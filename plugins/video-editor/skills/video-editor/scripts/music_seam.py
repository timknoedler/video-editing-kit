#!/usr/bin/env python3
"""Seamless music edits: a real beat/bar/phrase grid for a song, a seam checker for an edit, a seam fixer, and a renderer.

Why: song_map.py estimated a library song at 99.52 BPM; the song is 100.03. A grid that is 12 ms/bar wrong puts a 20-bar
jump ~250 ms (a third of a beat) off, even though every 'join' sat exactly on that grid (2026-12-04).

  vpy music_seam.py analyze SONG.wav [-o map.json]
      Beat This! (neural beats+downbeats, CPJKU ISMIR 2024) -> one constant-tempo grid fitted to the onset envelope
      (sub-ms phase) -> local drift check per 8 bars -> downbeat phase by vote -> per-bar features -> phrase length/offset
      from structural novelty -> phrase-level section letters. Prints a bar table.
  vpy music_seam.py check map.json pieces.json
      pieces.json = [{"name","tl_start","tl_end","song_in"}...] in timeline order (seconds; song_in = song time at tl_start).
      For each join: beat-phase error (ms), beat-in-bar and bar-in-phrase mismatch, and a continuity score
      (incoming bar vs the bar the song would really have played; 1.0 = the song's own typical bar-to-bar change).
  vpy music_seam.py fix map.json pieces.json -o fixed.json [--window 4] [--lock P6] [--join-move 2] [--move-cost .25]
      Solves all joins together: piece 1 is the anchor grid; each other piece gets its phase slip + n whole bars; each join
      may move +-join-move bars along the grid. Minimises join context costs + move costs. --lock = phase fix only.
      Writes song_in + join_at per piece; prints the slips to apply in Premiere.
  vpy music_seam.py render SONG.wav pieces.json out.wav [--xfade 0.04]
      Unity-gain render of the pieces (equal-power crossfade centred on each join) to listen to / re-analyze.
  vpy music_seam.py verify out.wav pieces.json
      Independent check: runs the beat tracker on the RENDER and reports beat-interval and downbeat continuity
      across every join (a seam you can't hear keeps beats ~period apart and downbeats one bar apart).
Needs the toolkit venv. beat_this (Beat This!, `EXTRAS=ai`) is needed for analyze; see reference/premiere.md "Music seams"."""
import sys, json, argparse, warnings
import numpy as np, soundfile as sf, librosa
warnings.filterwarnings("ignore")

def track(path):
    try:
        from beat_this.inference import File2Beats
        b, d = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)(path)
        return np.asarray(b, float), np.asarray(d, float), "beat_this"
    except Exception as e:  # fallback keeps the tool usable without torch
        y, sr = librosa.load(path, sr=22050, mono=True)
        _, bt = librosa.beat.beat_track(y=y, sr=sr, units="time")
        return np.asarray(bt, float), np.asarray(bt[::4], float), f"librosa ({e.__class__.__name__})"

def onset_env(y, sr, hop=128):
    o = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, aggregate=np.median, lag=1)
    return o / (o.max() + 1e-9), hop / sr

