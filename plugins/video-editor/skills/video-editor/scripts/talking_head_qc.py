#!/usr/bin/env python3
"""Talking-head QC on a finished render: finds what a viewer hears that a clean transcript hides.

Whisper's normal output is what the speaker MEANT: it drops doubled words, restarts and false starts, and on a whole file
it can silently skip a stretch. This script:

  1. transcribes VERBATIM in 25 s chunks (5 s overlap, no carried context, a disfluent prompt, DTW word times)
  2. repeats: doubled words, repeated 2-4 word phrases within ~6 s, sentence restarts
  3. extra words the verbatim pass hears that a clean pass (--clean JSON, whisper-cli -ojf -dtw) does not
  4. speech with no words: speech-level audio (>= --speech-db) that no word covers
  5. pauses: gaps between words >= --pause s (dead-silent ones marked)
  6. every visible cut + any --edits times: the words either side, the quiet at the cut, movement after the last word, eyes
     dropping (a blink or a look down at the end of a take), and a contact sheet (t-0.6 / t-0.15 / t+0.15 per row)

The eye check uses Apple Vision (Mac with the Xcode command line tools); anywhere else it is skipped and says so.
burst_check.py is the quick pass (~30 s); this is the slow one with pictures. Both flag places to look, not proven faults.

Usage:
  vpy talking_head_qc.py RENDER.mp4 --out DIR [--start 7.5] [--end 129.67]
        [--clean clean_dtw.json] [--edits 63.4,106.3] [--skip 54-63:card] [--lang en] [--no-eyes]
Writes DIR/<name>_qc.json, DIR/<name>_qc.md, DIR/<name>_edits.jpg
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
import numpy as np

MODEL = os.environ.get("WHISPER_MODEL") or next((p for p in (
    os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin"),
    os.path.expanduser("~/whisper.cpp/models/ggml-large-v3-turbo.bin")) if os.path.exists(p)), "")
PROMPT = "Um, uh, so, so the, the, I- I mean, we we, and and, that's, that's how."
F = 1001 / 24000      # one frame in seconds; main() sets it from the file
LANG = "en"


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path):
    """(fps, width, height) as displayed, or exit"""
    r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=avg_frame_rate,width,height:stream_side_data=rotation", "-of", "json", path])
    st = json.loads(r.stdout or "{}").get("streams") or sys.exit(f"no picture in {path}")
    n, _, d = st[0]["avg_frame_rate"].partition("/")
    w, h = st[0]["width"], st[0]["height"]
    if any(abs(int(x.get("rotation", 0))) == 90 for x in st[0].get("side_data_list", [])): w, h = h, w
    return float(n) / float(d or 1), w, h


def fit(w, h, long_side):
    """frame size scaled to long_side, even numbers"""
    k = long_side / max(w, h)
    return int(round(w * k / 2)) * 2, int(round(h * k / 2)) * 2


def load_wav(path):
    a = np.frombuffer(open(path, "rb").read()[44:], np.int16).astype(np.float32) / 32768
    return a


def env_db(a, hop=160):
    n = len(a) // hop * hop
    return 10 * np.log10((a[:n].reshape(-1, hop) ** 2).mean(1) + 1e-12)  # 10 ms frames at 16k


def words_from_json(path, offset=0.0):
    """whisper -ojf output -> [(start, end, text)] using DTW token times when present."""
    J = json.load(open(path))
    out = []
    for seg in J.get("transcription", []):
        cur = None
        for t in seg.get("tokens", []):
            txt = t.get("text", "")
            if txt.startswith("[_") or txt.startswith("<|"):
                continue
            tt = t.get("t_dtw", -1)
            st = (tt / 100.0) if tt is not None and tt >= 0 else t["offsets"]["from"] / 1000.0
            en = t["offsets"]["to"] / 1000.0
            if txt.startswith(" ") or cur is None:
                if cur:
                    out.append(cur)
                cur = [st + offset, max(st, en) + offset, txt.strip()]
            else:
                cur[2] += txt
                cur[1] = max(cur[1], en + offset)
        if cur:
            out.append(cur)
    # end of a word = start of next word if earlier (DTW gives starts; offsets can run long)
    out = [w for w in out if re.search(r"\w", w[2])]
    for i in range(len(out) - 1):
        out[i][1] = min(out[i][1], out[i + 1][0]) if out[i][1] > out[i + 1][0] else out[i][1]
    return [tuple(w) for w in out]


def norm(w):
    return re.sub(r"[^\w']", "", w.lower().replace("’", "'"))


def verbatim(wav16, start, end, tmp, chunk=25.0, overlap=5.0):
    words = []
    t = start
    k = 0
    while t < end - 0.5:
        c_end = min(end, t + chunk)
        cw = os.path.join(tmp, f"c{k}.wav")
        sh(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-t", f"{c_end - t:.3f}", "-i", wav16,
            "-c:a", "pcm_s16le", cw])
        base = os.path.join(tmp, f"c{k}")
        sh(["whisper-cli", "-m", MODEL, "-f", cw, "-l", LANG, "-mc", "0", "--prompt", PROMPT,
            "-ojf", "-dtw", "large.v3.turbo", "-nfa", "-of", base])
        cw_words = words_from_json(base + ".json", t) if os.path.exists(base + ".json") else []
        # keep core region: drop words in the overlap that the previous chunk owns
        lo = t + (overlap / 2 if k else 0)
        hi = c_end - (overlap / 2 if c_end < end else -1)
        words += [w for w in cw_words if lo <= w[0] < hi]
        t = c_end - overlap if c_end < end else end
        k += 1
    words.sort()
    return words


def find_repeats(W):
    out = []
    N = [norm(w[2]) for w in W]
    for i in range(len(W) - 1):
        if N[i] and N[i] == N[i + 1] and W[i + 1][0] - W[i][0] < 2.0:
            punct = bool(re.search(r"[,.?!:;]$", W[i][2]))
            out.append({"t": W[i][0], "kind": "doubled word", "sev": "LOW" if punct else "HIGH",
                        "text": f"{W[i][2]} {W[i+1][2]}"})
    for n in (4, 3, 2):
        for i in range(len(W) - n):
            g = N[i:i + n]
            if not all(g):
                continue
            for j in range(i + 1, min(len(W) - n + 1, i + n + 4)):
                if N[j:j + n] == g and W[j][0] - W[i][0] < 6.0:
                    if any(abs(o["t"] - W[i][0]) < 1.0 for o in out):
                        break
                    adj = j - i <= n + 1 and not re.search(r"[.?!]$", W[i + n - 1][2])
                    out.append({"t": W[i][0], "kind": "repeated phrase", "sev": "HIGH" if adj else "LOW",
                                "text": " ".join(w[2] for w in W[i:j + n])})
                    break
    return sorted(out, key=lambda o: o["t"])


def extra_words(V, C, start, end):
    """words in verbatim V not matched in clean C (difflib on normalized tokens)."""
    import difflib
    C = [w for w in C if start <= w[0] <= end]
    a = [norm(w[2]) for w in C]
    b = [norm(w[2]) for w in V]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("insert", "replace") and j2 > j1:
            txt = " ".join(w[2] for w in V[j1:j2])
            base = " ".join(w[2] for w in C[i1:i2])
            if op == "replace" and len(txt.split()) <= len(base.split()):
                continue  # spelling variants (10 / ten)
            out.append({"t": V[j1][0], "kind": "extra words (clean pass dropped them)", "text": txt,
                        "clean": base, "sev": "MED"})
        if op in ("delete", "replace") and i2 > i1 and (op == "delete" or (i2 - i1) > (j2 - j1)):
            out.append({"t": C[i1][0], "kind": "words only the clean pass heard (unclear speech?)",
                        "text": " ".join(w[2] for w in C[i1:i2]), "sev": "MED"})
    return out


def untranscribed(e, W, start, end, speech_db, skips):
    cov = np.zeros(len(e), bool)
    for w in W:
        cov[max(0, int(w[0] * 100) - 15):int(w[1] * 100) + 20] = True
    sp = e > speech_db
    un = sp & ~cov
    out = []
    i = int(start * 100)
    stop = min(len(e), int(end * 100))
    while i < stop:
        if un[i]:
            j = i
            while j < stop and (un[j] or un[j:j + 10].any()):
                j += 1
            dur = (j - i) / 100
            t = i / 100
            if dur >= 0.35 and not any(a <= t <= b for a, b, _ in skips):
                out.append({"t": round(t, 2), "kind": "speech with no words", "dur": round(dur, 2),
                            "sev": "HIGH" if dur >= 0.5 else "MED"})
            i = j
        else:
            i += 1
    return out


def pauses(W, e, start, end, min_pause):
    out = []
    for a, b in zip(W, W[1:]):
        g = b[0] - a[1]
        mid = not re.search(r"[.?!:]$", a[2])
        if (g >= min_pause or (mid and g >= 0.6)) and start <= a[1] <= end:
            seg = e[int(a[1] * 100) + 10:int(b[0] * 100) - 5]
            dead = bool(len(seg)) and float(np.median(seg)) < -45
            voiced = float((seg > -32).sum()) / 100 if len(seg) else 0.0
            mid = not re.search(r"[.?!:]$", a[2])
            sev = "HIGH" if voiced >= 0.25 or (mid and g >= 0.8) else ("MED" if mid or g >= 1.2 else "LOW")
            kind = "pause with speech inside (hidden repeat?)" if voiced >= 0.25 else (
                "mid-sentence pause" if mid else "pause")
            out.append({"t": round(a[1], 2), "kind": kind, "dur": round(g, 2), "dead": dead, "sev": sev,
                        "text": f"{a[2]} ... {b[2]}"})
    return out


def visible_cuts(mp4, start, end, size):
    W_, H_ = fit(*size, 160)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", mp4,
                          "-vf", f"scale={W_}:{H_},format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8)
    fr = fr[:len(fr) // (W_ * H_) * W_ * H_].reshape(-1, H_, W_)
    d = np.array([np.abs(fr[i + 1].astype(np.int16) - fr[i]).mean() for i in range(len(fr) - 1)])
    med = max(1.0, float(np.median(d))) if len(d) else 1.0
    idx = [i for i in range(len(d)) if d[i] > 8 * med and d[i] > 15]
    global MOTION
    MOTION = (start, d, med)
    cuts = []
    for i in idx:
        t = start + (i + 1) * F
        if not cuts or t - cuts[-1] > 0.3:
            cuts.append(t)
    return cuts


_EYES = {}


def head_pose():
    """path of the compiled Apple Vision helper, or None (not a Mac, no Swift compiler)"""
    if "exe" not in _EYES:
        exe = None
        if sys.platform == "darwin" and shutil.which("swiftc"):
            src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "head_pose.swift")
            d = os.path.expanduser("~/Library/Caches/talking_head_qc"); os.makedirs(d, exist_ok=True)
            exe = os.path.join(d, "head_pose")
            if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
                r = sh(["swiftc", "-O", src, "-o", exe])
                if r.returncode: exe = None
        _EYES["exe"] = exe
        if not exe: print("eye check skipped (needs a Mac with the Xcode command line tools): look at the contact sheet", file=sys.stderr)
    return _EYES["exe"]


def eyes_at_cut(mp4, t, size):
    """(eye openness just before the cut) / (median of the 1.5 s before). Under 0.82 = eyes dropping: a blink or a look down.
    Calibrated on one speaker: 3 of 9 cuts fell under 0.82, exactly the 3 the editor had called odd."""
    exe = head_pose()
    if not exe: return None
    w, h = fit(*size, 960)
    s = max(0, t - 1.6)
    if t - s < 0.7: return None
    with tempfile.NamedTemporaryFile(suffix=".raw") as f:
        sh(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{s:.3f}", "-t", f"{t - s - 0.04:.3f}", "-i", mp4, "-an",
            "-vf", f"fps=10,scale={w}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", f.name])
        n = os.path.getsize(f.name) // (w * h)
        if n < 6:
            return None
        out = sh([exe, str(w), str(h), str(n), f.name]).stdout
    ey = [float(l.split()[3]) for l in out.splitlines()]
    ey = [x for x in ey if x > 0]
    return round(ey[-1] / float(np.median(ey)), 2) if len(ey) >= 6 else None


def around(W, t):
    before = [w for w in W if w[0] < t][-3:]
    after = [w for w in W if w[0] >= t][:3]
    gap_b = t - before[-1][1] if before else None
    gap_a = after[0][0] - t if after else None
    return " ".join(w[2] for w in before) + " | " + " ".join(w[2] for w in after), gap_b, gap_a


def sheet(mp4, times, path, size):
    import cv2
    w, h = fit(*size, 320)
    rows = []
    for t in times:
        tiles = []
        for dt in (-0.6, -0.15, 0.15):
            b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t + dt):.3f}", "-i", mp4, "-frames:v", "1",
                                "-vf", f"scale={w}:{h}", "-f", "image2pipe", "-vcodec", "png", "-"],
                               capture_output=True).stdout
            img = cv2.imdecode(np.frombuffer(b, np.uint8), 1) if b else None
            if img is None: img = np.zeros((h, w, 3), np.uint8)
            cv2.putText(img, f"{t + dt:.2f}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            tiles.append(img)
        rows.append(np.hstack(tiles))
    top = max(1, 60000 // h)      # a JPEG can't be taller than 65535 px
    for k in range(0, len(rows), top):
        p = path if k == 0 else path.replace(".jpg", f"_{k // top + 1}.jpg")
        cv2.imwrite(p, np.vstack(rows[k:k + top]), [cv2.IMWRITE_JPEG_QUALITY, 80])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("render")
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--clean", help="clean whisper DTW json of the same render (for extra-word diff)")
    ap.add_argument("--edits", default="", help="extra edit times (comma list) e.g. audio-only pause cuts")
    ap.add_argument("--skip", default="", help="ranges to ignore for speech-with-no-words, a-b:label,...")
    ap.add_argument("--speech-db", type=float, default=-32)
    ap.add_argument("--pause", type=float, default=0.85)
    ap.add_argument("--lang", default="en"); ap.add_argument("--no-eyes", action="store_true")
    ap.add_argument("--reuse", action="store_true", help="reuse DIR/<name>_verbatim.json")
    a = ap.parse_args()
    if not shutil.which("whisper-cli") or not MODEL:
        sys.exit("whisper-cli or its model is missing: run the editor-setup skill, or set WHISPER_MODEL")
    global F, LANG
    fps, *size = probe(a.render); F, LANG = 1 / fps, a.lang
    os.makedirs(a.out, exist_ok=True)
    name = os.path.splitext(os.path.basename(a.render))[0]
    tmp = tempfile.mkdtemp(prefix="thqc_")
    wav = os.path.join(tmp, "a.wav")
    sh(["ffmpeg", "-v", "error", "-y", "-i", a.render, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav])
    if not os.path.exists(wav): sys.exit("this file has no audio")
    audio = load_wav(wav)
    dur = len(audio) / 16000
    end = min(a.end or dur, dur)
    e = env_db(audio)
    skips = []
    for s in filter(None, a.skip.split(",")):
        r, _, lab = s.partition(":")
        x, y = r.split("-")
        skips.append((float(x), float(y), lab))
    vj = os.path.join(a.out, f"{name}_verbatim.json")
    if a.reuse and os.path.exists(vj):
        V = [tuple(w) for w in json.load(open(vj))]
    else:
        V = verbatim(wav, max(0, a.start - 0.5), end, tmp)
        json.dump(V, open(vj, "w"))
    C = words_from_json(a.clean) if a.clean else []
    flags = []
    flags += find_repeats(V)
    if C:
        flags += extra_words(V, C, a.start, end)
    flags += untranscribed(e, V + C, a.start, end, a.speech_db, skips)
    flags += pauses(V, e, a.start, end, a.pause)
    cuts = visible_cuts(a.render, a.start, end, size)
    extra = [float(x) for x in a.edits.split(",") if x.strip()]
    edits = []
    for t, src in [(c, "visible cut") for c in cuts] + [(x, "listed edit") for x in extra]:
        ctx, gb, ga = around(V, t)
        edits.append({"t": round(t, 2), "kind": src, "words": ctx,
                      "gap_before": None if gb is None else round(gb, 2),
                      "gap_after": None if ga is None else round(ga, 2)})
    edits.sort(key=lambda x: x["t"])
    for k, x in enumerate(edits):
        i0 = int(x["t"] * 100)
        pre, post = e[max(0, i0 - 6):i0], e[i0:i0 + 6]
        quiet = e < a.speech_db - 6
        l = i0
        while l > 0 and quiet[l - 1] and i0 - l < 200: l -= 1
        r = i0
        while r < len(e) and quiet[r] and r - i0 < 200: r += 1
        x["silence_at_cut"] = round((r - l) / 100, 2)
        notes = []
        if len(pre) and len(post) and pre.max() > a.speech_db and post.max() > a.speech_db:
            notes.append("cut inside speech")
        elif x["silence_at_cut"] < 0.15:
            notes.append("tight cut")
        nxt = [y["t"] for y in edits[k + 1:] if y["t"] - x["t"] > 0.05]
        if nxt and nxt[0] - x["t"] < 1.0:
            notes.append(f"flash shot {nxt[0] - x['t']:.2f} s")
        # take-end check: picture keeps running after the last word, with more movement than usual
        before = [w for w in V if w[1] <= x["t"] + 0.05]
        tail = x["t"] - before[-1][1] if before else 0
        s0, d, med = MOTION
        j1 = int((x["t"] - s0) / F) - 2
        j0 = j1 - 12
        mv = float(np.mean(d[max(0, j0):max(1, j1)]) / med) if j1 > 0 else 0
        x["tail"] = round(tail, 2); x["tail_motion"] = round(mv, 2)
        if tail >= 0.3 and mv >= 1.8:
            notes.append(f"moves after last word ({tail:.2f} s tail, motion x{mv:.1f}): look-away/take end?")
        x["eyes"] = None if a.no_eyes else eyes_at_cut(a.render, x["t"], size)
        if x["eyes"] is not None and x["eyes"] < 0.82:
            notes.append(f"eyes dropping at cut ({x['eyes']}): look-down/take end?")
        x["notes"] = notes
        if notes:
            flags.append({"t": x["t"], "kind": "edit: " + ", ".join(notes), "sev": "HIGH", "text": x["words"]})
    sheet(a.render, [x["t"] for x in edits], os.path.join(a.out, f"{name}_edits.jpg"), size)
    flags.sort(key=lambda x: x["t"])
    json.dump({"render": a.render, "flags": flags, "edits": edits}, open(os.path.join(a.out, f"{name}_qc.json"), "w"), indent=1)
    mm = lambda t: f"{int(t // 60)}:{t % 60:05.2f}"
    L = [f"# {name} QC", ""]
    for sev in ("HIGH", "MED", "LOW"):
      L += ["", f"## {sev}"]
      for f in [f for f in flags if f.get("sev", "MED") == sev]:
        L.append(f"- {mm(f['t'])} {f['kind']}: {f.get('text', '')} {('(' + str(f['dur']) + ' s' + (', dead' if f.get('dead') else '') + ')') if 'dur' in f else ''}")
    L += ["", "## Edits (row order = contact sheet rows)"]
    for x in edits:
        L.append(f"- {mm(x['t'])} {x['kind']}: {x['words']}  (silence at cut {x['silence_at_cut']} s) {' '.join(x['notes'])}")
    open(os.path.join(a.out, f"{name}_qc.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
