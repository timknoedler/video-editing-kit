#!/usr/bin/env python3
"""lyric_check.py - review on-screen lyrics against what is actually sung, before showing anyone.

  vpy lyric_check.py WORDCUES.json VOCALS.wav [--render RENDER.mp4 --layer LAYER.mov]

Checks (each prints PASS/FAIL with the offending phrases):
  1. words: an independent whisper transcript of the vocal (no lyric prompt) is aligned to the on-screen words in
     order; on-screen words never heard nearby = WRONG, sung words missing from screen = MISSING. A supplied lyric sheet
     often isn't what was sung that day.
  2. pace: reveals closer than --min-reveal (0.1 s) or phrases on screen shorter than --min-phrase (0.5 s).
  3. early: a word revealed more than --early (3) frames before its vocal attack (70% of the rise into the note).
  4. layer (with --layer): every reveal and phrase change in the rendered layer lands on its exact frame.
  5. render (with --render): text changes in the final render line up with the layer (offset 0 is the peak).
Whisper word times run up to ~0.5 s off, so check 1 only matches within +-1.5 s.
"""
import argparse, json, os, re, subprocess, sys, tempfile, difflib
import numpy as np, librosa

ap = argparse.ArgumentParser()
ap.add_argument("cues"); ap.add_argument("vocals")
ap.add_argument("--render"); ap.add_argument("--layer")
ap.add_argument("--fps", type=float, default=30000 / 1001)
ap.add_argument("--min-reveal", type=float, default=0.1)  # fast lines pop per syllable (per word, not chunks)
ap.add_argument("--min-phrase", type=float, default=0.5)
ap.add_argument("--early", type=int, default=3)  # 100 ms: reads as on time
ap.add_argument("--model", default=os.environ.get("WHISPER_MODEL") or next((p for p in (
    os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin"),
    os.path.expanduser("~/whisper.cpp/models/ggml-large-v3-turbo.bin")) if os.path.exists(p)), ""))
a = ap.parse_args()
cues = json.load(open(a.cues)); fps = a.fps; fails = 0
norm = lambda w: re.sub(r"[^a-z']", "", w.lower().replace("’", "'"))

# on-screen words with reveal times
S = [(norm(w), t, i) for i, c in enumerate(cues) for w, t in zip(c[0].replace("|", " ").split(), c[3])]

# 1. independent transcript of the whole vocal (no lyric prompt), cached next to the cues
cache = os.path.splitext(a.cues)[0] + "_check_whisper.json"
if not os.path.exists(cache):
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["ffmpeg", "-v", "error", "-i", a.vocals, "-ar", "16000", "-ac", "1", f"{td}/v.wav"], check=True)
        subprocess.run(["whisper-cli", "-m", a.model, "-f", f"{td}/v.wav", "-ojf", "-of", f"{td}/o", "-ml", "1", "-sow", "-np"], capture_output=True)
        os.replace(f"{td}/o.json", cache)
H = [(norm(s["text"]), s["offsets"]["from"] / 1000) for s in json.load(open(cache))["transcription"] if norm(s["text"])]
H.sort(key=lambda x: x[1])
sm = difflib.SequenceMatcher(None, [w for w, _, _ in S], [w for w, _ in H], autojunk=False)
bad = []
for op, i1, i2, j1, j2 in sm.get_opcodes():
    if op == "equal": continue
    shown = " ".join(w for w, _, _ in S[i1:i2]); heard = " ".join(w for w, _ in H[j1:j2])
    t = S[i1][1] if i1 < len(S) else H[j1][1]
    # tolerate whisper mishearings of one word that sound alike (provide/prove, here/handed)
    if op == "replace" and i2 - i1 == j2 - j1 == 1 and (shown[:3] == heard[:3]): continue
    if op == "replace" and i2 - i1 == j2 - j1 == 1 and heard in shown: continue   # handed / and
    if op == "insert" and j2 - j1 == 1 and heard in ("and", "yeah", "oh", "sing", "so", "hey", "come", "ooh"):
        print(f"  note {H[j1][1]:6.2f}s  ad-lib [{heard}] not on screen"); continue
    if op == "delete" and all(abs(S[k][1] - min([h[1] for h in H] or [0], key=lambda x: abs(x - S[k][1]))) < 1.5 for k in range(i1, i2)) and i2 - i1 == 1 and S[i1][0] in ("the", "a", "and", "it"): continue
    bad.append(f"  {t:6.2f}s  {op:7s} shown [{shown}]  heard [{heard}]")
