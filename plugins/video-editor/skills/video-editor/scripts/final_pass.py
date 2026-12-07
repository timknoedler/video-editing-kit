#!/usr/bin/env python3
"""Final-pass QC of an exported film against the kit's bar (skills/final-pass/SKILL.md) and benchmark films.
Read-only on the film and the project: it only reads files and writes a report folder.

  vpy final_pass.py check FILM.mp4 [--type wedding|testimonial|social|corporate] [--out DIR]
        [--project P.prproj --sequence NAME] [--expect-duration 8:37] [--no-whisper] [--bench JSON]
        -> DIR/final_pass.md + final_pass.json + shots.jpg (one tile per shot) + flags.jpg (flagged moments)
  vpy final_pass.py bench FILM.mp4 ... --type wedding --role mine|reference [--name NAME]   (adds/updates benchmark rows)
  vpy final_pass.py bench-cuts CUTS.json ... --type wedding --role mine                     (style_profile cuts only)
  vpy final_pass.py validate TRUTH.json ... --out DIR   recall test: known defects per film -> hit / weak / miss table
        (truth files: <your truth files>/*.json; kinds in MATCH below)

What it measures (all from the exported file):
  file      codec/size/bitrate/resolution/fps, stream durations, decode errors, truncation (frames vs duration,
            audio vs video, ends on black, sibling exports with the same stem, --expect-duration, project sequence end)
  audio     integrated LUFS, true peak, LRA (ffmpeg ebur128); K-weighted momentary/short-term series (numpy);
            clipping, digital dropouts, channel balance/phase; whisper.cpp speech segments ->
            per-line loudness spread, music-only level, music HOLES (non-speech stretches well below the film's
            music level: held ducks, gain dips), speech-over-bed depth estimate, section evenness
  picture   cut detection -> shot list, flash frames / 1-frame glitches, black frames, frozen/held frames,
            shake per shot (phase correlation, px at 640 wide), tone per shot (p2/p50/p98, Lab a*/b* of neutrals)
            and neighbour jumps (warm shot in a cool scene, exposure jumps)
  structure length, median shot, pace by fifth, % runtime in >=4 s holds, spoken share by fifth, first/last line
Thresholds live in THRESH below and in the benchmark file (the benchmark films' own spread). Severity: blocker / fix / note.
Whisper misses quiet or overlapped speech and invents words over music: the speech mask is an estimate."""
import argparse, glob, json, os, re, subprocess, sys, tempfile, time, statistics as st
import numpy as np, cv2
from scipy.signal import lfilter
from scipy.ndimage import median_filter, uniform_filter1d

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_BENCH = os.path.join(HERE, "..", "data", "final_pass_benchmarks.json")   # house benchmarks shipped with the kit (read-only)
NOTES = os.path.expanduser(os.environ.get("EDIT_NOTES") or "~/Editing-Notes")
BENCH = os.path.join(NOTES, "final_pass_benchmarks.json")   # the editor's own copy: starts as the kit's, `bench` adds to it
WHISPER_MODEL = os.environ.get("WHISPER_MODEL") or os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin")
AW = 480          # analysis width for picture stats
SW = 240          # width for shake (phase correlation) and Lab stats

# Delivery targets per video type (the editor's notes; see SKILL.md). size_gb is for the film's own length.
DELIVERY = {
    "wedding":     dict(res=[(3840, 1900)], fps=23.976, mbps=(30, 50), size_gb_per_min=(0.22, 0.36), lufs=(-14.5, -10.0), tp_max=-1.0),  # The editor's films -12.4..-14.3, C&N target -10
    "testimonial": dict(res=[(3840, 2160), (1920, 1080)], fps=23.976, mbps=(35, 110), size_gb_per_min=None, lufs=(-16.0, -12.0), tp_max=-1.0),
    "corporate":   dict(res=[(3840, 2160), (1920, 1080)], fps=23.976, mbps=(35, 110), size_gb_per_min=None, lufs=(-16.0, -12.0), tp_max=-1.0),
    "social":      dict(res=[(2160, 3840), (1080, 1920), (3840, 2160), (1920, 1080)], fps=23.976, mbps=(60, 110), size_gb_per_min=None, lufs=(-15.0, -13.0), tp_max=-1.0),
}
THRESH = dict(
    flash_shot_s=0.25,        # a "shot" this short between two cuts = flash frame (blocker)
    short_shot_s=1.0,         # The editor: no flash cuts under 1 s (wedding); counted, compared with the benchmark films
    black_luma=10, black_p98=26,
    freeze_mad=0.12, freeze_min_s=0.5,
    shake_shaky=1.0, shake_ok=0.4,     # px at 640 wide (shot_quality.py scale)
    hole_db=6.0, hole_min_s=1.5,       # non-speech stretch this far under the film's music level
    speech_spread_fix=4.0,             # LU from the film's median line level
    passage_db=1.0,                    # neighbouring spoken passages (< 20 s apart) differing this much
    section_db=6.0,                    # 10 s blocks this far off the film median
    head_skip=6.0, tail_skip=12.0,     # seconds at the head/tail left out of holes/sections (builds, end card)
)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def tc(t):
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m)}:{s:05.2f}"


