#!/usr/bin/env python3
"""house_grade.py: propose a first-pass clip grade (Lumetri Basic Correction) in the kit's house style (skills/house-grade/SKILL.md).
Reads only (XML, proxies, LUT files); writes a table + a before/after contact sheet; applies NOTHING in Premiere.
Rules and numbers: skills/house-grade/SKILL.md (house defaults; the editor's MY_PREFERENCES.md overrides them).

  vpy house_grade.py propose --xml SEQ.xml --job "<job root>" --out DIR [--proxies DIR] [--convert-lut NAME.cube --neutral 110] [--look-lut NAME.cube --belmont 40]
                           [--night-after 18:45] [--scenes scenes.csv] [--sheet-max 80]
  vpy house_grade.py eval    --final EDITOR.xml [--start MINE.xml] --job ... --out DIR [same options]   (proposal vs the editor's values)

How it works
  1. Visible shots = V2 clips + the parts of V1 that V2 doesn't cover (other tracks ignored: layers, titles).
  2. Three frames per shot from the job's proxies (S-Log3), through the editor's look stack: the conversion LUT
     (--convert-lut, at --neutral %, not on DJI drone clips) then the creative look (--look-lut, at --belmont %), read from
     Premiere's LUT folder (Adobe/Common/LUTs/Creative) or a full path. Leave either out to skip that layer.
  3. Stats on that graded-with-no-clip-correction frame: luma p1/p5/p50/p90/p95/p99 (0-255), backlight (bright edges vs
     dark centre), neutral R-B and G-M, skin R-B.
  4. Scene from the camera clock (M01.XML CreationDate / DJI file name): getting_ready / day / night (--night-after),
     plus indoor-tungsten from the stats; override any clip with --scenes (csv: clip_prefix,scene).
  5. Rules (SKILL.md) -> Highlights, Shadows, Temperature, Tint, Exposure; then one value per source file and one
     Temperature/Tint per camera+scene group (the editor keeps same-source groups uniform).
  6. Contact sheet: left = look stack only, right = look stack + proposal through an APPROXIMATE Lumetri model
     (S-Log3 domain, calibrated to the house numbers). It is a preview, not Premiere's math.
"""
import sys, os, re, csv, glob, json, argparse, subprocess, datetime as dt
import xml.etree.ElementTree as ET
from urllib.parse import unquote
import numpy as np, cv2
from scipy.ndimage import map_coordinates

LUTDIR = os.path.expanduser('~/Library/Application Support/Adobe/Common/LUTs/Creative')
PARAMS = ('Highlights', 'Shadows', 'Temperature', 'Tint', 'Exposure')
W, H = 480, 270

# ---------------------------------------------------------------- XML
def first_vals(f):
    d = {}
    for p in f.findall('effect/parameter'):
        nm = p.findtext('name') or ''
        if nm in d or nm not in PARAMS + ('Contrast', 'Whites', 'Blacks', 'Saturation'): continue
        v = (p.findtext('value') or '').split(',')
        if len(v) > 1:
            try: d[nm] = float(v[1])
            except ValueError: pass
    return d