def fit_grid(beats, downs, o, dt, dur):
    dd = np.diff(downs); bpb_counts = [((beats >= downs[i] - .05) & (beats < downs[i + 1] - .05)).sum() for i in range(len(downs) - 1)]
    bpb = int(np.bincount(bpb_counts).argmax())
    P0 = float(np.median(dd)) / bpb
    t_o = np.arange(len(o)) * dt
    best = (-1, P0, 0.0)
    for P in P0 * (1 + np.linspace(-0.006, 0.006, 241)):
        k = np.arange(int(dur / P) + 1)
        phis = np.arange(0, P, 0.001)
        grid = phis[:, None] + k[None, :] * P
        s = np.interp(grid, t_o, o, right=0).sum(1)
        i = s.argmax()
        if s[i] > best[0]: best = (s[i], P, phis[i])
    _, P, phi = best
    # sub-ms phase refine
    k = np.arange(int(dur / P) + 1); fine = np.arange(phi - .002, phi + .002, 0.0001)
    s = [np.interp(f + k * P, t_o, o, right=0).sum() for f in fine]; phi = float(fine[int(np.argmax(s))])
    # downbeat phase: vote of tracker downbeats on the grid (mod bpb), ignoring ones far from a beat
    idx = (downs - phi) / P; ok = np.abs(idx - np.round(idx)) < 0.15
    votes = np.bincount((np.round(idx[ok]).astype(int)) % bpb, minlength=bpb); dphase = int(votes.argmax())
    # local drift: best offset per 8-bar window vs the global grid
    drift = []
    for w0 in np.arange(phi + dphase * P, dur - 8 * bpb * P, 8 * bpb * P):
        kk = np.arange(8 * bpb); offs = np.arange(-0.06, 0.0601, 0.001)
        sc = [np.interp(w0 + off + kk * P, t_o, o, right=0).sum() for off in offs]
        drift.append((round(float(w0), 2), round(1000 * float(offs[int(np.argmax(sc))]), 1)))
    return dict(period=P, bpm=60 / P, beat0=phi, beats_per_bar=bpb, downbeat_phase=dphase,
                downbeat_votes=votes.tolist(), drift_ms_per_8bars=drift)

def bar_features(y, sr, bars):
    hop = 512
    C = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    M = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13, hop_length=hop)
    S = np.abs(librosa.stft(y, hop_length=hop)); f = librosa.fft_frequencies(sr=sr)
    low = librosa.power_to_db((S[f < 150] ** 2).sum(0) + 1e-10); rms = librosa.power_to_db((S ** 2).sum(0) + 1e-10)
    fr = librosa.time_to_frames(np.asarray(bars), sr=sr, hop_length=hop)
    F = []
    for a, b in zip(fr[:-1], fr[1:]):
        b = max(b, a + 1)
        F.append(np.concatenate([C[:, a:b].mean(1) * 2.0, M[1:, a:b].mean(1) / 20.0, [rms[a:b].mean() / 10, low[a:b].mean() / 10]]))
    return np.array(F)

