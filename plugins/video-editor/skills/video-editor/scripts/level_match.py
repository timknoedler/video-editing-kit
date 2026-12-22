#!/usr/bin/env python3
"""Make a set of videos play at the same loudness, start to finish: measure them, or level their voice tracks to one target.

  vpy level_match.py measure A.mp4 B.mp4 ...                      LUFS of each file and the spread across the set
  vpy level_match.py match VOICE1.wav VOICE2.wav ... --out DIR    writes DIR/<name>_lvl.wav, one per file (never overwrites)

match does two gentle things, so the voice doesn't pump:
  ride   a slow gain (6 s wide, speech only) that closes 70% of a speaker's drift, at most +-2 dB (--ride-db 0 turns it off)
  trim   one gain for the whole file, so the voice lands on --target AFTER the clip gain and the limiter in your timeline
Options: --target -16 (LUFS)  --ceiling -1.5 (the limiter's ceiling in dB)  --gain-db 0 (clip Level the timeline adds)
  --pan-law-db -3 (a mono clip on a stereo track plays 3 dB down on each side in Premiere; 0 if your app doesn't do that)
  --limit (write the limited audio, for a timeline with no limiter; without it the file can peak above the ceiling)
Give it the voice as it plays in the cut (one bounced dialogue track per video), not whole raw recordings: what isn't in the cut
would count too. Swap each file in for the old voice at the same position and level, then `measure` the new renders: the limiter
here is a model of a hard limiter, not your app's own."""
import argparse, os, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, minimum_filter1d
from scipy.signal import lfilter, resample_poly

SR = 48000


def read(f):
    """(channels, samples) float64 at 48 kHz, first two channels"""
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels", "-of", "csv=p=0", f], capture_output=True, text=True)
    if not p.stdout.strip(): raise ValueError(f"no audio in {f}")
    n = 1 if p.stdout.strip().split(",")[0] == "1" else 2
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", f, "-vn", "-ac", str(n), "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, n).T.astype(np.float64)


def kw(x):
    """ITU-R BS.1770 K-weighting at 48 kHz"""
    x = lfilter([1.53512485958697, -2.69169618940638, 1.19839281085285], [1, -1.69065929318241, .73248077421585], x)
    return lfilter([1, -2, 1], [1, -1.99004745483398, .99007225036621], x)


def lufs(X):
    """integrated loudness (gated) of (channels, samples)"""
    h = SR // 10; n = X.shape[1] // h
    if n < 4: return float("-inf")
    b = sum((kw(x)[:n * h] ** 2).reshape(n, h).mean(1) for x in X); m = np.convolve(b, np.ones(4) / 4, "valid")
    L = -.691 + 10 * np.log10(m + 1e-12); g = m[L > -70]
    if not len(g): return float("-inf")
    return float(-.691 + 10 * np.log10(m[L > max(-.691 + 10 * np.log10(g.mean()) - 10, -70)].mean()))


def limit(X, ceiling_db):
    """look-ahead true-peak limiter, channels linked"""
    c = 10 ** (ceiling_db / 20); n = X.shape[1]
    p = np.max([maximum_filter1d(np.abs(resample_poly(x, 4, 1)), 5)[::4][:n] for x in X], axis=0)
    g = minimum_filter1d(np.minimum(1, c / np.maximum(p, 1e-9)), 2 * int(.004 * SR) + 1); h = 48
    q = np.pad(g, (0, -n % h), constant_values=1).reshape(-1, h).min(1); o = np.empty_like(q); s = 1.0; a = np.exp(-.001 / .1)
    for i, v in enumerate(q): s = min(v, 1 - (1 - s) * a) if v < 1 or s < 1 else 1.0; o[i] = s
    return X * np.interp(np.arange(n), np.arange(len(o)) * h + h / 2, gaussian_filter1d(o, 1.5))


