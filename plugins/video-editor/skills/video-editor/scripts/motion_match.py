#!/usr/bin/env python3
"""motion_match.py: measure a graphic move in a reference video (reel, ad, motion design), fit its timing and easing,
and rebuild it as Premiere layers with per-frame keyframes; then measure the rebuild against the reference.
Method borrowed from reanimate (MIT, github.com/NiazMorshed2007/reanimate; no code copied): spec the motion, rebuild,
compare frame by frame, repeat. Recipe and measured accuracy: recipes/motion-match.md.

  vpy motion_match.py measure  cfg.json --out ref/                    track.json + fit.json + spec.md (timing table) + strip.jpg
  vpy motion_match.py premiere cfg.json --fit ref/fit.json --out DIR --t0 S [--dur S] [--fps 29.97] [--name N] [--no-linear] [--nest]
        element layers (ProRes 4444 + alpha) + FCP XML, one keyframe per frame (Opacity, Scale, Position); sequence frame 0 = t0
  vpy motion_match.py compare  --ref ref/ --clone clone/ --out report.md   timing at 10/50/90% of each move, worst frame gap
  vpy motion_match.py rebuild  cfg.json --fit ref/fit.json --out test.mp4  synthetic render (offline self-test of the fit)
  vpy motion_match.py keys     --fit ref/fit.json --fps 29.97 --out keys.json   dense keys + AE 2-key ease values

cfg.json: {"video":..., "start":s, "end":s, "settle":s (all elements at rest), "plate":s|"black" (clean background),
           "work_scale":0.5, "elements":[{"name":..., "box":[x,y,w,h] (source px, at settle),
           "method":"blob"|"template", "margin":0.3}]}
  blob     = solid panel over the plate: position/scale from its bounding box, opacity from its difference to the plate.
  template = small element (icon, word) on a flat panel: matched against its settled look, background = ring median.
  An element whose box sits inside a blob is its child: its opacity is reported as its own (not times the panel's).
To measure a Premiere export of the rebuild: copy cfg.json, set "video" to the export, start/end/settle in sequence
time and "time_offset": t0, then measure + compare.
Channels: x, y (box centre, source px), scale (% of settled), opacity (% of settled).
Limits: one element per box, no rotation, flat or known backgrounds, position unreadable while an element is under ~15%
opacity; spring/bounce moves are flagged (dense keys carry them exactly)."""
import argparse, json, os, subprocess, sys
import numpy as np, cv2
from scipy.optimize import least_squares

def probe(video):
    o = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate',
                        '-of', 'json', video], capture_output=True, text=True, check=True).stdout
    s = json.loads(o)['streams'][0]; n, d = s['r_frame_rate'].split('/')
    return s['width'], s['height'], float(n) / float(d)

def frames(video, start, end, ws):
    W, H, fps = probe(video); w, h = int(W * ws) // 2 * 2, int(H * ws) // 2 * 2
    p = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{start:.4f}', '-i', video, '-t', f'{end - start:.4f}',
                        '-vf', f'scale={w}:{h}:flags=area', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], capture_output=True, check=True).stdout
    a = np.frombuffer(p, np.uint8).reshape(-1, h, w, 3)
    return a, fps, (W, H)

def grab(video, t, ws):
    a, _, _ = frames(video, t, t + 0.001 + 1 / 120, ws); return a[0]

def gray(a): return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)

def ring_median(g, x, y, w, h, pad):
    H, W = g.shape; x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
    m = np.ones((y1 - y0, x1 - x0), bool); m[y - y0:y - y0 + h, x - x0:x - x0 + w] = False
    return float(np.median(g[y0:y1, x0:x1][m]))

def load_cfg(p):
    c = json.load(open(p)); c.setdefault('work_scale', 0.5); c.setdefault('plate', 'black')
    for e in c['elements']: e.setdefault('method', 'blob'); e.setdefault('margin', 0.3)
    return c