def phrase_fit(F):
    Z = (F - F.mean(0)) / (F.std(0) + 1e-9)
    n = len(Z); D = np.sqrt(((Z[:, None] - Z[None]) ** 2).mean(-1))
    nov = np.zeros(n)
    for i in range(2, n - 1):   # boundary BEFORE bar i: difference between the 2 bars before and the 2 bars from i
        nov[i] = D[i - 2:i, i:i + 2].mean() - 0.5 * (D[i - 2:i, i - 2:i].mean() + D[i:i + 2, i:i + 2].mean())
    out = {}
    for L in (4, 8, 16):
        sc = [nov[o::L].mean() for o in range(L)]
        o = int(np.argmax(sc)); out[L] = (o, float(sc[o] / (np.mean(sc) + 1e-9)))
    L = 8 if out[8][1] >= 0.85 * out[4][1] else 4
    off = out[L][0]
    # section letters per phrase
    reps, letters, lab = [], [], []
    for p0 in range(off - L * (off // L), n, L):
        seg = Z[max(p0, 0):p0 + L]
        if len(seg) == 0: continue
        v = seg.mean(0)
        dist = [np.sqrt(((v - r) ** 2).mean()) for r in reps]
        if dist and min(dist) < 0.55: lab.append(letters[int(np.argmin(dist))])
        else: reps.append(v); letters.append(chr(65 + len(letters))); lab.append(letters[-1])
    return dict(phrase_len=L, phrase_offset=off, phrase_scores={str(k): v for k, v in out.items()}, novelty=nov.round(3).tolist(), phrase_labels=lab), D

def cmd_analyze(a):
    y, sr = sf.read(a.song, always_2d=True); y = y.mean(1).astype(np.float32); dur = len(y) / sr
    b, d, how = track(a.song)
    o, dt = onset_env(y, sr)
    g = fit_grid(b, d, o, dt, dur)
    P, bpb = g["period"], g["beats_per_bar"]
    first = g["beat0"] + g["downbeat_phase"] * P
    while first - bpb * P > -0.5 * P: first -= bpb * P
    bars = [first + k * bpb * P for k in range(int((dur - first) / (bpb * P)) + 2)]
    bars = [t for t in bars if t < dur + bpb * P]
    F = bar_features(y, sr, [max(0, t) for t in bars])
    ph, D = phrase_fit(F)
    adj = np.median([D[i, i + 1] for i in range(len(F) - 1)])
    m = dict(song=a.song, tracker=how, **g, bar_len=bpb * P, bars=bars, n_bars=len(F), **ph,
             typical_bar_change=float(adj), features=F.round(4).tolist(),
             tracker_beats=b.round(3).tolist(), tracker_downbeats=d.round(3).tolist())
    out = a.o or a.song.rsplit(".", 1)[0] + ".seam_map.json"
    json.dump(m, open(out, "w"))
    tb = np.array(b); res = []
    for t in tb:
        k = round((t - g["beat0"]) / (P / 2)); res.append(abs(t - (g["beat0"] + k * P / 2)))
    print(f"tracker {how}: {len(b)} beats, {len(d)} downbeats")
    print(f"grid: {g['bpm']:.3f} BPM (beat {P*1000:.2f} ms, bar {bpb*P:.4f} s), {bpb}/bar, first downbeat {first:.4f} s; downbeat votes {g['downbeat_votes']}")
    print(f"tracker beats vs grid (half-beat tolerant): median {1000*np.median(res):.1f} ms, 95% {1000*np.percentile(res,95):.1f} ms")
    dr = [x[1] for x in g["drift_ms_per_8bars"]]
    print(f"local drift per 8 bars (ms): {dr}  -> {'STEADY (one grid is fine)' if max(map(abs, dr)) <= 12 else 'DRIFTS: check those windows by ear'}")
    print(f"phrases: {ph['phrase_len']} bars, first phrase starts at bar {ph['phrase_offset']} (scores {ph['phrase_scores']}); typical bar change {adj:.3f}")
    print("bar  time    phrase-pos  section  novelty")
    L, off = ph["phrase_len"], ph["phrase_offset"]
    for i in range(len(F)):
        pp = (i - off) % L + 1
        if pp == 1 or a.verbose: print(f"{i:3d} {bars[i]:7.3f}   {pp}/{L}            nov {ph['novelty'][i]:+.2f}")
    print("phrase sections:", " ".join(ph["phrase_labels"]))
    print("wrote", out)

def load(mp):
    m = json.load(open(mp)); m["bars"] = np.array(m["bars"]); m["features"] = np.array(m["features"]); return m

def pos(m, s):
    """song time -> (bar float, beat float)"""
    P = m["period"]; b0 = m["bars"][0]
    return (s - b0) / m["bar_len"], (s - b0) / P

def _cos(a, b): return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))

