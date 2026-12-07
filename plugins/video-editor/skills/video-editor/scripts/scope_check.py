# Per-shot "scopes": luma percentiles (histogram spread), % of pixels in true highlights / deep shadows, neutral R-B / G-M, skin R-B.
import sys, glob, cv2, numpy as np
names = sys.argv[2].split(",")
light = sys.argv[3].split(",")
rows = []
for i, f in enumerate(sorted(glob.glob(sys.argv[1] + "/clip_*.png"))):
    im = cv2.resize(cv2.imread(f)[..., :3], (960, 540)).astype(float); b, g, r = im[..., 0], im[..., 1], im[..., 2]
    Y = .2126*r + .7152*g + .0722*b; ch = im.max(2) - im.min(2); neu = (ch < 25) & (Y > 40) & (Y < 220)
    sk = (r > g) & (g > b) & (r-b > 15) & (r-b < 90) & (Y > 60) & (Y < 200)
    m = lambda k, v: v[k].mean() if k.sum() > 500 else np.nan
    p = np.percentile(Y, [1, 5, 50, 95, 99])
    rows.append((i+1, names[i], light[i], *p, 100*(Y > 200).mean(), 100*(Y < 25).mean(), m(neu, r-b), m(neu, g-(r+b)/2), m(sk, r-b)))
print(f"{'#':>2} {'shot':14} {'L':5} {'p1':>5} {'p5':>5} {'p50':>5} {'p95':>5} {'p99':>5} {'hi%':>5} {'sh%':>5} {'nRB':>5} {'nGM':>5} {'skin':>5}  flags")
for r in rows:
    i, n, L, p1, p5, p50, p95, p99, hi, sh, rb, gm, skn = r
    fl = []
    if L != "drone" and p99 < 200 and p95 < 175: fl.append("LOW-HIGHLIGHTS")
    if p5 > 22: fl.append("LIFTED-SHADOWS")
    if (p95 - p5) < 140: fl.append("FLAT")
    print(f"{i:2d} {n:14.14} {L:5} {p1:5.1f} {p5:5.1f} {p50:5.1f} {p95:5.1f} {p99:5.1f} {hi:5.1f} {sh:5.1f} {rb:5.1f} {gm:5.1f} {skn:5.1f}  {' '.join(fl)}")
