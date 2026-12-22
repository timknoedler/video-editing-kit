#!/usr/bin/env python3
"""Offline audio mix of one sequence from an xml_from_spec.py JSON spec: music (gain, fades, dB keyframes in source time)
+ audio_tracks pieces (mono, gain, fades) + vo items -> 48 kHz stereo WAV. Pairs with preview_from_spec.py (picture only).
Usage: vpy mix_from_spec.py SPEC.json SEQUENCE OUT.wav [--mute-track N ...]
Approximates Premiere's mix (linear fades, dB keyframes interpolated in dB, no pan law, no master effects): good for
level/hole/dropout/transcript checks on a preview, not a delivery mix."""
import json, os, subprocess, sys, numpy as np
args = sys.argv[1:]; SR = 48000
spec = json.load(open(args[0])); s = spec["sequences"][args[1]]; out = args[2]
mute = {int(args[i + 1]) for i, a in enumerate(args) if a == "--mute-track"}
ROOT = (os.environ.get("MEDIA_ROOT") or spec["media_root"]).rstrip("/")
def full(p): return p if p.startswith("/") else f"{ROOT}/{p}"
def read(f, a, d, stereo):
    pan = [] if stereo else ["-af", "pan=mono|c0=c0"]
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.6f}", "-t", f"{d:.6f}", "-i", full(f), "-map", "0:a:0"] + pan + ["-ac", "2" if stereo else "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True, check=True)
    x = np.frombuffer(r.stdout, np.float32)
    return x.reshape(-1, 2) if stereo else np.repeat(x[:, None], 2, 1)
items = [("music", m) for m in s.get("music", [])] + [("at", a) for a in s.get("audio_tracks", []) if a.get("track") not in mute]
items += [("vo", dict(file=v["clip"], **{"in": v["in"]}, start=v["at"], end=v["at"] + v["out"] - v["in"], gain_db=v.get("gain_db", 0))) for v in s.get("vo", [])]
end = max(it["end"] for _, it in items) + 1.0; mix = np.zeros((int(end * SR), 2), np.float32)
for kind, it in items:
    d = it["end"] - it["start"]; x = read(it["file"], it["in"], d, kind == "music"); n = len(x)
    t_src = it["in"] + np.arange(n) / SR
    if it.get("kf"):
        kt = np.array([k[0] for k in it["kf"]]); kg = np.array([k[1] for k in it["kf"]])
        g = np.interp(t_src, kt, kg, left=kg[0] if kt[0] <= it["in"] else it.get("gain_db", 0), right=kg[-1])
        # before the first keyframe Premiere holds the first keyframe's value
        g = np.where(t_src < kt[0], kg[0], g)
    else: g = np.full(n, float(it.get("gain_db", 0)))
    amp = 10 ** (g / 20)
    fi, fo = it.get("fade_in", 0) or 0, it.get("fade_out", 0) or 0
    tt = np.arange(n) / SR
    if fi: amp *= np.clip(tt / fi, 0, 1)
    if fo: amp *= np.clip((d - tt) / fo, 0, 1)
    s0 = int(round(it["start"] * SR)); m = min(n, len(mix) - s0)
    mix[s0:s0 + m] += x[:m] * amp[:m, None]
pk = float(np.abs(mix).max()); print(f"peak {20 * np.log10(pk + 1e-9):.1f} dBFS (before export limiter)")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "pcm_s24le", out], input=mix.tobytes(), check=True)
