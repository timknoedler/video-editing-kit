#!/usr/bin/env python3
"""Fast talking-head check on a finished render (~20-40 s per few-minute video, Mac or Windows).

Whisper writes down what a speaker MEANT: on a whole file it quietly drops a restarted line or a doubled word. This
transcribes every burst of speech ALONE, so there is no context to tidy it with, then flags:
  HIDDEN REPEAT   a burst that starts again in the next one ("the way you", "the way you do that")
  REPEATED LINE   the same five words within 10 s
  LONG GAP        0.85 s or more with no speech
  RUN TOGETHER    under 0.22 s of quiet at a cut you list with --edits
  FLASH FRAME?    two picture changes within 12 frames (a stray frame or two between shots)
  NO END FADE     the last frames are not dark (ignore it when the film is meant to end on a picture)
  CLICK/POP       a 1 ms spike, 25 dB over what surrounds it (a click at an audio join; mouth sounds are 2-3 ms or wider)
A flag is a place to listen, not proof. It reads the FINISHED mix, so loud music under the voice hides the gaps: run it on
a render with the music off when there is one. It can't see a word that a cut removed: join_loss_check.py does that.

usage: vpy burst_check.py RENDER.mp4 [--start S] [--end S] [--edits t,t,...] [--quiet-db -36] [--lang en] [--json OUT]
  --start/--end  the part to check, in seconds (skip a title card or an end card)"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, wave
import numpy as np

MODEL = os.environ.get("WHISPER_MODEL") or next((p for p in (
    os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin"),
    os.path.expanduser("~/whisper.cpp/models/ggml-large-v3-turbo.bin")) if os.path.exists(p)), "")
SR = 16000


def probe(path):
    """(fps or None, has_audio)"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,avg_frame_rate", "-of", "json", path],
                       capture_output=True, text=True)
    if r.returncode: sys.exit(f"can't read {path}: {r.stderr.strip()}")
    st = json.loads(r.stdout).get("streams", [])
    fps = None
    for s in st:
        if s["codec_type"] == "video" and fps is None:
            n, _, d = s.get("avg_frame_rate", "0/1").partition("/")
            if float(d or 1) and float(n): fps = float(n) / float(d or 1)
    return fps, any(s["codec_type"] == "audio" for s in st)


def pcm(path, *x):
    return subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, *x, "-"], capture_output=True).stdout


def speech_bursts(e, start, end, quiet_db, hold=22, shortest=0.08):
    """[[start, end]] of sound above quiet_db; hold = 10 ms frames of quiet that end a burst."""
    out, st, q = [], None, 0
    for i in range(int(start * 100), min(len(e), int(end * 100))):
        if e[i] > quiet_db:
            if st is None: st = i
            q = 0
        else:
            q += 1
            if st is not None and q >= hold: out.append([st / 100, (i - q + 1) / 100]); st = None
    if st is not None: out.append([st / 100, end])
    return [b for b in out if b[1] - b[0] >= shortest]


