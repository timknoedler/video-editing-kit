#!/usr/bin/env python3
"""join_check.py - one verdict per dialogue edge, plus a picture of every doubtful one (2026-11-23).

Why: edge_check (decay/tail transcription) and flub_check (energy at the cut) miss different things, and both have passed
words the editor heard as clipped. This puts the independent evidence for one edge side by side and NEVER says "clean" about a join
that cannot be judged from numbers: those come out as LISTEN with a picture and a timecode for the editor.

Evidence per edge (all local; measure on the processed dialogue that plays, 16 kHz mono):
  mid-word  Whisper DTW word times on the CONTINUOUS source (-nfa -dtw): the edge word is timed on the far side of the cut (strong)
  tail      edge_check EXTEND with her voice still up on the cut-away side
  words     the edge word is heard differently with 0.25 s more
  no pause  the level never dips within 30 ms of the cut
  spill?    sound between the last dip and the cut adds no word (next word's start OR this word's last syllable: look/listen)
Verdicts: FIX (strong or several agree) / LISTEN / OK. OK means "nothing found", not "sounds good".
Calibration (Nov 2026): the two clips the editor actually HEARD ("understanding", "things") come out FIX. Three v13 tails that edge_check called
clipped score as breath here (unconfirmed by ear). Known blind spots: a stray sound pulled in before a line (v14 iepcar~1), a missing one-vowel
word ("I spent": only LISTEN). LOOK at the picture of every flagged edge; run flub_check and edge_check too.

Usage: vpy join_check.py layout.json R1=a16.wav R3=b16.wav [--spec spec.json --root footage_dir] [--pics DIR] [--json out.json]
       [--only name,name] [--markers markers.json]
layout.json: {"bites":[{name,file,start,end,src_in,src_out,fi,fo_len}]}; --spec adds 5 picture frames around each cut."""
import sys, os, json, subprocess, tempfile
import numpy as np, soundfile as sf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from edge_check import _load, env, floor, HALLU, MODEL, check_edges
def _wav(x, sr):
    f = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name; sf.write(f, x, sr); return f