# ---------------------------------------------------------------- file
def probe(path):
    j = json.loads(run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", path]).stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = j.get("format", {})
    fr = v.get("r_frame_rate", "0/1").split("/")
    fps = float(fr[0]) / float(fr[1]) if float(fr[1]) else 0
    f = lambda x: float(x) if x not in (None, "N/A") else None
    return dict(path=path, size_gb=round(os.path.getsize(path) / 1e9, 3), duration=f(fmt.get("duration")),
                mbps=round(f(fmt.get("bit_rate") or 0) / 1e6, 2), vcodec=v.get("codec_name"), profile=v.get("profile"),
                pix_fmt=v.get("pix_fmt"), width=v.get("width"), height=v.get("height"), fps=round(fps, 3),
                v_duration=f(v.get("duration")), v_frames=int(v["nb_frames"]) if v.get("nb_frames") else None,
                color=v.get("color_primaries"), acodec=a.get("codec_name"), a_rate=int(a.get("sample_rate") or 0),
                a_channels=a.get("channels"), a_kbps=round(f(a.get("bit_rate") or 0) / 1e3), a_duration=f(a.get("duration")),
                v_start=f(v.get("start_time")), a_start=f(a.get("start_time")))


# ---------------------------------------------------------------- picture
def picture_pass(path, info):
    w, h = info["width"], info["height"]
    H = int(round(AW * h / w / 2)) * 2
    sh = int(round(SW * h / w / 2)) * 2
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-threads", "0", "-i", path, "-map", "0:v:0", "-vf", f"scale={AW}:{H}:flags=area",
                          "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    n = AW * H * 3
    win = cv2.createHanningWindow((int(SW * .7) // 2 * 2, int(sh * .7) // 2 * 2), cv2.CV_32F)
    y0, x0 = (sh - win.shape[0]) // 2, (SW - win.shape[1]) // 2
    rows = []; thumbs = {}; tinies = []; prev_g = prev_s = prev_h = None
    i = 0
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        f = np.frombuffer(b, np.uint8).reshape(H, AW, 3)
        sm = cv2.resize(f, (SW, sh), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
        tiny = cv2.resize(g, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
        hsv = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]); cv2.normalize(hist, hist, 1, 0, cv2.NORM_L1)
        y = cv2.cvtColor(f[::2, ::2], cv2.COLOR_BGR2GRAY)
        q = np.percentile(y, [2, 50, 98])
        lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB).astype(np.float32)
        L, A, B = lab[..., 0], lab[..., 1] - 128, lab[..., 2] - 128
        C = np.hypot(A, B)
        neu = (C < np.percentile(C, 40)) & (L > 50) & (L < 220)
        gf = g.astype(np.float32)
        r = dict(mean=float(y.mean()), p2=float(q[0]), p50=float(q[1]), p98=float(q[2]), clip=float((y >= 250).mean()),
                 a=float(A[neu].mean()) if neu.any() else 0.0, b=float(B[neu].mean()) if neu.any() else 0.0,
                 chroma=float(C[(L > 40) & (L < 230)].mean()) if ((L > 40) & (L < 230)).any() else 0.0,
                 mad=float(np.abs(tiny - prev_s).mean()) if prev_s is not None else 99.0,
                 hd=float(cv2.compareHist(prev_h, hist, cv2.HISTCMP_BHATTACHARYYA)) if prev_h is not None else 1.0,
                 dx=0.0, dy=0.0, resp=0.0)
        if prev_g is not None:
            (dx, dy), resp = cv2.phaseCorrelate(prev_g[y0:y0 + win.shape[0], x0:x0 + win.shape[1]], gf[y0:y0 + win.shape[0], x0:x0 + win.shape[1]], win)
            r.update(dx=float(dx), dy=float(dy), resp=float(resp))
        rows.append(r); tinies.append(tiny.astype(np.uint8))
        if i % 6 == 0:
            thumbs[i] = cv2.resize(f, (160, int(160 * H / AW) // 2 * 2), interpolation=cv2.INTER_AREA)
        prev_g, prev_s, prev_h = gf, tiny, hist
        i += 1
        if i % 2400 == 0:
            print(f"  picture {i / info['fps']:.0f} s", file=sys.stderr, flush=True)
    err = p.stderr.read().decode(errors="ignore")
    p.wait()
    return rows, thumbs, err, np.array(tinies)


def sdiff(a, b):
    """structure difference of two tiny frames with brightness/contrast taken out (a light flash scores low)"""
    a = a.astype(np.float32); b = b.astype(np.float32)
    a = (a - a.mean()) / (a.std() + 4); b = (b - b.mean()) / (b.std() + 4)
    return float(np.abs(a - b).mean())


def detect_cuts(rows, fps, tiny=None):
    mad = np.array([r["mad"] for r in rows]); hd = np.array([r["hd"] for r in rows])
    mad[0] = 0; hd[0] = 0
    loc = median_filter(mad, size=13, mode="nearest")
    cuts = []
    for i in range(1, len(rows)):
        if (hd[i] > 0.28 and mad[i] > 9 and mad[i] > 2.5 * max(loc[i], 1.5)) or (hd[i] > 0.5 and mad[i] > 20):
            cuts.append(i)
    if tiny is None:
        return cuts, []
    # a short burst (<= 6 frames) whose frames match the picture before AND after = light/camera flash inside one shot
    flashes, keep, k = [], [], 0
    while k < len(cuts):
        c = cuts[k]; j = k
        while j + 1 < len(cuts) and cuts[j + 1] - c <= 6: j += 1
        if j == k:
            keep.append(c); k += 1; continue
        e = cuts[j]
        if sdiff(tiny[c - 1], tiny[e]) < 0.35:              # same picture either side: flash inside a shot
            flashes.append(dict(t=round(c / fps, 3), frames=e - c))
        elif sdiff(tiny[c], tiny[c - 1]) < 0.35:            # burst belongs to the shot before: one real cut at its end
            flashes.append(dict(t=round(c / fps, 3), frames=e - c)); keep.append(e)
        elif sdiff(tiny[e - 1], tiny[e]) < 0.35:            # burst belongs to the shot after
            flashes.append(dict(t=round(c / fps, 3), frames=e - c)); keep.append(c)
        else:
            keep.extend(cuts[k:j + 1])                      # frames unlike both sides: a real flash shot
        k = j + 1
    return keep, flashes


def one_frame_glitches(rows, fps, tiny):
    """frame i differs strongly from both neighbours while i-1 and i+1 look alike (flash/glitch frame)."""
    mad = np.array([r["mad"] for r in rows]); out = []
    lum = np.array([r["mean"] for r in rows])
    # stray frame of other content at a similar exposure (a light flash changes exposure a lot)
    for i in range(1, len(rows) - 1):
        if mad[i] > 12 and mad[i + 1] > 12 and abs(lum[i] - lum[i - 1]) <= 10 and abs(lum[i - 1] - lum[i + 1]) < 4:
            sd = sdiff(tiny[i - 1], tiny[i])
            if sd > 0.6 and sdiff(tiny[i - 1], tiny[i + 1]) < 0.35:
                out.append(dict(t=round(i / fps, 3), frame=i, kind="other content", foreign=True, sdiff=round(sd, 2),
                                luma=(round(lum[i - 1]), round(lum[i]), round(lum[i + 1]))))
    for i in range(1, len(rows) - 1):
        if mad[i] > 12 and mad[i + 1] > 12 and abs(lum[i - 1] - lum[i + 1]) < 4 and abs(lum[i] - lum[i - 1]) > 10:
            sd = sdiff(tiny[i - 1], tiny[i])
            out.append(dict(t=round(i / fps, 3), frame=i, kind="bright" if lum[i] > lum[i - 1] else "dark", foreign=False,
                            sdiff=round(sd, 2), luma=(round(lum[i - 1]), round(lum[i]), round(lum[i + 1]))))
    return out


def runs(mask):
    out, s = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and s is None: s = i
        if not m and s is not None: out.append((s, i)); s = None
    return out


def shot_table(rows, cuts, fps):
    bounds = [0] + cuts + [len(rows)]
    shots = []
    for k, (s, e) in enumerate(zip(bounds, bounds[1:])):
        if e <= s: continue
        a, b = (s + 2, e - 2) if e - s > 6 else (s, e)
        seg = rows[a:b]
        black = np.mean([r["mean"] < THRESH["black_luma"] and r["p98"] < THRESH["black_p98"] for r in rows[s:e]])
        md = lambda key: float(np.median([r[key] for r in seg]))
        # shake: cumulative trajectory minus its ~0.5 s moving average (shot_quality.py), reliable frames only
        jit = None; resp = float(np.median([r["resp"] for r in rows[s + 1:e]])) if e - s > 2 else 0.0
        if e - s >= fps * 1.0:
            dx = np.array([r["dx"] if r["resp"] > 0.08 else 0.0 for r in rows[s + 1:e]]); dy = np.array([r["dy"] if r["resp"] > 0.08 else 0.0 for r in rows[s + 1:e]])
            # phase correlation locks onto subjects now and then: replace velocity outliers by the local median
            for v in (dx, dy):
                mv = median_filter(v, size=5, mode="nearest"); bad = np.abs(v - mv) > 4; v[bad] = mv[bad]
            tx, ty = np.cumsum(dx), np.cumsum(dy); kk = max(3, int(fps / 2) | 1)
            sx, sy = uniform_filter1d(tx, kk, mode="nearest"), uniform_filter1d(ty, kk, mode="nearest")
            j = np.hypot(tx - sx, ty - sy)[kk // 2: len(tx) - kk // 2]
            if len(j): jit = round(float(np.sqrt(np.mean(j ** 2))) * 640 / SW, 2)
        shots.append(dict(i=len(shots) + 1, s=round(s / fps, 3), e=round(e / fps, 3), dur=round((e - s) / fps, 3), f0=s, f1=e,
                          black=round(float(black), 2), p2=round(md("p2"), 1), p50=round(md("p50"), 1), p98=round(md("p98"), 1),
                          clip=round(md("clip") * 100, 2), a=round(md("a"), 2), b=round(md("b"), 2), chroma=round(md("chroma"), 1),
                          motion=round(md("mad"), 2), jitter=jit, pc_resp=round(resp, 3)))
    return shots


def neighbour_devs(shots, k=3):
    """per shot: deviation of b*, a*, p50 from the median of up to k shots either side (content shots only)."""
    ok = [s for s in shots if s["black"] < 0.5 and s["dur"] >= 0.5]
    for n, s in enumerate(ok):
        nb = [o for o in ok[max(0, n - k):n] + ok[n + 1:n + 1 + k]]
        if len(nb) < 2: continue
        for key in ("b", "a", "p50", "p2"):
            s["d_" + key] = round(s[key] - float(np.median([o[key] for o in nb])), 2)
        # how much the neighbours disagree among themselves (a scene that is mixed anyway)
        s["nb_spread_b"] = round(float(np.std([o["b"] for o in nb])), 2)
    return ok


# ---------------------------------------------------------------- audio
def kweight(x, sr):
    if sr != 48000:
        raise ValueError("expects 48 kHz")
    b1, a1 = [1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585]
    b2, a2 = [1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621]
    return lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)


def audio_pass(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "2", "-ar", "48000", "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)
    sr = 48000; hop = sr // 10
    nb = len(x) // hop
    y = kweight(x, sr)
    blk = (y[:nb * hop] ** 2).reshape(nb, hop, 2).mean(1).sum(1)          # 100 ms K-weighted energy, channels summed
    lu = lambda e: -0.691 + 10 * np.log10(np.maximum(e, 1e-12))
    mom = lu(uniform_filter1d(blk, 4, mode="nearest"))                     # ~400 ms, centred
    short = lu(uniform_filter1d(blk, 30, mode="nearest"))                  # ~3 s, centred
    b100 = lu(blk)
    # ffmpeg ebur128 for the official integrated / LRA / true peak
    log = run(["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]).stderr
    g = lambda pat: float(re.findall(pat, log)[-1]) if re.findall(pat, log) else None
    ebu = dict(I=g(r"I:\s+(-?[\d.]+) LUFS"), LRA=g(r"LRA:\s+(-?[\d.]+) LU"), TP=g(r"Peak:\s+(-?[\d.]+) dBFS"))
    pk = np.abs(x).max(0)
    clipped = int(((np.abs(x) >= 0.9995).sum(1) > 0).sum())
    # digital dropouts: >= 30 ms of exact silence inside the film (head/tail excluded)
    silent = (np.abs(x).max(1) < 3e-5)          # -90 dBFS: AAC does not decode exact zeros
    drop = []
    win = int(0.03 * sr)
    if silent.any():
        cs = np.convolve(silent.astype(np.int32), np.ones(win, np.int32), "valid") >= win      # int32: int8 overflowed
        for s, e in runs(cs):
            t0, t1 = s / sr, (e + win) / sr
            if t0 > 1.0 and t1 < len(x) / sr - 1.0:
                drop.append((round(t0, 2), round(t1 - t0, 3)))
    L, R = x[:, 0], x[:, 1]
    rmsL, rmsR = np.sqrt(np.mean(L ** 2)), np.sqrt(np.mean(R ** 2))
    corr = float(np.corrcoef(L[::7], R[::7])[0, 1]) if rmsL > 0 and rmsR > 0 else None
    return dict(x16=None, dur=len(x) / sr, mom=mom, short=short, b100=b100, ebu=ebu,
                peak_dbfs=[round(float(20 * np.log10(v + 1e-12)), 2) for v in pk], clipped_samples=clipped, dropouts=drop[:50],
                lr_balance_db=round(float(20 * np.log10((rmsL + 1e-12) / (rmsR + 1e-12))), 2), lr_corr=round(corr, 3) if corr is not None else None)


HALLU = re.compile(r"^\s*(\[.*\]|\(.*\)|♪.*|\*.*\*|thank you\.?|thanks for watching.*|you|\.+|subtitles by.*|"
                   r"(we'll )?see you (next time|in the next (video|one))\.?|bye\.?|please subscribe.*)\s*$", re.I)


def whisper_segments(path, out_dir):
    cdir = os.path.join(tempfile.gettempdir(), "final_pass_cache"); os.makedirs(cdir, exist_ok=True)
    cache = os.path.join(cdir, re.sub(r"[^\w.-]+", "_", os.path.basename(path)) + ".whisper.json")
    if not os.path.exists(cache) and os.path.exists(os.path.join(out_dir, "whisper.json")):
        cache = os.path.join(out_dir, "whisper.json")
    key = f"{os.path.getsize(path)}:{int(os.path.getmtime(path))}"
    if os.path.exists(cache):
        c = json.load(open(cache))
        if c.get("key") == key:
            if not os.path.exists(os.path.join(out_dir, "whisper.json")): json.dump(c, open(os.path.join(out_dir, "whisper.json"), "w"), indent=0)
            return [x for x in c["segments"] if not HALLU.match(x["text"])]
    if not os.path.exists(WHISPER_MODEL):
        print("whisper model missing; speech checks skipped", file=sys.stderr); return None
    with tempfile.TemporaryDirectory() as td:
        wav = os.path.join(td, "a.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "16000", wav], check=True)
        run(["whisper-cli", "-m", WHISPER_MODEL, "-f", wav, "-l", "en", "-t", "8", "-oj", "-of", os.path.join(td, "w"), "-np"])
        try:
            j = json.load(open(os.path.join(td, "w.json")))
        except Exception:
            print("whisper failed; speech checks skipped", file=sys.stderr); return None
    segs = []
    for s in j.get("transcription", []):
        t = s["text"].strip()
        a, b = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        if not t or HALLU.match(t) or b - a > 30:
            continue
        segs.append(dict(s=round(a, 2), e=round(b, 2), text=t))
    # drop whisper's loops (same text 3+ times in a row)
    out = []
    for s in segs:
        if len(out) >= 2 and s["text"] == out[-1]["text"] == out[-2]["text"]:
            continue
        out.append(s)
    for c in (os.path.join(cdir, re.sub(r"[^\w.-]+", "_", os.path.basename(path)) + ".whisper.json"), os.path.join(out_dir, "whisper.json")):
        json.dump(dict(key=key, segments=out), open(c, "w"), indent=0)
    return out


def drop_loops(segs):
    """whisper repeats a phrase over music every 30 s window: drop text seen 3+ times, or twice exactly n*30 s apart"""
    from collections import defaultdict
    byt = defaultdict(list)
    for s in segs: byt[s["text"].lower().strip(" .!?")].append(s["s"])
    bad = set()
    for t, ts in byt.items():
        if len(ts) >= 3 and len(t) < 60: bad.add(t)
        elif len(ts) == 2 and abs((ts[1] - ts[0]) / 30 - round((ts[1] - ts[0]) / 30)) < 0.01: bad.add(t)
    return [s for s in segs if s["text"].lower().strip(" .!?") not in bad]


def gated_lufs(blk_lu):
    e = 10 ** ((blk_lu + 0.691) / 10)
    e = e[blk_lu > -70]
    if not len(e): return None
    m = -0.691 + 10 * np.log10(e.mean())
    e2 = e[(-0.691 + 10 * np.log10(e)) > m - 10]
    return float(-0.691 + 10 * np.log10(e2.mean())) if len(e2) else float(m)


def audio_analysis(A, segs, dur, black_runs):
    mom, short = A["mom"], A["short"]; n = len(mom); t = np.arange(n) / 10 + 0.05
    res = dict()
    body = (t > THRESH["head_skip"]) & (t < dur - THRESH["tail_skip"])
    for s, e in black_runs:          # long black stretches (intentional blackouts, end) are not music
        body &= ~((t >= s) & (t <= e))
    speech = np.zeros(n, bool)
    for s in segs or []:
        speech[int(max(0, s["s"] - 0.3) * 10):int((s["e"] + 0.3) * 10) + 1] = True
    res["speech_mask_share"] = round(float(speech.mean()), 3)
    # speech: per-line loudness (gated within the line)
    lines = []
    for s in segs or []:
        a, b = int(s["s"] * 10), int(s["e"] * 10) + 1
        if b - a < 5: continue
        lv = gated_lufs(A["b100"][a:b])
        if lv is None: continue
        # bed under the line: quiet 100 ms blocks between syllables
        blk = A["b100"][a:b]
        bed = float(np.percentile(blk, 12)); peak = float(np.percentile(blk, 90))
        lines.append(dict(s=s["s"], e=s["e"], text=s["text"][:80], lufs=round(lv, 1), over_bed=round(peak - bed, 1)))
    if lines:
        med = float(np.median([l["lufs"] for l in lines]))
        for l in lines: l["dev"] = round(l["lufs"] - med, 1)
        res["speech_median_lufs"] = round(med, 1)
        res["speech_iqr"] = round(float(np.subtract(*np.percentile([l["lufs"] for l in lines], [75, 25]))), 1)
        res["speech_p90_absdev"] = round(float(np.percentile([abs(l["dev"]) for l in lines], 90)), 1)
        res["over_bed_median"] = round(float(np.median([l["over_bed"] for l in lines])), 1)
    res["lines"] = lines
    # passages: lines with < 2.5 s between them (a vow, a toast); vows should sound like one recording
    pas = []
    for s in segs or []:
        if pas and s["s"] - pas[-1]["e"] < 2.5: pas[-1]["e"] = s["e"]; pas[-1]["n"] += 1; pas[-1]["text"] = pas[-1]["text"] or s["text"][:50]
        else: pas.append(dict(s=s["s"], e=s["e"], n=1, text=s["text"][:50]))
    pas = [p for p in pas if p["e"] - p["s"] >= 4]
    for p in pas:
        p["lufs"] = round(gated_lufs(A["b100"][int(p["s"] * 10):int(p["e"] * 10) + 1]) or -70, 1)
    if pas:
        pm = float(np.median([p["lufs"] for p in pas]))
        for k, p in enumerate(pas):
            p["dev"] = round(p["lufs"] - pm, 1)
            p["vs_prev"] = round(p["lufs"] - pas[k - 1]["lufs"], 1) if k and p["s"] - pas[k - 1]["e"] < 20 else None
    res["passages"] = pas
    # music-only (non-speech) level and holes
    ns = body & ~speech & (mom > -60)
    M = float(np.median(mom[ns])) if ns.sum() > 50 else None
    res["music_only_median_lufs"] = round(M, 1) if M is not None else None
    if M is not None and lines:
        res["speech_minus_music_lu"] = round(res["speech_median_lufs"] - M, 1)
    holes = []
    if M is not None:
        sm = median_filter(mom, size=11, mode="nearest")      # ~1 s
        cand = body & ~speech & (sm < M - THRESH["hole_db"])
        for s, e in runs(cand):
            if (e - s) / 10 < THRESH["hole_min_s"]: continue
            t0, t1 = s / 10, e / 10
            # local music level: non-speech within +-20 s outside the hole
            lo, hi = max(0, s - 200), min(n, e + 200)
            m = np.zeros(n, bool); m[lo:hi] = True; m[s:e] = False
            m &= ns
            loc = float(np.median(mom[m])) if m.sum() > 20 else M
            lvl = float(np.median(mom[s:e]))
            after = [x for x in segs or [] if 0 <= t0 - x["e"] <= 1.2]
            before = [x for x in segs or [] if 0 <= x["s"] - t1 <= 1.2]
            kind = "duck held after speech" if after else ("duck starts early before speech" if before else "music dip with no speech")
            holes.append(dict(s=round(t0, 1), e=round(t1, 1), dur=round(t1 - t0, 1), level=round(lvl, 1),
                              below_film=round(M - lvl, 1), below_local=round(loc - lvl, 1), kind=kind,
                              after_line=after[-1]["text"][:60] if after else None, before_line=before[0]["text"][:60] if before else None))
    res["holes"] = holes
    # section evenness: 10 s blocks of short-term loudness
    blocks = []
    for k in range(0, n, 100):
        m = body[k:k + 100]
        if m.mean() < 0.6: continue
        v = short[k:k + 100][m]
        blocks.append((k / 10, float(np.median(v))))
    if blocks:
        bm = float(np.median([b for _, b in blocks]))
        res["sections"] = [dict(s=a, lufs=round(b, 1), dev=round(b - bm, 1)) for a, b in blocks]
        res["section_spread_p90"] = round(float(np.percentile([abs(b - bm) for _, b in blocks], 90)), 1)
    return res


# ---------------------------------------------------------------- structure
def structure(shots, segs, dur):
    content = [s for s in shots if s["black"] < 0.5]
    d = [s["dur"] for s in content]
    out = dict(length_s=round(dur, 2), shots=len(content))
    if d:
        out.update(median_shot=round(st.median(d), 2), mean_shot=round(st.mean(d), 2),
                   share_ge4s=round(sum(x for x in d if x >= 4) / max(sum(d), 1e-6), 3),
                   share_shots_lt1s=round(sum(1 for x in d if x < 1.0) / len(d), 3),
                   pace_by_fifth=[round(st.median([s["dur"] for s in content if k * dur / 5 <= (s["s"] + s["e"]) / 2 < (k + 1) * dur / 5] or [0]), 2) for k in range(5)],
                   longest=sorted(((s["dur"], s["s"]) for s in content), reverse=True)[:3])
    if segs is not None:
        mask = np.zeros(int(dur * 10) + 1, bool)
        for s in segs: mask[int(s["s"] * 10):int(s["e"] * 10)] = True
        out["spoken_share"] = round(float(mask.mean()), 3)
        out["spoken_by_fifth"] = [round(float(mask[int(k * len(mask) / 5):int((k + 1) * len(mask) / 5)].mean() * 100)) for k in range(5)]
        out["first_line"] = (segs[0]["s"], segs[0]["text"][:70]) if segs else None
        out["last_line"] = (segs[-1]["s"], segs[-1]["text"][:70]) if segs else None
        out["music_after_last_line_s"] = round(dur - segs[-1]["e"], 1) if segs else None
    return out


# ---------------------------------------------------------------- main analysis
def analyse(path, out_dir, use_whisper=True):
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    info = probe(path)
    fps = info["fps"] or 24000 / 1001
    print(f"{os.path.basename(path)}: {info['width']}x{info['height']} {fps} fps {info['duration']:.1f} s", file=sys.stderr)
    seg_holder = {}
    wproc = None
    if use_whisper:
        import threading
        wproc = threading.Thread(target=lambda: seg_holder.update(s=whisper_segments(path, out_dir)))
        wproc.start()
    import pickle
    cdir = os.path.join(tempfile.gettempdir(), "final_pass_cache"); os.makedirs(cdir, exist_ok=True)   # big (thumbnails): kept off the editor's drives
    cache = os.path.join(cdir, re.sub(r"[^\w.-]+", "_", os.path.basename(path)) + ".pkl")
    key = f"{os.path.getsize(path)}:{int(os.path.getmtime(path))}"
    c = pickle.load(open(cache, "rb")) if os.path.exists(cache) else None
    if c and c["key"] == key:
        rows, thumbs, dec_err, tiny = c["rows"], c["thumbs"], c["err"], c["tiny"]     # picture only; audio is cheap, always fresh
    else:
        rows, thumbs, dec_err, tiny = picture_pass(path, info)
        pickle.dump(dict(key=key, rows=rows, thumbs=thumbs, err=dec_err, tiny=tiny), open(cache, "wb"))
    A = audio_pass(path)
    if wproc: wproc.join()
    segs = seg_holder.get("s") if use_whisper else None
    if segs: segs = drop_loops(segs)
    nfr = len(rows)
    cuts, light_flashes = detect_cuts(rows, fps, tiny)
    shots = shot_table(rows, cuts, fps)
    neighbour_devs(shots)
    blk = [r["mean"] < THRESH["black_luma"] and r["p98"] < THRESH["black_p98"] for r in rows]
    black_runs = [(s / fps, e / fps) for s, e in runs(blk)]
    mad = np.array([r["mad"] for r in rows]); mad[0] = 99
    # frozen stretches: picture identical for >= freeze_min_s, not black
    frz = [(s / fps, e / fps) for s, e in runs((mad < THRESH["freeze_mad"]) & ~np.array(blk)) if (e - s) / fps >= THRESH["freeze_min_s"]]
    # held single frames inside motion (render_qc.py): duplicates of the previous frame while neighbours move
    med = median_filter(mad, size=9, mode="nearest")
    held = [i for i in range(5, nfr - 5) if mad[i] < 0.35 * med[i] and med[i] > 1.2 and mad[i] < 0.6]
    held_clusters = []
    for i in held:
        if held_clusters and i - held_clusters[-1][-1] <= fps: held_clusters[-1].append(i)
        else: held_clusters.append([i])
    glitches = one_frame_glitches(rows, fps, tiny)
    aud = audio_analysis(A, segs, info["duration"] or A["dur"], [(s, e) for s, e in black_runs if e - s >= 1.0])
    stc = structure(shots, segs, info["duration"] or nfr / fps)
    res = dict(file=info, analysed=time.strftime("%Y-%m-%d %H:%M"), seconds=round(time.time() - t0),
               frames_decoded=nfr, decode_errors=dec_err.strip().splitlines()[:20], cuts=[round(c / fps, 3) for c in cuts],
               shots=shots, black_runs=[(round(s, 3), round(e - s, 3)) for s, e in black_runs], frozen=[(round(s, 2), round(e - s, 2)) for s, e in frz],
               held_frame_clusters=[(round(c[0] / fps, 2), len(c)) for c in held_clusters], glitch_frames=glitches, light_flashes=light_flashes,
               frame_luma=[round(r["mean"], 1) for r in rows],
               audio=dict(ebu=A["ebu"], peak_dbfs=A["peak_dbfs"], clipped_samples=A["clipped_samples"], dropouts=A["dropouts"],
                          lr_balance_db=A["lr_balance_db"], lr_corr=A["lr_corr"], duration=round(A["dur"], 3), **aud),
               structure=stc, speech=segs)
    np.savez_compressed(os.path.join(out_dir, "frames.npz"), **{k: np.array([r[k] for r in rows], np.float32) for k in ("mean", "p2", "p50", "p98", "a", "b", "mad", "hd", "dx", "dy", "resp")},
                        mom=A["mom"].astype(np.float32), short=A["short"].astype(np.float32))
    # loudness strip for the report (1 s short-term)
    res["audio"]["short_1s"] = [round(float(v), 1) for v in A["short"][5::10]]
    return res, thumbs, rows


def metrics_of(res):
    """the numbers that get compared with benchmarks"""
    s, a, f = res["structure"], res["audio"], res["file"]
    sh = [x for x in res["shots"] if x["black"] < 0.5]
    jit = [x["jitter"] for x in sh if x.get("jitter") is not None]
    devb = [abs(x["d_b"]) for x in sh if "d_b" in x]; devp = [abs(x["d_p50"]) for x in sh if "d_p50" in x]
    m = dict(length_s=s.get("length_s"), shots=s.get("shots"), median_shot=s.get("median_shot"), share_ge4s=s.get("share_ge4s"),
             share_shots_lt1s=s.get("share_shots_lt1s"), pace_by_fifth=s.get("pace_by_fifth"),
             spoken_share=s.get("spoken_share"), spoken_by_fifth=s.get("spoken_by_fifth"),
             first_line_s=s["first_line"][0] if s.get("first_line") else None, music_after_last_line_s=s.get("music_after_last_line_s"),
             lufs_i=a["ebu"]["I"], true_peak=a["ebu"]["TP"], lra=a["ebu"]["LRA"],
             speech_median_lufs=a.get("speech_median_lufs"), speech_iqr=a.get("speech_iqr"), speech_p90_absdev=a.get("speech_p90_absdev"),
             music_only_median_lufs=a.get("music_only_median_lufs"), speech_minus_music_lu=a.get("speech_minus_music_lu"),
             over_bed_median=a.get("over_bed_median"), section_spread_p90=a.get("section_spread_p90"), holes=len(a.get("holes", [])),
             black_floor_p2=round(float(np.median([x["p2"] for x in sh])), 1) if sh else None,
             mid_p50=round(float(np.median([x["p50"] for x in sh])), 1) if sh else None,
             white_p98=round(float(np.median([x["p98"] for x in sh])), 1) if sh else None,
             chroma=round(float(np.median([x["chroma"] for x in sh])), 1) if sh else None,
             jitter_median=round(float(np.median(jit)), 2) if jit else None, jitter_p90=round(float(np.percentile(jit, 90)), 2) if jit else None,
             share_shaky=round(sum(1 for j in jit if j > THRESH["shake_shaky"]) / len(jit), 3) if jit else None,
             nb_dev_b_p95=round(float(np.percentile(devb, 95)), 2) if devb else None, nb_dev_p50_p95=round(float(np.percentile(devp, 95)), 1) if devp else None,
             mbps=f["mbps"], size_gb=f["size_gb"], width=f["width"], height=f["height"])
    return m


# ---------------------------------------------------------------- benchmarks
def load_bench(path):
    if not os.path.exists(path) and os.path.abspath(path) == os.path.abspath(BENCH) and os.path.exists(KIT_BENCH): path = KIT_BENCH
    return json.load(open(path)) if os.path.exists(path) else dict(about="final_pass.py benchmarks", films=[])


def save_bench(b, path):
    b["films"].sort(key=lambda f: (f["type"], f["role"], f["name"]))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(b, open(path, "w"), indent=1)


def bench_ranges(bench, typ, role):
    if role == "own":   # the editor's own films ("mine") once there are any of this type, else the kit's house films
        mine = [f for f in bench["films"] if f["type"] == typ and f["role"] == "mine"]
        fs = mine or [f for f in bench["films"] if f["type"] == typ and f["role"] == "house"]
    else:
        fs = [f for f in bench["films"] if f["type"] == typ and f["role"] == role]
    out = {}
    keys = set(k for f in fs for k, v in f["metrics"].items() if isinstance(v, (int, float)) and v is not None)
    for k in keys:
        v = [f["metrics"][k] for f in fs if isinstance(f["metrics"].get(k), (int, float))]
        if v: out[k] = dict(n=len(v), median=round(float(np.median(v)), 2), lo=round(min(v), 2), hi=round(max(v), 2))
    return out, fs


# ---------------------------------------------------------------- findings
def findings(res, typ, bench):
    F = []
    add = lambda sev, sec, t, msg, **kw: F.append(dict(sev=sev, section=sec, t=t, msg=msg, **kw))
    f, a, s = res["file"], res["audio"], res["structure"]
    dlv = DELIVERY.get(typ, DELIVERY["wedding"])
    dur = f["duration"] or 0
    tim, _ = bench_ranges(bench, typ, "own")
    # --- technical file
    if (f["width"], f["height"]) not in dlv["res"]:
        add("fix", "file", None, f"resolution {f['width']}x{f['height']}, expected {' or '.join('%dx%d' % r for r in dlv['res'])}")
    if abs((f["fps"] or 0) - dlv["fps"]) > 0.01:
        add("fix", "file", None, f"frame rate {f['fps']}, expected {dlv['fps']}")
    if f["vcodec"] not in ("h264", "hevc"):
        add("fix", "file", None, f"video codec {f['vcodec']} (the editor delivers H.264; never ProRes to clients)")
    lo, hi = dlv["mbps"]
    if not lo <= f["mbps"] <= hi:
        add("fix", "file", None, f"bitrate {f['mbps']} Mbps outside {lo}-{hi} Mbps")
    if dlv["size_gb_per_min"]:
        a0, a1 = [x * dur / 60 for x in dlv["size_gb_per_min"]]
        if not a0 <= f["size_gb"] <= a1:
            add("fix", "file", None, f"size {f['size_gb']:.2f} GB, target {a0:.1f}-{a1:.1f} GB for {tc(dur)} (the editor: 2-3 GB for ~8-9 min)")
    if f["acodec"] != "aac" or f["a_rate"] != 48000 or f["a_channels"] != 2:
        add("fix", "file", None, f"audio {f['acodec']} {f['a_rate']} Hz {f['a_channels']} ch (expected AAC 48 kHz stereo)")
    elif f["a_kbps"] and f["a_kbps"] < 256:
        add("note", "file", None, f"audio bitrate {f['a_kbps']} kbps (320 is Premiere's high setting)")
    if f["v_duration"] and f["a_duration"] and abs(f["v_duration"] - f["a_duration"]) > 0.1:
        add("blocker" if abs(f["v_duration"] - f["a_duration"]) > 1 else "fix", "file", None,
            f"video {f['v_duration']:.2f} s vs audio {f['a_duration']:.2f} s: streams differ by {abs(f['v_duration'] - f['a_duration']):.2f} s")
    exp = round((f["v_duration"] or dur) * (f["fps"] or 24))
    if res["frames_decoded"] < exp - 3:
        add("blocker", "file", res["frames_decoded"] / (f["fps"] or 24), f"only {res['frames_decoded']} of ~{exp} frames decode: file is truncated or damaged")
    if res["decode_errors"]:
        add("blocker", "file", None, "decoder errors: " + "; ".join(res["decode_errors"][:3]))
    # the end: benchmark films end on the end card and fade to black
    last_black = res["black_runs"][-1] if res["black_runs"] else None
    ends_black = last_black and abs(last_black[0] + last_black[1] - dur) < 0.25
    if typ == "wedding" and not ends_black:
        add("blocker", "file", dur, "film does not end on black: benchmark films end on the end card + fade to black. Truncated export or missing end card?")
    sib = res.get("siblings") or []
    for sb in sib:
        if abs(sb["duration"] - dur) > 20:
            add("note", "file", None, f"length {tc(dur)} vs sibling export '{sb['name']}' {tc(sb['duration'])}: check this is the full film")
    if res.get("expect_duration") and abs(res["expect_duration"] - dur) > 0.2:
        add("blocker", "file", None, f"length {tc(dur)} but expected {tc(res['expect_duration'])} (sequence / --expect-duration)")
    # --- audio
    e = a["ebu"]
    if e["I"] is not None:
        lo, hi = dlv["lufs"]
        if not lo <= e["I"] <= hi:
            add("fix", "audio", None, f"integrated loudness {e['I']} LUFS outside the editor's {lo}..{hi} for {typ}")
    if e["TP"] is not None:
        if e["TP"] > 0: add("fix", "audio", None, f"true peak {e['TP']} dBTP: over 0, can clip on playback (limiter ceiling -1.5..-2; the editor's older films also sit at +0.1..+0.3)")
        elif e["TP"] > dlv["tp_max"]: add("note", "audio", None, f"true peak {e['TP']} dBTP above {dlv['tp_max']} (streaming spec; a -1.5..-2 limiter ceiling leaves AAC room)")
    if a["clipped_samples"] > 10:
        add("fix", "audio", None, f"{a['clipped_samples']} samples at full scale (clipping)")
    for t0, d in a["dropouts"][:10]:
        add("blocker", "audio", t0, f"digital silence {d * 1000:.0f} ms inside the film (dropout / audio gap)")
    if abs(a["lr_balance_db"]) > 3:
        add("fix", "audio", None, f"left/right imbalance {a['lr_balance_db']} dB (one-sided lav/shotgun?)")
    if a["lr_corr"] is not None and a["lr_corr"] < 0:
        add("fix", "audio", None, f"L/R correlation {a['lr_corr']}: phase problem")
    for h in a.get("holes", []):
        sev = "fix" if h["below_local"] >= 5 or (h["below_local"] >= 3 and h["kind"] != "music dip with no speech") else "note"
        if h["kind"] != "music dip with no speech" and h["dur"] < 2.5:
            sev = "note"     # 1.6-1.8 s dips right after a line sounded fine by ear; a real held duck measured 3.9 s
        ctx = f" (after \"{h['after_line']}\")" if h.get("after_line") else (f" (before \"{h['before_line']}\")" if h.get("before_line") else "")
        add(sev, "audio", h["s"], f"music hole {tc(h['s'])}-{tc(h['e'])} ({h['dur']} s): {h['below_film']} dB under the film's music level, "
            f"{h['below_local']} dB under the music around it; {h['kind']}{ctx}", e=h["e"])
    for l in a.get("lines", []):
        if abs(l["dev"]) >= THRESH["speech_spread_fix"] + 2:
            add("fix", "audio", l["s"], f"line {l['dev']:+.1f} LU off the film's dialogue level: \"{l['text']}\"")
        elif abs(l["dev"]) >= THRESH["speech_spread_fix"]:
            add("note", "audio", l["s"], f"line {l['dev']:+.1f} LU off the dialogue level (listen): \"{l['text']}\"")
        if l["over_bed"] < 8 and l["e"] - l["s"] >= 1.5:
            add("note", "audio", l["s"], f"speech only {l['over_bed']} dB over the bed under it (music/room too close?): \"{l['text'][:50]}\"")
    for p in a.get("passages", []):
        if p.get("vs_prev") is not None and abs(p["vs_prev"]) >= THRESH["passage_db"]:
            add("note", "audio", p["s"], f"passage {tc(p['s'])}-{tc(p['e'])} is {p['vs_prev']:+.1f} LU vs the passage just before it "
                f"(vows/toasts should sit level; in-mix estimate, music counts): \"{p['text']}\"", e=p["e"])
    for b in a.get("sections", []):
        if abs(b["dev"]) >= THRESH["section_db"]:
            add("fix", "audio", b["s"], f"10 s section {tc(b['s'])} is {b['dev']:+.1f} LU off the film's median (uneven mix)")
    # --- picture
    fps = f["fps"] or 24
    fl = res.get("frame_luma") or []
    for s0, d in res["black_runs"]:
        if s0 < 0.1 or abs(s0 + d - dur) < 0.25: continue
        f0, f1 = int(round(s0 * fps)), int(round((s0 + d) * fps))
        before = fl[f0 - 1] if 0 < f0 <= len(fl) else 99; after = fl[f1] if f1 < len(fl) else 99
        abrupt = before > 25 or after > 25          # a dip to black ramps through dark frames on both sides
        if d <= 3 / fps + 1e-3: add("blocker", "picture", s0, f"black flash {round(d * fps)} frame(s)")
        elif abrupt and d >= 1.2: add("fix", "picture", s0, f"black {d:.2f} s mid-film, hard cut into/out of it (gap after a trim? confirm if intentional)", e=s0 + d)
        elif abrupt: add("note", "picture", s0, f"black {d:.2f} s mid-film, hard cut (the editor uses short blackouts on the beat: confirm intentional)", e=s0 + d)
        else: add("note", "picture", s0, f"dip to black {d:.2f} s (fades both sides: a transition?)", e=s0 + d)
    allsh = res["shots"]
    shorts = [k for k, sh in enumerate(allsh) if sh["black"] < 0.5 and sh["dur"] < THRESH["flash_shot_s"] and 0 < sh["s"] and sh["e"] < dur - 0.1]
    strobe = []
    for k in shorts:
        sh = allsh[k]
        near = [j for j in shorts if j != k and abs(allsh[j]["s"] - sh["s"]) < 3]
        side = [allsh[j]["p50"] for j in (k - 1, k + 1) if 0 <= j < len(allsh)]
        brighter = side and sh["p50"] > max(side) + 15
        if near or brighter: strobe.append(sh["s"])
        elif round(sh["dur"] * fps) <= 3: add("blocker", "picture", sh["s"], f"flash shot {round(sh['dur'] * fps)} frame(s) between two cuts (stray clip end / 1-frame overlap?)")
        else: add("fix", "picture", sh["s"], f"very short shot {round(sh['dur'] * fps)} frames (intended?)")
    if strobe:
        add("note", "picture", None, f"{len(strobe)} very short flashes in clusters or brighter than both sides (strobe / camera flashes / fast light changes; look if outside the party)",
            times=strobe[:40])
    for g in res["glitch_frames"]:
        if g["foreign"]: add("fix", "picture", g["t"], f"single frame of other content at the same exposure (luma {g['luma']}): stray frame?")
    nflash = sum(1 for g in res["glitch_frames"] if not g["foreign"]) + len(res.get("light_flashes", []))
    if nflash:
        add("note", "picture", None, f"{nflash} light flashes inside shots (camera flashes / party lights in the footage; look if any fall outside the reception)",
            times=sorted(set([g["t"] for g in res["glitch_frames"] if not g["foreign"]] + [f["t"] for f in res.get("light_flashes", [])]))[:40])
    for s0, d in res["frozen"]:
        sh = next((x for x in res["shots"] if x["s"] <= s0 < x["e"]), None)
        moving = sh is not None and sh["dur"] > d + 0.5 and sh["motion"] > 0.25
        add("fix" if moving else "note", "picture", s0, f"picture frozen {d:.2f} s" + (" inside a moving shot (Warp/slow-mo freeze, stale keyframe?)" if moving else " (a still, title or freeze-frame?)"), e=s0 + d)
    for s0, k in res["held_frame_clusters"]:
        if k >= 3: add("fix", "picture", s0, f"{k} held/duplicated frames within 1 s while the picture moves (stutter)")
    sl = [x for x in res["shots"] if x["black"] < 0.5]
    lt1 = [x for x in sl if THRESH["flash_shot_s"] <= x["dur"] < THRESH["short_shot_s"]]
    if typ == "wedding" and lt1:
        tl = tim.get("share_shots_lt1s")
        share = len(lt1) / max(1, len(sl))
        sev = "fix" if tl and share > tl["hi"] else "note"
        add(sev, "edit", None, f"{len(lt1)} hard-cut shots under 1 s ({share:.0%}; benchmark films {tl['lo']:.0%}-{tl['hi']:.0%})" if tl else f"{len(lt1)} shots under 1 s",
            times=[x["s"] for x in lt1][:30])
    jp90 = max(THRESH["shake_shaky"], (tim.get("jitter_p90") or {}).get("hi", 1.5))
    shaky = [x for x in sl if x.get("jitter") is not None and x["jitter"] > jp90]
    for x in shaky:
        # dark, busy or low-texture shots (dance floor, lights) give unreliable phase correlation: note only
        reliable = x.get("pc_resp", 0) >= 0.15 and x["p50"] > 45
        if reliable and x["jitter"] > 1.5 * jp90:
            add("note", "picture", x["s"], f"shot {x['i']} shake {x['jitter']} px (benchmark films' shot p90 up to {jp90}; steady < {THRESH['shake_ok']}): look, subject motion also counts", e=x["e"])
    # long holds show shake more: >= 4 s at > 1.5 px (Nov 2026); benchmark films have 4-6 such shots
    for x in sl:
        if x["dur"] >= 4 and x.get("jitter") is not None and 1.5 < x["jitter"] <= jp90 and x["p50"] > 45:
            add("note", "picture", x["s"], f"shot {x['i']} long hold ({x['dur']:.1f} s) with {x['jitter']} px shake: Warp 1-3% / Gyroflow candidate", e=x["e"])
    rest = [x for x in shaky if not (x.get("pc_resp", 0) >= 0.15 and x["p50"] > 45 and x["jitter"] > 1.5 * jp90)]
    if rest:
        add("note", "picture", None, f"{len(rest)} more shots above {jp90} px shake (handheld, or subject/light motion on dark/busy shots)",
            times=[x["s"] for x in rest][:40])
    # --- color
    db = (tim.get("nb_dev_b_p95") or {}).get("hi", 6.0); dp = (tim.get("nb_dev_p50_p95") or {}).get("hi", 35.0)
    dbn = (tim.get("nb_dev_b_p95") or {}).get("median", 5.0)      # note level: a typical film's p95
    for x in sl:
        if "d_b" not in x or x["dur"] < 0.75: continue
        if abs(x["d_b"]) > max(db, 3 * x.get("nb_spread_b", 0) + 2) or abs(x["d_b"]) > dbn:
            sev = "fix" if abs(x["d_b"]) > max(1.5 * db, 3 * x.get("nb_spread_b", 0) + 2) else "note"
            add(sev, "color", x["s"], f"shot {x['i']} {'warmer' if x['d_b'] > 0 else 'cooler'} than its neighbours (neutral b* {x['d_b']:+.1f}; "
                f"benchmark films p95 {dbn:.1f} typical, {db} max)", e=x["e"])
        if abs(x["d_p50"]) > dp:
            add("note", "color", x["s"], f"shot {x['i']} {'brighter' if x['d_p50'] > 0 else 'darker'} than its neighbours (mid luma {x['d_p50']:+.0f}; benchmark films p95 <= {dp:.0f})", e=x["e"])
        if x["p2"] > 40 and x["p98"] - x["p2"] < 150:
            add("note", "color", x["s"], f"shot {x['i']} lifted blacks (p2 {x['p2']:.0f}; the editor's floor ~9-13)", e=x["e"])
        if x["clip"] > 8:
            add("note", "color", x["s"], f"shot {x['i']} {x['clip']:.0f}% of the frame clipped (>=250)", e=x["e"])
    # --- structure (wedding: recipes/wedding-film.md)
    if typ == "wedding":
        L = s["length_s"]
        if not 300 <= L <= 9.5 * 60:
            add("note", "edit", None, f"length {tc(L)}: the editor's wedding films run 6-9 min (sweet spot 5-8, scaled to coverage)")
        if s.get("first_line") and s["first_line"][0] > 30:
            add("note", "story", None, f"first spoken line at {tc(s['first_line'][0])}: benchmark films open on the couple's words near 0:00")
        if s.get("spoken_by_fifth") and s["spoken_by_fifth"][4] > 40:
            add("note", "story", None, f"last fifth is {s['spoken_by_fifth'][4]}% speech: the editor's finales are mostly music (0-15% in 3 of 4)")
    return F


def compare_table(m, bench, typ):
    tim, tf = bench_ranges(bench, typ, "own"); ref, rf = bench_ranges(bench, typ, "reference")
    rows = []
    spec = [("length_s", "Length (s)"), ("median_shot", "Median shot (s)"), ("share_ge4s", "Runtime in >=4 s holds"),
            ("share_shots_lt1s", "Shots under 1 s"), ("spoken_share", "Spoken share"), ("first_line_s", "First line at (s)"),
            ("music_after_last_line_s", "Music after last line (s)"), ("lufs_i", "Integrated LUFS"), ("true_peak", "True peak dBTP"),
            ("lra", "Loudness range LU"), ("speech_p90_absdev", "Dialogue spread (p90 |dev| LU)"), ("speech_minus_music_lu", "Speech minus music-only LU"),
            ("section_spread_p90", "Section spread p90 LU"), ("holes", "Music holes"), ("black_floor_p2", "Black floor p2"), ("mid_p50", "Mid p50"),
            ("white_p98", "Whites p98"), ("chroma", "Chroma"), ("jitter_median", "Shake median px"), ("jitter_p90", "Shake p90 px"),
            ("nb_dev_b_p95", "Neighbour b* jump p95"), ("mbps", "Bitrate Mbps"), ("size_gb", "Size GB")]
    for k, label in spec:
        v = m.get(k)
        t, r = tim.get(k), ref.get(k)
        if v is None and t is None: continue
        verdict = ""
        if v is not None and t:
            span = max(t["hi"] - t["lo"], 1e-6)
            if t["lo"] <= v <= t["hi"]: verdict = "on par"
            elif v < t["lo"]: verdict = "below the benchmark range"
            else: verdict = "above the benchmark range"
            if t["n"] < 2: verdict += " (1 film)"
        fmt = lambda x: "-" if x is None else (f"{x:.0%}" if k.startswith("share") or k == "spoken_share" else (f"{x:g}"))
        rows.append(dict(metric=label, key=k, film=v, tim_median=t["median"] if t else None, tim_range=(t["lo"], t["hi"]) if t else None,
                         tim_n=t["n"] if t else 0, ref_median=r["median"] if r else None, verdict=verdict, fmt=[fmt(v), fmt(t["median"]) if t else "-",
                         f"{fmt(t['lo'])}-{fmt(t['hi'])}" if t else "-", fmt(r["median"]) if r else "-"]))
    return rows, [f["name"] for f in tf], [f["name"] for f in rf]


# ---------------------------------------------------------------- sheets
def label(im, txt, col=(0, 255, 255)):
    cv2.putText(im, txt, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 3); cv2.putText(im, txt, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1)
    return im


def shots_sheet(res, thumbs, path, cols=10):
    fps = res["file"]["fps"] or 24
    keys = sorted(thumbs)
    tiles = []
    for sh in res["shots"]:
        mid = (sh["f0"] + sh["f1"]) // 2
        k = min(keys, key=lambda x: abs(x - mid))
        im = thumbs[k].copy(); label(im, f"{sh['i']} {tc(sh['s'])} {sh['dur']:.1f}s")
        tiles.append(im)
    if not tiles: return
    h = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 1, cv2.BORDER_CONSTANT) for t in tiles]
    while len(tiles) % cols: tiles.append(np.zeros_like(tiles[0]))
    cv2.imwrite(path, np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]), [cv2.IMWRITE_JPEG_QUALITY, 80])


def flags_sheet(film, F, path, limit=36):
    pts = [f for f in F if f["t"] is not None and f["section"] in ("picture", "color")][:limit]
    if not pts: return
    rows = []
    for f in pts:
        tiles = []
        for dt in (-1 / 24, 0, 2 / 24) if "frame" in f["msg"] or "flash" in f["msg"] else (0, ((f.get("e") or f["t"] + 1) - f["t"]) / 2, (f.get("e") or f["t"] + 1) - f["t"] - 0.05):
            t = max(0, f["t"] + dt)
            b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", film, "-frames:v", "1", "-vf", "scale=256:-2", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], capture_output=True).stdout
            hgt = len(b) // (256 * 3)
            if not hgt: continue
            tiles.append(label(np.frombuffer(b, np.uint8)[:hgt * 256 * 3].reshape(hgt, 256, 3).copy(), tc(t)))
        if not tiles: continue
        row = np.hstack(tiles + [np.zeros_like(tiles[0])] * (3 - len(tiles)))
        bar = np.zeros((22, row.shape[1], 3), np.uint8)
        cv2.putText(bar, f"[{f['sev']}] {f['msg'][:120]}", (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1)
        rows.append(np.vstack([bar, row]))
    w = max(r.shape[1] for r in rows)
    cv2.imwrite(path, np.vstack([cv2.copyMakeBorder(r, 0, 0, 0, w - r.shape[1], cv2.BORDER_CONSTANT) for r in rows]), [cv2.IMWRITE_JPEG_QUALITY, 80])


# ---------------------------------------------------------------- report
def plain(x):
    """one line in plain words for the editor"""
    m = x["msg"]; t = tc(x["t"]) if x["t"] is not None else ""
    rules = [(r"does not open|truncat|expected|not end on black|streams differ", "the file looks incomplete or broken; re-export"),
             (r"music hole", "the music drops away here; listen"), (r"LU off the film's dialogue", "this line is much quieter or louder than the rest; listen"),
             (r"flash shot|stray frame|very short shot", "a frame or two of a stray clip; look"), (r"black", "the picture goes black; check it's on purpose"),
             (r"frozen|held", "the picture freezes or stutters; look"), (r"digital silence", "the sound cuts out for a moment; listen"),
             (r"warmer|cooler", "this shot's color doesn't match the shots around it; look"), (r"true peak|clipping|full scale", "the mix is too hot and may distort; lower the limiter"),
             (r"integrated loudness", "the whole film is louder or quieter than your usual"), (r"section .* off the film's median", "this stretch is louder or quieter than the rest; listen"),
             (r"resolution|frame rate|codec|bitrate|size|audio ", "export settings differ from your usual")]
    for rx, txt in rules:
        if re.search(rx, m): return (f"**{t}** " if t else "") + txt
    return (f"**{t}** " if t else "") + m[:80]


def report_md(res, F, table, tim_names, ref_names, typ, out_md):
    f, a, s = res["file"], res["audio"], res["structure"]
    nb = sum(x["sev"] == "blocker" for x in F); nf = sum(x["sev"] == "fix" for x in F); nn = sum(x["sev"] == "note" for x in F)
    verdict = "NOT READY: blockers" if nb else ("READY AFTER FIXES" if nf else "READY (notes only)")
    onpar = sum(r["verdict"].startswith("on par") for r in table); judged = sum(bool(r["verdict"]) for r in table)
    L = [f"# Final pass: {os.path.basename(f['path'])}", "",
         "## In plain words", "",
         ("**Not ready: something is broken (below).**" if nb else ("**Nearly ready: please check the moments below.** If they look and sound fine to you, it's good to go." if nf
          else "**Ready.** Nothing needs fixing; the notes further down are optional.")), ""]
    L += [f"- {plain(x)}" for x in F if x["sev"] in ("blocker", "fix")][:15]
    L += ["", "Everything below this line is the technical detail (for Claude, or if you're curious).", "", "---", "",
          f"- Type: **{typ}**  |  analysed {res['analysed']} in {res['seconds']} s by `scripts/final_pass.py` (read-only)",
          f"- **Verdict: {verdict}**: {nb} blocker, {nf} fix, {nn} note",
          f"- Against the {typ} benchmark films ({', '.join(tim_names) or 'none on file'}): {onpar} of {judged} measured numbers inside their range"
          + (f"; references: {', '.join(ref_names)}" if ref_names else ""), "",
         "Checks are measurements of the exported file (picture stats, loudness, whisper speech segments). Nothing was watched or listened to;",
         "the manual items in `skills/final-pass/SKILL.md` (people in frame, story, headroom, kiss count, etc.) still need a look.", "",
         "## Where this film lands", "", "| Metric | This film | Benchmark median | Benchmark range | References | |", "|---|---|---|---|---|---|"]
    for r in table:
        L.append(f"| {r['metric']} | {r['fmt'][0]} | {r['fmt'][1]} | {r['fmt'][2]} | {r['fmt'][3]} | {r['verdict']} |")
    if s.get("pace_by_fifth"):
        L += ["", f"Pace by fifth (median shot s): {s['pace_by_fifth']}" + (f"  |  spoken % by fifth: {s.get('spoken_by_fifth')}" if s.get("spoken_by_fifth") else "")]
    if s.get("first_line"):
        L.append(f"First line {tc(s['first_line'][0])} \"{s['first_line'][1]}\"  |  last line {tc(s['last_line'][0])} \"{s['last_line'][1]}\", then {s['music_after_last_line_s']} s to the end")
    for sec, title in (("file", "Technical file"), ("audio", "Audio"), ("picture", "Picture / glitches"), ("color", "Color"), ("edit", "Edit / pacing"), ("story", "Story / structure")):
        items = [x for x in F if x["section"] == sec]
        L += ["", f"## {title}", ""]
        if sec == "file":
            L.append(f"{f['vcodec']} {f['profile']} {f['width']}x{f['height']} {f['fps']} fps, {tc(f['duration'])}, {f['mbps']} Mbps, {f['size_gb']:.2f} GB; "
                     f"{f['acodec']} {f['a_rate']} Hz {f['a_channels']} ch {f['a_kbps']} kbps; {res['frames_decoded']} frames decoded")
        if sec == "audio":
            e = a["ebu"]
            L.append(f"Integrated {e['I']} LUFS, true peak {e['TP']} dBTP, LRA {e['LRA']} LU; dialogue median {a.get('speech_median_lufs')} LUFS over "
                     f"{len(a.get('lines', []))} whisper lines (p90 |dev| {a.get('speech_p90_absdev')} LU); music-only median {a.get('music_only_median_lufs')} LUFS; "
                     f"speech minus music {a.get('speech_minus_music_lu')} LU; speech over bed (median) {a.get('over_bed_median')} dB; L/R {a['lr_balance_db']} dB, corr {a['lr_corr']}")
        if sec == "picture":
            sl = [x for x in res["shots"] if x["black"] < 0.5]
            jit = [x["jitter"] for x in sl if x.get("jitter") is not None]
            L.append(f"{len(sl)} shots detected (hard cuts; dissolves read as one shot), {len(res['black_runs'])} black runs, {len(res['frozen'])} frozen runs, "
                     f"{len(res['glitch_frames'])} single-frame outliers; shake median {np.median(jit) if jit else '-'} px")
        if not items: L.append("- nothing flagged"); continue
        # repeated note types read as one line with timecodes (the JSON keeps every finding)
        groups = [(r"warmer than|cooler than", "color jumps vs neighbours (neutral b*; look at flags.jpg)"), (r"lifted blacks", "lifted blacks (p2 > 40 on a flat shot)"),
                  (r"brighter than|darker than", "exposure jumps vs neighbours"), (r"long hold", "long holds (>= 4 s) with > 1.5 px shake: Warp 1-3% / Gyroflow candidates"),
                  (r"^shot \d+ shake", "shots above the editor's p90 shake (dance floor / subject motion counts too)"),
                  (r"speech only", "lines < 8 dB over the bed under them (music or room close to the voice)"), (r"passage .* LU vs", "spoken passages differing from the one before")]
        grouped = []
        for rx, label in groups:
            g = [y for y in items if y["sev"] == "note" and re.search(rx, y["msg"])]
            if len(g) >= 3:
                grouped += g
                L.append(f"- **note** {len(g)} {label}: " + ", ".join(tc(y["t"]) for y in g if y["t"] is not None))
        items = [y for y in items if y not in grouped]
        for sev in ("blocker", "fix", "note"):
            for x in [y for y in items if y["sev"] == sev]:
                tt = f"{tc(x['t'])}" + (f"-{tc(x['e'])}" if x.get("e") else "") + " " if x["t"] is not None else ""
                extra = f" at {', '.join(tc(t) for t in x['times'])}" if x.get("times") else ""
                L.append(f"- **{sev}** {tt}{x['msg']}{extra}")
    L += ["", "## Not checked by the script (do these by eye/ear, SKILL.md)", "",
          "- Crew, photographers, phones, the hiring client in frame; repeated shots; kiss count; reactions from the right moment",
          "- Word edges and stray syllables (run `flub_check.py` + `edge_check.py` on the project), names/spellings on cards",
          "- Headroom (`headroom.py propose`), horizon, jello/Warp artefacts, Gyroflow corners, MOGRTs/titles rendering",
          "- Whether a music hole or black run is intentional; whether the story beats land", "",
          "Files: `final_pass.json` (all numbers), `shots.jpg` (one tile per detected shot), `flags.jpg` (picture/color flags), `whisper.json`."]
    open(out_md, "w").write("\n".join(L) + "\n")


def siblings(path):
    d, b = os.path.split(path); stem = re.sub(r"\s*v\d+\w*.*$", "", os.path.splitext(b)[0], flags=re.I)
    out = []
    for p in glob.glob(os.path.join(d, "*.mp4")) + glob.glob(os.path.join(d, "*.mov")):
        if p == path or os.path.basename(p).startswith("._") or not os.path.basename(p).lower().startswith(stem.lower()): continue
        dd = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).stdout.strip()
        if dd: out.append(dict(name=os.path.basename(p), duration=float(dd)))
    return out


def parse_dur(x):
    if x is None: return None
    if ":" in x:
        m, s = x.split(":"); return int(m) * 60 + float(s)
    return float(x)


def guess_type(info):
    if info["height"] and info["width"] and info["height"] > info["width"]: return "social"
    if (info["duration"] or 0) > 240 and (info["width"], info["height"]) == (3840, 1900): return "wedding"
    return "testimonial" if (info["duration"] or 0) > 120 else "social"


def cmd_check(args):
    film = os.path.abspath(os.path.expanduser(args.film))
    out = args.out or os.path.join(os.environ.get("EDIT_DIR") or tempfile.gettempdir(), "final_pass", re.sub(r"[^\w.-]+", "_", os.path.splitext(os.path.basename(film))[0]))
    os.makedirs(out, exist_ok=True)
    if getattr(args, "wait_stable", 0):
        # Media Encoder pauses for minutes on stabilised shots: only call it finished after N minutes without growth
        last, since = -1, time.time()
        while True:
            sz = os.path.getsize(film)
            if sz != last: last, since = sz, time.time()
            if time.time() - since >= args.wait_stable * 60 and probe(film).get("duration"): break
            time.sleep(15)
    info = probe(film)
    if not info.get("width") or not info.get("duration"):
        err = run(["ffprobe", "-v", "error", film]).stderr.strip()[-300:]
        age = (time.time() - os.path.getmtime(film)) / 60
        why = (f"last written {age:.0f} min ago: probably still encoding (AME pauses on stabilised shots); re-run with --wait-stable 10"
               if age < 10 else f"unchanged for {age:.0f} min: stalled or broken export")
        F = [dict(sev="blocker", section="file", t=None, msg=f"file does not open ({err.splitlines()[0] if err else 'no video stream'}); {why}")]
        json.dump(dict(file=info, findings=F, type=args.type), open(os.path.join(out, "final_pass.json"), "w"), indent=1, default=str)
        open(os.path.join(out, "final_pass.md"), "w").write(f"# Final pass: {os.path.basename(film)}\n\n- **Verdict: NOT READY: blockers**: 1 blocker\n\n- **blocker** {F[0]['msg']}\n")
        print(f"{os.path.join(out, 'final_pass.md')}  blockers 1  fixes 0  notes 0"); return
    res, thumbs, _ = analyse(film, out, not args.no_whisper)
    typ = args.type or guess_type(res["file"])
    res["siblings"] = siblings(film)
    res["expect_duration"] = parse_dur(args.expect_duration)
    if args.project and args.sequence:
        sys.path.insert(0, HERE)
        import flub_check
        items = [i for i in flub_check.parse_prproj(args.project, args.sequence) if not i.disabled]
        end = max(i.end for i in items) if items else None
        res["project"] = dict(path=args.project, sequence=args.sequence, end_s=round(end, 3) if end else None)
        if end and not res["expect_duration"]: res["expect_duration"] = end
    bench = load_bench(args.bench)
    F = findings(res, typ, bench)
    F.sort(key=lambda x: ({"blocker": 0, "fix": 1, "note": 2}[x["sev"]], x["t"] if x["t"] is not None else -1))
    m = metrics_of(res)
    table, tn, rn = compare_table(m, bench, typ)
    res.update(type=typ, findings=F, metrics=m, comparison=table)
    json.dump(res, open(os.path.join(out, "final_pass.json"), "w"), indent=1, default=str)
    report_md(res, F, table, tn, rn, typ, os.path.join(out, "final_pass.md"))
    if not getattr(args, "no_sheets", False):
        shots_sheet(res, thumbs, os.path.join(out, "shots.jpg"))
        flags_sheet(film, F, os.path.join(out, "flags.jpg"))
    nb = sum(x["sev"] == "blocker" for x in F); nf = sum(x["sev"] == "fix" for x in F)
    print(f"{os.path.join(out, 'final_pass.md')}  blockers {nb}  fixes {nf}  notes {len(F) - nb - nf}")


def cmd_bench(args):
    bench = load_bench(args.bench)
    for film in args.films:
        film = os.path.abspath(film)
        name = args.name if args.name and len(args.films) == 1 else os.path.splitext(os.path.basename(film))[0]
        out = os.path.join(tempfile.gettempdir(), "final_pass_bench", re.sub(r"[^\w.-]+", "_", name))
        res, thumbs, _ = analyse(film, out, not args.no_whisper)
        m = metrics_of(res)
        bench["films"] = [f for f in bench["films"] if f["name"] != name]
        bench["films"].append(dict(name=name, file=film.replace(os.path.expanduser("~"), "~"), type=args.type, role=args.role,
                                   measured=time.strftime("%Y-%m-%d"), source="final_pass.py", metrics=m))
        save_bench(bench, args.bench)
        json.dump(res, open(os.path.join(out, "final_pass.json"), "w"), indent=1, default=str)
        print(f"bench: {name} ({args.type}/{args.role}) median shot {m['median_shot']} LUFS {m['lufs_i']} -> {args.bench}")


def cmd_bench_cuts(args):
    bench = load_bench(args.bench)
    for p in args.cuts:
        j = json.load(open(p)); D = j["duration"]; c = [0.0] + list(j["cuts"]) + [D]
        d = [b - a for a, b in zip(c, c[1:]) if b - a > 0.05]
        mids = [(a + b) / 2 for a, b in zip(c, c[1:]) if b - a > 0.05]
        name = re.sub(r"\.cuts$", "", os.path.splitext(os.path.basename(p))[0])
        m = dict(length_s=round(D, 2), shots=len(d), median_shot=round(st.median(d), 2), share_ge4s=round(sum(x for x in d if x >= 4) / D, 3),
                 share_shots_lt1s=round(sum(1 for x in d if x < 1) / len(d), 3),
                 pace_by_fifth=[round(st.median([x for x, mm in zip(d, mids) if k * D / 5 <= mm < (k + 1) * D / 5] or [0]), 2) for k in range(5)])
        m.update(json.loads(args.extra) if args.extra else {})
        bench["films"] = [f for f in bench["films"] if f["name"] != name]
        bench["films"].append(dict(name=name, file=j.get("file"), type=args.type, role=args.role, measured=time.strftime("%Y-%m-%d"),
                                   source="style_profile cuts.json (file not on disk; shot stats only)", metrics=m))
        print(f"bench-cuts: {name} {m}")
    save_bench(bench, args.bench)


MATCH = {  # defect kind -> (finding sections, regex on the message, time tolerance s)
    "music_hole": (("audio",), r"music hole", 1.5), "black": (("picture",), r"black", 0.2),
    "flash_shot": (("picture",), r"flash shot|unlike both|light flash", 0.2), "color_jump": (("color",), r"warmer|cooler", 0.0),
    "shake": (("picture",), r"shake", 0.3), "dropout": (("audio",), r"digital silence", 0.3), "freeze": (("picture",), r"frozen|held", 0.3),
    "line_level": (("audio",), r"LU off|LU vs the passage", 1.0), "passage_level": (("audio",), r"LU vs the passage|LU off", 2.0),
    "truncation": (("file",), r"truncat|not end on black|expected|streams differ|sibling|does not open", None), "content": ((), r"$^", None)}


def match_defect(d, F):
    secs, rx, tol = MATCH[d["kind"]]
    hits = []
    for f in F:
        if f["section"] not in secs or not re.search(rx, f["msg"]): continue
        if tol is None: hits.append(f); continue
        ts = [(f["t"], f.get("e") or f["t"])] if f["t"] is not None else []
        ts += [(t, t) for t in f.get("times", [])]
        if any(a <= d["t1"] + tol and b >= d["t0"] - tol for a, b in ts): hits.append(f)
    return hits


def cmd_validate(args):
    """run check on every truth file's film (decode is cached) and print/write the recall table"""
    rows, extra = [], []
    for tp in args.truth:
        T = json.load(open(tp))
        film = T["file"] if os.path.isabs(os.path.expanduser(T["file"])) else os.path.join(os.path.dirname(os.path.abspath(tp)), T["file"])
        film = os.path.expanduser(film)
        out = os.path.join(args.out, re.sub(r"[^\w.-]+", "_", os.path.splitext(os.path.basename(film))[0]))
        a = argparse.Namespace(film=film, type=T.get("type", "wedding"), out=out, project=None, sequence=None,
                               expect_duration=T.get("expect_duration"), no_whisper=False, bench=args.bench, no_sheets=True)
        cmd_check(a)
        F = json.load(open(os.path.join(out, "final_pass.json")))["findings"]
        used = set()
        for d in T["defects"]:
            h = match_defect(d, F)
            for f in h: used.add(id(f) if False else (f["msg"], f["t"]))
            sev = "-" if not h else ("blocker" if any(x["sev"] == "blocker" for x in h) else ("fix" if any(x["sev"] == "fix" for x in h) else "note"))
            res = "not checkable" if d["kind"] == "content" else ("HIT" if sev in ("blocker", "fix") else ("weak (note)" if sev == "note" else "MISS"))
            rows.append(dict(film=os.path.basename(film), id=d["id"], kind=d["kind"], at=f"{tc(d['t0'])}-{tc(d['t1'])}" if d.get("t0") is not None else "-",
                             desc=d["desc"], result=res, severity=sev, finding=h[0]["msg"][:110] if h else ""))
        other = [f for f in F if f["sev"] in ("blocker", "fix") and (f["msg"], f["t"]) not in used]
        extra.append(dict(film=os.path.basename(film), unmatched_fix_or_blocker=len(other), examples=[f"{tc(f['t']) if f['t'] is not None else ''} {f['msg'][:90]}" for f in other[:8]]))
    det = [r for r in rows if r["result"] != "not checkable"]
    hit = sum(r["result"] == "HIT" for r in det); weak = sum(r["result"].startswith("weak") for r in det)
    L = ["# final_pass.py recall test", "", f"{hit} of {len(det)} checkable known defects flagged as fix/blocker, {weak} more only as a note, "
         f"{len(det) - hit - weak} missed; {len(rows) - len(det)} not checkable by design.", "",
         "| Film | ID | Defect | At | Result | Finding |", "|---|---|---|---|---|---|"]
    for r in rows: L.append(f"| {r['film']} | {r['id']} | {r['desc']} | {r['at']} | **{r['result']}** | {r['finding']} |")
    L += ["", "Other fix/blocker findings on the same files (not in the truth list: real extra problems or false alarms, look):", ""]
    for e in extra: L.append(f"- {e['film']}: {e['unmatched_fix_or_blocker']}" + "".join(f"\n  - {x}" for x in e["examples"]))
    os.makedirs(args.out, exist_ok=True)
    open(os.path.join(args.out, "recall.md"), "w").write("\n".join(L) + "\n")
    json.dump(dict(rows=rows, extra=extra), open(os.path.join(args.out, "recall.json"), "w"), indent=1)
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("check"); c.add_argument("film"); c.add_argument("--type", choices=list(DELIVERY)); c.add_argument("--out")
    c.add_argument("--project"); c.add_argument("--sequence"); c.add_argument("--expect-duration"); c.add_argument("--no-whisper", action="store_true")
    c.add_argument("--wait-stable", type=float, default=0, metavar="MIN", help="wait until the file has not grown for MIN minutes and opens (exports in progress)")
    c.add_argument("--no-sheets", action="store_true", help="skip shots.jpg / flags.jpg (the flags sheet seeks into the film)")
    c.add_argument("--bench", default=BENCH)
    b = sp.add_parser("bench"); b.add_argument("films", nargs="+"); b.add_argument("--type", required=True, choices=list(DELIVERY))
    b.add_argument("--role", required=True, choices=["mine", "house", "reference"]); b.add_argument("--name"); b.add_argument("--no-whisper", action="store_true")
    b.add_argument("--bench", default=BENCH)
    bc = sp.add_parser("bench-cuts"); bc.add_argument("cuts", nargs="+"); bc.add_argument("--type", required=True); bc.add_argument("--role", required=True)
    bc.add_argument("--extra", help="JSON of extra metrics, e.g. spoken_share from recipes/wedding-film.md"); bc.add_argument("--bench", default=BENCH)
    v = sp.add_parser("validate"); v.add_argument("truth", nargs="+"); v.add_argument("--out", required=True); v.add_argument("--bench", default=BENCH)
    a = ap.parse_args()
    {"check": cmd_check, "bench": cmd_bench, "bench-cuts": cmd_bench_cuts, "validate": cmd_validate}[a.cmd](a)


if __name__ == "__main__":
    main()