def played(X, gain_db, pan_db):
    """the file as the timeline plays it: a mono clip goes to both sides"""
    g = 10 ** (gain_db / 20)
    return np.vstack([X[0], X[0]]) * g * 10 ** (pan_db / 20) if len(X) == 1 else X * g


def slow_ride(X, most_db):
    h = SR // 10; n = X.shape[1] // h
    if not most_db or n < 4: return np.zeros(max(n, 1)), h
    e = sum((kw(x)[:n * h] ** 2).reshape(n, h).mean(1) for x in X); d = 10 * np.log10(e + 1e-12)
    sp = (d > np.percentile(d, 95) - 12).astype(float); G = lambda q: gaussian_filter1d(q, 60, mode="nearest")
    lev = 10 * np.log10((G(e * sp) + 1e-12) / (G(sp) + 1e-6)); ref = 10 * np.log10((e * sp).sum() / sp.sum())
    # hold the ride still where nobody talks for a long time
    return np.where(G(sp) > .02, np.clip(.7 * (ref - lev), -most_db, most_db), 0), h


def one(job):
    f, out, a = job
    X = read(f); before = lufs(limit(played(X, a.gain_db, a.pan_law_db), a.ceiling))
    if before == float("-inf"): return f"{os.path.basename(f)}: silent, skipped"
    ride, h = slow_ride(X, a.ride_db)
    Y = X * 10 ** (np.interp(np.arange(X.shape[1]), np.arange(len(ride)) * h + h / 2, ride) / 20); t = 0.0
    for _ in range(8): t += a.target - lufs(limit(played(Y, a.gain_db + t, a.pan_law_db), a.ceiling))
    Y = Y * 10 ** (t / 20); P = limit(played(Y, a.gain_db, a.pan_law_db), a.ceiling); after = lufs(P)
    if a.limit:       # same limiting, written back at the file's own level
        g = 10 ** ((a.gain_db + (a.pan_law_db if len(X) == 1 else 0)) / 20); Y = P[:len(X)] / g
    subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "f32le", "-ar", str(SR), "-ac", str(len(Y)), "-i", "-", "-c:a", "pcm_f32le", out],
                   input=Y.T.astype(np.float32).tobytes(), check=True)
    note = "" if abs(after - a.target) < .2 else "  <- can't reach the target through this limiter: lower --target"
    return f"{os.path.basename(f)}: {before:.1f} -> {after:.1f} LUFS  (ride {ride.min():+.1f}..{ride.max():+.1f} dB, trim {t:+.1f} dB){note}"


def loud(f): return f, lufs(read(f))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["measure", "match"]); ap.add_argument("files", nargs="+"); ap.add_argument("--out")
    ap.add_argument("--target", type=float, default=-16.0); ap.add_argument("--ceiling", type=float, default=-1.5)
    ap.add_argument("--gain-db", type=float, default=0.0); ap.add_argument("--pan-law-db", type=float, default=-3.0103)
    ap.add_argument("--ride-db", type=float, default=2.0); ap.add_argument("--limit", action="store_true")
    a = ap.parse_args(); bad = [f for f in a.files if not os.path.exists(f)]
    if bad: sys.exit("not found: " + ", ".join(bad))
    with ProcessPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        if a.mode == "measure":
            V = []
            for f, L in ex.map(loud, a.files): print(f"{L:7.1f} LUFS  {os.path.basename(f)}", flush=True); V.append(L)
            if len(V) > 1: print(f"spread {max(V) - min(V):.1f} LU")
        else:
            if not a.out: sys.exit("give --out DIR")
            os.makedirs(a.out, exist_ok=True)
            outs = [os.path.join(a.out, os.path.splitext(os.path.basename(f))[0] + "_lvl.wav") for f in a.files]
            if len(set(outs)) < len(outs): sys.exit("two files share a name: level them in separate folders")
            there = [o for o in outs if os.path.exists(o)]
            if there: sys.exit("already there, not overwriting: " + ", ".join(there))
            for s in ex.map(one, zip(a.files, outs, [a] * len(outs))): print(s, flush=True)
