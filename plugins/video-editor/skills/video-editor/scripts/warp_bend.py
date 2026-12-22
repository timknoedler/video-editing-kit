"""Does a stabilizer bend the picture? Registers each rendered frame to the SAME source frame and measures what is left.
  vpy warp_bend.py RENDER SPEC.json SEQUENCE PROXY_ROOT WARP.json OUT.json [workers=4]
WARP.json: [[time_inside_shot, clip, smoothness], ...]. All V1 shots are measured, unwarped ones are the baseline.
Per shot (px at 1920 wide):
  bend      p90 residual after the best similarity (move/scale/rotate) = the frame is not a rigid copy of the source
  skew_hf   p90 frame-to-frame change of the shear/stretch part, as px at the frame edge = visible jello
  move_hf   p90 frame-to-frame jump (2nd difference) of the correction itself = stabilizer jitter
Independent of people or camera moving, because both pictures show the same instant.
NOISE: shallow focus and dark party shots read 1-2 with NO stabilizer. Compare with an unwarped render of the same shot before calling it jello."""
import sys, json, glob, os, numpy as np, cv2
from concurrent.futures import ProcessPoolExecutor
W = 960
def prep(f, crop=None):
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
    if crop:
        h = int(g.shape[1] * crop); y = (g.shape[0] - h) // 2; g = g[y:y + h]
    g = cv2.resize(g, (W, int(round(W * g.shape[0] / g.shape[1]))), interpolation=cv2.INTER_AREA)
    return cv2.createCLAHE(3.0, (8, 8)).apply(g)
def reg(a, b, M0):
    """source a -> render b, guess M0 (2x3)."""
    h, w = b.shape
    aw = cv2.warpAffine(a, M0, (w, h), borderMode=cv2.BORDER_REPLICATE)
    p = cv2.goodFeaturesToTrack(aw, 700, 0.005, 8)
    if p is None or len(p) < 40: return None
    q, st, _ = cv2.calcOpticalFlowPyrLK(aw, b, p, None, winSize=(25, 25), maxLevel=4)
    r, st2, _ = cv2.calcOpticalFlowPyrLK(b, aw, q, None, winSize=(25, 25), maxLevel=4)
    ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((r - p).reshape(-1, 2), axis=1) < 0.4)
    p, q = p.reshape(-1, 2)[ok], q.reshape(-1, 2)[ok]
    if len(p) < 40: return None
    p = cv2.transform(p[None], cv2.invertAffineTransform(M0))[0]
    S, inl = cv2.estimateAffinePartial2D(p, q, method=cv2.RANSAC, ransacReprojThreshold=6.0, maxIters=1500)
    if S is None: return None
    i = inl.ravel() == 1
    if i.sum() < 40: return None
    p, q = p[i], q[i]; e = q - cv2.transform(p[None], S)[0]
    c = []
    for x in range(6):
        for y in range(4):
            m = (q[:, 0] // (w / 6) == x) & (q[:, 1] // (h / 4) == y)
            if m.sum() >= 4: c.append(np.median(e[m], axis=0))
    if len(c) < 6: return None
    A = np.c_[p, np.ones(len(p))]; F = np.linalg.lstsq(A, q, rcond=None)[0].T       # full affine
    L = F[:, :2] @ np.linalg.inv(S[:, :2]) - np.eye(2)                              # non-rigid part
    return S, float(np.sqrt((np.array(c) ** 2).sum(1).mean())), L
def shot(a):
    render, root, s, lab = a
    cv2.setNumThreads(1)
    folder, name = os.path.split(s["clip"]); stem = os.path.splitext(name)[0]
    pf = [p for p in glob.glob(os.path.join(glob.escape(os.path.join(root, folder)), stem + "*")) if p.lower().endswith((".mov", ".mp4"))]
    if not pf: return None
    c, v = cv2.VideoCapture(render), cv2.VideoCapture(pf[0]); fc, fv = c.get(5), v.get(5)
    n = round((s["end"] - s["start"]) * fc); lo, hi = 3, n - 4
    if hi - lo < 12: return None
    if hi - lo > 72: mid = (lo + hi) // 2; lo, hi = mid - 36, mid + 36              # 3 s is plenty
    f0 = round(s["start"] * fc) + lo; c.set(1, f0); R = [prep(c.read()[1]) for _ in range(hi - lo)]; crop = R[0].shape[0] / R[0].shape[1]
    g0 = round((s["in"] + lo / fc) * fv); v.set(1, max(0, g0 - 3)); P = []
    for _ in range(hi - lo + 6):
        ok, f = v.read()
        if not ok: break
        P.append(prep(f))
    d = (P[0].shape[0] - R[0].shape[0]) / 2; k = s.get("scale", 100) / 100; k = k if 0.8 < k < 2 else 1
    best = None
    for kk in {k, 1.0}:
        M0 = np.float32([[kk, 0, (1 - kk) * W / 2], [0, kk, (1 - kk) * P[0].shape[0] / 2 - d]])
        for o in range(7):
            e = [reg(P[i + o], R[i], M0) for i in (0, len(R) // 2) if i + o < len(P)]
            e = [x[1] for x in e if x]
            if e and (best is None or np.mean(e) < best[0]): best = (np.mean(e), o, M0)
    if best is None: return dict(clip=stem, start=s["start"], warp=lab, fail="no registration")
    _, o, M = best; T = []
    for i in range(len(R)):
        r = reg(P[i + o], R[i], M) if i + o < len(P) else None
        T.append(r)
        if r: M = np.float32(r[0])
    ok = [t for t in T if t]
    if len(ok) < 10: return dict(clip=stem, start=s["start"], warp=lab, fail=f"{len(ok)} frames")
    bend = np.array([t[1] for t in ok]) * 1920 / W
    sk, mv = [], []
    for x, y, z in zip(T, T[1:], T[2:]):
        if x and y and z:
            sk.append(np.linalg.norm(y[2] - (x[2] + z[2]) / 2) * 960)
            ctr = np.array([W / 2, 250, 1]); mv.append(np.linalg.norm((y[0] - (x[0] + z[0]) / 2) @ ctr) * 1920 / W)
    sc = float(np.median([np.sqrt(abs(np.linalg.det(t[0][:, :2]))) for t in ok]))
    return dict(clip=stem, start=round(s["start"], 2), warp=lab, off=o - 3, n=len(ok), scale=round(sc, 3), bend=round(float(np.percentile(bend, 90)), 2),
                skew_hf=round(float(np.percentile(sk, 90)), 2) if sk else None, move_hf=round(float(np.percentile(mv, 90)), 2) if mv else None)
if __name__ == "__main__":
    render, spec, seq, root, warp, out = sys.argv[1:7]; nw = int(sys.argv[7]) if len(sys.argv) > 7 else 4
    B = [b for b in json.load(open(spec))["sequences"][seq]["broll"] if b.get("track", 1) == 1]; WP = json.load(open(warp))
    lab = lambda b: next((w[2] for w in WP if w[1] in b["clip"] and b["start"] <= w[0] < b["end"]), 0)
    with ProcessPoolExecutor(nw) as ex: res = [r for r in ex.map(shot, [(render, root, b, lab(b)) for b in B]) if r]
    json.dump(res, open(out, "w"), indent=0)
    for r in sorted(res, key=lambda r: (-(r["warp"] > 0), -(r.get("bend") or 99))): print(r)