_C = {}
def heard(p, a, b):
    k = (p, round(a, 3), round(b, 3))
    if k not in _C:
        x, sr = _load(p); s = x[max(0, int(a * sr)):int(b * sr)]
        f = _wav(np.r_[s, np.zeros(int(.5 * sr))], sr)     # trailing silence: no context to finish a word from
        o = subprocess.run(["whisper-cli", "-m", MODEL, "-f", f, "-l", "en", "-nt"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
        os.unlink(f); _C[k] = [w for w in (t.strip(".,?!\"'-*[]()").lower() for t in o.split()) if w]
    return _C[k]
def dtw(p, a, b):
    """[(word, t_dtw)] on the continuous source"""
    x, sr = _load(p); f = _wav(x[max(0, int(a * sr)):int(b * sr)], sr); base = f[:-4]
    subprocess.run(["whisper-cli", "-m", MODEL, "-f", f, "-l", "en", "-nfa", "-dtw", "large.v3.turbo", "-ojf", "-of", base], capture_output=True, stdin=subprocess.DEVNULL)
    out = []
    try:
        for s in json.load(open(base + ".json"))["transcription"]:
            for t in s["tokens"]:
                if t["text"].startswith("[_") or t.get("t_dtw", -1) < 0: continue
                w = t["text"]
                if w.startswith(" ") or not out: out.append([w.strip(), a + t["t_dtw"] / 100])
                elif any(c.isalnum() for c in w): out[-1] = [out[-1][0] + w.strip(), a + t["t_dtw"] / 100]   # last piece of the word
    except Exception: pass
    for q in (f, base + ".json"):
        if os.path.exists(q): os.unlink(q)
    return [w for w in out if any(c.isalnum() for c in w[0])]
def smooth(p, a, b):   # 20 ms average, edge-padded (zero padding made every end of the window look 10-20 dB louder)
    e = env(p, a, b); return np.convolve(np.pad(e, (2, 1), "edge"), np.ones(4) / 4, "valid") if len(e) else e
def voiced(p, a, b):
    """share of 30 ms frames with a clear pitch (80-350 Hz): a breath is not a clipped word"""
    x, sr = _load(p); n = int(.03 * sr); k = []
    for i in range(int(a * sr), int(b * sr) - n, n // 2):
        f = x[i:i + n] - x[i:i + n].mean(); r0 = (f * f).sum() + 1e-12
        ac = np.correlate(f, f, "full")[n - 1:] / r0; k.append(ac[int(sr / 350):int(sr / 80)].max() > .5)
    return float(np.mean(k)) if k else 0.0
def valley(p, t, back, side):
    """deepest dip within `back` s before (side=-1) / after (+1) t that is >=6 dB under BOTH neighbours -> (time, dB) or None"""
    a, b = (t - back, t) if side < 0 else (t, t + back)
    e = smooth(p, a, b)
    if len(e) < 8: return None
    i = int(np.argmin(e[2:-2])) + 2
    if e[:i].max() - e[i] >= 6 and e[i + 1:].max() - e[i] >= 6: return a + i * .005, float(e[i])
    return None
def edges(b, wavs, ec):
    p = wavs[b["file"]]; a, z = b["src_in"], b["src_out"]; out = []
    sp = float(np.percentile(env(p, a, z), 80)); fl = floor(p, z); k = ec.get(b["name"], {})
    for side, t in (("in", a), ("out", z)):
        r = dict(name=b["name"], edge=side, t=round(b["start"] if side == "in" else b["end"], 2), src=round(t, 3), why=[]); score = 0
        r["fade"] = bool(b.get("fi")) if side == "in" else bool(b.get("fo") or b.get("fo_len"))
        near = smooth(p, t - .06, t + .06)[6:18]; r["dip"] = round(float(near.min()), 1); r["speech"] = round(sp, 1)   # quietest point within 30 ms of the cut
        hot = r["dip"] > sp - 5
        if hot: r["why"].append(f"no pause: her voice stays at {r['dip']:.0f} dB through the cut (speech {sp:.0f})"); score += .5
        w0 = heard(p, max(a, z - 2.5), z) if side == "out" else heard(p, a, min(z, a + 2.5))
        r["as_cut"] = " ".join(w0[-3:] if side == "out" else w0[:3]); ew = (w0[-1] if side == "out" else w0[0]) if w0 else ""
        d = dtw(p, t - 2.5, t + 2.0); prev = [w for w in d if w[1] <= t]; nxt = [w for w in d if w[1] > t]
        r["align"] = " ".join(f"{w}@{q - t:+.2f}" for w, q in prev[-2:] + nxt[:2])
        if side == "out" and nxt and ew and nxt[0][0].lower().strip(".,") == ew and nxt[0][1] - t > .12 and not (prev and prev[-1][0].lower().strip(".,") == ew):
            r["why"].append(f"mid-word: '{ew}' is timed {nxt[0][1] - t:.2f} s AFTER the cut"); score += 1.5
        if side == "in" and prev and ew and prev[-1][0].lower().strip(".,") == ew and t - prev[-1][1] > .04 and not (nxt and nxt[0][0].lower().strip(".,") == ew):
            r["why"].append(f"mid-word: '{ew}' is timed {t - prev[-1][1]:.2f} s BEFORE the cut"); score += 1.5
        ms = (k.get("out_tail_ms") if side == "out" else k.get("in_lead_ms")) or 0
        if k.get(side) == "EXTEND" and ms >= 70:
            after = smooth(p, z, z + .08) if side == "out" else smooth(p, a - .08, a)
            vo = voiced(p, z, z + min(.15, ms / 1000)) if side == "out" else voiced(p, a - min(.15, ms / 1000), a); r["tail_voiced"] = round(vo, 2)
            if len(after) and after.max() > sp - 14 and vo >= .3: r["why"].append(f"tail: {ms} ms of her voice on the cut-away side, up to {after.max():.0f} dB"); score += 1.5 if ms >= 90 and after.max() > sp - 4 else 1
            else: r["why"].append(f"soft tail/breath: {ms} ms past the cut"); score += .25
        v = valley(p, t, .2, 1 if side == "in" else -1)
        if v and .04 <= abs(t - v[0]) and hot:
            r["valley"] = round(v[0], 3); w1 = heard(p, max(a, z - 2.5), v[0]) if side == "out" else heard(p, v[0], min(z, a + 2.5))
            if w0 and w0 == w1: r["why"].append(f"spill?: the {abs(t - v[0]) * 1000:.0f} ms between the dip at {v[0]:.3f} and the cut adds no word (neighbouring word, or this word's last syllable)"); score += .5
        if score >= .5:
            ext = heard(p, max(a, z - 2.5), z + .25) if side == "out" else heard(p, a - .25, min(z, a + 2.5)); r["longer"] = " ".join(ext[-3:] if side == "out" else ext[:3])
            if ew and ext and ew not in (ext[-3:] if side == "out" else ext[:3]): r["why"].append(f"words: '{ew}' is heard differently with 0.25 s more ('{r['longer']}')"); score += .75
        r["score"] = score; r["verdict"] = "FIX" if score >= 1.5 else "LISTEN" if score >= .5 else "OK"; out.append(r)
    return out
def frames(spec, root, t, n=2, fps=24000 / 1001):
    import cv2
    seq = list(spec["sequences"].values())[0]; ims = []
    for k in range(-n, n + 1):
        tt = t + (k + .5) / fps; c = [b for b in seq["broll"] if b["start"] <= tt < b["end"] and b.get("enabled", True)]
        im = np.zeros((108, 192, 3), np.uint8)
        if c:
            b = max(c, key=lambda q: q["track"]); cap = cv2.VideoCapture(os.path.join(root, b["clip"])); sp = 2.5 if b.get("rt") and cap.get(cv2.CAP_PROP_FPS) < 30 else 1.0
            cap.set(cv2.CAP_PROP_POS_MSEC, (b["in"] + tt - b["start"]) * sp * 1000); ok, f = cap.read()
            if ok: im = cv2.resize(f, (192, 108))
        ims.append(im[:, :, ::-1])
    return ims
def picture(r, b, wavs, path, spec=None, root=None):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    p = wavs[b["file"]]; x, sr = _load(p); t = r["src"]; a, z = t - .7, t + .7
    fig, ax = plt.subplots(3 if spec else 2, 1, figsize=(11, 7.2 if spec else 5.4), gridspec_kw=dict(height_ratios=[2, 1.3, 1][:3 if spec else 2]))
    s = x[int(a * sr):int(z * sr)]; ax[0].specgram(s, NFFT=256, noverlap=224, Fs=sr, cmap="magma", vmin=-130, vmax=-50, xextent=(a, z)); ax[0].set_ylim(0, 6000)
    e = env(p, a, z); ax[1].plot(a + np.arange(len(e)) * .005, e, lw=1); ax[1].set_ylim(-70, -10); ax[1].set_xlim(a, z)
    for q in ax[:2]:
        q.axvline(t, color="cyan", lw=1.5); q.axvspan(*((a, t) if r["edge"] == "in" else (t, z)), color="white" if q is ax[0] else "gray", alpha=.18)
        if r.get("valley"): q.axvline(r["valley"], color="lime", ls="--", lw=1)
    for w, st in dtw(p, t - 2.5, t + 2.0):
        if a < st < z: ax[0].text(st, 5400, w, color="white", ha="center", fontsize=9); ax[0].axvline(st, color="white", lw=.4, ls=":")
    ax[0].set_title(f"{r['verdict']}  {int(r['t'] // 60)}:{r['t'] % 60:05.2f}  {r['name']} {r['edge'].upper()}  (gray = cut away)  " + " | ".join(r["why"])[:110], fontsize=8)
    if spec:
        ax[2].imshow(np.hstack(frames(spec, root, r["t"]))); ax[2].axis("off"); ax[2].set_title("picture: 2 frames before the cut | cut | after", fontsize=8)
    fig.tight_layout(); fig.savefig(path, dpi=75); plt.close(fig)
if __name__ == "__main__":
    A = sys.argv[1:]; opt = lambda k, d=None: A[A.index(k) + 1] if k in A else d
    L = json.load(open(A[0]))["bites"]; wavs = dict(q.split("=", 1) for q in A[1:] if "=" in q and not q.startswith("--"))
    if opt("--only"): L = [b for b in L if b["name"] in opt("--only").split(",")]
    ec = {r["name"]: r for r in check_edges(L, wavs)}; 
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex: R = [r for q in ex.map(lambda b: edges(b, wavs, ec), L) for r in q]
    B = {b["name"]: b for b in L}
    spec = json.load(open(opt("--spec"))) if opt("--spec") else None
    if opt("--pics"): os.makedirs(opt("--pics"), exist_ok=True)
    for r in R:
        if r["verdict"] != "OK":
            print(f"{r['verdict']:6} {int(r['t'] // 60)}:{r['t'] % 60:05.2f} {r['name']:11}{r['edge']:4} cut='{r.get('as_cut', '')}' longer='{r.get('longer', '')}' [{r.get('align', '')}] fade={r['fade']} :: " + "; ".join(r["why"]))
            if opt("--pics"): picture(r, B[r["name"]], wavs, os.path.join(opt("--pics"), f"{r['verdict']}_{r['t']:06.2f}_{r['name']}_{r['edge']}.png"), spec, opt("--root", "."))
    print({v: sum(r["verdict"] == v for r in R) for v in ("FIX", "LISTEN", "OK")}, "of", len(R), "edges (OK = nothing found, not 'sounds good')")
    if opt("--json"): json.dump(R, open(opt("--json"), "w"), indent=1)
    if opt("--markers"): json.dump([dict(time_seconds=r["t"], name=r["verdict"] + " " + r["name"] + " " + r["edge"], comments="; ".join(r["why"]), color=1 if r["verdict"] == "FIX" else 4) for r in R if r["verdict"] != "OK"], open(opt("--markers"), "w"), indent=1)
