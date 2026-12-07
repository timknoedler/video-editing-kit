#!/usr/bin/env python3
"""edge_check.py - find dialogue cuts that end a word too early or start too late (2026-11-23).

Why: energy rules ("first 20 ms of quiet = word end") cut mid-word on words with an internal dip ("th|ings",
"understand|ing"), and a cut while the tail is still above the room-noise floor sounds chopped. This checks each
edge against the room floor and confirms with transcription:
  OUT: find where her voice really dies into the floor (< floor+8 dB for 60 ms) after the cut. If that is >30 ms
       later, transcribe the line ending at the cut and at the real decay. Same words -> EXTEND (the cut was inside
       the word's tail). Extra word -> RUN-ON (the next word starts in the tail): use a longer fade-out (~0.12 s).
  IN:  same backwards: if her voice is already above the floor >30 ms before the in-point and moving the in earlier
       adds no word -> EXTEND earlier, else RUN-ON -> fade-in.
Measure on the audio that actually plays (the processed dialogue), 16 kHz mono WAVs.

Library use:  check_edges(lines, wavs) -> list of dicts ; lines = [{"name","file","src_in","src_out"}], wavs = {file: path}
CLI:          edge_check.py layout.json R1=/path/a16.wav R3=/path/b16.wav [--json out.json]
"""
import sys, json, os, subprocess, tempfile
import numpy as np, soundfile as sf
MODEL = os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin")
_X = {}
HALLU = {"thank", "you", "thanks", "yeah", "okay", "ok", "bye", "cool", "laughs", "mm", "hmm", "the", "end", "so", "-", "oh"}   # whisper's inventions on breaths/decays
def _real(ws): return [w for w in (x.strip("-*[]() ").lower() for x in ws) if w and w not in HALLU]
def _load(p):
    if p not in _X:
        x, sr = sf.read(p); _X[p] = (x if x.ndim == 1 else x.mean(1), sr)
    return _X[p]
def env(p, a, b):
    x, sr = _load(p); h = int(sr * 0.005); s = x[max(0, int(a * sr)):int(b * sr)]; n = len(s) // h
    return 10 * np.log10((s[:n * h].reshape(n, h) ** 2).mean(1) + 1e-12)
def floor(p, t):
    e = env(p, t - 20, t + 20); return min(float(np.percentile(e, 8)), -45.0)   # room floor (speech-dense passages pushed the 10 s estimate too high)
def rises(e, db=6.0):   # a new onset inside the tail: level climbs >db above the running minimum
    m = np.inf
    for v in e:
        m = min(m, v)
        if v - m > db: return True
    return False
def words(p, a, b):
    x, sr = _load(p); f = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    sf.write(f, x[int(a * sr):int(b * sr)], sr)
    o = subprocess.run(["whisper-cli", "-m", MODEL, "-f", f, "-l", "en", "-nt"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    os.unlink(f)
    return [w.strip(".,?!\"'").lower() for w in o.split() if w.strip(".,?!\"'")]
def decay_after(p, t, fl, maxs=1.0):
    e = env(p, t, t + maxs); q = e < fl + 8; run = 12   # 60 ms
    for i in range(len(e) - run):
        if q[i:i + run].all(): return t + i * 0.005
    return None
def onset_before(p, t, fl, maxs=1.0):
    e = env(p, t - maxs, t)[::-1]; q = e < fl + 8; run = 12
    for i in range(len(e) - run):
        if q[i:i + run].all(): return t - i * 0.005
    return None
def check_edges(lines, wavs, ctx=2.5):
    out = []
    for l in lines:
        p = wavs[l["file"]]; a, b = l["src_in"], l["src_out"]; fl = floor(p, b)
        d = decay_after(p, b, fl)
        r = dict(name=l["name"], src_in=a, src_out=b, floor=round(fl, 1))
        if d is not None and d - b > 0.03:
            w0 = words(p, max(a, b - ctx), b); tail = words(p, b, d)
            last = w0[-1] if w0 else ""
            rt = _real(tail); sm = np.convolve(env(p, b, d), np.ones(4) / 4, "valid")
            part = ((not rt) and not rises(sm, 10.0)) or (rt and all(t == last or (len(t) >= 3 and last.endswith(t)) or (len(t) >= 5 and t in last) for t in rt))   # tail = rest of her last word or its decay/breath
            r["out"] = "EXTEND" if part else "RUN-ON"; r["tail_says"] = " ".join(tail)
            r["confirmed"] = bool(rt) and r["out"] == "EXTEND"   # her own word heard in the tail (vs breath/decay)
            r["out_to"] = round(d + 0.02, 3) if r["out"] == "EXTEND" else None
            r["out_tail_ms"] = round((d - b) * 1000); r["line_ends"] = " ".join(w0[-3:])
        else: r["out"] = "OK"
        fl2 = floor(p, a); o = onset_before(p, a, fl2)
        if o is not None and a - o > 0.03:
            w0 = words(p, a, min(b, a + ctx)); lead = words(p, o, a)
            first = w0[0] if w0 else ""
            rl = _real(lead)
            part = (not rl and (a - o) <= 0.25) or (rl and all(t == first or (len(t) >= 3 and first.startswith(t)) for t in rl))
            r["in"] = "EXTEND" if part else ("BREATH" if not rl else "RUN-ON"); r["lead_says"] = " ".join(lead)
            r["in_to"] = round(o - 0.02, 3) if r["in"] == "EXTEND" else None
            r["in_lead_ms"] = round((a - o) * 1000); r["line_starts"] = " ".join(w0[:3])
        else: r["in"] = "OK"
        out.append(r)
    return out
if __name__ == "__main__":
    lay = json.load(open(sys.argv[1])); lines = lay["bites"] if isinstance(lay, dict) else lay
    wavs = dict(a.split("=", 1) for a in sys.argv[2:] if "=" in a and not a.startswith("--"))
    res = check_edges(lines, wavs)
    for r in res:
        if r["out"] != "OK" or r["in"] != "OK": print(json.dumps(r))
    if "--json" in sys.argv: json.dump(res, open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)