def shots(xmlp):
    seq = ET.parse(xmlp).getroot().find('.//sequence')
    tb = int(seq.findtext('rate/timebase') or 24); fps = tb * (1000 / 1001 if seq.findtext('rate/ntsc') == 'TRUE' else 1)
    files = {}
    for fe in ET.parse(xmlp).getroot().iter('file'):
        if fe.findtext('pathurl'): files[fe.get('id')] = unquote(fe.findtext('pathurl').replace('file://localhost', ''))
    tr = seq.findall('media/video/track')
    items = []
    for ti, t in enumerate(tr[:2]):
        for c in t.findall('clipitem'):
            s, e = int(c.findtext('start')), int(c.findtext('end'))
            if s < 0 or e <= s or c.findtext('enabled') == 'FALSE': continue
            fe = c.find('file'); path = files.get(fe.get('id')) if fe is not None else None
            if not path or path.lower().endswith(('.png', '.jpg', '.wav')): continue
            lum = {}
            for f in c.findall('filter'):
                if f.findtext('effect/effectid') == 'Lumetri': lum = first_vals(f); break
            items.append(dict(track=ti + 1, start=s, end=e, src_in=int(c.findtext('in')), name=c.findtext('name'),
                              path=path, lum=lum, has_lum=bool(lum)))
    # visible parts: V2 wins
    v2 = sorted((i['start'], i['end']) for i in items if i['track'] == 2)
    out = []
    for i in items:
        segs = [(i['start'], i['end'])]
        if i['track'] == 1:
            for a, b in v2:
                segs = [p for s, e in segs for p in ((s, min(e, a)), (max(s, b), e)) if p[1] - p[0] > 0]
        vis = sum(e - s for s, e in segs)
        if vis < 6: continue                                   # < 1/4 s visible: ignore
        s, e = max(segs, key=lambda x: x[1] - x[0])
        i.update(vis_start=s / fps, vis_end=e / fps, vis=vis / fps,
                 src_mid=(i['src_in'] + (s - i['start']) + (e - s) / 2) / fps, src_a=(i['src_in'] + (s - i['start'])) / fps,
                 src_b=(i['src_in'] + (e - i['start'])) / fps, t=s / fps)
        out.append(i)
    return sorted(out, key=lambda x: x['t'])

# ---------------------------------------------------------------- media
def base_clip(name):
    n = os.path.splitext(name)[0]
    m = re.match(r'(DJI_\d+|C\d{4})', n)
    return m.group(1) if m else n

def find_proxy(sh, proxies):
    stem = os.path.splitext(os.path.basename(sh['path']))[0]
    for cand in (stem, os.path.splitext(sh['name'])[0]):
        g = glob.glob(os.path.join(glob.escape(proxies), '**', glob.escape(cand) + '_Proxy.*'), recursive=True)
        if g: return g[0]
    return sh['path'] if os.path.exists(sh['path']) else None

def capture_time(sh, job):
    p = sh['path']; stem = os.path.splitext(os.path.basename(p))[0]
    m = re.match(r'DJI_(\d{14})', stem)
    if m: return dt.datetime.strptime(m.group(1), '%Y%m%d%H%M%S')
    c = base_clip(sh['name'])
    for x in glob.glob(os.path.join(glob.escape(job), '**', c + 'M01.XML'), recursive=True)[:1]:
        m = re.search(r'CreationDate value="([^"]+)"', open(x, errors='replace').read())
        if m: return dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=None)
    return None

def camera(sh):
    p = sh['path'].replace('\\', '/')
    if 'DJI' in os.path.basename(p) or '/Drone' in p: return 'drone'
    parts = p.split('/')
    return parts[-2] if len(parts) > 1 else 'cam'

def grab(src, t):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(t, 0):.3f}', '-i', src, '-frames:v', '1', '-vf', f'scale={W}:{H}',
                        '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], capture_output=True).stdout
    if len(r) != W * H * 3: return None
    return np.frombuffer(r, np.uint8).reshape(H, W, 3).astype(np.float64) / 255

# ---------------------------------------------------------------- look stack
def loadcube(p):
    r = [l.split() for l in open(p, errors='replace') if l.strip() and l.strip()[0] in '0123456789-.']
    n = round(len(r) ** (1 / 3)); return np.array(r, float).reshape(n, n, n, 3)

def apply_cube(x, C, inten):
    n = C.shape[0]; s = x.reshape(-1, 3); c = np.clip(s, 0, 1) * (n - 1); co = [c[:, 2], c[:, 1], c[:, 0]]
    o = np.stack([map_coordinates(C[..., k], co, order=1, mode='nearest') for k in range(3)], -1)
    return np.clip(s + inten * (o - s), 0, 1).reshape(x.shape)

class Look:
    convert = look = None
    def __init__(s, neutral, belmont):
        lut = lambda n: loadcube(n if os.path.isabs(n) else os.path.join(LUTDIR, n)) if n else None
        s.N = lut(Look.convert); s.B = lut(Look.look)
        s.n, s.b = neutral / 100, belmont / 100
    def __call__(s, x, drone=False):
        if not drone and s.N is not None: x = apply_cube(x, s.N, s.n)
        return apply_cube(x, s.B, s.b) if s.B is not None else x

