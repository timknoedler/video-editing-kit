#!/usr/bin/env python3
"""song_listen.py - a written "listen" of a song, so music can be judged without ears (2026-11-20).
Per song: tempo + bar grid, key check (Krumhansl on CQT chroma), sections (bar-level novelty on chroma/timbre/energy, snapped
to 4-bar phrases), loudness per section on a 0-9 scale, which stems are playing (Demucs htdemucs: drums / bass / vocals(+oohs)
/ other), what each section sounds like (CLAP zero-shot against an instrument + feel vocabulary, scored relative to the
vocabulary's average so a tag means "more than usual"), events (drums/bass/oohs enter or drop out, biggest lifts and drops),
and an opener check (does the first 2 min keep moving or sit flat?). Optional --brief "text" ranks the song's sections
against a brief.
Usage: scripts/vpy song_listen.py song.(wav|mp3|m4a) [more songs] [--out DIR] [--brief "warm acoustic wedding song that builds"]
       [--no-stems] (skip Demucs, ~3x faster)  [--json]
Writes DIR/<name>.listen.txt and .json (default DIR = next to the song). Reads previews fine (lower bitrate does not matter).
Calibration: run it on songs the editor picked before and compare (the editor's picks in MY_PREFERENCES.md; house calibration in `data/music-taste.md`)."""
import sys, os, json, warnings, numpy as np
warnings.filterwarnings("ignore")
import librosa, torch
A = sys.argv[1:]
def opt(k, d=None):
    return A[A.index(k) + 1] if k in A else d
OUT = opt("--out"); BRIEF = opt("--brief"); STEMS = "--no-stems" not in A
FILES = [a for i, a in enumerate(A) if not a.startswith("--") and (i == 0 or A[i - 1] not in ("--out", "--brief"))]
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
INSTR = ["solo piano", "acoustic guitar strumming", "plucked fingerpicked guitar", "electric guitar", "string section and orchestra",
         "cello", "acoustic drum kit", "big cinematic drums and percussion", "hand claps", "bass guitar", "synth pads and ambient textures",
         "bells and glockenspiel", "choir and oohs and ahhs vocals", "lead vocals singing", "banjo and mandolin", "electronic beat"]
FEEL = ["dramatic and cinematic", "sparse and minimal", "warm and intimate", "uplifting and hopeful", "emotional and sentimental",
        "joyful and celebratory", "playful and bouncy", "intense and epic", "calm and peaceful", "dark and tense", "nostalgic",
        "driving and energetic"]
_clap = None
def clap():
    global _clap
    if _clap is None:
        from transformers import ClapModel, ClapProcessor
        m = ClapModel.from_pretrained("laion/clap-htsat-unfused").eval(); p = ClapProcessor.from_pretrained("laion/clap-htsat-unfused")
        with torch.no_grad():
            te = m.get_text_features(**p(text=INSTR + FEEL + ([BRIEF] if BRIEF else []), return_tensors="pt", padding=True))
        _clap = (m, p, torch.nn.functional.normalize(te, dim=-1))
    return _clap
