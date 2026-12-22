#!/usr/bin/env python3
"""Word-level lyric timing: every word of every lyric phrase gets the time it starts being sung.
Usage: vpy lyric_wordsync.py CUES.json VOCALS.wav OUT.json [--whisper words.json] [--plot strip.png] [--lead 0.0]
  CUES.json   phrase cues from lyric_align.py: [["TEXT (| = line break)", start, end], ...] in sequence time
  VOCALS.wav  timeline-aligned isolated vocal (demucs: python -m demucs --two-stems vocals -n htdemucs MIX.wav)
  OUT.json    [["TEXT", start, end, [word_start, ...]], ...] -> caption_layer.py --reveal
How: (1) whisper-cli DTW token times on the VOCAL stem (whisper on the full mix drifted ~1 s on sung lyrics),
(2) align lyric words to whisper words (difflib), interpolate the unmatched ones, (3) snap each word to the strongest
vocal onset (librosa onset envelope, backtracked to the energy dip before the attack) near its estimate, keeping order.
--plot writes one row per phrase (vocal energy + onset strength, word marks) to eyeball the timing.
Whisper JSON is cached next to OUT (…_whisper.json); pass --whisper to reuse one."""
import argparse, json, os, re, subprocess, difflib, unicodedata
import numpy as np, librosa

ap = argparse.ArgumentParser()
ap.add_argument("cues"); ap.add_argument("vocals"); ap.add_argument("out")
ap.add_argument("--whisper", help="existing whisper-cli -ojf JSON of the vocal stem")
ap.add_argument("--model", default=os.environ.get("WHISPER_MODEL") or next((p for p in (
    os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin"),
    os.path.expanduser("~/whisper.cpp/models/ggml-large-v3-turbo.bin")) if os.path.exists(p)), ""))
ap.add_argument("--dtw", default="large.v3.turbo")
ap.add_argument("--win", type=float, default=0.30, help="max snap distance from the estimate (s)")
ap.add_argument("--min-gap", type=float, default=0.10, help="minimum spacing between words (s)")
ap.add_argument("--lead", type=float, default=0.0, help="show each word this much before its onset")
ap.add_argument("--prior", choices=["from", "dtw"], default="from", help="whisper word estimate: segment start (default) or DTW token time (ran 0.3-0.7 s late on sung vocals)")
ap.add_argument("--join", type=float, default=0.05,
                help="a word sung within this many seconds of the last reveal pops together with it (fast runs read as a "
                     "flicker: five words in 0.8 s)")
ap.add_argument("--set", default="", help="hand fixes that survive re-syncs: 'IDX=SECONDS' or word 'IDX.K=SECONDS', comma-separated; IDX=SECONDS moves phrase IDX's first word "
                "there (words before that time follow it), e.g. a breath the onset picker took for the word")
ap.add_argument("--whole", default="", help="comma-separated phrase indexes shown whole on their first word")
ap.add_argument("--anchor", choices=["attack", "dip"], default="attack",
                help="attack (default): where the vocal has risen 70%% of the way into the note; dip: the quiet spot just before it "
                     "(reads 2-3 frames early, pickups up to 10 frames early)")
ap.add_argument("--plot")
a = ap.parse_args()

def norm(w):
    w = unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", w)

# ---- 1. whisper word times on the vocal stem
wj = a.whisper or os.path.splitext(a.out)[0] + "_whisper.json"
if not os.path.exists(wj):
    tmp = os.path.splitext(a.out)[0] + "_vocals16k.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a.vocals, "-ac", "1", "-ar", "16000", tmp], check=True)
    subprocess.run(["whisper-cli", "-m", a.model, "-f", tmp, "-ojf", "-ml", "1", "-sow", "-nfa", "-dtw", a.dtw,
                    "-l", "en", "-of", os.path.splitext(wj)[0]], check=True, capture_output=True)
    os.remove(tmp)
W = []  # (word, segment start, DTW token time): whisper's word starts within [start, dtw]
for seg in json.load(open(wj))["transcription"]:
    toks = [t for t in seg.get("tokens", []) if not t["text"].startswith("[_")]
    if not seg["text"].strip() or not toks: continue
    fr = seg["offsets"]["from"] / 1000; d = toks[0].get("t_dtw", -1)
    d = d / 100 if d is not None and d >= 0 else fr + 0.3
    for w in seg["text"].split():
        if norm(w): W.append((norm(w), d if a.prior == "dtw" else fr, max(d, fr + 0.15)))

