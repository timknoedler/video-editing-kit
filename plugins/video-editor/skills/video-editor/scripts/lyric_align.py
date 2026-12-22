#!/usr/bin/env python3
"""Time a SUPPLIED lyrics file to the sung audio -> cues JSON for caption_layer.py (on-screen lyrics).

Claude does not type out, research or transcribe song lyrics. The words come from the editor or the client
(their licensed lyric sheet or slides), one on-screen line per row in sung order (repeat lines as sung).
Whisper is used ONLY for timing: its word onsets are aligned to the supplied words; its text is never written out.

Usage:
  vpy lyric_align.py LYRICS.txt WORDS.json OUT_cues.json [--offset S] [--end S] [--lead 0.12] [--min-hold 0.8]
    LYRICS.txt  one line per row; blank rows ignored; '|' inside a row = manual line break on screen
    WORDS.json  whisper-cli -ojf -ml 1 output for the song audio (word offsets in ms)
    --offset    seconds to SUBTRACT from whisper times to get sequence time (0 if you transcribed a clip cut to the edit)
    --end       sequence time the last line leaves (default: last word + 1.5 s)
Each line comes on --lead before its first sung word and holds until the next line comes on (back to back, no gaps).
Lines with no matched word are interpolated between neighbours and listed as 'UNMATCHED' so you can check them.

Typical run (song master, timeline time = source time - offset):
  whisper-cli -m MODEL -f song16k.wav -l en -ojf -ml 1 -sow -of lyrics/song_words
  vpy lyric_align.py lyrics/lyrics.txt lyrics/song_words.json lyrics/cues.json --offset 0 --end 61.6
  vpy caption_layer.py lyrics/cues.json lyrics/layer --size 2160x3840 --dur 64.3309 \\
      --font /System/Library/Fonts/Supplemental/Futura.ttc --font-index 2 --caps --px 150 --cy 0.23 \\
      --maxw 0.65 --stroke 0 --shadow 200 --blur 16 --lead 0
"""
import argparse, json, re, difflib, unicodedata

ap = argparse.ArgumentParser()
ap.add_argument("lyrics"); ap.add_argument("words"); ap.add_argument("out")
ap.add_argument("--offset", type=float, default=0.0); ap.add_argument("--end", type=float)
ap.add_argument("--lead", type=float, default=0.12); ap.add_argument("--min-hold", type=float, default=0.8)
a = ap.parse_args()

def norm(w):
    w = unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9']", "", w).strip("'")

lines = [l.strip() for l in open(a.lyrics, encoding="utf-8") if l.strip()]
lw = []   # (line index, normalized word)
for i, l in enumerate(lines):
    for w in l.replace("|", " ").split():
        n = norm(w)
        if n: lw.append((i, n))

d = json.load(open(a.words))
ww = []   # (time, normalized word)
for t in d["transcription"]:
    n = norm(t["text"])
    if n: ww.append((t["offsets"]["from"] / 1000 - a.offset, n))

# global alignment of supplied words to heard words (order preserved, so repeated lines map in turn)
sm = difflib.SequenceMatcher(None, [w for _, w in lw], [w for _, w in ww], autojunk=False)
hit = {}
for blk in sm.get_matching_blocks():
    for k in range(blk.size): hit[blk.a + k] = ww[blk.b + k][0]
# fuzzy pass for words whisper misheard: inside each unmatched gap pair words by similarity in order
ops = sm.get_opcodes()
for tag, i1, i2, j1, j2 in ops:
    if tag != "replace": continue
    j = j1
    for i in range(i1, i2):
        best, bj = 0.0, None
        for jj in range(j, min(j2, j + 4)):
            r = difflib.SequenceMatcher(None, lw[i][1], ww[jj][1]).ratio()
            if r > best: best, bj = r, jj
        if bj is not None and best >= 0.6: hit[i] = ww[bj][0]; j = bj + 1

starts, conf = [], []
for li in range(len(lines)):
    idx = [k for k, (l, _) in enumerate(lw) if l == li]
    m = [(k, hit[k]) for k in idx if k in hit]
    if m:
        k0, t0 = m[0]
        # back off to the line's first word using ~0.3 s per unmatched leading word
        starts.append(t0 - 0.3 * (idx.index(k0))); conf.append(f"{len(m)}/{len(idx)}")
    else:
        starts.append(None); conf.append("UNMATCHED")
# interpolate missing starts
known = [i for i, s in enumerate(starts) if s is not None]
if not known: raise SystemExit("no lyric words matched the audio: wrong song, wrong offset, or empty transcript")
for i, s in enumerate(starts):
    if s is None:
        lo = max([k for k in known if k < i], default=None); hi = min([k for k in known if k > i], default=None)
        if lo is None: starts[i] = starts[hi] - 2.0 * (hi - i)
        elif hi is None: starts[i] = starts[lo] + 2.0 * (i - lo)
        else: starts[i] = starts[lo] + (starts[hi] - starts[lo]) * (i - lo) / (hi - lo)
for i in range(1, len(starts)):   # keep order and a minimum hold
    starts[i] = max(starts[i], starts[i - 1] + a.min_hold)

end = a.end if a.end is not None else ww[-1][0] + 1.5
cues = []
for i, l in enumerate(lines):
    st = max(0.0, starts[i] - a.lead)
    en = (starts[i + 1] - a.lead) if i + 1 < len(lines) else end
    cues.append([l, round(st, 3), round(en, 3)])
json.dump(cues, open(a.out, "w"), indent=1, ensure_ascii=False)
for i, (c, (l, st, en)) in enumerate(zip(conf, cues)):
    print(f"{i+1:2d} {st:7.2f}-{en:7.2f}  matched {c}")
print("wrote", a.out, "| feed it to caption_layer.py with --lead 0 (lead is already applied)")
