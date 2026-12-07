#!/usr/bin/env python3
"""shake_test.py - camera-shake score for each b-roll shot as used in a spec (2026-11-23).
Global motion per frame by phase correlation on 320 px greyscale frames (24 fps); shake = high-frequency part
(motion minus its 0.5 s moving average), reported as RMS px at 1920 width. Smooth pans/pushes score low.
Usage: shake_test.py spec.json [track=4] -> one line per shot, worst first. >~6 px = visibly shaky, 3-6 = some handheld float."""
import sys, json, subprocess, numpy as np
def frames(path, a, d, w=320):
    o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", path,
                        "-vf", f"scale={w}:-2,format=gray", "-r", "23.976", "-f", "rawvideo", "-"], capture_output=True).stdout
    h = len(o) // w // max(1, int(round(d * 23.976)) or 1)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height", "-of", "csv=p=0", path], capture_output=True, text=True).stdout.split()[0].split(",")
    H = int(round(w * int(probe[1]) / int(probe[0]) / 2) * 2)
    n = len(o) // (w * H)
    return np.frombuffer(o[:n * w * H], np.uint8).reshape(n, H, w).astype(np.float32)
def shift(a, b):
    A, B = np.fft.fft2(a - a.mean()), np.fft.fft2(b - b.mean()); R = A * np.conj(B); R /= np.abs(R) + 1e-9
    r = np.fft.ifft2(R).real; y, x = np.unravel_index(np.argmax(r), r.shape)
    if y > r.shape[0] // 2: y -= r.shape[0]
    if x > r.shape[1] // 2: x -= r.shape[1]
    return x, y
def score(path, a, d, interp=1.0):
    f = frames(path, a, d * interp)
    if len(f) < 6: return 0.0, 0.0
    m = np.array([shift(f[i + 1], f[i]) for i in range(len(f) - 1)], float) * (1920 / 320)
    k = max(3, int(12 / interp) | 1); ker = np.ones(k) / k
    sm = np.stack([np.convolve(m[:, j], ker, "same") for j in (0, 1)], 1)
    jit = m - sm
    return float(np.sqrt((jit ** 2).sum(1).mean())), float(np.abs(sm).sum(1).mean())
if __name__ == "__main__":
    sp = json.load(open(sys.argv[1])); root = sp["media_root"]; seq = list(sp["sequences"].values())[0]
    tr = int(sys.argv[2]) if len(sys.argv) > 2 else 4; res = []
    for b in seq["broll"]:
        if b.get("track") != tr: continue
        d = b["end"] - b["start"]
        if d < 0.3: continue
        j, mv = score(f"{root}/{b['clip']}", b["in"], d, b.get("interp", 1.0))
        res.append((round(j, 1), round(mv, 1), b["clip"].split("/")[-1], round(b["start"], 2), round(b["in"], 2), round(d, 2)))
    for r in sorted(res, reverse=True): print("shake %5.1f px  move %5.1f px/f  %-12s at %7.2f  in %6.2f  dur %4.2f" % r)