def bar_cost(m, i_next_out, j_in, ctx=4, detail=False):
    """How different the music around the incoming bar is from the music around the bar the song would really have played.
    Pairs bars i+k with j+k for k in [-ctx, ctx): a jump to the SAME place in the chord cycle / a repeat of the section
    scores low, even when the song inserts 2- or 4-bar breakdowns that break a fixed 8-bar grid (library tracks often do).
    Harmony (chroma) weighs double; the two bars touching the seam weigh double. 1.0 = the song's typical bar-to-bar change."""
    F = m["features"]; n = len(F)
    if not (0 < i_next_out < n and 0 < j_in < n): return (np.nan, np.nan) if detail else np.nan
    C = F[:, :12]; T = F[:, 12:]; Tz = (T - T.mean(0)) / (T.std(0) + 1e-9)
    hd = lambda a, b: 1 - _cos(C[a], C[b]); td = lambda a, b: np.sqrt(((Tz[a] - Tz[b]) ** 2).mean())
    h_typ = np.median([hd(k, k + 1) for k in range(n - 1)]); t_typ = np.median([td(k, k + 1) for k in range(n - 1)])
    ks = [k for k in range(-ctx, ctx) if 0 <= i_next_out + k < n and 0 <= j_in + k < n]
    w = np.array([1.0 if k in (-1, 0) else 0.5 for k in ks])
    h = np.array([hd(i_next_out + k, j_in + k) for k in ks]) / h_typ; t = np.array([td(i_next_out + k, j_in + k) for k in ks]) / t_typ
    cost = float((w * (2 * h + t)).sum() / w.sum() / 3)
    chord = _cos(C[i_next_out], C[j_in])   # does the incoming bar play the chord the song would have played?
    return (cost, chord) if detail else cost

def join_report(m, a, c):
    t = c.get("join_at", c["tl_start"] if c["tl_start"] >= a["tl_end"] else 0.5 * (c["tl_start"] + a["tl_end"]))
    so = t - a["tl_start"] + a["song_in"]; si = t - c["tl_start"] + c["song_in"]
    bo, beo = pos(m, so); bi, bei = pos(m, si)
    P = m["period"]; L, off = m["phrase_len"], m["phrase_offset"]
    phase = ((beo - round(beo)) - (bei - round(bei))) * P * 1000
    beat_in_bar_o = round(beo) % m["beats_per_bar"]; beat_in_bar_i = round(bei) % m["beats_per_bar"]
    io, ii = int(round(bo)), int(round(bi))
    ppo, ppi = (io - off) % L + 1, (ii - off) % L + 1
    cost, chord = bar_cost(m, io, ii, detail=True)
    flags = []
    if abs(phase) > 15: flags.append(f"OFF THE BEAT {phase:+.0f} ms")
    if beat_in_bar_o != beat_in_bar_i: flags.append(f"beat {beat_in_bar_o+1} -> beat {beat_in_bar_i+1}")
    if chord == chord and chord < 0.85: flags.append(f"WRONG CHORD (match {chord:.2f})")
    if cost == cost and cost > 1.5: flags.append(f"sound jump x{cost:.1f}")
    return dict(t=t, so=so, si=si, bar_out=bo, bar_in=bi, phase_ms=phase, pp_out=ppo, pp_in=ppi, cost=cost, chord=chord, flags=flags)

def cmd_check(a):
    m = load(a.map); pcs = json.load(open(a.pieces)); bad = 0
    for x, y in zip(pcs, pcs[1:]):
        r = join_report(m, x, y)
        ok = not r["flags"]; bad += not ok
        print(f"{x['name']} -> {y['name']} @ {r['t']:7.3f}: song {r['so']:7.3f} (bar {r['bar_out']:6.2f}) -> "
              f"{r['si']:7.3f} (bar {r['bar_in']:6.2f}) | phase {r['phase_ms']:+5.0f} ms | chord match {r['chord']:.2f} | context x{r['cost']:.2f} | "
              + ("OK" if ok else "; ".join(r["flags"])))
    print(f"{len(pcs)-1-bad}/{len(pcs)-1} joins clean")

