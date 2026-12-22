#!/usr/bin/env python3
"""What did every dialogue cut throw away? For each audio join, go back to the full recording and check the part that was removed.

Every other checker listens to what is LEFT, so none can hear a word whose first letters went out with a pause ("...ould
start") or a restart that stayed in. This takes the piece between one clip's out and the next clip's in and reports:
  speech   seconds of speech-level sound inside the removed piece; when there is any, whisper writes out what was REMOVED
           and the line with it put back (CONTEXT). Read those: a cough or a dropped restart is fine, half a word is not.
  edge     the level right at the out and at the in. A cut in quiet sits well under the speech line; EDGE marks one that doesn't.
~40 s for ~250 joins. Run it after every pause-tightening pass.

usage: vpy join_loss_check.py PROJECT.prproj --sequence NAME [options]     (the saved project file; never talks to Premiere)
       vpy join_loss_check.py SEQ.xml [--sequence NAME] [options]          (FCP7 XML: Premiere, Resolve)
       vpy join_loss_check.py --list CLIPS.json [options]                  ([{"file","in","out","start"}] in play order, seconds)
options:
  --dialogue REGEX   which source files are dialogue (default: every audio clip with a source file, so set it when there is music)
  --track N          only this audio track
  --recording TPL    check against another file, e.g. "/audio/{stem}_enhanced.wav" ({stem} = the clip's file name without its
                     extension; it must run on the same clock as the clip's own file)
  --speech-db X      what counts as speech; default is worked out per recording (printed as "speech line")
  --longest 28       removed pieces longer than this many seconds are a jump to another answer: edges only
  --out DIR          keep the audio snippets and joins.json here;  --no-whisper;  --lang en;  --flagged (print only those)
Run it on the sequence that holds the dialogue clips, not on one that nests it."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, wave
from concurrent.futures import ThreadPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flub_check import WHISPER_MODEL, parse_fcp7, parse_prproj

SR = 16000


def load(key):
    path, chan = key
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-af", f"pan=mono|c0=c{chan}", "-ar", str(SR), "-f", "s16le", "-"],
                       capture_output=True)
    if not r.stdout: sys.exit(f"no audio from {path} (channel {chan + 1}): {r.stderr.decode(errors='replace').strip()[-200:]}")
    return np.frombuffer(r.stdout, np.int16)


def db(x):
    return 10 * np.log10((x.astype(float) ** 2).mean() / 32768 ** 2 + 1e-10) if len(x) else -100.0


def frames(x):
    n = len(x) // 160
    return 10 * np.log10((x[:n * 160].astype(np.float32).reshape(n, 160) ** 2).mean(1) / 32768 ** 2 + 1e-10)


def speech_line(x):
    """10 ms level that separates speech from room, for one recording"""
    e = frames(x); return float(max(np.percentile(e, 10) + 10, np.percentile(e, 95) - 23))


def edge(x, a, b):
    """loudest 10 ms between a and b seconds"""
    return max(db(x[max(0, int(t * SR)):max(0, int((t + .01) * SR))]) for t in np.arange(a, b - .005, .01))


def read_clips(a):
    if a.list:
        return [dict(path=c["file"], src_in=float(c["in"]), src_out=float(c["out"]), start=float(c.get("start", 0)), chan=int(c.get("chan", 0)),
                     track=1) for c in json.load(open(a.list, encoding="utf8"))]
    if a.timeline.lower().endswith(".prproj"):
        if not a.sequence: sys.exit("give --sequence NAME (flub_check.py PROJECT.prproj --list prints the names)")
        items = parse_prproj(a.timeline, a.sequence)
    else: items = parse_fcp7(a.timeline, a.sequence)
    keep = re.compile(a.dialogue or "."); out, seen, fast = [], set(), 0
    for i in sorted(items, key=lambda i: (i.track, i.start)):
        if i.kind != "a" or i.disabled or i.muted or not i.path or (a.track and i.track != a.track): continue
        if (i.vol_db is not None and i.vol_db <= -40) or not keep.search(os.path.basename(i.path)): continue
        if abs((i.speed or 1) - 1) > .001: fast += 1; continue
        k = (i.path, round(i.start, 3), round(i.src_in, 3))      # the two sides of one clip on A1/A2 are one line
        if k in seen: continue
        seen.add(k); out.append(i)
    if fast: print(f"note: {fast} speed-changed clip(s) skipped")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("timeline", nargs="?"); ap.add_argument("--sequence"); ap.add_argument("--list"); ap.add_argument("--dialogue")
    ap.add_argument("--track", type=int); ap.add_argument("--recording"); ap.add_argument("--speech-db", type=float)
    ap.add_argument("--longest", type=float, default=28.0); ap.add_argument("--out"); ap.add_argument("--lang", default="en")
    ap.add_argument("--no-whisper", action="store_true"); ap.add_argument("--flagged", action="store_true")
    a = ap.parse_args()
    if not a.timeline and not a.list: ap.error("give a .prproj, an FCP7 .xml, or --list")
    clips = read_clips(a)
    for c in clips:
        p = c["path"]
        c["rec"] = (a.recording.replace("{stem}", os.path.splitext(os.path.basename(p))[0]), 0) if a.recording else (p, c["chan"] or 0)
    J = []
    for p, n in zip(clips, clips[1:]):
        if p["track"] != n["track"]: continue
        if p["rec"] == n["rec"] and abs(n["src_in"] - p["src_out"]) < .03: continue      # a through edit: nothing removed
        J.append((p, n))
    if not J: sys.exit(f"{len(clips)} dialogue clips, no joins to check")
    keys = sorted({c["rec"] for j in J for c in j})
    gone = [k[0] for k in keys if not os.path.exists(k[0])]
    if gone: sys.exit("missing recordings:\n  " + "\n  ".join(gone))
    with ThreadPoolExecutor(4) as ex: X = dict(zip(keys, ex.map(load, keys)))
    line = {k: a.speech_db if a.speech_db is not None else speech_line(X[k]) for k in keys}
    for k in keys: print(f"{os.path.basename(k[0])} ch{k[1] + 1}: speech line {line[k]:.0f} dB")
    out_dir = a.out or tempfile.mkdtemp(prefix="joinloss_"); os.makedirs(out_dir, exist_ok=True)
    rows, wavs = [], []
    for ix, (p, n) in enumerate(J):
        A, B, o, i = X[p["rec"]], X[n["rec"]], p["src_out"], n["src_in"]
        same = p["rec"] == n["rec"]; cut = i - o if same and i > o else None
        r = dict(t=round(n["start"], 3), track=p["track"], out_clip=os.path.basename(p["path"]), in_clip=os.path.basename(n["path"]), out=round(o, 3),
                 **{"in": round(i, 3)}, removed=None if cut is None else round(cut, 2), speech=0.0,
                 out_db=round(edge(A, o - .03, o + .01)), in_db=round(edge(B, i - .01, i + .03)))
        r["edge"] = r["out_db"] > line[p["rec"]] - 4 or r["in_db"] > line[n["rec"]] - 4
        if cut and cut <= a.longest:
            r["speech"] = round(float((frames(A[int(o * SR):int(i * SR)]) > line[p["rec"]]).sum() / 100), 2)
            if r["speech"] >= .05 and not a.no_whisper:
                for tag, s, e in (("removed", o, i), ("context", max(0, o - 2.5), i + 2.5)):
                    f = os.path.join(out_dir, f"j{ix:04d}_{tag}.wav")
                    with wave.open(f, "wb") as w:
                        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
                        w.writeframes(np.concatenate([np.zeros(6400, np.int16), A[int(s * SR):int(e * SR)], np.zeros(12800, np.int16)]).tobytes())
                    wavs.append(f); r[tag + "_wav"] = f
        elif cut: r["jump"] = True
        rows.append(r)
    if wavs:
        if not shutil.which("whisper-cli") or not WHISPER_MODEL: sys.exit("whisper-cli or its model is missing: run the editor-setup skill, or use --no-whisper")
        def wh(l):
            for k in range(0, len(l), 100):
                q = subprocess.run(["whisper-cli", "-m", WHISPER_MODEL, "-l", a.lang, "-mc", "0", "-otxt", "-np", *l[k:k + 100]], capture_output=True, text=True)
                if q.returncode: raise SystemExit("whisper-cli failed: " + q.stderr.strip()[-300:])
        with ThreadPoolExecutor(2) as ex: list(ex.map(wh, [w for w in (wavs[0::2], wavs[1::2]) if w]))
    rd = lambda f: " ".join(open(f + ".txt", encoding="utf8").read().split()) if f and os.path.exists(f + ".txt") else ""
    hit = 0
    for r in rows:
        r["removed_text"], r["context_text"] = rd(r.pop("removed_wav", None)), rd(r.pop("context_wav", None))
        flag = [k for k, v in (("SPEECH", r["speech"] >= .05), ("EDGE", r["edge"])) if v]; hit += bool(flag)
        if a.flagged and not flag: continue
        what = f"removed {r['removed']:.2f} s, speech {r['speech']:.2f} s" if r["removed"] is not None and not r.get("jump") else \
               "jump to another part" if r["out_clip"] == r["in_clip"] else "other recording"
        print(f"{int(r['t'] // 60)}:{r['t'] % 60:05.2f} A{r['track']} {r['out_clip']} {r['out']:.2f} > {r['in']:.2f}  {what}  edge {r['out_db']}/{r['in_db']} dB  {' '.join(flag)}")
        if r["speech"] >= .05: print(f"      REMOVED: {r['removed_text'][:420]}\n      CONTEXT: {r['context_text'][:420]}")
    json.dump(rows, open(os.path.join(out_dir, "joins.json"), "w"), indent=0)
    print(f"{len(rows)} joins, {hit} to read" + (f"; details in {out_dir}" if a.out else ""))
    if not a.out: shutil.rmtree(out_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
