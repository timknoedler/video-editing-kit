#!/usr/bin/env python3
"""Review render (picture + dialogue audio) of a talking_head_assemble.py / xml_from_spec.py sequence with stacked
angles: V1 dialogue clips with their scale/center punch-ins, V2 items (second angle) over them, audio = dialogue ch1
with each item's gain_db (10 ms fades at every edit). No Premiere needed; review only.
Usage: vpy talking_head_preview.py SPEC.json SEQUENCE OUT.mp4 [--h 540]
Crop model (matches xml_from_spec motion()): 4K media in the sequence at scale s%; FCP center v shifts the picture
down by v*media_h sequence px. Verify the first Premiere import with a frame export."""
import json, os, subprocess, sys, tempfile, shutil

spec = json.load(open(sys.argv[1])); s = spec["sequences"][sys.argv[2]]; out = sys.argv[3]
H = int(sys.argv[sys.argv.index("--h") + 1]) if "--h" in sys.argv else 540
f = spec["fps"]; FPS = round(f) * 1000 / 1001 if abs(f - round(f) * 1000 / 1001) < 0.01 else f
RATE = f"{round(f) * 1000}/1001" if abs(f - round(f) * 1000 / 1001) < 0.01 else str(f)
SW, SH = spec.get("width", 1920), spec.get("height", 1080); W = round(H * SW / SH / 2) * 2
ROOT = spec["media_root"].rstrip("/"); P = lambda c: c if c.startswith("/") else f"{ROOT}/{c}"
fr = lambda x: int(round(x * FPS))

def dims(clip):
    o = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", P(clip)],
                       capture_output=True, text=True).stdout.split(",")
    return int(o[0]), int(o[1])

def vf(item):
    mw, mh = dims(item["clip"]); sc = item.get("scale", 100) / 100; h, v = item.get("center") or (0, 0)
    cw, ch = SW / sc, SH / sc   # source px visible in the frame
    cx = mw / 2 - h * mw / sc   # h shifts the picture right, like v shifts it down
    cy = mh / 2 - v * mh / sc
    x0, y0 = max(0, min(mw - cw, cx - cw / 2)), max(0, min(mh - ch, cy - ch / 2))
    return f"crop={int(cw)}:{int(ch)}:{int(x0)}:{int(y0)},scale={W}:{H},fps={RATE},setsar=1,format=yuv420p"

# timeline of V1 dialogue (butted unless "at")
shots, t = [], 0
for d in s["dialogue"]:
    st = fr(d["at"]) if "at" in d else t; n = fr(d["out"] - d["in"]); shots.append((st, n, d)); t = st + n
total = t
v2 = [(fr(b["start"]), fr(b["end"]) - fr(b["start"]), b) for b in s.get("broll", [])]
# flatten: for every V1 shot, split by V2 coverage
segs = []
for st, n, d in shots:
    cur = st
    for bs, bn, b in sorted(v2, key=lambda x: x[0]):
        if bs + bn <= cur or bs >= st + n: continue
        if bs > cur: segs.append((cur, bs - cur, d, d["in"] + (cur - st) / FPS))
        a = max(bs, cur); e = min(bs + bn, st + n)
        segs.append((a, e - a, b, b["in"] + (a - bs) / FPS)); cur = e
    if cur < st + n: segs.append((cur, st + n - cur, d, d["in"] + (cur - st) / FPS))
tmp = tempfile.mkdtemp(); parts = []
for i, (a, n, it, src) in enumerate(segs):
    p = f"{tmp}/{i:03d}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{src:.4f}", "-i", P(it["clip"]), "-an", "-vf", vf(it) + ",tpad=stop_mode=clone:stop_duration=1",
                    "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", p], check=True)
    parts.append(p)
open(f"{tmp}/v.txt", "w").write("".join(f"file '{p}'\n" for p in parts))
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{tmp}/v.txt", "-c", "copy", f"{tmp}/v.mp4"], check=True)
aparts = []
for i, (st, n, d) in enumerate(shots):
    p = f"{tmp}/a{i:03d}.wav"; L = n / FPS
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{d['in']:.4f}", "-t", f"{L:.4f}", "-i", P(d["clip"]), "-vn",
                    "-af", f"pan=mono|c0=c0,volume={d.get('gain_db', 0)}dB,afade=t=in:d=0.01,afade=t=out:st={L - 0.01:.4f}:d=0.01,apad=whole_dur={L:.4f}",
                    "-ar", "48000", "-ac", "1", p], check=True)
    aparts.append(p)
open(f"{tmp}/a.txt", "w").write("".join(f"file '{p}'\n" for p in aparts))
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{tmp}/a.txt", "-c", "copy", f"{tmp}/a.wav"], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f"{tmp}/v.mp4", "-i", f"{tmp}/a.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "160k", "-t", f"{total / FPS:.4f}", out], check=True)
shutil.rmtree(tmp); print("wrote", out, f"{total / FPS:.2f}s", len(segs), "shots")
