#!/usr/bin/env python3
"""Burned-in caption layer: cues JSON -> PNG per cue -> one frame-exact ProRes 4444 alpha .mov for the top video track.
Usage: vpy caption_layer.py CUES.json OUT_DIR --size 2160x3840 --fps 29.97 --dur 60.1267 [--font PATH] [--px 175] [--cy 0.60] [--lead 0.1]
CUES.json: [["TEXT (| = line break)", start_s, end_s], ...] in sequence time. Time cues from speech onsets in the final mix
(see speech_regions.py), not raw whisper word times (they drift up to ~1 s). --lead shows each cue that much early
(never overlapping the previous cue). Default style: Arial Black, white, black stroke, soft shadow, centred at 60% height.
Word-by-word reveal (--reveal): CUES rows carry a 4th item, each word's sung onset ([text, start, end, [t1, t2, ...]],
from lyric_wordsync.py); the full phrase is laid out once and each word pops in at its own time (--pop frames of
half-alpha just before, 0 = hard cut).
Lyrics: build CUES with lyric_align.py from a lyrics file the client or editor supplies (Claude does not type out song lyrics)."""
import json, os, sys, subprocess, argparse
from PIL import Image, ImageDraw, ImageFont, ImageFilter
ap = argparse.ArgumentParser(); ap.add_argument("cues"); ap.add_argument("out")
ap.add_argument("--size", default="2160x3840"); ap.add_argument("--fps", type=float, default=29.97); ap.add_argument("--dur", type=float, required=True)
ap.add_argument("--font", default="/System/Library/Fonts/Supplemental/Arial Black.ttf"); ap.add_argument("--px", type=int, default=175)
ap.add_argument("--cy", type=float, default=0.60); ap.add_argument("--lead", type=float, default=0.1); ap.add_argument("--stroke", type=int, default=16); ap.add_argument("--maxw", type=float, default=0.78); ap.add_argument("--shadow", type=int, default=150)
ap.add_argument("--font-index", type=int, default=0, help="face index inside a .ttc (Futura.ttc: 2 = Bold)"); ap.add_argument("--caps", action="store_true", help="upper-case every cue")
ap.add_argument("--blur", type=float, default=10, help="shadow blur radius at px 175"); ap.add_argument("--shadow-dy", type=float, default=14, help="shadow drop at px 175")
ap.add_argument("--reveal", action="store_true", help="pop each word in at its own time (CUES rows need word times)")
ap.add_argument("--pop", type=int, default=1, help="reveal: frames of partial alpha before each word lands")
a = ap.parse_args(); W, H = map(int, a.size.split("x")); s = a.px / 175
F = ImageFont.truetype(a.font, a.px, index=a.font_index); MAXW = int(W * a.maxw); LH = int(205 * s)
fps = round(a.fps) * 1000 / 1001 if abs(a.fps - round(a.fps) * 1000 / 1001) < 0.01 else a.fps
rate = f"{round(a.fps)*1000}/1001" if fps != a.fps else str(a.fps)
cues = json.load(open(a.cues))
if a.caps: cues = [[c[0].upper(), *c[1:]] for c in cues]
os.makedirs(f"{a.out}/png", exist_ok=True)
def wrap(t):
    if "|" in t: return t.split("|")
    out = [""]
    for w in t.split():
        test = (out[-1] + " " + w).strip()
        if F.getlength(test) <= MAXW: out[-1] = test
        else: out.append(w)
    return out
Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(f"{a.out}/png/blank.png")
def draw(L, alpha, name):
    """L = lines of words; alpha = per-word opacity 0-1 in reading order (one PNG with only those words)."""
    y0 = int(H * a.cy) - LH * len(L) // 2; sp = F.getlength(" ")
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh); n = 0
    for k, l in enumerate(L):
        ws = l.split(); x = (W - F.getlength(l)) / 2; y = y0 + k * LH
        for w in ws:
            al = alpha[n]; n += 1
            if al > 0:
                ds.text((x + 10 * s * a.shadow_dy / 14, y + a.shadow_dy * s), w, font=F, fill=(0, 0, 0, int(a.shadow * al)))
                d.text((x, y), w, font=F, fill=(255, 255, 255, int(255 * al)), stroke_width=int(a.stroke * s), stroke_fill=(0, 0, 0, int(255 * al)))
            x += F.getlength(w) + sp
    Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(a.blur * s)), im).save(f"{a.out}/png/{name}")