def cmd_fix(a):
    """Solve all joins together (dynamic programming over the chain of pieces).
    Piece 1 is the anchor: its bar grid becomes the timeline's bar grid. Every other piece is slipped by the smallest amount
    that puts its downbeats on that grid (phase fix, |slip| <= half a bar) plus n whole bars (n in +-window).
    Each join stays at the timeline grid line nearest where it is now. Score = sum of join context costs
    + move_cost * |n| per piece. --lock P6 keeps a piece at n=0 (phase fix only)."""
    m = load(a.map); pcs = json.load(open(a.pieces)); B = m["bar_len"]; bars = m["bars"]; b0 = bars[0]
    anchor = pcs[0]; T0 = b0 - anchor["song_in"] + anchor["tl_start"]          # a downbeat on the timeline
    def phase_slip(p):
        tl_of_b0 = b0 - p["song_in"] + p["tl_start"]                        # where this piece's bar grid sits on the timeline
        d = ((tl_of_b0 - T0) + B / 2) % B - B / 2                              # how far it is off the anchor grid
        return d                                                             # slip song_in by +d to line up
    joins = []
    for x, y in zip(pcs, pcs[1:]):
        tj = 0.5 * (y["tl_start"] + x["tl_end"]) if y["tl_start"] < x["tl_end"] else y["tl_start"]
        joins.append(T0 + round((tj - T0) / B) * B)
    locks = set(a.lock.split(",")) if a.lock else set()
    cand = []
    for k, p in enumerate(pcs):
        if k == 0: cand.append([0.0]); continue
        ns = [0] if p["name"] in locks else range(-a.window, a.window + 1)
        cand.append([phase_slip(p) + n * B for n in ns])
    def bar_at(p, slip, t): return int(round((t - p["tl_start"] + p["song_in"] + slip - b0) / B))
    INF = 1e9
    best = [{0.0: (0.0, None, None)}]
    for k in range(1, len(pcs)):
        layer = {}
        for s_new in cand[k]:
            nmove = abs(round((s_new - phase_slip(pcs[k])) / B))
            for s_old, (c_old, _, _) in best[k - 1].items():
                opts = []
                for q in range(-a.join_move, a.join_move + 1):      # the join may move a bar or two along the grid
                    tj = joins[k - 1] + q * B
                    if tj <= pcs[k - 1]["tl_start"] + B or tj >= pcs[k]["tl_end"] - B: continue
                    i = bar_at(pcs[k - 1], s_old, tj); j = bar_at(pcs[k], s_new, tj)
                    if abs(i - j) < 2: continue
                    jc = bar_cost(m, i, j)
                    if jc == jc: opts.append((jc + a.join_move_cost * abs(q), tj))
                if not opts: continue
                jc, tj = min(opts)
                c = c_old + jc + a.move_cost * nmove
                if s_new not in layer or c < layer[s_new][0]: layer[s_new] = (c, s_old, tj)
        best.append(layer)
    s_last = min(best[-1], key=lambda s: best[-1][s][0]); path = [s_last]
    jt = {}
    for k in range(len(pcs) - 1, 0, -1): jt[k] = best[k][path[-1]][2]; path.append(best[k][path[-1]][1])
    path = path[::-1]; joins = [jt[k] for k in range(1, len(pcs))]
    orig = [dict(p) for p in pcs]
    for k, (p, sl) in enumerate(zip(pcs, path)):
        if k:
            pcs_k1 = orig[k - 1]; p0 = orig[k]
            i = bar_at(pcs_k1, path[k - 1], joins[k - 1]); j = bar_at(p0, sl, joins[k - 1]); c, ch = bar_cost(m, i, j, detail=True)
            print(f"{pcs[k-1]['name']} -> {p['name']}: join at timeline {joins[k-1]:.4f}: song bar {i} -> bar {j} (chord match {ch:.2f}, context x{c:.2f})")
            print(f"   {p['name']}: song_in {p0['song_in']:.4f} -> {p0['song_in'] + sl:.4f}  (slip {sl:+.4f} s = phase {phase_slip(p0):+.3f} + {round((sl - phase_slip(p0)) / B):+d} bars)")
            p["join_at"] = float(joins[k - 1])
        p["song_in"] = float(p["song_in"] + sl)
    json.dump(pcs, open(a.o, "w"), indent=1); print("wrote", a.o)

