#!/usr/bin/env python3
# Whole-shot camera review (Nov 2026). edge_review.py only looks 0.35 s at each edge and bg_shake.py's 1 s smoothing hides slow
# reframes, so neither caught a mid-shot reposition. For every shot as VISIBLE on the timeline (top layer wins) this measures,
# over the whole on-screen window, the background-ring camera path (bg_shake.py's tracker: border features, RANSAC):
#   jit / peak  = bg_shake's shake numbers (bar: jit <= 0.8 %, peak <= 2 %)
#   repos       = a reframe that starts or stops inside the shot: the largest 0.5 s camera displacement (% of width) when it is
#                 > 3 % AND > 2.5x the shot's median 0.5 s displacement (a steady pan/slider is uniform, so it passes)
#   whip        = any 0.25 s with > 8 % displacement
# Flagged shots then get a search of the source clip (+-SEARCH s around the current window, default 20) for a window of the
# SAME length that passes all three, ranked by closeness to the current in-point then by subject action, so the cut and the
# music sync stay put. Use the sheets to confirm the moment still matches the story before changing an in-point.
# usage: vpy shot_motion_review.py spec.json SEQ outdir --proxies DIR [--search 20] [--tracks 1,2]; then motion_sheets.py to judge by eye
import json, sys, os, glob, subprocess, numpy as np, cv2
from concurrent.futures import ThreadPoolExecutor
# importable: `from shot_motion_review import path, score` (path(file, t0, t1) -> (t0, dx, dy, action); score(dx, dy) -> flags)
A = sys.argv[1:] if __name__ == "__main__" else []
def opt(k, d=None): return A[A.index(k) + 1] if k in A else d
SEARCH = float(opt("--search", 20)); _idx = {}
if __name__ == "__main__":
    spec = json.load(open(A[0])); seq = spec["sequences"][A[1]]; OUT = A[2]; PROX = opt("--proxies")
    TRACKS = [int(x) for x in opt("--tracks", "1,2").split(",")]
    ROOT = spec.get("media_root", ""); fps = spec.get("fps", 23.976); FPS = 24000/1001 if abs(fps - 23.976) < 0.01 else fps
    os.makedirs(OUT, exist_ok=True)
    if PROX:
        for p in glob.glob(f"{PROX}/**/*_Proxy.mov", recursive=True): _idx[os.path.basename(p)[:-10]] = p
def media(clip):
    c = os.path.basename(clip).rsplit(".", 1)[0]
    return _idx.get(c) or (clip if clip.startswith("/") else os.path.join(ROOT, clip))
def visible():
    it = [x for x in seq["broll"] if x.get("track", 1) in (1, 2) and x.get("enabled", True)]
    end = max(x["end"] for x in it); n = int(round(end * FPS)); top = [None] * n
    for x in sorted(it, key=lambda x: x.get("track", 1)):
        for f in range(int(round(x["start"] * FPS)), int(round(x["end"] * FPS))):
            if 0 <= f < n: top[f] = x
    out = []
    for f, x in enumerate(top):
        if out and out[-1][0] is x: out[-1][2] = f + 1
        else: out.append([x, f, f + 1])
    return [(x, a / FPS, b / FPS) for x, a, b in out if x is not None]
W, H, R = 640, 360, 24
MASK = np.full((H, W), 255, np.uint8); MASK[int(H * .25):int(H * .85), int(W * .25):int(W * .75)] = 0
def path(f, t0, t1):
    t0 = max(0.0, t0); raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", f, "-vf", f"fps={R},scale={W}:{H}",
                                            "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    fr = np.frombuffer(raw[:len(raw) // (W * H) * W * H], np.uint8).reshape(-1, H, W)
    dx, dy, act = [0.0], [0.0], [0.0]
    for p, q in zip(fr[:-1], fr[1:]):
        m = None; pts = cv2.goodFeaturesToTrack(p, 300, 0.01, 8, mask=MASK)
        if pts is not None and len(pts) >= 10:
            nx, st, _ = cv2.calcOpticalFlowPyrLK(p, q, pts, None); g = st.ravel() == 1
            if g.sum() >= 10: m, _ = cv2.estimateAffinePartial2D(pts[g], nx[g], ransacReprojThreshold=1.0)
        dx.append(m[0, 2] if m is not None else 0.0); dy.append(m[1, 2] if m is not None else 0.0)
        w = cv2.warpAffine(p, m, (W, H)) if m is not None else p
        act.append(float(np.mean(cv2.absdiff(w, q)[int(H * .2):int(H * .8), int(W * .2):int(W * .8)])))
    return t0, np.array(dx), np.array(dy), np.array(act)