def clap_windows(y, sr, win=5.0):
    m, p, te = clap(); y48 = librosa.resample(y, orig_sr=sr, target_sr=48000); n = int(win * 48000)
    segs = [y48[i:i + n] for i in range(0, max(1, len(y48) - n // 2), n)]
    out = []
    for k in range(0, len(segs), 16):
        with torch.no_grad():
            ae = m.get_audio_features(**p(audios=segs[k:k + 16], sampling_rate=48000, return_tensors="pt"))
        out.append((torch.nn.functional.normalize(ae, dim=-1) @ te.T).numpy())
    return np.vstack(out), win                                      # [windows, texts] cosine
MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]); MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
NOTES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
def key_of(ch):
    v = ch.mean(1); best = []
    for i in range(12):
        best.append((np.corrcoef(np.roll(MAJ, i), v)[0, 1], f"{NOTES[i]} major")); best.append((np.corrcoef(np.roll(MIN, i), v)[0, 1], f"{NOTES[i]} minor"))
    best.sort(reverse=True); return best[0][1], round(best[0][0], 2), best[1][1], round(best[1][0], 2)
def stems_rms(path, sr_bar_times):
    from demucs.pretrained import get_model
    from demucs.apply import apply_model
    md = get_model("htdemucs").to(DEV).eval()
    wav, sr = librosa.load(path, sr=md.samplerate, mono=False)
    if wav.ndim == 1: wav = np.stack([wav, wav])
    x = torch.tensor(wav, dtype=torch.float32)[None]; ref = x.mean(1).std() + 1e-8
    with torch.no_grad(): s = apply_model(md, (x - x.mean()) / ref, device=DEV, split=True, overlap=0.1, progress=False)[0] * ref
    s = s.mean(1).cpu().numpy()                                   # [4 sources, samples] mono
    out = {}
    for name, sig in zip(md.sources, s):
        r = [float(np.sqrt(np.mean(sig[int(a * sr):max(int(a * sr) + 1, int(b * sr))] ** 2))) for a, b in sr_bar_times]
        out[name] = r
    return out
def db(x): return 20 * np.log10(np.maximum(x, 1e-6))
def fmt(t): return f"{int(t // 60)}:{int(t % 60):02d}"
def listen(path):
    y, sr = librosa.load(path, sr=22050, mono=True); dur = len(y) / sr
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time"); tempo = float(np.atleast_1d(tempo)[0])
    if len(beats) < 8: beats = np.arange(0, dur, 60 / max(tempo, 60))
    bt = np.arange(len(beats)); a, b = np.polyfit(bt, beats, 1); b = b - np.floor(b / a) * a                     # straight grid, extended back to 0:00
    beats = a * np.arange(int((dur - b) / a) + 1) + b; tempo = 60 / a
    bars = beats[::4]; bars = np.append(bars[bars < dur - 0.5], dur); bt_ = list(zip(bars[:-1], bars[1:]))
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512)); fr = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=512)
    rms = librosa.feature.rms(S=S)[0]; ch = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=512); mf = librosa.feature.mfcc(S=librosa.power_to_db(S ** 2), n_mfcc=13)
    cen = librosa.feature.spectral_centroid(S=S, sr=sr)[0]
    def agg(f, a_, b_): k = (fr >= a_) & (fr < b_); return f[..., k].mean(-1) if k.any() else f[..., :1].mean(-1)
    BR = np.array([float(agg(rms, a_, b_)) for a_, b_ in bt_]); BC = np.array([agg(ch, a_, b_) for a_, b_ in bt_]); BM = np.array([agg(mf, a_, b_) for a_, b_ in bt_])
    BB = np.array([float(agg(cen, a_, b_)) for a_, b_ in bt_])
    key, kc, key2, kc2 = key_of(ch)
    # sections: novelty on bar features, boundaries on 4-bar phrases (8 bars min)
    F = np.hstack([BC / (BC.max(1, keepdims=True) + 1e-9), (BM - BM.mean(0)) / (BM.std(0) + 1e-9) * 0.5, (db(BR) - db(BR).mean())[:, None] / 6])
    nov = np.zeros(len(F))
    for i in range(4, len(F) - 4): nov[i] = np.linalg.norm(F[i:i + 4].mean(0) - F[i - 4:i].mean(0))
    cand = [i for i in range(4, len(F) - 4, 4)]; cand.sort(key=lambda i: -max(nov[max(0, i - 1):i + 2]))
    k_sec = max(3, min(10, int(round(dur / 28)))); bnd = []
    for i in cand:
        if all(abs(i - j) >= 8 for j in bnd): bnd.append(i)
        if len(bnd) >= k_sec - 1: break
    bnd = [0] + sorted(bnd) + [len(F)]
    lvl = db(BR); lo, hi = np.percentile(lvl, 5), lvl.max(); L = np.clip(np.round((lvl - lo) / max(hi - lo, 1e-6) * 9), 0, 9).astype(int)
    st = stems_rms(path, bt_) if STEMS else None
    cos, win = clap_windows(y, sr); nI, nF = len(INSTR), len(FEEL)
    rel = cos[:, :nI + nF] - cos[:, :nI + nF].mean(1, keepdims=True)  # relative to this window's vocabulary average
    secs = []
    for s0, s1 in zip(bnd[:-1], bnd[1:]):
        t0, t1 = bars[s0], bars[s1]; w = [i for i in range(len(cos)) if t0 - win / 2 <= i * win < t1 - win / 2] or [min(int(t0 // win), len(cos) - 1)]
        r = rel[w].mean(0); ins = [INSTR[j] for j in np.argsort(-r[:nI])[:3]]; feel = [FEEL[j] for j in np.argsort(-r[nI:])[:2]]
        sec = {"t0": round(float(t0), 1), "t1": round(float(t1), 1), "bars": int(s1 - s0), "level": int(round(L[s0:s1].mean())), "level_range": [int(L[s0:s1].min()), int(L[s0:s1].max())],
               "bright": round(float(BB[s0:s1].mean()) / 1000, 1), "sounds": ins, "feel": feel}
        if BRIEF: sec["brief"] = round(float(cos[w, -1].mean()), 3)
        if st:
            tot = {k: np.mean(v[s0:s1]) for k, v in st.items()}; mx = {k: max(v) for k, v in st.items()}
            sec["stems"] = [k for k in ("drums", "bass", "vocals", "other") if tot[k] > 0.18 * mx[k]]
        secs.append(sec)
    ev = []
    if st:
        for k, lab in (("drums", "drums"), ("bass", "bass"), ("vocals", "oohs/vocals")):
            v = np.convolve(np.array(st[k]), np.ones(2) / 2, "same"); on = v > 0.18 * v.max()
            i = 0; runs = []                                         # runs of >= 4 bars only (oohs flicker otherwise)
            while i < len(on):
                j = i
                while j < len(on) and on[j] == on[i]: j += 1
                runs.append([bool(on[i]), i, j]); i = j
            m = []
            for r in runs:
                if m and (r[2] - r[1] < 4 or r[0] == m[-1][0]): m[-1][2] = r[2]
                else: m.append(r)
            for r in m[1:]:
                if r[1] < len(on) - 2: ev.append((float(bars[r[1]]), f"{lab} {'in' if r[0] else 'out'}"))
    d4 = np.array([lvl[i:i + 2].mean() - lvl[max(0, i - 2):i].mean() if i >= 2 else 0 for i in range(len(lvl))])
    for i in np.argsort(-d4)[:3]:
        if d4[i] > 3: ev.append((float(bars[i]), f"lift +{d4[i]:.0f} dB"))
    for i in np.argsort(d4)[:2]:
        if d4[i] < -4 and bars[i] < dur - 20: ev.append((float(bars[i]), f"drop {d4[i]:.0f} dB"))
    ev.sort()
    k120 = bars < 120; L120 = L[k120[:-1]] if len(L) == len(bars) - 1 else L[:int(k120.sum())]
    flat = 0; run = 1
    for i in range(1, len(L120)):
        run = run + 1 if abs(int(L120[i]) - int(L120[i - 1])) <= 1 and L120[i] <= 5 else 1; flat = max(flat, run)   # quiet/mid stretch that doesn't move (full-level choruses don't count)
    flat_s = flat * 4 * 60 / tempo
    peak_early = int(L120[:int(len(L120) / 3)].max()) if len(L120) > 3 else 0; mid_after = int(np.median(L120[int(len(L120) / 3):])) if len(L120) > 3 else 0
    opener = {"first_2min_levels": "".join(str(int(v)) for v in L120[::2]), "longest_flat_s": round(flat_s), "big_open_then_dip": bool(peak_early >= mid_after + 3)}
    return {"file": os.path.basename(path), "dur": round(dur, 1), "bpm": round(tempo, 1), "key": key, "key_conf": kc, "key_alt": f"{key2} ({kc2})",
            "sections": secs, "events": [(round(t, 1), e) for t, e in ev], "opener": opener, "level_per_bar": "".join(str(int(v)) for v in L)}
def report(R):
    bpm = f"{R['bpm']:.0f} BPM" + (f" (feels like {R['bpm'] / 2:.0f})" if R["bpm"] > 140 else "")
    o = [f"{R['file']}  {fmt(R['dur'])}  {bpm}  key {R['key']} (r={R['key_conf']}; next {R['key_alt']})",
         f"loudness per bar (0-9): {R['level_per_bar']}"]
    for s in R["sections"]:
        o.append(f"  {fmt(s['t0'])}-{fmt(s['t1'])} {s['bars']:2d} bars  level {s['level']} ({s['level_range'][0]}-{s['level_range'][1]})"
                 + (f"  stems: {'+'.join(s['stems']) or 'quiet'}" if "stems" in s else "") + f"  | {', '.join(s['sounds'])} | {', '.join(s['feel'])}"
                 + (f" | brief {s['brief']}" if "brief" in s else ""))
    if R["events"]: o.append("  events: " + "; ".join(f"{fmt(t)} {e}" for t, e in R["events"]))
    op = R["opener"]; o.append(f"  first 2 min (every 2 bars): {op['first_2min_levels']}  longest flat stretch {op['longest_flat_s']} s"
                               + ("  ** big open then dips **" if op["big_open_then_dip"] else ""))
    return "\n".join(o)
if __name__ == "__main__":
    for f in FILES:
        R = listen(f); txt = report(R); print(txt + "\n")
        d = OUT or os.path.dirname(os.path.abspath(f)); os.makedirs(d, exist_ok=True); base = os.path.join(d, os.path.splitext(os.path.basename(f))[0])
        open(base + ".listen.txt", "w").write(txt + "\n"); json.dump(R, open(base + ".listen.json", "w"), indent=1)