# ---------------- measure ----------------
def measure(cfg, video=None):
    v = video or cfg['video']; ws = cfg['work_scale']
    F, fps, (W, H) = frames(v, cfg['start'], cfg['end'], ws)
    settle = gray(grab(v, cfg['settle'], ws))
    plate = np.zeros_like(settle) if cfg['plate'] == 'black' else gray(grab(v, cfg['plate'], ws))
    tracks = {}
    for e in cfg['elements']:
        bx, by, bw, bh = [int(round(q * ws)) for q in e['box']]
        mx, my = int(bw * e['margin']) + 4, int(bh * e['margin']) + 4
        sx0, sy0 = max(0, bx - mx), max(0, by - my); sx1, sy1 = min(settle.shape[1], bx + bw + mx), min(settle.shape[0], by + bh + my)
        rows = []
        if e['method'] == 'blob':
            ref = np.abs(settle - plate)[by:by + bh, bx:bx + bw]; iy, ix = bh // 10, bw // 10
            ref_level = float(np.median(ref[iy:bh - iy, ix:bw - ix]))
            for i, f in enumerate(F):
                d = np.abs(gray(f) - plate)[sy0:sy1, sx0:sx1]; m = (d > 8).astype(np.uint8)
                m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
                n, lab, st, _ = cv2.connectedComponentsWithStats(m)
                r = dict(t=cfg['start'] + i / fps, x=None, y=None, scale=None, opacity=0.0)
                if n > 1:
                    k = 1 + int(np.argmax(st[1:, 4])); X, Y, w_, h_, area = st[k]
                    if area > 0.02 * bw * bh:
                        jy, jx = h_ // 10, w_ // 10; lvl = float(np.median(d[Y + jy:Y + h_ - jy, X + jx:X + w_ - jx]))
                        r.update(x=(sx0 + X + w_ / 2) / ws, y=(sy0 + Y + h_ / 2) / ws, scale=100 * (w_ / bw + h_ / bh) / 2,
                                 opacity=min(150.0, 100 * lvl / max(ref_level, 1e-3)))
                rows.append(r)
        else:
            T = settle[by:by + bh, bx:bx + bw]; tb = ring_median(settle, bx, by, bw, bh, max(4, bw // 8)); DT = T - tb
            scales = np.arange(0.6, 1.41, 0.04)
            for i, f in enumerate(F):
                g = gray(f); S = g[sy0:sy1, sx0:sx1]
                fb = ring_median(g, bx, by, bw, bh, max(4, bw // 8)); DS = S - fb
                best = (-2, None)
                def try_s(s):
                    nonlocal best
                    tw, th = max(4, int(bw * s)), max(4, int(bh * s))
                    if tw >= DS.shape[1] or th >= DS.shape[0]: return
                    t_ = cv2.resize(DT, (tw, th), interpolation=cv2.INTER_AREA)
                    if t_.std() < 1e-3: return
                    R = cv2.matchTemplate(DS, t_, cv2.TM_CCOEFF_NORMED); _, mv, _, ml = cv2.minMaxLoc(R)
                    if mv > best[0]: best = (mv, (s, ml, t_))
                for s in scales: try_s(s)
                if best[1] is not None:
                    s0 = best[1][0]
                    for s in np.arange(s0 - 0.04, s0 + 0.041, 0.005): try_s(s)
                r = dict(t=cfg['start'] + i / fps, x=None, y=None, scale=None, opacity=0.0, score=best[0])
                if best[1] is not None and best[0] > 0.5:
                    s, (lx, ly), t_ = best[1]; th, tw = t_.shape; P = DS[ly:ly + th, lx:lx + tw]
                    a = float((P * t_).sum() / max((t_ * t_).sum(), 1e-6))
                    r.update(opacity=max(0.0, 100 * a))
                    if a > 0.15: r.update(x=(sx0 + lx + tw / 2) / ws, y=(sy0 + ly + th / 2) / ws, scale=100 * s)
                rows.append(r)
        tracks[e['name']] = rows
    # an element inside a blob panel is seen through the panel's fade: report its own opacity (what a layer above needs)
    for e in cfg['elements']:
        x, y, w, h = e['box']
        par = [q for q in cfg['elements'] if q is not e and q['method'] == 'blob' and q['box'][0] <= x and q['box'][1] <= y
               and q['box'][0] + q['box'][2] >= x + w and q['box'][1] + q['box'][3] >= y + h]
        if not par: continue
        e['parent'] = par[0]['name']
        for r, pr in zip(tracks[e['name']], tracks[par[0]['name']]):
            if r['opacity'] > 0: r['opacity'] = min(100.0, 100 * r['opacity'] / max(pr['opacity'], 5.0))
    return dict(video=v, fps=fps, size=[W, H], start=cfg['start'], end=cfg['end'], tracks=tracks)

# ---------------- fit ----------------
def bez(u, x1, y1, x2, y2):
    u = np.clip(u, 0, 1); s = u.copy()
    for _ in range(8):
        bx = 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s ** 2 * x2 + s ** 3 - u
        dx = 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s ** 2 * (1 - x2)
        s = np.clip(s - bx / np.where(np.abs(dx) < 1e-6, 1e-6, dx), 0, 1)
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s ** 2 * y2 + s ** 3

PRESETS = {'linear': (0, 0, 1, 1), 'AE Easy Ease (33/33)': (1 / 3, 0, 2 / 3, 1), 'Easy Ease Out (33)': (1 / 3, 0, 1, 1),
           'Easy Ease In (33)': (0, 0, 2 / 3, 1), 'strong ease-out (expo)': (0.16, 1, 0.3, 1),
           'ease-out cubic': (0.33, 1, 0.68, 1), 'back-out (overshoot)': (0.34, 1.56, 0.64, 1)}
MIN_RANGE = dict(x=3, y=3, scale=3, opacity=4)

def fit_channel(t, v, ch):
    ok = np.array([q is not None for q in v]); t = np.asarray(t)[ok]; v = np.array([q for q in v if q is not None], float)
    if len(v) < 5: return None
    a, b = float(np.median(v[:3])), float(np.median(v[-3:]))
    if ch == 'opacity': a, b = (0.0, b) if b > a else (a, 0.0)   # fades run from/to 0 even when the window starts mid-fade
    rng = b - a
    if abs(rng) < MIN_RANGE[ch] and np.ptp(v) < 2 * MIN_RANGE[ch]: return dict(static=True, value=float(np.median(v)))
    p = (v - a) / rng; dt = t[1] - t[0]
    i0 = int(np.argmax(p > 0.05)); i1 = len(p) - 1 - int(np.argmax((np.abs(p - 1) > 0.05)[::-1]))
    t0g, Tg = t[max(i0 - 1, 0)], max(t[min(i1 + 1, len(t) - 1)] - t[max(i0 - 1, 0)], 2 * dt)
    def model(q, tt): t0, T, x1, y1, x2, y2 = q; return bez((tt - t0) / max(T, 1e-3), x1, y1, x2, y2)
    best = None
    for init in [(1 / 3, 0, 2 / 3, 1), (0.2, 0.8, 0.4, 1), (0.4, 0, 1, 1), (0.3, 1.3, 0.6, 1)]:
        r = least_squares(lambda q: model(q, t) - p, [t0g, Tg, *init],
                          bounds=([t[0] - 0.5, dt, 0, -1, 0, -1], [t[-1], t[-1] - t[0] + 0.5, 1, 2, 1, 2.5]))
        if best is None or r.cost < best.cost: best = r
    free_rms = float(np.sqrt(np.mean((model(best.x, t) - p) ** 2))); preset = None
    for k, bz in PRESETS.items():   # a named preset wins unless the free curve fits clearly better (1% of the move)
        r = least_squares(lambda q: bez((t - q[0]) / max(q[1], 1e-3), *bz) - p, [t0g, Tg],
                          bounds=([t[0] - 0.5, dt], [t[-1], t[-1] - t[0] + 0.5]))
        e = float(np.sqrt(np.mean(r.fun ** 2)))
        if e <= free_rms + 0.01 and (preset is None or e < preset[1]): preset = (k, e, [*r.x, *bz])
    if preset: best.x = np.array(preset[2], float)
    t0, T, x1, y1, x2, y2 = best.x; res = model(best.x, t) - p; rms = float(np.sqrt(np.mean(res ** 2)))
    after = p[t > t0 + T] - 1; osc = int(np.sum(np.diff(np.sign(after[np.abs(after) > 0.03])) != 0)) if len(after) > 2 else 0
    u = np.linspace(0, 1, 101); mine = bez(u, x1, y1, x2, y2)
    near = min(PRESETS, key=lambda k: np.sqrt(np.mean((bez(u, *PRESETS[k]) - mine) ** 2)))
    near_rms = float(np.sqrt(np.mean((bez(u, *PRESETS[near]) - mine) ** 2)))
    d = rng / T; lin = (preset and preset[0] == 'linear') or (near == 'linear' and near_rms < 0.03)
    cx1, cx2 = max(x1, 0.05), min(x2, 0.95)   # AE speed is undefined at 0% influence: clamp
    return dict(static=False, start=float(t0), duration=float(T), frm=a, to=b, bezier=[round(float(q), 3) for q in (x1, y1, x2, y2)],
                fit_rms_pct=round(100 * rms, 1), overshoot_pct=round(100 * max(0.0, float(p.max()) - 1), 1), spring_like=osc >= 2,
                preset=preset[0] if preset else None, nearest=near, nearest_rms_pct=round(100 * near_rms, 1),
                ae=dict(linear=True, speed=round(float(d), 2)) if lin else
                   dict(out_influence=round(100 * cx1, 1), out_speed=round(float(y1 / cx1 * d), 2),
                        in_influence=round(100 * (1 - cx2), 1), in_speed=round(float((1 - y2) / (1 - cx2) * d), 2)))

def fit(track):
    out = {}
    for name, rows in track['tracks'].items():
        t = [r['t'] for r in rows]; out[name] = {ch: fit_channel(t, [r[ch] for r in rows], ch) for ch in ('x', 'y', 'scale', 'opacity')}
    return out

UNITS = dict(x='px', y='px', scale='%', opacity='%')
def spec_md(track, fits):
    fps = track['fps']; L = [f"# Motion spec: {os.path.basename(track['video'])} {track['start']:.2f}-{track['end']:.2f} s ({fps:g} fps)", '',
                             '| element | channel | start (s) | duration | from -> to | curve (cubic-bezier) | nearest preset | AE ease out / in (influence %, speed) | fit err | overshoot |',
                             '|---|---|---|---|---|---|---|---|---|---|']
    for n, chs in fits.items():
        for ch, f in chs.items():
            if f is None: continue
            if f['static']: L.append(f"| {n} | {ch} | static | | {f['value']:.1f} {UNITS[ch]} | | | | | |"); continue
            ae = f['ae']; aes = 'Linear keys' if ae.get('linear') else f"{ae['out_influence']}% {ae['out_speed']} / {ae['in_influence']}% {ae['in_speed']}"
            L.append(f"| {n} | {ch} | {f['start']:.3f} | {1000 * f['duration']:.0f} ms ({f['duration'] * fps:.1f} fr) | "
                                   f"{f['frm']:.1f} -> {f['to']:.1f} {UNITS[ch]} | {('= ' + f['preset']) if f.get('preset') else tuple(f['bezier'])} | {f['nearest']} ({f['nearest_rms_pct']}%) | "
                                   f"{aes} | {f['fit_rms_pct']}% | "
                                   f"{f['overshoot_pct']}%{' SPRING: use dense keys' if f['spring_like'] else ''} |")
    return '\n'.join(L) + '\n'

def strip(cfg, out, video=None):
    v = video or cfg['video']; F, fps, _ = frames(v, cfg['start'], cfg['end'], 0.25)
    xs = [e['box'] for e in cfg['elements']]; x0 = min(b[0] for b in xs) - 40; y0 = min(b[1] for b in xs) - 40
    x1 = max(b[0] + b[2] for b in xs) + 40; y1 = max(b[1] + b[3] for b in xs) + 40
    c = [f[max(0, y0 // 4):y1 // 4, max(0, x0 // 4):x1 // 4] for f in F[::max(1, round(fps / 30))]]
    cols = 10; c += [np.zeros_like(c[0])] * (-len(c) % cols)
    cv2.imwrite(out, np.vstack([np.hstack(c[i:i + cols]) for i in range(0, len(c), cols)]))

# ---------------- rebuild (synthetic test render) ----------------
def curve(f, t):
    if f is None: return None
    if f['static']: return np.full_like(t, f['value'])
    return f['frm'] + (f['to'] - f['frm']) * bez((t - f['start']) / f['duration'], *f['bezier'])

def rebuild(cfg, fits, out):
    v = cfg['video']; W, H, fps = probe(v); settle = grab(v, cfg['settle'], 1.0).astype(np.float32)
    plate = np.zeros_like(settle) if cfg['plate'] == 'black' else grab(v, cfg['plate'], 1.0).astype(np.float32)
    els = sorted(cfg['elements'], key=lambda e: -e['box'][2] * e['box'][3]); sprites = {}
    for e in els:
        x, y, w, h = e['box']; s = settle[y:y + h, x:x + w].copy()
        if e['method'] == 'blob':
            for c in cfg['elements']:  # paint children out of the parent sprite
                cx, cy, cw, ch = c['box']
                if c is not e and cx >= x and cy >= y and cx + cw <= x + w and cy + ch <= y + h:
                    g = gray(settle.astype(np.uint8)); q = 8   # pad past antialiased edges
                    s[max(0, cy - y - q):cy - y + ch + q, max(0, cx - x - q):cx - x + cw + q] = settle[cy - 2 * q, cx - 2 * q]
            a = np.ones(s.shape[:2], np.float32)
        else:
            g = gray(settle.astype(np.uint8)); bgv = ring_median(g, x, y, w, h, max(4, w // 8))
            a = np.clip(np.abs(gray(s.astype(np.uint8)) - bgv) / 60, 0, 1)
        sprites[e['name']] = (s, a)
    n = int(round((cfg['end'] - cfg['start']) * fps)); ts = cfg['start'] + np.arange(n) / fps
    G, _, _ = frames(v, cfg['start'], cfg['end'], 0.125)   # motion cadence: 30p content in a 60p file repeats every frame
    dup = np.mean([np.abs(G[i].astype(int) - G[i - 1]).mean() < 0.3 for i in range(1, len(G))]); step = 2 if dup > 0.4 else 1
    if step == 2:
        ph = int(np.argmax([np.abs(G[i].astype(int) - G[i - 1]).mean() >= 0.3 for i in range(1, len(G))])) + 1   # first new frame
        ts = cfg['start'] + ((np.arange(n) - ph) // 2 * 2 + ph) / fps
    print(f'cadence: {fps / step:g} fps of motion in a {fps:g} fps file')
    cv = {e['name']: {ch: curve(fits[e['name']].get(ch), ts) for ch in ('x', 'y', 'scale', 'opacity')} for e in els}
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', f'{fps}', '-i', '-',
                          '-vf', 'scale=out_color_matrix=bt709:out_range=tv', '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p',
                          '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', out], stdin=subprocess.PIPE)
    for i in range(n):
        fr = plate.copy()
        for e in els:
            c = cv[e['name']]; x, y, w, h = e['box']; s, a = sprites[e['name']]
            op = (c['opacity'][i] if c['opacity'] is not None else 100) / 100
            if op <= 0.002: continue
            sc = (c['scale'][i] if c['scale'] is not None else 100) / 100
            cx = c['x'][i] if c['x'] is not None else x + w / 2; cy = c['y'][i] if c['y'] is not None else y + h / 2
            M = np.float32([[sc, 0, cx - sc * w / 2], [0, sc, cy - sc * h / 2]])
            sw = cv2.warpAffine(s, M, (W, H), flags=cv2.INTER_LINEAR); aw = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR)[..., None] * min(op, 1.0)
            fr = fr * (1 - aw) + sw * aw
        p.stdin.write(np.clip(fr, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close(); p.wait()
    # the rebuild starts at t=0: shift the config so measure reads the same window
    return dict(cfg, video=out, start=0.0, end=cfg['end'] - cfg['start'], settle=cfg['settle'] - cfg['start'],
                plate=cfg['plate'] if cfg['plate'] == 'black' else 0.0, time_offset=cfg['start'])

# ---------------- compare ----------------
def compare(ref_dir, clone_dir, out, tol_ms=80):
    R = json.load(open(os.path.join(ref_dir, 'fit.json'))); C = json.load(open(os.path.join(clone_dir, 'fit.json')))
    CT = json.load(open(os.path.join(clone_dir, 'track.json'))); off = CT.get('time_offset', 0.0)
    RT = json.load(open(os.path.join(ref_dir, 'track.json')))
    def raw_gap(n, ch, rng):   # measured values frame by frame, only where both are visible enough to measure (opacity >= 30%)
        r = RT['tracks'][n]; c = CT['tracks'][n]; ct = np.array([q['t'] + off for q in c])
        g = []
        for q in r:
            j = int(np.argmin(np.abs(ct - q['t'])))
            if abs(ct[j] - q['t']) > 0.6 / RT['fps'] or q[ch] is None or c[j][ch] is None: continue
            if ch != 'opacity' and min(q['opacity'], c[j]['opacity']) < 30: continue
            g.append(abs(c[j][ch] - q[ch]))
        return 100 * max(g) / rng if g else float('nan')
    L = ['| element | channel | timing err at 10 / 50 / 90% of travel | worst measured gap | end-value err | verdict |', '|---|---|---|---|---|---|']; fails = 0
    u = np.linspace(0, 1, 101)
    for n, chs in R.items():
        for ch, r in chs.items():
            c = C.get(n, {}).get(ch)
            if r is None or r['static']:
                if c is not None and not c['static']: L.append(f'| {n} | {ch} | clone moves, ref static | | | FAIL |'); fails += 1
                continue
            if c is None or c['static']: L.append(f'| {n} | {ch} | clone static, ref moves | | | FAIL |'); fails += 1; continue
            # perceptual timing: when the move reaches 10/50/90% of its travel, and the worst gap between the curves
            tt = np.linspace(min(r['start'], c['start'] + off) - 0.1, max(r['start'] + r['duration'], c['start'] + off + c['duration']) + 0.1, 2000)
            rv = curve(r, tt); cv_ = curve(c, tt - off); rng = abs(r['to'] - r['frm']) or 1e-6
            def cross(f, v, q): pr = (v - f['frm']) / (f['to'] - f['frm']); return tt[int(np.argmax(pr >= q))]
            dts = [1000 * (cross(c, cv_, q) - cross(r, rv, q)) for q in (0.1, 0.5, 0.9)]
            gap = raw_gap(n, ch, rng); de = 100 * max(0.0, abs(c['to'] - r['to']) - MIN_RANGE[ch] / 2) / rng   # tiny moves: allow half the noise floor
            ok = max(map(abs, dts)) <= tol_ms and gap <= 10 and de <= 5; fails += not ok
            L.append(f"| {n} | {ch} | {dts[0]:+.0f} / {dts[1]:+.0f} / {dts[2]:+.0f} ms | {gap:.1f}% | {de:.1f}% | {'pass' if ok else 'FAIL'} |")
    L.insert(0, f"# Compare: {'PASS' if not fails else f'{fails} channel(s) FAIL'} (10/50/90% timing within +-{tol_ms} ms, curves never more than 10% of the move apart, end value within 5%)\n")
    open(out, 'w').write('\n'.join(L) + '\n'); print('\n'.join(L)); return fails

# ---------------- premiere (layers + FCP XML) ----------------
def premiere(cfg, fits, out, t0, dur=None, fps=30000 / 1001, name='MotionMatch', linear=True, nest=False):
    """One ProRes 4444 layer per element (largest at the bottom) + FCP7 XML with a keyframe on every frame.
    linear: Premiere blends a layer over another layer in linear light (reference/premiere.md, measured), so a child's
    display-space opacity o over its panel is keyed as (L(bg) - L(target)) / (L(bg) - L(fg)), L(v) = (v/255)^2.2.
    nest: each panel (blob) and the elements inside it go in a nested sequence the size of the panel; the panel's
    opacity/scale/position keys go on the nest clip and the panel sits at 100% inside, so children fade over a solid
    panel (how a design tool groups them). Without it, every element is its own layer in one sequence."""
    os.makedirs(out, exist_ok=True); v = cfg['video']; SW, SH, _ = probe(v)
    settle = grab(v, cfg['settle'], 1.0).astype(np.float32); g = gray(settle.astype(np.uint8))
    plate = np.zeros_like(settle) if cfg['plate'] == 'black' else grab(v, cfg['plate'], 1.0).astype(np.float32)
    els = sorted(cfg['elements'], key=lambda e: -e['box'][2] * e['box'][3])
    NF = int(round((dur or (cfg['end'] - t0)) * fps)); ts = t0 + np.arange(NF) / fps
    num, den_ = (30000, 1001) if abs(fps - 30000 / 1001) < 1e-3 else ((24000, 1001) if abs(fps - 24000 / 1001) < 1e-3 else
                 ((60000, 1001) if abs(fps - 60000 / 1001) < 1e-3 else (round(fps), 1)))
    TB, NT = round(fps), ('TRUE' if den_ == 1001 else 'FALSE'); RATE = f'<rate><timebase>{TB}</timebase><ntsc>{NT}</ntsc></rate>'
    P_ = '<parameter authoringApp="PremierePro">'
    def inside(c, e):
        cx, cy, cw, ch = c['box']; x, y, w, h = e['box']
        return c is not e and cx >= x and cy >= y and cx + cw <= x + w and cy + ch <= y + h
    parent = {c['name']: e for c in els for e in els if e['method'] == 'blob' and inside(c, e)}
    level = {}; layers = {}; movs = {}
    for e in els:   # ---- element layers (ProRes 4444 + alpha)
        x, y, w, h = e['box']; s = settle[y:y + h, x:x + w].copy(); gg = g[y:y + h, x:x + w]
        if e['method'] == 'blob':
            for c in els:   # children are their own layers: paint them out of the panel
                if inside(c, e):
                    cx, cy, cw, ch = c['box']; q = 8
                    s[max(0, cy - y - q):cy - y + ch + q, max(0, cx - x - q):cx - x + cw + q] = settle[cy - 2 * q, cx - 2 * q]
            d = np.abs(gg - gray(plate.astype(np.uint8))[y:y + h, x:x + w]); lvl = float(np.median(d[h // 4:-h // 4, w // 4:-w // 4]))
            cs, _ = cv2.findContours((d > lvl / 2).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            solid = np.zeros(gg.shape, np.uint8); cv2.drawContours(solid, [max(cs, key=cv2.contourArea)], -1, 1, -1)
            a = np.maximum(np.clip(d / max(lvl, 1), 0, 1), cv2.erode(solid, np.ones((5, 5), np.uint8)).astype(np.float32))
            rgb = s; level[e['name']] = float(np.median(gg[solid > 0]))
        else:
            bgv = ring_median(g, x, y, w, h, max(4, w // 8)); con = np.abs(gg - bgv); ink = con > 0.6 * con.max()
            fg = np.median(s[ink], axis=0); fgl = float(np.median(gg[ink]))
            a = np.clip(con / max(abs(fgl - bgv), 1), 0, 1); rgb = np.broadcast_to(fg, s.shape).copy()
            level[e['name']] = (fgl, bgv)
        png = os.path.join(out, f'{name}_{e["name"]}.png'); cv2.imwrite(png, np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), (a * 255).astype(np.uint8)]))
        mov = os.path.join(out, f'{name}_{e["name"]}.mov'); movs[e['name']] = mov
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-r', f'{num}/{den_}', '-i', png, '-frames:v', str(NF + 2),
                        '-vf', 'scale=out_color_matrix=bt709:out_range=tv', '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p10le',
                        '-alpha_bits', '16', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', mov], check=True)

    def chans(e):   # per-frame display-space values from the fit
        f = fits[e['name']]; x, y, w, h = e['box']
        full = lambda ch, dv: np.clip(curve(f[ch], ts), *((0, 100) if ch == 'opacity' else (-1e9, 1e9))) if f.get(ch) else np.full(NF, dv)
        return full('opacity', 100.0), full('scale', 100.0), full('x', x + w / 2), full('y', y + h / 2)
    def lin_op(e, op, panel_op):   # display-space opacity of a child over its panel -> linear-light Opacity key
        fgl, bgv = level[e['name']]; L = lambda q: (np.asarray(q, float) / 255) ** 2.2
        bg = bgv * np.clip(panel_op / 100, 0, 1); tgt = bg * (1 - op / 100) + fgl * op / 100; dn = L(bg) - L(fgl)
        return np.clip(np.where(np.abs(dn) > 1e-4, 100 * (L(bg) - L(tgt)) / np.where(np.abs(dn) > 1e-4, dn, 1), op), 0, 100)
    def fx(op, sc, H_, V_):
        kf = lambda arr: ''.join(f'<keyframe><when>{i}</when><value>{arr[i]:.3f}</value></keyframe>' for i in range(NF))
        cen = ''.join(f'<keyframe><when>{i}</when><value><horiz>{H_[i]:.5f}</horiz><vert>{V_[i]:.5f}</vert></value></keyframe>' for i in range(NF))
        return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype>'
                f'<mediatype>video</mediatype>{P_}<parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax>'
                f'<value>{sc[0]:.3f}</value>{kf(sc)}</parameter>{P_}<parameterid>center</parameterid><name>Center</name>'
                f'<value><horiz>{H_[0]:.5f}</horiz><vert>{V_[0]:.5f}</vert></value>{cen}</parameter></effect></filter>'
                '<filter><effect><name>Opacity</name><effectid>opacity</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype>'
                f'<mediatype>video</mediatype>{P_}<parameterid>opacity</parameterid><name>Opacity</name><valuemin>0</valuemin><valuemax>100</valuemax>'
                f'<value>{op[0]:.3f}</value>{kf(op)}</parameter></effect></filter>')
    def media_clip(e, op, sc, X, Y, FW, FH):   # element layer in a frame FWxFH; X, Y = its centre in that frame
        w, h = e['box'][2:]; mov = movs[e['name']]; fid = f'file-{name}-{e["name"]}'
        fxml = (f'<file id="{fid}"><name>{os.path.basename(mov)}</name><pathurl>file://{mov}</pathurl>{RATE}<duration>{NF + 2}</duration>'
                f'<media><video><samplecharacteristics>{RATE}<width>{w}</width><height>{h}</height></samplecharacteristics></video></media></file>')
        return (f'<clipitem id="ci-{name}-{e["name"]}"><name>{name}_{e["name"]}</name><enabled>TRUE</enabled><duration>{NF + 2}</duration>'
                f'{RATE}<start>0</start><end>{NF}</end><in>0</in><out>{NF}</out>{fxml}{fx(op, sc, (X - FW / 2) / w, (Y - FH / 2) / h)}</clipitem>')
    track = lambda c: f'<track>{c}<enabled>TRUE</enabled><locked>FALSE</locked></track>'
    def sequence(sid, sname, FW, FH, tracks):
        return (f'<sequence id="{sid}"><name>{sname}</name><duration>{NF}</duration>{RATE}'
                f'<media><video><format><samplecharacteristics>{RATE}<width>{FW}</width><height>{FH}</height><anamorphic>FALSE</anamorphic>'
                f'<pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics></format>{"".join(tracks)}</video></media></sequence>')

    outer = []; done = set()
    for e in els:
        if e['name'] in done: continue
        op, sc, X, Y = chans(e); kids = [c for c in els if parent.get(c['name']) is e]
        if nest and e['method'] == 'blob' and kids:   # ---- nested group: panel + children, group keys on the nest clip
            x, y, w, h = e['box']; pad = 30; NW, NH = w + 2 * pad, h + 2 * pad; ox, oy = x - pad, y - pad
            inner = [track(media_clip(e, np.full(NF, 100.0), np.full(NF, 100.0), np.full(NF, NW / 2), np.full(NF, NH / 2), NW, NH))]
            for c in kids:
                cop, csc, cX, cY = chans(c)
                if linear and c['method'] == 'template': cop = lin_op(c, cop, np.full(NF, 100.0))   # over the solid panel
                inner.append(track(media_clip(c, cop, csc, cX - ox, cY - oy, NW, NH))); done.add(c['name'])
                layers[c['name']] = dict(file=movs[c['name']], where=f'inside nest {name}_{e["name"]}_group',
                                         linear_light=bool(linear and c['method'] == 'template'))
            gname = f'{name}_{e["name"]}_group'
            outer.append(track(f'<clipitem id="ci-{gname}"><name>{gname}</name><enabled>TRUE</enabled><duration>{NF}</duration>{RATE}'
                               f'<start>0</start><end>{NF}</end><in>0</in><out>{NF}</out>{sequence("seq-" + gname, gname, NW, NH, inner)}'
                               f'{fx(op, sc, (X - SW / 2) / NW, (Y - SH / 2) / NH)}</clipitem>'))
            layers[e['name']] = dict(file=movs[e['name']], where=f'inside nest {gname} (its fade/scale/position keys are on the nest clip, V{len(outer)})')
        else:
            if linear and e['method'] == 'template' and e['name'] in parent:
                P = parent[e['name']]; pop = chans(P)[0]; op = lin_op(e, op, pop)
            outer.append(track(media_clip(e, op, sc, X, Y, SW, SH)))
            layers[e['name']] = dict(file=movs[e['name']], where=f'V{len(outer)}',
                                     linear_light=bool(linear and e['method'] == 'template' and e['name'] in parent))
        done.add(e['name'])
    xp = os.path.join(out, f'{name}.xml')
    open(xp, 'w').write(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">{sequence("seq-" + name, name, SW, SH, outer)}</xmeml>\n')
    json.dump(dict(xml=xp, t0=t0, fps=fps, frames=NF, nest=nest, layers=layers), open(os.path.join(out, f'{name}.layers.json'), 'w'), indent=1)
    print('wrote', xp); [print(f"  {k}: {v_['where']}{' (opacity converted for linear-light blending)' if v_.get('linear_light') else ''}") for k, v_ in layers.items()]
    return xp

# ---------------- keys ----------------
def keys(fits, fps):
    out = {}
    for n, chs in fits.items():
        for ch, f in chs.items():
            if f is None or f['static']: continue
            k = np.arange(int(np.floor(f['start'] * fps)), int(np.ceil((f['start'] + f['duration']) * fps)) + 1)
            out[f'{n}.{ch}'] = dict(dense=[[round(float(i / fps), 4), round(float(curve(f, np.array([i / fps]))[0]), 3)] for i in k],
                                     two_key=dict(t0=f['start'], t1=f['start'] + f['duration'], v0=f['frm'], v1=f['to'], ae_ease=f['ae']))
    return out

def write_measure(cfg, out, video=None, extra=None):
    os.makedirs(out, exist_ok=True); tr = measure(cfg, video); tr.update(extra or {}); fi = fit(tr)
    json.dump(tr, open(os.path.join(out, 'track.json'), 'w'), indent=1); json.dump(fi, open(os.path.join(out, 'fit.json'), 'w'), indent=1)
    open(os.path.join(out, 'spec.md'), 'w').write(spec_md(tr, fi)); strip(cfg, os.path.join(out, 'strip.jpg'), video)
    print(spec_md(tr, fi)); return tr, fi

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['measure', 'premiere', 'rebuild', 'compare', 'keys']); ap.add_argument('cfg', nargs='?')
    ap.add_argument('--out'); ap.add_argument('--fit'); ap.add_argument('--ref'); ap.add_argument('--clone'); ap.add_argument('--fps', type=float, default=30000 / 1001)
    ap.add_argument('--t0', type=float); ap.add_argument('--dur', type=float); ap.add_argument('--name', default='MotionMatch'); ap.add_argument('--no-linear', action='store_true'); ap.add_argument('--nest', action='store_true')
    a = ap.parse_args()
    if a.cmd == 'measure': c = load_cfg(a.cfg); write_measure(c, a.out, extra={'time_offset': c.get('time_offset', 0.0)})
    elif a.cmd == 'rebuild':
        cfg = load_cfg(a.cfg); c2 = rebuild(cfg, json.load(open(a.fit)), a.out)
        json.dump(c2, open(os.path.splitext(a.out)[0] + '.cfg.json', 'w'), indent=1); print('wrote', a.out, 'and', os.path.splitext(a.out)[0] + '.cfg.json')
    elif a.cmd == 'premiere':
        premiere(load_cfg(a.cfg), json.load(open(a.fit)), a.out, a.t0 if a.t0 is not None else load_cfg(a.cfg)['start'], a.dur, a.fps, a.name, not a.no_linear, a.nest)
    elif a.cmd == 'compare': sys.exit(1 if compare(a.ref, a.clone, a.out) else 0)
    else: json.dump(keys(json.load(open(a.fit)), a.fps), open(a.out, 'w'), indent=1); print('wrote', a.out)