# Approximate clip Lumetri, applied BEFORE the look (as in Premiere). S-Log3 code <-> linear.
def slog3_to_lin(v):
    return np.where(v >= 171.2102946929 / 1023, (10 ** ((v * 1023 - 420) / 261.5)) * 0.19 - 0.01, (v * 1023 - 95) * 0.01125 / (171.2102946929 - 95))
def lin_to_slog3(x):
    return np.where(x >= 0.01125, (420 + np.log10(np.maximum(x + 0.01, 1e-9) / 0.19) * 261.5) / 1023, (x * (171.2102946929 - 95) / 0.01125 + 95) / 1023)
def smooth(a, b, v): t = np.clip((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

KH, KS, KT, KTi = 0.6, 0.6, 0.008, 0.006   # preview calibration (SKILL.md): H+50 -> p95 +29, S-25 -> lifted p5 -18, T-10 -> R-B -10
def lumetri(x, H=0, S=0, T=0, Ti=0, E=0, drone=False):
    if drone:       # Rec.709-ish drone renders: work on display values directly
        lin = np.clip(x, 0, 1) ** 2.4
    else:
        lin = np.maximum(slog3_to_lin(x), 0)
    g = np.array([1 + KT * T, 1 - KTi * Ti, 1 - KT * T])     # Tint + = magenta (less green)
    lin = lin * g * (2 ** E)
    v = np.clip(lin, 0, None) ** (1 / 2.4) if drone else lin_to_slog3(lin)
    y = (v * np.array([.2126, .7152, .0722])).sum(-1, keepdims=True)
    lo, hi = (0.1, 0.55) if drone else (0.3, 0.62)
    wh = smooth(lo + 0.15, hi + 0.1, y); ws = 1 - smooth(lo - 0.1, lo + 0.25, y)
    v = v + (H / 100) * KH * wh * (1 - v) * 1.6 + (S / 100) * KS * ws * np.where(S > 0, 1 - v, v) * 1.6
    return np.clip(v, 0, 1)

# ---------------------------------------------------------------- stats
def stats(img):
    x = img * 255; R, G, B = x[..., 0], x[..., 1], x[..., 2]
    Y = .2126 * R + .7152 * G + .0722 * B
    p = np.percentile(Y, [1, 5, 50, 90, 95, 99])
    ch = x.max(-1) - x.min(-1); neu = (ch < 25) & (Y > 40) & (Y < 225)
    sk = (R > G) & (G > B) & (R - B > 15) & (R - B < 90) & (Y > 60) & (Y < 210)
    m = lambda k, v: float(v[k].mean()) if k.sum() > 300 else np.nan
    h, w = Y.shape; edge = np.concatenate([Y[:h // 5].ravel(), Y[:, :w // 8].ravel(), Y[:, -w // 8:].ravel()])
    centre = Y[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    return dict(p1=p[0], p5=p[1], p50=p[2], p90=p[3], p95=p[4], p99=p[5], clip=float((Y > 250).mean() * 100),
                nRB=m(neu, R - B), nGM=m(neu, G - (R + B) / 2), skRB=m(sk, R - B), skin=float(sk.mean() * 100),
                back=float(np.percentile(edge, 80) - np.median(centre)), RB=float((R - B).mean()), GM=float((G - (R + B) / 2).mean()))

# ---------------------------------------------------------------- rules (SKILL.md, "The numbers")
# Fitted on the editor's own values (Nov 2026).
RULES = dict(
    H=dict(getting_ready=50, day=40, night=52, drone=85),   # Highlights per scene (house medians: 50 / 37 / 51, drones 80-100)
    H_p95=-0.15, p95_ref=dict(getting_ready=170, day=185, night=140),   # a little less on shots that are already bright
    H_clip=3.0, H_clip_cap=20,                              # >3% of the frame already clipped: cap (white drapes, sky)
    H_min=15, H_max=90,
    S_p5_knee=24, S_slope=-0.9, S_min=-42,                 # Shadows = -0.9 per graded p5 point above 24, floor -42 (r = -0.84)
    S_drone=-62, S_dark=10, dark_p50=30,                    # drones get the house drone pair; small lift only on truly dark day shots
    T_skin_hot=48, T_hot=-6,                                # skin reads very warm (skin R-B > 48): cool it (the house values go -10..-18 on the worst)
    T_skin_cool=24, T_cool=8,                               # daylight skin reads blue (skin R-B < 24, shade after sunset): warm it
    Ti_gm=-4, Ti_k=0.4, Ti_max=3,                           # only magenta casts (neutral G-M < -4) get Tint toward green
    E_dark=0.3, E_dark_p50=30,                              # Exposure only for a really dark shot
)

def scene_of(sh, R, night_after, gr_before):
    if sh.get('scene_override'): return sh['scene_override']
    if sh['cam'] == 'drone': return 'drone'
    t = sh.get('ctime')
    if t is not None and night_after and t.time() >= night_after: return 'night'
    if t is not None and gr_before and t.time() < gr_before: return 'getting_ready'
    if t is not None and night_after: return 'day'
    st = sh['st']
    return 'night' if (st['p50'] < 70 and st['RB'] > 12) else 'day'

def propose_one(sh, R=RULES):
    st, sc = sh['st'], sh['scene']
    if sc == 'drone':
        return dict(Highlights=R['H']['drone'], Shadows=R['S_drone'], Temperature=0.0, Tint=0.0, Exposure=0.0)
    H = R['H'].get(sc, R['H']['day']) + R['H_p95'] * (st['p95'] - R['p95_ref'].get(sc, 185))
    if st['clip'] > R['H_clip']: H = min(H, R['H_clip_cap'])
    H = float(np.clip(H, R['H_min'], R['H_max']))
    S = float(np.clip(R['S_slope'] * (st['p5'] - R['S_p5_knee']), R['S_min'], 0))
    if S == 0 and sc == 'day' and st['p50'] < R['dark_p50']: S = R['S_dark']
    sk = st['skRB']; T = 0.0
    if not np.isnan(sk) and sk > R['T_skin_hot']: T = R['T_hot']
    elif not np.isnan(sk) and sk < R['T_skin_cool'] and sc == 'day': T = R['T_cool']
    Ti = 0.0
    if not np.isnan(st['nGM']) and st['nGM'] < R['Ti_gm']: Ti = max(R['Ti_k'] * st['nGM'], -R['Ti_max'])
    E = R['E_dark'] if (st['p50'] < R['E_dark_p50'] and sc != 'night') else 0.0
    return dict(Highlights=H, Shadows=S, Temperature=T, Tint=Ti, Exposure=E)

def match_multicam(rows, window=90.0, kH=0.6, kT=0.5):
    """Fast-cut multicam sections (toasts, speeches): within a window, cameras other than the main one get their
    Highlights / Temperature shifted so their p90-ish brightness (p95 here) and R-B land on the main camera's
    (the editor matched the toast cams this way). Off by default (--match); see SKILL.md."""
    for r in rows:
        if r['cam'] == 'drone': continue
        win = [x for x in rows if abs(x['t'] - r['t']) <= window / 2 and x['scene'] == r['scene'] and x['cam'] != 'drone']
        cams = {}
        for x in win: cams[x['cam']] = cams.get(x['cam'], 0) + x['vis']
        if len(cams) < 2: continue
        ref = max(cams, key=cams.get)
        if r['cam'] == ref: continue
        a = [x for x in win if x['cam'] == ref]; b = [x for x in win if x['cam'] == r['cam']]
        dp = np.median([x['st']['p95'] for x in a]) - np.median([x['st']['p95'] for x in b])
        drb = np.median([x['st']['RB'] for x in a]) - np.median([x['st']['RB'] for x in b])
        r['prop']['Highlights'] = float(np.clip(r['prop']['Highlights'] + kH * dp, RULES['H_min'], RULES['H_max']))
        r['prop']['Temperature'] = float(np.clip(r['prop']['Temperature'] + kT * drb, -20, 20))
        r['matched_to'] = ref

def uniform(rows):
    """One value per source file (median over its uses); Temperature/Tint shared per camera+scene group."""
    by = {}
    for r in rows: by.setdefault(base_clip(r['name']), []).append(r)
    for g in by.values():
        for k in PARAMS:
            m = float(np.median([r['prop'][k] for r in g]))
            for r in g: r['prop'][k] = m
    grp = {}
    for r in rows: grp.setdefault((r['cam'], r['scene']), []).append(r)
    for g in grp.values():
        for k in ('Temperature', 'Tint'):
            m = float(np.median([r['prop'][k] for r in g]))
            for r in g:
                if abs(r['prop'][k] - m) < 5: r['prop'][k] = m
    for r in rows:
        p = r['prop']
        for k in ('Highlights', 'Shadows', 'Temperature', 'Tint'): p[k] = int(round(p[k]))
        p['Exposure'] = round(p['Exposure'], 2)

# ---------------------------------------------------------------- pipeline
def measure(xmlp, a):
    Look.convert, Look.look = a.convert_lut, a.look_lut
    look = Look(a.neutral, a.belmont)
    prox = a.proxies or os.path.join(a.job, '_edit', 'proxies')
    na = dt.time.fromisoformat(a.night_after) if a.night_after else None
    gb = dt.time.fromisoformat(a.gr_before) if a.gr_before else None
    over = {}
    if a.scenes:
        for row in csv.reader(open(a.scenes)):
            if row and not row[0].startswith('#'): over[row[0].strip()] = row[1].strip()
    cache = os.path.join(a.out, 'frames'); os.makedirs(cache, exist_ok=True)
    rows = []
    for sh in shots(xmlp):
        src = find_proxy(sh, prox)
        if not src: print('no media for', sh['name'], file=sys.stderr); continue
        sh['cam'] = camera(sh); sh['ctime'] = capture_time(sh, a.job)
        key = f"{os.path.basename(src)}_{sh['src_mid']:.2f}"
        fp = os.path.join(cache, key + '.npz')
        if os.path.exists(fp): raw = np.load(fp)['raw']
        else:
            fr = [grab(src, sh['src_a'] + f * (sh['src_b'] - sh['src_a'])) for f in (0.2, 0.5, 0.8)]
            fr = [f for f in fr if f is not None]
            if not fr: print('decode failed', src, file=sys.stderr); continue
            raw = np.stack(fr); np.savez_compressed(fp, raw=(raw * 255).astype(np.uint8)); raw = (raw * 255).astype(np.uint8)
        raw = raw.astype(np.float64) / 255
        drone = sh['cam'] == 'drone'
        graded = [look(f, drone) for f in raw]
        ss = [stats(g) for g in graded]
        sh['st'] = {k: float(np.nanmedian([s[k] for s in ss])) if not all(np.isnan(s[k]) for s in ss) else np.nan for k in ss[0]}
        for pre, sc in over.items():
            if base_clip(sh['name']).startswith(pre) or sh['name'].startswith(pre): sh['scene_override'] = sc
        sh['scene'] = scene_of(sh, RULES, na, gb)
        sh['raw'] = raw[len(raw) // 2]; sh['graded'] = graded[len(graded) // 2]
        rows.append(sh)
    return rows, look

def sheet(rows, look, path, maxn):
    sel = rows if len(rows) <= maxn else [rows[i] for i in np.linspace(0, len(rows) - 1, maxn).astype(int)]
    tw, th = 320, 180; cols = 2; cells = []
    for r in sel:
        p = r['prop']; drone = r['cam'] == 'drone'
        after = look(lumetri(r['raw'], p['Highlights'], p['Shadows'], p['Temperature'], p['Tint'], p['Exposure'], drone), drone)
        a = cv2.resize((r['graded'] * 255).astype(np.uint8), (tw, th)); b = cv2.resize((after * 255).astype(np.uint8), (tw, th))
        pair = np.concatenate([a, np.full((th, 4, 3), 255, np.uint8), b], 1)
        lab = np.full((26, pair.shape[1], 3), 20, np.uint8)
        txt = f"{r['t']:6.1f}s {base_clip(r['name'])} {r['scene'][:5]}  H{p['Highlights']:+d} S{p['Shadows']:+d} T{p['Temperature']:+d} Ti{p['Tint']:+d}" + (f" E{p['Exposure']:+.2f}" if p['Exposure'] else '')
        cv2.putText(lab, txt, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (235, 235, 235), 1, cv2.LINE_AA)
        cells.append(np.concatenate([lab, pair], 0))
    while len(cells) % cols: cells.append(np.zeros_like(cells[0]))
    gap = lambda c: np.concatenate([c, np.full((c.shape[0], 10, 3), 0, np.uint8)], 1)
    rws = [np.concatenate([gap(c) for c in cells[i:i + cols]], 1) for i in range(0, len(cells), cols)]
    head = np.full((40, rws[0].shape[1], 3), 0, np.uint8)
    cv2.putText(head, "each pair: LEFT look layers only | RIGHT + proposed clip Lumetri (approximate preview)", (8, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
    img = np.concatenate([head] + rws, 0)
    cv2.imwrite(path, cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])

def write_table(rows, out, extra=None):
    cols = ['t', 'track', 'clip', 'cam', 'ctime', 'scene', 'p1', 'p5', 'p50', 'p95', 'p99', 'clip%', 'back', 'nRB', 'nGM', 'skRB'] + [f'prop_{k}' for k in PARAMS]
    if extra: cols += extra
    with open(os.path.join(out, 'proposal.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(cols)
        for r in rows:
            st = r['st']
            line = [f"{r['t']:.2f}", r['track'], r['name'], r['cam'], r['ctime'].strftime('%H:%M:%S') if r.get('ctime') else '', r['scene']] + [f"{st[k]:.1f}" for k in ('p1', 'p5', 'p50', 'p95', 'p99', 'clip', 'back', 'nRB', 'nGM', 'skRB')] + [r['prop'][k] for k in PARAMS]
            if extra: line += [r.get(k, '') for k in extra]
            w.writerow(line)
    with open(os.path.join(out, 'proposal.md'), 'w') as f:
        f.write('| time | V | clip | scene | p5 | p50 | p95 | Highlights | Shadows | Temp | Tint | Exposure |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n')
        for r in rows:
            p, st = r['prop'], r['st']
            f.write(f"| {r['t']:.1f} | V{r['track']} | {r['name']} | {r['scene']} | {st['p5']:.0f} | {st['p50']:.0f} | {st['p95']:.0f} | {p['Highlights']} | {p['Shadows']} | {p['Temperature']} | {p['Tint']} | {p['Exposure']} |\n")

def cmd_propose(a):
    os.makedirs(a.out, exist_ok=True)
    rows, look = measure(a.xml, a)
    for r in rows: r['prop'] = propose_one(r)
    if a.match: match_multicam(rows)
    uniform(rows); write_table(rows, a.out)
    sheet(rows, look, os.path.join(a.out, 'contact_sheet.jpg'), a.sheet_max)
    print(f"{len(rows)} shots -> {a.out}/proposal.csv, proposal.md, contact_sheet.jpg (nothing applied)")

def touched_keys(pairs):
    """(clip, source in) of shots whose Lumetri the editor changed between a before/after XML pair, or that carry
    non-round values (editors drag sliders; Claude's values are whole numbers)."""
    ch = set()
    for pr in pairs or []:
        bx, ax = pr.split(':', 1) if os.path.exists(pr.split(':', 1)[0]) else pr.rsplit(':', 1)
        bi = {(x['name'], x['src_in']): x['lum'] for x in shots(bx)}
        for x in shots(ax):
            k = (x['name'], x['src_in'])
            if k in bi and any(abs(x['lum'].get(q, 0) - bi[k].get(q, 0)) > 0.01 for q in PARAMS): ch.add(k)
    return ch

def cmd_eval(a):
    os.makedirs(a.out, exist_ok=True)
    rows, look = measure(a.final, a)
    start = {(x['name'], x['src_in']): x['lum'] for x in shots(a.start)} if a.start else {}
    ch = touched_keys(a.pass_pair)
    for r in rows:
        r['prop'] = propose_one(r)
        r['tim'] = {k: r['lum'].get(k, 0.0) for k in PARAMS}
        r['mine'] = {k: start.get((r['name'], r['src_in']), {}).get(k, 0.0) for k in PARAMS}
        r['touched'] = (r['name'], r['src_in']) in ch or any(abs(r['tim'][k] - round(r['tim'][k])) > 0.05 for k in PARAMS[:4])
    if a.match: match_multicam(rows)
    uniform(rows)
    ex = ['touched'] + [f'tim_{k}' for k in PARAMS] + ([f'start_{k}' for k in PARAMS] if a.start else [])
    for r in rows:
        for k in PARAMS:
            r[f'tim_{k}'] = round(r['tim'][k], 2)
            if a.start: r[f'start_{k}'] = r['mine'][k]
    write_table(rows, a.out, ex)
    sheet(rows, look, os.path.join(a.out, 'contact_sheet.jpg'), a.sheet_max)
    rep = '## Shots the editor set by hand (changed in their passes or non-round values)\n\n' + report([r for r in rows if r['touched']], bool(a.start))
    rep += '\n## Every visible shot (vs the values the film shipped with)\n\n' + report(rows, bool(a.start))
    open(os.path.join(a.out, 'eval.md'), 'w').write(rep); print(rep)

def report(rows, has_start):
    L = ['| param | n | proposal MAE | proposal within tol | no-correction MAE | ' + ('start XML MAE | ' if has_start else '') + 'the editor median |',
         '|---|---|---|---|---|' + ('---|' if has_start else '') + '---|']
    for k in PARAMS:
        t = np.array([r['tim'][k] for r in rows]); p = np.array([r['prop'][k] for r in rows])
        tol = 0.2 if k == 'Exposure' else (10 if k in ('Highlights', 'Shadows') else 4)
        line = f"| {k} | {len(t)} | {np.mean(np.abs(p - t)):.2f} | {np.mean(np.abs(p - t) <= tol) * 100:.0f}% (±{tol}) | {np.mean(np.abs(t)):.2f} | "
        if has_start:
            m = np.array([r['mine'][k] for r in rows]); line += f"{np.mean(np.abs(m - t)):.2f} | "
        L.append(line + f"{np.median(t):.1f} |")
    L.append('')
    L.append('By scene: MAE Highlights / Shadows / Temperature / Tint (the editor median in brackets)')
    for sc in sorted(set(r['scene'] for r in rows)):
        g = [r for r in rows if r['scene'] == sc]
        e = [np.mean([abs(r['prop'][k] - r['tim'][k]) for r in g]) for k in PARAMS[:4]]
        tm = [np.median([r['tim'][k] for r in g]) for k in PARAMS[:4]]
        L.append(f"- {sc} (n={len(g)}): " + ' / '.join(f"{x:.1f} [{y:.0f}]" for x, y in zip(e, tm)))
    return '\n'.join(L) + '\n'

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for n in ('propose', 'eval'):
        s = sub.add_parser(n)
        if n == 'propose': s.add_argument('--xml', required=True)
        else:
            s.add_argument('--final', required=True); s.add_argument('--start', help='XML of the state before the editor (baseline)')
            s.add_argument('--pass-pair', nargs='*', help='BEFORE.xml:AFTER.xml of each editor pass (finds the shots they set)')
        s.add_argument('--job', required=True); s.add_argument('--out', required=True); s.add_argument('--proxies')
        s.add_argument('--neutral', type=float, default=110); s.add_argument('--belmont', type=float, default=40)
        s.add_argument('--convert-lut', help='log -> Rec.709 conversion LUT (.cube name in Premiere\'s LUT folder or a path)'); s.add_argument('--look-lut', help='creative look LUT on top')
        s.add_argument('--night-after', default=None); s.add_argument('--gr-before', default=None)
        s.add_argument('--scenes'); s.add_argument('--sheet-max', type=int, default=80)
        s.add_argument('--match', action='store_true', help='measure-then-match cameras in multicam sections')
    a = ap.parse_args()
    {'propose': cmd_propose, 'eval': cmd_eval}[a.cmd](a)

if __name__ == '__main__':
    main()