# 1b. timing of matched words: whisper runs ~0.3-0.6 s late, so a word shown well before it is heard was put on
#     a neighbouring note, which check 3 can miss. Only 'shown before heard' counts: whisper's start times run early after pauses
for op, i1, i2, j1, j2 in sm.get_opcodes():
    if op != "equal": continue
    for k, j in zip(range(i1, i2), range(j1, j2)):
        d = H[j][1] - S[k][1]
        if d > 0.9: bad.append(f"  {S[k][1]:6.2f}s  [{S[k][0]}] shown, heard at {H[j][1]:.2f}s ({d:+.2f} s)")
print(("FAIL" if bad else "PASS") + " 1 words: on screen vs independently heard"); print("\n".join(bad)); fails += bool(bad)

# 2. pace
bad = []
rev = sorted(set(t for _, t, _ in S) | set(c[1] for c in cues))
for x, y in zip(rev, rev[1:]):
    if y - x < a.min_reveal - 1e-3: bad.append(f"  {x:6.2f}s  reveals {1000 * (y - x):.0f} ms apart")
for c in cues:
    if c[2] - c[1] < a.min_phrase: bad.append(f"  {c[1]:6.2f}s  phrase [{c[0]}] on screen only {c[2] - c[1]:.2f} s")
print(("FAIL" if bad else "PASS") + " 2 pace"); print("\n".join(bad)); fails += bool(bad)

# 3. early words: attack = where the level has risen 70% of the way from the quiet spot before the word
#    (within 0.3 s before the reveal) to the peak after it (within 0.35 s); measured from that dip, so a
#    word already sitting on its attack is not pushed later again
y, sr = librosa.load(a.vocals, sr=22050); hop = 128; fr_s = sr / hop
r = 20 * np.log10(librosa.feature.rms(y=y, frame_length=1024, hop_length=hop)[0] + 1e-6)
bad = []
for w, t, i in S:
    nxt = min([x for _, x, _ in S if x > t + 1e-3] or [t + 0.35])  # peak search stops at the next reveal
    f = int(t * fr_s); f0 = max(0, f - int(0.3 * fr_s)); f1 = f + max(3, int(min(0.35, nxt - t) * fr_s))
    if f1 >= len(r): continue
    d = f0 + int(np.argmin(r[f0:f + 3])); pk = r[f:f1].max()
    if pk - r[d] < 6: continue
    att = d + int(np.argmax(r[d:f1] >= r[d] + 0.7 * (pk - r[d])))
    e = (att / fr_s - t) * fps
    if e > a.early: bad.append(f"  {t:6.2f}s  [{w}] shows {e:.1f} frames before its attack")
print(("FAIL" if bad else "PASS") + f" 3 early (> {a.early} frames before the sung attack)"); print("\n".join(bad)); fails += bool(bad)

def frames(path, vf):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", vf, "-f", "rawvideo", "-"], capture_output=True).stdout
    return out
exp = sorted(set([int(round(t * fps)) for _, t, _ in S] + [int(round(c[2] * fps)) for c in cues]))
if a.layer:
    raw = frames(a.layer, "scale=540:960,format=rgba")
    al = (np.frombuffer(raw, np.uint8).reshape(-1, 960, 540, 4)[..., 3] > 128).sum((1, 2))
    ch = [f for f in range(1, len(al)) if al[f] != al[f - 1]]; exp = [e for e in exp if 0 < e < len(al)]   # a phrase may outlast the layer
    off = [min(ch, key=lambda c: abs(c - e)) - e for e in exp] if ch else [99]
    bad = [f"  frame {e}: nearest change {o:+d}" for e, o in zip(exp, off) if o]
    print(("FAIL" if bad else "PASS") + f" 4 layer frame-exact ({len(exp) - len(bad)}/{len(exp)})"); print("\n".join(bad[:20])); fails += bool(bad)
if a.render:
    raw = frames(a.render, "crop=iw:ih*0.24:0:ih*0.11,scale=540:224,format=gray")  # band around the lyric line
    v = np.frombuffer(raw, np.uint8).reshape(-1, 224, 540).astype(int); nf = len(v)
    ev = [int(round(t * fps)) for _, t, _ in S]
    sc = {o: sum(np.abs(v[f + o] - v[f + o - 1]).mean() for f in ev if 1 < f + o < nf) for o in (-2, -1, 0, 1, 2)}
    ok = max(sc, key=sc.get) == 0
    print(("PASS" if ok else "FAIL") + " 5 render text changes line up with the layer: " + str({k: round(x) for k, x in sc.items()})); fails += not ok
print("\nRESULT:", "ALL PASS" if not fails else f"{fails} check(s) failed")
sys.exit(1 if fails else 0)