# ---- 2. lyric words, aligned to whisper words
cues = json.load(open(a.cues))
LW = []  # (cue index, word)
for i, c in enumerate(cues):
    for w in c[0].replace("|", " ").split(): LW.append((i, w))
est = [None] * len(LW); top = [None] * len(LW)
sm = difflib.SequenceMatcher(None, [norm(w) for _, w in LW], [x[0] for x in W], autojunk=False)
for blk in sm.get_matching_blocks():
    for k in range(blk.size): est[blk.a + k], top[blk.a + k] = W[blk.b + k][1], W[blk.b + k][2]
# matched words far from their cue window are wrong matches (repeated phrases): drop them
for k, (i, _) in enumerate(LW):
    if est[k] is not None and not (cues[i][1] - 1.0 <= est[k] <= cues[i][2] + 0.5): est[k] = top[k] = None
# the phrase start in CUES is a reviewed anchor for its first word when whisper missed it
for k, (i, _) in enumerate(LW):
    if est[k] is None and (k == 0 or LW[k - 1][0] != i): est[k] = cues[i][1]
# interpolate the rest by character count between known neighbours
known = [k for k, e in enumerate(est) if e is not None]
for k in range(len(LW)):
    if est[k] is not None: continue
    lo = max([j for j in known if j < k], default=None); hi = min([j for j in known if j > k], default=None)
    if lo is None: est[k] = est[hi]; continue
    if hi is None: est[k] = est[lo] + 0.35 * (k - lo); continue
    ln = [len(norm(w)) + 1 for _, w in LW]
    f = sum(ln[lo:k]) / max(1, sum(ln[lo:hi])); est[k] = est[lo] + f * (est[hi] - est[lo])
matched = sum(1 for k in range(len(LW)) if any(blk.a <= k < blk.a + blk.size for blk in sm.get_matching_blocks()))

# ---- 3. snap to vocal onsets
y, sr = librosa.load(a.vocals, sr=22050, mono=True); hop = 256
env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
on = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=hop, backtrack=True, units="frames",
                                delta=0.05, wait=3)
on_t = librosa.frames_to_time(on, sr=sr, hop_length=hop)
peak = np.array([env[f:f + 6].max() for f in on]); peak = peak / (np.percentile(env, 99) + 1e-9)
rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=hop)[0]
rms_db = 20 * np.log10(rms + 1e-6)
def rise(t):  # dB the vocal climbs from the dip at t to the attack just after it
    f = int(t * sr / hop); return rms_db[f:f + 10].max() - rms_db[max(0, f - 7):f + 2].min()
on_rise = np.array([rise(t) for t in on_t])
# candidate starts per word (inside whisper's span for it), then one ordered choice for all words (DP),
# so a word can't take the next word's attack
C = []
for k, (i, w) in enumerate(LW):
    e = est[k]
    lo, hi = (e - 0.10, top[k] + 0.05) if top[k] is not None else (e - a.win, e + a.win)
    m = np.where((on_t >= lo) & (on_t <= hi))[0]
    cand = [(float(on_t[j]), float(np.clip(on_rise[j], 0, 25) + 8 * peak[j] - 4 * abs(on_t[j] - e)), "onset") for j in m]
    cand.append((float(e), -3.0, "est"))
    C.append(cand)
best = [[(c[1], None) for c in C[0]]]
for k in range(1, len(LW)):
    row = []
    for t, sc, _ in C[k]:
        opts = [(best[k - 1][q][0] + sc, q) for q, (tp, _, _) in enumerate(C[k - 1]) if t >= tp + a.min_gap]
        row.append(max(opts) if opts else (-1e9, int(np.argmin([tp for tp, _, _ in C[k - 1]]))))
    best.append(row)
q = int(np.argmax([b[0] for b in best[-1]])); pick = [0] * len(LW)
for k in range(len(LW) - 1, -1, -1):
    pick[k] = q; q = best[k][q][1]
out_t = [C[k][pick[k]][0] for k in range(len(LW))]; how = [C[k][pick[k]][2] for k in range(len(LW))]
if a.anchor == "attack":  # move each word from the dip to the audible attack of its note
    hp2 = 128; r2 = 20 * np.log10(librosa.feature.rms(y=y, frame_length=1024, hop_length=hp2)[0] + 1e-6)
    for k, t in enumerate(out_t):
        f = int(t * sr / hp2); win = r2[f:f + int(0.35 * sr / hp2)]
        if len(win) < 2: continue
        lo = r2[max(0, f - 4):f + 3].min(); thr = lo + 0.7 * (win.max() - lo)
        out_t[k] = t + int(np.argmax(win >= thr)) * hp2 / sr