def score(dx, dy):
    n = len(dx)
    if n < 6: return dict(jit=0, peak=0, repos=0, whip=0, flags=[])
    tx, ty = np.cumsum(dx[1:]), np.cumsum(dy[1:]); k = R; ker = np.ones(k) / k
    sx = np.convolve(np.pad(tx, k // 2, mode="edge"), ker, "valid")[:len(tx)]; sy = np.convolve(np.pad(ty, k // 2, mode="edge"), ker, "valid")[:len(ty)]
    r = np.hypot(tx - sx, ty - sy); stp = np.hypot(np.diff(tx - sx), np.diff(ty - sy)) if len(tx) > 1 else np.array([0])
    jit = 100 * np.sqrt(np.mean(r ** 2)) / W; peak = 100 * stp.max() / W
    cx, cy = np.concatenate([[0], tx]), np.concatenate([[0], ty])
    def disp(win):
        if len(cx) <= win: return np.array([100 * np.hypot(cx[-1] - cx[0], cy[-1] - cy[0]) / W])
        return 100 * np.hypot(cx[win:] - cx[:-win], cy[win:] - cy[:-win]) / W
    d5 = disp(R // 2); d25 = disp(R // 4)
    repos = float(d5.max()); med = float(np.median(d5)); whip = float(d25.max())
    fl = []
    if jit > 0.8 or peak > 2.0: fl.append("SHAKE")
    if repos > 3.0 and repos > 2.5 * max(med, 0.3): fl.append("REPOS")
    if whip > 8.0: fl.append("WHIP")
    at = None
    if "REPOS" in fl: at = float(np.argmax(d5)) / R
    return dict(jit=round(jit, 2), peak=round(peak, 2), repos=round(repos, 1), med=round(med, 2), whip=round(whip, 1), flags=fl, repos_at=at)
def analyse(xab):
    x, a, b = xab; p = media(x["clip"]); s_in = x["in"] + (a - x["start"]); dur = b - a
    r = {"t": round(a, 3), "dur": round(dur, 3), "clip": os.path.basename(x["clip"]).rsplit(".", 1)[0], "src": x["clip"], "track": x.get("track", 1),
         "in": round(s_in, 3), "path": p, "flags": []}
    if not os.path.exists(p) or p.endswith(".png") or dur < 0.4: return r
    t0, dx, dy, act = path(p, s_in, s_in + dur); r.update(score(dx, dy)); r["action"] = round(float(act.mean()), 2)
    return r
def search(r):
    t0, dx, dy, act = path(r["path"], r["in"] - SEARCH, r["in"] + r["dur"] + SEARCH)
    n = int(round(r["dur"] * R)); best = []
    for s in range(0, len(dx) - n, 3):
        sc = score(np.concatenate([[0], dx[s + 1:s + n]]), np.concatenate([[0], dy[s + 1:s + n]]))
        if not sc["flags"]:
            t = t0 + s / R; best.append((abs(t - r["in"]), -float(act[s:s + n].mean()), round(t, 2), sc["jit"], sc["repos"], round(float(act[s:s + n].mean()), 1)))
    best.sort(); return [dict(at=b[2], dist=round(b[0], 1), jit=b[3], repos=b[4], action=b[5]) for b in best[:1]] + \
        [dict(at=b[2], dist=round(b[0], 1), jit=b[3], repos=b[4], action=b[5]) for b in sorted(best, key=lambda b: b[1])[:3]]
if __name__ == "__main__":
    shots = [s for s in visible() if s[0].get("track", 1) in TRACKS]
    with ThreadPoolExecutor(6) as ex: RES = list(ex.map(analyse, shots))
    bad = [r for r in RES if r.get("flags")]
    with ThreadPoolExecutor(6) as ex: alts = list(ex.map(search, bad))
    for r, al in zip(bad, alts): r["alternatives"] = al
    for r in RES:
        if r.get("flags"):
            print(f"{int(r['t']//60)}:{r['t']%60:05.2f} {r['dur']:5.2f}s V{r['track']} {r['clip']:16s} in {r['in']:8.2f}  {'+'.join(r['flags']):12s} "
                  f"jit {r['jit']:.2f} peak {r['peak']:.2f} repos {r['repos']:.1f}@{r.get('repos_at')} whip {r['whip']:.1f} | alt " +
                  ", ".join(f"{a['at']:.2f}(d{a['dist']},act{a['action']})" for a in r["alternatives"]))
    json.dump(RES, open(f"{OUT}/motion.json", "w"), indent=1)
    print(f"{len(RES)} shots, {len(bad)} flagged -> {OUT}/motion.json")
