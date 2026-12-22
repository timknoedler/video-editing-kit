"""Is the stabilizer worth it, shot by shot? Compares source and render on their own frame-to-frame motion.
  vpy warp_worth.py RENDER SPEC.json SEQUENCE PROXY_ROOT BEND.json [workers=5]     (BEND.json from warp_bend.py)
shake  = rms frame-to-frame jump of the picture position (2nd difference), px at 1920
wobble = rms frame-to-frame jump of the shear/stretch, px at the frame edge (rolling-shutter jello seen on screen)"""
import sys, json, glob, os, numpy as np, cv2
from concurrent.futures import ProcessPoolExecutor
from warp_bend import prep, W
def motion(fr):
    out = []
    for a, b in zip(fr, fr[1:]):
        p = cv2.goodFeaturesToTrack(a, 500, 0.005, 9)
        if p is None or len(p) < 40: out.append(None); continue
        q, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(25, 25), maxLevel=4); ok = st.ravel() == 1
        A, i = cv2.estimateAffine2D(p[ok], q[ok], method=cv2.RANSAC, ransacReprojThreshold=1.2, maxIters=1500)
        if A is None or i.sum() < 40: out.append(None); continue
        L = A[:, :2]; s = np.array([[L[0, 0] + L[1, 1], L[0, 1] - L[1, 0]], [L[1, 0] - L[0, 1], L[0, 0] + L[1, 1]]]) / 2
        c = np.array([W / 2, fr[0].shape[0] / 2]); out.append(((A[:, :2] @ c + A[:, 2] - c) * 1920 / W, (L - s).ravel() * 960))
    sh = [np.sum((y[0] - (x[0] + z[0]) / 2) ** 2) for x, y, z in zip(out, out[1:], out[2:]) if x and y and z]
    wo = [np.sum((y[1] - (x[1] + z[1]) / 2) ** 2) for x, y, z in zip(out, out[1:], out[2:]) if x and y and z]
    f = lambda v: float(np.sqrt(np.median(v))) if len(v) > 8 else float("nan")
    return f(sh), f(wo)
def one(a):
    render, root, s, r = a; cv2.setNumThreads(1)
    folder, name = os.path.split(s["clip"]); pf = [p for p in glob.glob(os.path.join(glob.escape(os.path.join(root, folder)), name[:-4] + "*")) if p.lower().endswith((".mov", ".mp4"))][0]
    c, v = cv2.VideoCapture(render), cv2.VideoCapture(pf); fc = c.get(5); n = round((s["end"] - s["start"]) * fc) - 7; n0 = min(n, 72); lo = 3 + (n - n0) // 2
    c.set(1, round(s["start"] * fc) + lo); R = [prep(c.read()[1]) for _ in range(n0)]
    v.set(1, round((s["in"] + lo / fc) * v.get(5)) + r.get("off", 0)); P = [prep(v.read()[1], R[0].shape[0] / R[0].shape[1]) for _ in range(n0)]
    return r, motion(P), motion(R)
if __name__ == "__main__":
    render, spec, seq, root, bend = sys.argv[1:6]; nw = int(sys.argv[6]) if len(sys.argv) > 6 else 5
    B = json.load(open(spec))["sequences"][seq]["broll"]; J = []
    for r in json.load(open(bend)):
        if r["warp"]: J.append((render, root, next(b for b in B if r["clip"] in b["clip"] and abs(b["start"] - r["start"]) < .02), r))
    with ProcessPoolExecutor(nw) as ex:
        print("shot           warp | shake src->out | wobble src->out | bend skew")
        for r, (s0, w0), (s1, w1) in ex.map(one, J):
            print(f"{r['start']:7.2f} {r['clip']} {r['warp']:2d}% | {s0:5.2f} -> {s1:5.2f} | {w0:5.2f} -> {w1:5.2f} | {r.get('bend')} {r.get('skew_hf')}")