fr = lambda t: int(round(t * fps)); END = fr(a.dur)
if a.reveal:
    ev = []  # (frame, png): the layer shows each png from its frame until the next event
    for i, (t, st, en, wt) in enumerate(cues):
        L = wrap(t); n = sum(len(l.split()) for l in L)
        if n != len(wt): sys.exit(f"cue {i}: {n} words but {len(wt)} word times")
        if len(L) > 2: print(f"warning: cue {i} wraps to {len(L)} lines: {L}")
        for k in range(n):
            f_on = fr(wt[k] - a.lead)
            for p in range(a.pop, 0, -1):  # partial frames just before the word lands
                al = [1.0] * k + [0.5 / p] + [0.0] * (n - k - 1); nm = f"cap_{i:02d}_{k:02d}_p{p}.png"
                draw(L, al, nm); ev.append((f_on - p, nm))
            nm = f"cap_{i:02d}_{k:02d}.png"; draw(L, [1.0] * (k + 1) + [0.0] * (n - k - 1), nm); ev.append((f_on, nm))
        ev.append((fr(en), "blank.png"))
    ev.sort(key=lambda e: e[0]); seg = []; cur, png = 0, "blank.png"
    for f, nm in ev:
        f = max(f, cur)
        if f > cur: seg.append((png, f - cur)); cur = f
        png = nm
    if END > cur: seg.append((png, END - cur))
    seg = [x for x in seg if x[1] > 0]
else:
    for i, (t, *_rest) in enumerate(cues):
        L = wrap(t); y0 = int(H * a.cy) - LH * len(L) // 2
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh)
        for k, l in enumerate(L):
            x = (W - F.getlength(l)) / 2; y = y0 + k * LH
            ds.text((x + 10 * s * a.shadow_dy / 14, y + a.shadow_dy * s), l, font=F, fill=(0, 0, 0, a.shadow))
            d.text((x, y), l, font=F, fill=(255, 255, 255, 255), stroke_width=int(a.stroke * s), stroke_fill=(0, 0, 0, 255))
        Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(a.blur * s)), im).save(f"{a.out}/png/cap_{i:02d}.png")
        if len(L) > 2: print(f"warning: cue {i} wraps to {len(L)} lines: {L}")
    fr = lambda t: int(round(t * fps)); END = fr(a.dur); seg = []; cur = 0
    for i, (t, st, en, *_rest) in enumerate(cues):
        A, B = max(cur, fr(st - a.lead)), fr(en)
        if A > cur: seg.append(("blank.png", A - cur))
        seg.append((f"cap_{i:02d}.png", B - A)); cur = B
    if END > cur: seg.append(("blank.png", END - cur))
# frame-exact: one link per output frame, read as an image sequence at the timeline rate. The old concat +
# durations route put ~1 in 6 changes a frame early or late, and no duration offset fixed it.
import shutil
fd = f"{a.out}/frames"; shutil.rmtree(fd, ignore_errors=True); os.makedirs(fd)
def link(p, q):   # Windows only allows symlinks for admins: hard link there, plain copy as the last resort
    for f in (os.symlink, os.link, shutil.copyfile):
        try: return f(p, q)
        except OSError: pass
    sys.exit(f"can't write {q}")
k = 0
for p, n in seg:
    for _ in range(n): link(os.path.abspath(f"{a.out}/png/{p}"), f"{fd}/{k:06d}.png"); k += 1
mov = f"{a.out}/captions.mov"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", rate, "-i", f"{fd}/%06d.png", "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format=yuva444p10le",   # tagged 709: untagged RGB->YUV uses 601 and Premiere darkens colours
                "-frames:v", str(END), "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", mov], check=True)
shutil.rmtree(fd, ignore_errors=True); print(mov, END, "frames")
