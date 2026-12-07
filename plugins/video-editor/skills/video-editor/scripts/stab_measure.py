# Compare camera jitter in stabilized timeline frames (exported) vs the same moments in the source proxy.
# usage: stab_measure.py framesdir proxyroot "NAME:t0:src0" ...   (t0 = first exported frame's timeline time, src0 = matching source time)
import sys, glob, cv2, numpy as np, subprocess
W, H = 640, 360
mask = np.full((H, W), 255, np.uint8); mask[int(H*.25):int(H*.85), int(W*.25):int(W*.75)] = 0
def jit(frames):
    xs, ys, rs = [0.0], [0.0], [0.0]
    for a, b in zip(frames[:-1], frames[1:]):
        p = cv2.goodFeaturesToTrack(a, 300, 0.01, 8, mask=mask)
        q, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None)
        ok = st.ravel() == 1
        M, _ = cv2.estimateAffinePartial2D(p[ok], q[ok], method=cv2.RANSAC, ransacReprojThreshold=2)
        xs.append(xs[-1] + M[0, 2]); ys.append(ys[-1] + M[1, 2]); rs.append(rs[-1] + np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    t = np.arange(len(xs)); res = []
    for v in (xs, ys):
        v = np.array(v); fit = np.polyval(np.polyfit(t, v, 2), t); res.append(v - fit)   # remove the intended (smooth) move
    return 100 * np.sqrt((res[0]**2 + res[1]**2).mean()) / W
fd, root = sys.argv[1], sys.argv[2]
for spec in sys.argv[3:]:
    name, t0, s0 = spec.split(":"); s0 = float(s0)
    stab = [cv2.cvtColor(cv2.resize(cv2.imread(f), (W, H)), cv2.COLOR_BGR2GRAY) for f in sorted(glob.glob(f"{fd}/{name}_*.jpg"))]
    n = len(stab); px = glob.glob(f"{root}/FX3/{name}_Proxy.mov")[0]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{s0:.4f}", "-i", px, "-frames:v", str(n), "-vf", f"scale={W}:{H}", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    src = list(np.frombuffer(raw, np.uint8).reshape(-1, H, W))
    print(f"{name}: source jitter {jit(src):.2f}%  ->  stabilized {jit(stab):.2f}%  ({n} frames)")