for k in range(1, len(LW)):  # safety: keep order even where the DP had to fall back
    out_t[k] = max(out_t[k], out_t[k - 1] + a.min_gap)

# ---- 4. phrases: show at the first word, hold until the next phrase's first word
res = []
for i, c in enumerate(cues):
    ks = [k for k, (j, _) in enumerate(LW) if j == i]
    ws = [round(max(0.0, out_t[k] - a.lead), 3) for k in ks]
    fix = dict(x.split("=") for x in a.set.split(",") if x)
    if str(i) in fix: t0 = float(fix[str(i)]); ws = [max(w, t0) for w in ws]
    for k in range(len(ws)):  # word-level: 'IDX.K=SECONDS' (K 0-based); later words never before it
        if f"{i}.{k}" in fix:
            ws[k] = float(fix[f"{i}.{k}"]); ws[k + 1:] = [max(w, ws[k]) for w in ws[k + 1:]]
    if str(i) in a.whole.split(","): ws = [ws[0]] * len(ws)
    for k in range(1, len(ws)):
        g = max(x for x in ws[:k] if ws.count(x) and ws.index(x) <= k - 1 and x <= ws[k])  # last reveal time
        if ws[k] - g < a.join and f"{i}.{k}" not in fix: ws[k] = g  # hand-set words keep their own pop
    res.append([c[0], ws[0], None, ws])
for i, r in enumerate(res):
    r[2] = round(res[i + 1][1], 3) if i + 1 < len(res) else cues[i][2]
    # a last word revealed just before the phrase changes only flashes: show it with the previous reveal
    for k in range(len(r[3]) - 1, 0, -1):
        if r[2] - r[3][k] < 0.2: r[3][k] = r[3][k - 1]  # shows < 6 frames: would flash
json.dump(res, open(a.out, "w"), indent=1)
n_on = how.count("onset")
print(f"{len(LW)} words, {matched} matched to whisper, {n_on} snapped to an onset, {len(LW) - n_on} kept at estimate -> {a.out}")
for i, r in enumerate(res):
    ks = [k for k, (j, _) in enumerate(LW) if j == i]
    print(f"{i:2d} {r[1]:6.2f}-{r[2]:6.2f} " + " ".join(f"{LW[k][1]}@{out_t[k]:.2f}{'' if how[k]=='onset' else '*'}" for k in ks))

if a.plot:
    import cv2
    rows = []; Wd, Hr = 1600, 110
    for i, r in enumerate(res):
        t0, t1 = r[1] - 0.5, min(r[2], r[1] + 4) + 0.3
        img = np.full((Hr, Wd, 3), 255, np.uint8)
        t0 = max(0.0, t0); f0, f1 = int(t0 * sr / hop), int(t1 * sr / hop)
        xs = np.linspace(0, Wd - 1, max(2, f1 - f0)).astype(int)
        seg = np.clip((rms_db[f0:f1] + 60) / 60, 0, 1); e2 = np.clip(env[f0:f1] / (np.percentile(env, 99) + 1e-9), 0, 1)
        for x, v, o in zip(xs, seg, e2):
            cv2.line(img, (x, Hr - 5), (x, Hr - 5 - int(v * 80)), (210, 210, 210), 1)
            cv2.circle(img, (x, Hr - 5 - int(o * 80)), 1, (200, 120, 0), -1)
        for k in [k for k, (j, _) in enumerate(LW) if j == i]:
            x = int((out_t[k] - t0) / (t1 - t0) * Wd)
            cv2.line(img, (x, 15), (x, Hr), (0, 0, 220) if how[k] == "onset" else (0, 160, 0), 2)
            cv2.putText(img, norm(LW[k][1])[:10], (x + 3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
            xe = int((est[k] - t0) / (t1 - t0) * Wd); cv2.line(img, (xe, 18), (xe, 30), (120, 120, 120), 2)
        cv2.putText(img, f"{i} {t0:.2f}s", (4, Hr - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1)
        rows.append(img)
    cv2.imwrite(a.plot, np.vstack(rows)); print("plot", a.plot)