def cmd_render(a):
    y, sr = sf.read(a.song, always_2d=True); pcs = json.load(open(a.pieces))
    T = max(p["tl_end"] for p in pcs); out = np.zeros((int((T + 1) * sr), y.shape[1])); xf = a.xfade
    for i, p in enumerate(pcs):
        t0 = p["tl_start"] if i == 0 else p.get("join_at", 0.5 * (p["tl_start"] + pcs[i - 1]["tl_end"])) - xf / 2
        t1 = p["tl_end"] if i == len(pcs) - 1 else pcs[i + 1].get("join_at", 0.5 * (pcs[i + 1]["tl_start"] + p["tl_end"])) + xf / 2
        a0 = int(round(t0 * sr)); a1 = int(round(t1 * sr)); s0 = (p["song_in"] + (a0 / sr - p["tl_start"])) * sr
        idx = np.arange(a1 - a0) + s0
        seg = np.stack([np.interp(idx, np.arange(len(y)), y[:, c], left=0, right=0) for c in range(y.shape[1])], 1)
        g = np.ones(len(seg)); nx = int(xf * sr)
        if i > 0: g[:nx] = np.sin(np.linspace(0, np.pi / 2, nx))
        if i < len(pcs) - 1: g[-nx:] = np.cos(np.linspace(0, np.pi / 2, nx))
        out[a0:a1] += seg * g[:, None]
    sf.write(a.out, out[:int(T * sr)], sr, subtype="FLOAT"); print("wrote", a.out)

def cmd_verify(a):
    b, d, how = track(a.render); pcs = json.load(open(a.pieces))
    P = np.median(np.diff(d)) / 4
    for i in range(1, len(pcs)):
        t = pcs[i].get("join_at", 0.5 * (pcs[i]["tl_start"] + pcs[i - 1]["tl_end"]))
        near = b[(b > t - 4 * P) & (b < t + 4 * P)]; gaps = np.diff(near)
        dn = d[(d > t - 2.5 * 4 * P) & (d < t + 2.5 * 4 * P)]; dg = np.diff(dn)
        # the tracker sometimes counts double-time in busy parts: a gap of P or P/2 (downbeats 4P or 2P) is still steady
        bok = all(min(abs(g - P), abs(g - P / 2)) < 0.03 for g in gaps)
        dok = all(min(abs(g - 4 * P), abs(g - 2 * P)) < 0.05 for g in dg)
        print(f"join @ {t:7.3f}: beat gaps {np.round(gaps,2).tolist()}  downbeat gaps {np.round(dg,2).tolist()}  -> "
              + ("steady" if bok and dok else "IRREGULAR: listen"))

ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
p = sp.add_parser("analyze"); p.add_argument("song"); p.add_argument("-o"); p.add_argument("-v", "--verbose", action="store_true"); p.set_defaults(f=cmd_analyze)
p = sp.add_parser("check"); p.add_argument("map"); p.add_argument("pieces"); p.set_defaults(f=cmd_check)
p = sp.add_parser("fix"); p.add_argument("map"); p.add_argument("pieces"); p.add_argument("-o", required=True); p.add_argument("--window", type=int, default=12)
p.add_argument("--move-cost", type=float, default=0.25, help="score per bar the incoming music moves (higher = smaller changes)")
p.add_argument("--join-move", type=int, default=2, help="bars a join may move along the grid from where it is now")
p.add_argument("--join-move-cost", type=float, default=0.2, help="score per bar a join moves")
p.add_argument("--lock", help="pieces that may only be phase-fixed (no whole-bar moves), e.g. P5,P6"); p.set_defaults(f=cmd_fix)
p = sp.add_parser("render"); p.add_argument("song"); p.add_argument("pieces"); p.add_argument("out"); p.add_argument("--xfade", type=float, default=0.04); p.set_defaults(f=cmd_render)
p = sp.add_parser("verify"); p.add_argument("render"); p.add_argument("pieces"); p.set_defaults(f=cmd_verify)
a = ap.parse_args(); a.f(a)
