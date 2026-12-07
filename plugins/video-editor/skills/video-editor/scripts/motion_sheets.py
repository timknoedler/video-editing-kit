#!/usr/bin/env python3
# Frame strips for shot_motion_review.py flags: per flagged shot, row 1 = 8 frames evenly across the window as it is on the
# timeline (label: time, clip, flags, numbers); row 2 = the closest clean alternative window (if any), same length.
# usage: vpy motion_sheets.py motion.json outdir [--rows 8] [--all]
import json, sys, os, subprocess, numpy as np, cv2
from concurrent.futures import ThreadPoolExecutor
A = sys.argv[1:]; R = json.load(open(A[0])); OUT = A[1]; os.makedirs(OUT, exist_ok=True)
ROWS = int(A[A.index("--rows") + 1]) if "--rows" in A else 8
sel = [r for r in R if r.get("flags") or "--all" in A]
W, H, N = 200, 99, 8
def grab(p, t):
    raw = subprocess.run(["ffmpeg", "-v", "quiet", "-ss", f"{max(0, t):.3f}", "-i", p, "-frames:v", "1", "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    return np.frombuffer(raw[:W*H*3], np.uint8).reshape(H, W, 3).copy() if len(raw) >= W*H*3 else np.zeros((H, W, 3), np.uint8)
def strip(p, a, d, tag):
    fr = []
    for k in range(N):
        t = a + d * k / (N - 1) - (1/24 if k == N - 1 else 0); im = grab(p, t)
        cv2.putText(im, f"{t:.1f}", (3, H - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 255, 255), 1); fr.append(im)
    lab = np.zeros((16, W * N, 3), np.uint8); cv2.putText(lab, tag, (4, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
    return np.vstack([lab, np.hstack(fr)])
def block(ir):
    i, r = ir; t = r["t"]
    tag = f"#{i} {int(t//60)}:{t%60:05.2f} {r['dur']:.2f}s V{r['track']} {r['clip']} in {r['in']:.2f}  {'+'.join(r.get('flags', []))}  jit {r.get('jit')} repos {r.get('repos')}@{r.get('repos_at')} whip {r.get('whip')}"
    rows = [strip(r["path"], r["in"], r["dur"], tag)]
    al = (r.get("alternatives") or [None])[0]
    if al: rows.append(strip(r["path"], al["at"], r["dur"], f"   ALT closest clean: in {al['at']:.2f} (d {al['dist']} s, jit {al['jit']}, repos {al['repos']})"))
    rows.append(np.full((6, W * N, 3), 60, np.uint8)); return np.vstack(rows)
with ThreadPoolExecutor(8) as ex: B = list(ex.map(block, enumerate(sel)))
for k in range(0, len(B), ROWS): cv2.imwrite(f"{OUT}/motion_{k//ROWS:02d}.jpg", np.vstack(B[k:k+ROWS]), [cv2.IMWRITE_JPEG_QUALITY, 80])
print(f"{len(sel)} shots -> {OUT}/motion_*.jpg")