def transcribe_alone(w, B, lang):
    """Text of every burst, each in its own file with silence round it."""
    if not B: return []
    tmp = tempfile.mkdtemp(prefix="burst_")
    try:
        fs = []
        for k, (s, t) in enumerate(B):
            p = os.path.join(tmp, f"{k:04d}.wav")
            x = w[int(max(0, s - .08) * SR):int((t + .1) * SR)]
            with wave.open(p, "wb") as o:
                o.setnchannels(1); o.setsampwidth(2); o.setframerate(SR)
                o.writeframes(np.concatenate([np.zeros(6400, np.int16), x, np.zeros(12800, np.int16)]).tobytes())
            fs.append(p)
        for k in range(0, len(fs), 200):     # Windows has a short command-line limit
            r = subprocess.run(["whisper-cli", "-m", MODEL, "-l", lang, "-mc", "0", "-otxt", "-np", *fs[k:k + 200]], capture_output=True, text=True)
            if r.returncode: sys.exit("whisper-cli failed: " + r.stderr.strip()[-300:])
        return [" ".join(open(p + ".txt", encoding="utf8").read().split()) if os.path.exists(p + ".txt") else "" for p in fs]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def repeats(B, X):
    tok = lambda s: re.sub(r"[^\w' ]", " ", s.lower().replace("’", "'")).split()
    N, R = [tok(x) for x in X], []
    for i in range(len(B)):
        for j in range(i + 1, min(i + 4, len(B))):
            A, C = N[i], N[j]
            if not A or not C or B[j][0] - B[i][1] > 6: continue
            k = 0
            while k < min(len(A), len(C)) and A[k] == C[k]: k += 1
            stem = j == i + 1 and len(A) == 1 and len(A[0]) >= 4 and C[0][:4] == A[0][:4]
            if (j == i + 1 and k and k >= len(A) - 1 and len(A) <= 5) or stem or k >= 4:
                R.append((B[i][0], "HIDDEN REPEAT", f"'{X[i]}' then '{X[j]}'"))
        for j in range(i + 1, min(i + 5, len(B))):
            if B[j][0] - B[i][1] < 10:
                c = {tuple(N[j][z:z + 5]) for z in range(len(N[j]) - 4)}
                h = [z for z in range(len(N[i]) - 4) if tuple(N[i][z:z + 5]) in c]
                if h: R.append((B[i][0], "REPEATED LINE", " ".join(N[i][h[0]:h[0] + 5])))
    return R


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("render"); ap.add_argument("--start", type=float, default=0.0); ap.add_argument("--end", type=float)
    ap.add_argument("--edits", default=""); ap.add_argument("--quiet-db", type=float, default=-36.0)
    ap.add_argument("--lang", default="en"); ap.add_argument("--json")
    a = ap.parse_args()
    if not shutil.which("whisper-cli") or not MODEL: sys.exit("whisper-cli or its model is missing: run the editor-setup skill, or set WHISPER_MODEL")
    fps, has_audio = probe(a.render)
    if not has_audio: sys.exit("this file has no audio")
    w = np.frombuffer(pcm(a.render, "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le"), np.int16)
    f = w.astype(np.float32) / 32768
    end = min(a.end or 1e9, len(f) / SR)
    e = 10 * np.log10((f[:len(f) // 160 * 160].reshape(-1, 160) ** 2).mean(1) + 1e-12)
    B = speech_bursts(e, a.start, end, a.quiet_db)
    X = transcribe_alone(w, B, a.lang)
    R = repeats(B, X)
    for i in range(len(B) - 1):
        g = B[i + 1][0] - B[i][1]
        if g >= 0.85: R.append((B[i][1], "LONG GAP", f"{g:.2f} s: '{X[i][-35:]}' | '{X[i + 1][:30]}'"))
    for t in [float(z) for z in a.edits.split(",") if z.strip()]:
        i = min(len(e) - 1, int(t * 100)); l = r = i
        while l > 0 and e[l - 1] <= a.quiet_db and i - l < 200: l -= 1
        while r < len(e) and e[r] <= a.quiet_db and r - i < 200: r += 1
        if (r - l) / 100 < 0.22: R.append((t, "RUN TOGETHER", f"only {(r - l) / 100:.2f} s of quiet at this cut"))
    if fps:
        v = np.frombuffer(pcm(a.render, "-an", "-t", str(end), "-vf", "scale=96:54,format=gray", "-f", "rawvideo"), np.uint8)
        v = v[:len(v) // 5184 * 5184].reshape(-1, 54, 96)
        d = np.array([np.abs(v[i + 1].astype(np.int16) - v[i]).mean() for i in range(len(v) - 1)])
        c = [i + 1 for i in range(len(d)) if d[i] > 12]
        for x, y in zip(c, c[1:]):
            if y - x <= 12 and x / fps >= a.start: R.append((x / fps, "FLASH FRAME?", f"{y - x} frame(s) between two picture changes"))
        if len(v) > 1 and v[-2].mean() > 12: R.append((end, "NO END FADE", f"brightness {v[-2].mean():.0f} at the last frames"))
    h = np.frombuffer(pcm(a.render, "-vn", "-ac", "1", "-ar", "48000", "-af", "highpass=f=300", "-f", "s16le"), np.int16).astype(np.float32) / 32768
    E = 10 * np.log10((h[:len(h) // 48 * 48].reshape(-1, 48) ** 2).mean(1) + 1e-12)
    for i in range(int(a.start * 1000) + 60, min(int(end * 1000), len(E)) - 60):
        if E[i] < -42 or E[i] < E[i - 15:i + 16].max(): continue
        if (E[i - 2:i + 3] > E[i] - 12).sum() <= 2 and max(np.percentile(E[i - 40:i - 11], 80), np.percentile(E[i + 12:i + 41], 80)) < E[i] - 25:
            R.append((i / 1000, "CLICK/POP", f"{E[i]:.0f} dB, about 1 ms"))
    R = sorted(set(R))
    print(f"## {os.path.basename(a.render)}: {len(B)} bursts, {len(R)} flags")
    for t, k, s in R: print(f"  {int(t // 60)}:{t % 60:05.2f} {k}: {s}")
    if a.json: json.dump({"bursts": [[*b, x] for b, x in zip(B, X)], "flags": R}, open(a.json, "w"), indent=0)


if __name__ == "__main__":
    main()
