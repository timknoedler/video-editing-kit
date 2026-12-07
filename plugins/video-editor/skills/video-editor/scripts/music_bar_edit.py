#!/usr/bin/env python3
"""Bar-aligned music edit: splice bar ranges of a song (from song_map.py) into one WAV placed on the edit's clock.
Usage: vpy music_bar_edit.py song.wav map.json plan.json out.wav
plan.json: {"start": 3.4,                     # timeline time (s) of the first piece's first sample
            "pieces": [[0, 28], [20, 24], ...],  # [from_bar, to_bar) bar indexes; from_bar 0 may use "song_in": seconds
            "song_in": 0.0,                     # optional: song time where piece 1 starts (default: its bar start)
            "song_out": null,                   # optional: song time where the last piece ends (default: its to_bar start / song end)
            "fade_in": 0.5, "fade_out": [186.5, 190.0],   # timeline seconds
            "xfade_ms": 50}
Each join is cut at the incoming bar's real downbeat (grid snapped to the nearest low-end onset within 40 ms) with an
equal-power crossfade that ends 10 ms after it. Prints the timeline time of every piece and named bar, and a join score:
log-mel distance between the outgoing bar and the incoming bar's natural predecessor (0 = same sound; compare with the
'adjacent bars' baseline). Scores flag joins to LISTEN to; they do not prove a join is clean."""
import sys, json, numpy as np, soundfile as sf, librosa, warnings
warnings.filterwarnings("ignore")
song, mp, pl, out = sys.argv[1:5]
y, sr = sf.read(song, always_2d=True); y = y.astype(np.float64)
m = json.load(open(mp)); p = json.load(open(pl)); bars = np.array(m["bars"])
mono = librosa.to_mono(y.T); on = librosa.onset.onset_strength(y=mono, sr=sr, fmax=200); ot = librosa.times_like(on, sr=sr)

def downbeat(k):
    if k >= len(bars): return len(y) / sr
    g = bars[k]; w = (ot > g - 0.04) & (ot < g + 0.04)
    return float(ot[w][np.argmax(on[w])]) if w.any() else float(g)

mel = lambda a, b: np.log(librosa.feature.melspectrogram(y=mono[int(a * sr):int(b * sr)], sr=sr, n_mels=40).mean(1) + 1e-9)
def bar_mel(k): return mel(downbeat(k), downbeat(k + 1))
dist = lambda u, v: float(np.sqrt(((u - v) ** 2).mean()))
base = np.median([dist(bar_mel(k), bar_mel(k + 1)) for k in range(4, len(bars) - 4, 3)])
print(f"adjacent-bar baseline distance {base:.2f}")

xf = p.get("xfade_ms", 50) / 1000; nx = int(xf * sr); pieces = p["pieces"]
segs = []
for i, (a, b) in enumerate(pieces):
    s0 = p["song_in"] if i == 0 and "song_in" in p else downbeat(a)
    s1 = p["song_out"] if i == len(pieces) - 1 and p.get("song_out") else downbeat(b)
    segs.append((s0, s1))
outbuf = np.zeros((int((sum(s1 - s0 for s0, s1 in segs) + 2) * sr), y.shape[1])); t = 0.0; pos = 0
for i, ((s0, s1), (a, b)) in enumerate(zip(segs, pieces)):
    lead = 0 if i == 0 else xf - 0.01       # incoming starts this much before its downbeat
    tail = 0 if i == len(segs) - 1 else 0.01  # outgoing runs this much past its end downbeat
    i0 = int((s0 - lead) * sr); i1 = min(len(y), int((s1 + tail) * sr)); chunk = y[i0:i1].copy()
    if i > 0: chunk[:nx] *= np.sin(np.linspace(0, np.pi / 2, nx))[:, None]
    if i < len(segs) - 1: chunk[-nx:] *= np.cos(np.linspace(0, np.pi / 2, nx))[:, None]
    st = pos - int(lead * sr); outbuf[st:st + len(chunk)] += chunk
    tl = p["start"] + pos / sr
    note = ""
    if i > 0:
        pa, pb = pieces[i - 1]
        note = f"join {pb - 1}->{a}: score {dist(bar_mel(pb - 1), bar_mel(a - 1)):.2f} (out bar vs in's predecessor)"
    print(f"piece {i}: bars {a}-{b - 1}  song {s0:7.2f}-{s1:7.2f}  timeline {tl:7.2f}-{tl + s1 - s0:7.2f}  {note}")
    for k in p.get("show_bars", []):
        if a <= k < b: print(f"    bar {k} at timeline {tl + downbeat(k) - s0:.2f}")
    pos += int((s1 - s0) * sr)
outbuf = outbuf[:pos + int(0.01 * sr)]
# fades on the timeline clock
T = p["start"] + np.arange(len(outbuf)) / sr
g = np.ones(len(outbuf))
if p.get("fade_in"): g *= np.clip((T - p["start"]) / p["fade_in"], 0, 1)
if p.get("fade_out"):
    f0, f1 = p["fade_out"]; g *= np.clip((f1 - T) / (f1 - f0), 0, 1) ** 2; outbuf = outbuf[T <= f1]; g = g[T <= f1]
outbuf *= g[:, None]
pk = np.abs(outbuf).max(); trim = min(1.0, 0.891 / pk)   # crossfades of correlated audio can sum past 0 dBFS; PCM would clip
if trim < 1: outbuf *= trim; print(f"trimmed {20 * np.log10(trim):.1f} dB to keep -1 dBFS peak headroom")
sf.write(out, outbuf, sr, subtype="PCM_24")
print(f"wrote {out}: {len(outbuf) / sr:.2f} s, timeline {p['start']:.2f}-{p['start'] + len(outbuf) / sr:.2f}, peak {20 * np.log10(np.abs(outbuf).max()):.1f} dBFS")
