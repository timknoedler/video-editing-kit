#!/usr/bin/env python3
"""Audio flub checker for dialogue edits, offline (never talks to Premiere; reads the saved .prproj or an FCP7 XML).
Run before every hand-off to the editor. Checks every dialogue clip of one sequence for:
  1 cut-in-word   clip edge sits in speech energy, or a speech burst runs on within ~60 ms past the out / before the in
  2 stray syllable / false start / breath / doubled word across a cut / off-script (whisper + edge energy)
  4 also: both channels of one recording at once (both lavs = 'echo'), a line louder on the other person's lav
  3 mouth-moves-no-audio   interview camera on top where no dialogue clip plays and the lips move
                  (Apple Vision lip landmarks; Swift helper compiled once into ~/Library/Caches/flub_check)
  4 double-lav / overlap   two dialogue clips (or camera audio + lav) playing at once
  5 level-jump    > 3 dB speech-level jump between consecutive clips of one speaker (source RMS + clip Volume)
  6 gap           every gap between dialogue clips (< 0.08 s maybe clipped, > 0.9 s maybe draggy), info
Usage:
  vpy flub_check.py PROJECT.prproj --sequence NAME [--json out.json] [options]
  vpy flub_check.py SEQ.xml [--json out.json]                    (FCP7 XML export; first sequence unless --sequence)
  vpy flub_check.py PROJECT.prproj --list                        (sequence names)
  vpy flub_check.py --clip WAV IN OUT [--clip WAV IN OUT ...]    (spot-check source ranges as consecutive clips)
Options: --dialogue REGEX (dialogue sources, default '(?i)lav|interview|dialog|_vo\\b'), --camera REGEX (interview
  picture, default matches 'interview': set it per job), --overlay REGEX (upper-track media
  that doesn't hide the picture), --script FILE (expected words), --no-whisper, --no-video, --checks 1,2,3,4,5,6.
Speaker = the word before 'Lav' in the file name (AnnaLav -> Anna), else the file stem. Clips at <= -40 dB
Volume count as muted. Severity: fix HIGH, listen to MEDIUM, LOW/info are notes.
The .prproj is only read (gunzip into memory). Media must be online at the paths the project stores."""
import argparse, gzip, json, os, re, shutil, subprocess, sys, tempfile, urllib.parse
import xml.etree.ElementTree as ET
import numpy as np

TICKS = 254016000000
SR = 16000
HOP, WIN = 0.010, 0.030          # energy map: 30 ms RMS every 10 ms
WHISPER_MODEL = os.environ.get("WHISPER_MODEL") or next((p for p in (
    os.path.expanduser("~/Library/Application Support/whisper.cpp/models/ggml-large-v3-turbo.bin"),
    os.path.expanduser("~/whisper.cpp/models/ggml-large-v3-turbo.bin")) if os.path.exists(p)), "")


# ----------------------------------------------------------------------------------------------- project parsing
class Item(dict):
    __getattr__ = dict.get


def _prproj_root(path):
    with open(path, "rb") as f:
        head = f.read(2)
    data = gzip.open(path).read() if head == b"\x1f\x8b" else open(path, "rb").read()
    return ET.fromstring(data)


def prproj_sequences(root):
    return [s.findtext("Name") for s in root.findall("Sequence")]


def parse_prproj(path, seq_name):
    root = _prproj_root(path)
    byid, byuid = {}, {}
    for ch in root:
        if ch.get("ObjectID"): byid[ch.get("ObjectID")] = ch
        if ch.get("ObjectUID"): byuid[ch.get("ObjectUID")] = ch
    seqs = [s for s in root.findall("Sequence") if s.findtext("Name") == seq_name]
    if not seqs:
        sys.exit(f"sequence {seq_name!r} not found; have: {prproj_sequences(root)}")
    seq = seqs[0]
    ref = lambda e: (byid.get(e.get("ObjectRef")) if e.get("ObjectRef") else byuid.get(e.get("ObjectURef"))) if e is not None else None
    items = []
    for tg in seq.findall("./TrackGroups/TrackGroup"):
        g = ref(tg.find("Second"))
        if g is None or g.tag not in ("VideoTrackGroup", "AudioTrackGroup"): continue
        kind = "v" if g.tag.startswith("Video") else "a"
        for tr in g.findall("./TrackGroup/Tracks/Track"):
            t = ref(tr); ti = int(tr.get("Index")) + 1
            if t is None: continue
            muted = (t.findtext(".//IsMuted") == "true")
            for tir in t.findall("./ClipTrack/ClipItems/TrackItems/TrackItem"):
                it = ref(tir)
                if it is None: continue
                cti = it.find("ClipTrackItem")
                st, en = int(cti.findtext("./TrackItem/Start") or 0), int(cti.findtext("./TrackItem/End") or 0)
                disabled = (it.findtext(".//ClipTrackItem/Disabled") == "true") or (cti.findtext("Disabled") == "true")
                sc = ref(cti.find("SubClip"))
                if sc is None: continue
                clip = ref(sc.find("Clip"))
                if clip is None: continue
                c = clip.find("Clip")
                speed = float(c.findtext("PlaybackSpeed") or 1)
                cin = int(c.findtext("InPoint") or 0)
                src = ref(c.find("Source"))
                media = None
                if src is not None:
                    ms = src.find("MediaSource")
                    if ms is not None: media = ref(ms.find("Media"))
                path = None
                if media is not None:
                    path = media.findtext("ActualMediaFilePath") or media.findtext("FilePath")
                chan = 0
                for sci in clip.findall("./SecondaryContents/SecondaryContentItem"):
                    s2 = ref(sci)
                    if s2 is not None and s2.findtext("ChannelIndex"): chan = int(s2.findtext("ChannelIndex")); break
                vol = None
                if kind == "a":
                    comps = ref(cti.find("./ComponentOwner/Components"))
                    if comps is not None:
                        for cr in comps.findall(".//Component"):
                            comp = ref(cr)
                            if comp is None or "Volume" not in (comp.findtext("FilterMatchName") or ""): continue
                            for pr in comp.findall(".//Param"):
                                p = ref(pr)
                                if p is not None and p.findtext("Name") == "Level":
                                    v = float(p.findtext("CurrentValue") or 0.1778)
                                    kf = p.findtext("Keyframes")
                                    if kf and p.findtext("IsTimeVarying") != "false":   # body level of a faded clip (Premiere often omits IsTimeVarying)
                                        v = max(float(k.split(",")[1]) for k in kf.split(";") if k.count(",") > 1)
                                    # Premiere's internal Level: 1.0 = +15 dB real (playbook section 5)
                                    vol = 20 * np.log10(max(v, 1e-6)) + 15
                dur = (en - st) / TICKS
                items.append(Item(kind=kind, track=ti, start=st / TICKS, end=en / TICKS, path=path,
                                  src_in=cin / TICKS, src_out=cin / TICKS + dur * abs(speed), speed=speed,
                                  name=sc.findtext("Name") or (os.path.basename(path) if path else ""),
                                  chan=chan, vol_db=vol, disabled=disabled, muted=muted))
    return items


def parse_fcp7(path, seq_name=None):
    root = ET.parse(path).getroot()
    seqs = root.findall(".//sequence")
    seq = next((s for s in seqs if seq_name in (None, s.findtext("name"))), None)
    if seq is None: sys.exit(f"sequence {seq_name!r} not in XML")
    tb = int(seq.findtext("./rate/timebase") or 24); ntsc = (seq.findtext("./rate/ntsc") or "").upper() == "TRUE"
    fps = tb * 1000 / 1001 if ntsc else tb
    files = {}
    for f in root.iter("file"):
        p = f.find("pathurl")
        if p is not None and f.get("id"):
            files[f.get("id")] = urllib.parse.unquote(re.sub(r"^file://(localhost)?", "", p.text))
    items = []
    for kind, tag in (("v", "video"), ("a", "audio")):
        for ti, t in enumerate(seq.findall(f"./media/{tag}/track"), 1):
            for c in t.findall("clipitem"):
                s, e, i = int(c.findtext("start")), int(c.findtext("end")), int(c.findtext("in"))
                if s < 0 or e < 0: continue
                fe = c.find("file"); pth = files.get(fe.get("id")) if fe is not None else None
                vol = None
                for p in c.iter("parameter"):
                    if p.findtext("parameterid") == "level" and p.findtext("value"):
                        # faded clips: <value> is the static (floor) level; the body level is the highest keyframe
                        vs = [float(k.findtext("value")) for k in p.findall("keyframe")] or [float(p.findtext("value"))]
                        vol = 20 * np.log10(max(max(vs), 1e-6))
                stk = c.find("sourcetrack")
                chan = int(stk.findtext("trackindex")) - 1 if stk is not None and stk.findtext("trackindex") else 0
                items.append(Item(kind=kind, track=ti, start=s / fps, end=e / fps, path=pth, src_in=i / fps,
                                  src_out=i / fps + (e - s) / fps, speed=1.0, name=c.findtext("name") or "",
                                  chan=chan, vol_db=vol, disabled=c.findtext("enabled") == "FALSE", muted=False))
    return items


# ----------------------------------------------------------------------------------------------- audio helpers
_AUD = {}


def load_audio(path, a, b, chan=0):
    """Mono float32 at 16 kHz of [a, b] seconds of path (one channel); zero-padded where a<0 or past the end."""
    key = (path, round(a, 3), round(b, 3), chan)
    if key in _AUD: return _AUD[key]
    a0 = max(0.0, a)
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "quiet", "-ss", f"{a0:.4f}", "-t", f"{b - a0:.4f}", "-i", path,
                          "-vn", "-af", f"pan=mono|c0=c{chan}", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True).stdout
    x = np.frombuffer(raw, np.float32).astype(np.float64)
    if a < 0: x = np.concatenate([np.zeros(int(round(-a * SR))), x])
    n = int(round((b - a) * SR))
    x = np.pad(x, (0, max(0, n - len(x))))[:n]
    _AUD[key] = x
    return x


def energy(x, t0):
    """(times, dB) of 30 ms RMS every 10 ms after a 100 Hz high-pass; time = window centre on the source clock."""
    from scipy.signal import butter, sosfiltfilt
    if len(x) > 50: x = sosfiltfilt(butter(2, 100, "hp", fs=SR, output="sos"), x)
    h, w = int(HOP * SR), int(WIN * SR)
    n = max(0, (len(x) - w) // h + 1)
    if n == 0: return np.zeros(0), np.zeros(0)
    idx = np.arange(w)[None, :] + h * np.arange(n)[:, None]
    e = 10 * np.log10(np.mean(x[idx] ** 2, axis=1) + 1e-12)
    return t0 + (np.arange(n) * h + w / 2) / SR, e


_PROFILE = {}


def speaker_profile(path, chan, ranges):
    """Noise floor and speech level of one source (dB on the energy map) from the used ranges +-3 s."""
    key = (path, chan)
    if key in _PROFILE: return _PROFILE[key]
    es = []
    for a, b in ranges:
        t, e = energy(load_audio(path, a - 3, b + 3, chan), a - 3)
        es.append(e)
    e = np.concatenate(es) if es else np.array([-80.0])
    floor = float(np.percentile(e, 8))
    speech = float(np.percentile(e, 90))
    _PROFILE[key] = (floor, speech)
    return floor, speech


def bursts(t, e, thr, min_gap=0.06, min_len=0.03):
    """Contiguous runs of e > thr, merging gaps shorter than min_gap -> [(t_start, t_end, peak_db)]."""
    on = e > thr
    runs, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j + 1 < len(on) and on[j + 1]: j += 1
            runs.append([t[i] - HOP / 2, t[j] + HOP / 2, float(e[i:j + 1].max())])
            i = j + 1
        else:
            i += 1
    out = []
    for r in runs:
        if out and r[0] - out[-1][1] < min_gap:
            out[-1][1] = r[1]; out[-1][2] = max(out[-1][2], r[2])
        else:
            out.append(r)
    return [tuple(r) for r in out if r[1] - r[0] >= min_len]


def nuclei(t, e, F, S, dip=5.0):
    """Syllable-ish nuclei: peaks above the floor-speech midpoint split where the energy dips >= `dip` dB below both
    neighbouring peaks; each spans from its valley (or the sound's start) to the next valley (or the sound's end)."""
    if len(e) < 3: return []
    es = np.convolve(e, np.ones(3) / 3, mode="same")
    mid = F + 0.5 * (S - F)
    pk = [i for i in range(1, len(es) - 1) if es[i] >= es[i - 1] and es[i] >= es[i + 1] and es[i] > mid]
    if not pk: return []
    keep = [pk[0]]
    for i in pk[1:]:
        v = int(np.argmin(es[keep[-1]:i + 1])) + keep[-1]
        if es[v] <= min(es[keep[-1]], es[i]) - dip: keep.append(i)
        elif es[i] > es[keep[-1]]: keep[-1] = i
    on = np.where(es > F + 8)[0]
    lo, hi = (on[0], on[-1]) if len(on) else (0, len(es) - 1)
    out = []
    for n, i in enumerate(keep):
        a = lo if n == 0 else int(np.argmin(es[keep[n - 1]:i + 1])) + keep[n - 1]
        b = hi if n == len(keep) - 1 else int(np.argmin(es[i:keep[n + 1] + 1])) + i
        out.append((float(t[a]), float(t[b]), float(e[i])))
    return out


# ----------------------------------------------------------------------------------------------- whisper
_WCACHE = {}


def whisper_audio(y, t0):
    """Whisper an in-memory 16 kHz signal whose sample 0 sits at source time t0 -> [(word, t_dtw, t_from, t_to)].
    t_dtw: DTW token start (on lav files it ran 0.3-0.6 s late); t_from/t_to: segment-level token offsets, often
    better for word ENDS but collapsed to zero length at a clip end. Whisper also invents words to finish a clipped
    sentence, so never trust a word that energy doesn't confirm."""
    tmp = tempfile.mkdtemp(prefix="flub_")
    try:
        import soundfile as sf
        sf.write(f"{tmp}/w.wav", y.astype(np.float32), SR, subtype="PCM_16")
        subprocess.run(["whisper-cli", "-m", WHISPER_MODEL, "-f", f"{tmp}/w.wav", "-l", "en", "-nfa", "-dtw",
                        "large.v3.turbo", "-ojf", "-of", f"{tmp}/w", "-np"], capture_output=True, check=True)
        out = []
        for s in json.load(open(f"{tmp}/w.json"))["transcription"]:
            for tk in s.get("tokens", []):
                tx = tk["text"]
                if tx.startswith("[_") or not tx.strip(): continue
                td = (tk["t_dtw"] / 100 if tk.get("t_dtw", -1) >= 0 else tk["offsets"]["from"] / 1000) + t0
                tf, tt = tk["offsets"]["from"] / 1000 + t0, tk["offsets"]["to"] / 1000 + t0
                if (tx.startswith(" ") or not out) and norm(tx):
                    out.append([tx.strip(), td, tf, tt])
                elif out:
                    out[-1][0] += tx.strip()
                    if norm(tx): out[-1][3] = max(out[-1][3], tt)   # punctuation doesn't extend the word
        return [(w, float(a), float(b), float(c)) for w, a, b, c in out]
    except Exception as ex:  # whisper missing / failed: degrade, don't die
        print(f"  whisper failed: {ex}", file=sys.stderr)
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def whisper_words(path, a, b, chan=0, pad=1.0):
    """Words for exactly [a, b] of the source, padded with `pad` s of digital silence so whisper hears the clip as it
    plays. Returns [(word, t_dtw, t_from, t_to)] on the source clock."""
    key = (path, round(a, 3), round(b, 3), chan)
    if key not in _WCACHE:
        x = load_audio(path, a, b, chan)
        y = np.concatenate([np.zeros(int(pad * SR)), x, np.zeros(int(pad * SR))])
        _WCACHE[key] = whisper_audio(y, a - pad)
    return _WCACHE[key]


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'")).strip("'")


DANGLING = {"we", "i", "and", "the", "a", "an", "so", "but", "to", "of", "that", "it's", "we're", "we've", "i'm",
            "you", "our", "my", "in", "for", "with", "or", "because", "is", "was", "they", "he", "she", "this", "if",
            "uh", "um", "when", "what", "just", "like", "it"}
FILLERS = {"uh", "um", "uhm", "erm", "hmm", "mm"}


def same_channels(path, c1, c2, a, b):
    """True when two channels of a file carry the same signal over [a, b] (dual-mono), so A1/A2 are one line."""
    if c1 == c2: return True
    x, y = load_audio(path, a, min(b, a + 10), c1), load_audio(path, a, min(b, a + 10), c2)
    d = np.sqrt(np.mean((x - y) ** 2)); r = np.sqrt(np.mean(x ** 2)) + 1e-12
    return bool(d < r * 0.03)


def speaker_of(path):
    b = os.path.basename(path or "")
    m = re.search(r"([A-Za-z]+?)_?Lav", b)
    return m.group(1) if m else os.path.splitext(b)[0]


# ----------------------------------------------------------------------------------------------- the checker
class Checker:
    def __init__(self, items, args):
        self.a = args
        self.flags = []
        dre, cre = re.compile(args.dialogue), re.compile(args.camera)
        self.ore = re.compile(args.overlay)
        # clips pulled down to -40 dB or less (Premiere's way of muting one clip) count as muted
        live = [i for i in items if i.path and not i.disabled and not i.muted
                and not (i.kind == "a" and i.vol_db is not None and i.vol_db <= -40)]
        # one "line" per dialogue clip; the A1/A2 copies of a dual-mono clip (same file, times, source) are one line
        lines = {}
        for i in sorted(live, key=lambda i: (i.start, i.track)):
            if i.kind != "a" or not dre.search(os.path.basename(i.path)): continue
            k = (i.path, round(i.start, 3), round(i.end, 3), round(i.src_in, 3))
            same = [l for l in lines.get(k, []) if l.chan == i.chan or same_channels(i.path, l.chan, i.chan, i.src_in, i.src_out)]
            if same: same[0].tracks.append(i.track); continue
            lines.setdefault(k, []).append(Item(i, tracks=[i.track], speaker=speaker_of(i.path)))
        for group in lines.values():          # two different channels of one recording at once (e.g. both lavs)
            if len(group) > 1:
                for l in group: l.speaker = f"{l.speaker}-ch{l.chan + 1}"
        self.lines = sorted([l for g in lines.values() for l in g], key=lambda l: (l.start, l.chan))
        for n, l in enumerate(self.lines, 1): l.idx = n
        self.cam_audio = [i for i in live if i.kind == "a" and cre.search(os.path.basename(i.path))
                          and not dre.search(os.path.basename(i.path))]
        self.video = [i for i in live if i.kind == "v"]
        self.cam_re = cre
        rng = {}
        for l in self.lines: rng.setdefault((l.path, l.chan), []).append((l.src_in, l.src_out))
        for (p, c), r in rng.items(): speaker_profile(p, c, r)

    # helpers ----------------------------------------------------------------------------------------------------
    def prof(self, l): return _PROFILE[(l.path, l.chan)]

    def label(self, l):
        return f"A{'/'.join(map(str, l.tracks))} #{l.idx} {l.speaker} src {l.src_in:.3f}-{l.src_out:.3f}"

    def flag(self, t, l, kind, sev, ev, check):
        self.flags.append(dict(t=round(float(t), 3), clip=self.label(l) if isinstance(l, dict) else l, kind=kind,
                               severity=sev, evidence=ev, check=check))

    def tl(self, l, src_t):  # source time -> timeline time for a line
        return l.start + (src_t - l.src_in) / (abs(l.speed) or 1)

    # 1 cut inside a word ----------------------------------------------------------------------------------------
    def check_edges(self):
        for l in self.lines:
            F, S = self.prof(l)
            for side, edge in (("in", l.src_in), ("out", l.src_out)):
                t, e = energy(load_audio(l.path, edge - 0.5, edge + 0.5, l.chan), edge - 0.5)
                sgn = 1 if side == "out" else -1          # +1: "beyond" is after the edge
                inside = e[(sgn * (edge - t) >= 0.015) & (sgn * (edge - t) <= 0.045)]
                ins = float(inside.max()) if len(inside) else -99
                at_edge = e[np.abs(t - edge) <= 0.025]
                silent_at_edge = len(at_edge) and float(at_edge.min()) <= F + 6
                tt = l.start if side == "in" else l.end
                if ins > S - 6:
                    # is the cut at least near the valley between two words (no pause existed to cut in)?
                    near = e[(sgn * (t - edge) >= -0.03) & (sgn * (t - edge) <= 0.06)]
                    vmin = float(near.min()) if len(near) else ins
                    valley = vmin <= ins - 5
                    self.flag(tt, l, "cut-in-word", "medium" if valley else "high",
                              f"{side} point at src {edge:.3f} sits in voiced sound: {ins:.0f} dB just inside "
                              f"(speech {S:.0f}, floor {F:.0f})" + (f"; it is near a {vmin:.0f} dB valley, so the words "
                              f"run together here with no pause to cut in (listen for a clipped word end/start)" if valley
                              else "; no valley nearby: the cut is mid-word"), 1)
                    continue
                # a speech burst (>= 40 ms above speech-10 dB) starting or running within 60 ms beyond the edge
                loud = e > S - 10
                order = np.argsort(sgn * (t - edge))
                hit = None
                for k in order:
                    d = sgn * (t[k] - edge)
                    if d < 0.015: continue
                    if d > 0.075: break
                    if loud[k]:
                        j0 = j1 = k
                        while j0 > 0 and loud[j0 - 1]: j0 -= 1
                        while j1 + 1 < len(e) and loud[j1 + 1]: j1 += 1
                        if (j1 - j0 + 1) * HOP >= 0.04: hit = (j0, j1); break
                if hit is None: continue
                j0, j1 = hit
                # widen to the whole burst above floor+6 for the report
                while j0 > 0 and e[j0 - 1] > F + 6: j0 -= 1
                while j1 + 1 < len(e) and e[j1 + 1] > F + 6: j1 += 1
                seg = np.arange(hit[0], hit[1] + 1); seg = seg[sgn * (t[seg] - edge) > 0]   # beyond side only
                pk = float(e[seg].max()) if len(seg) else float(e[hit[0]:hit[1] + 1].max())
                gap_ms = max(0.0, sgn * ((t[j0] - HOP / 2 if side == "out" else t[j1] + HOP / 2) - edge)) * 1000
                if not silent_at_edge and pk > S - 6: sev = "high"      # cut inside a dip of a running word
                elif silent_at_edge and gap_ms >= 25: sev = "low"       # tight but there is a real pause
                else: sev = "medium"
                self.flag(tt, l, "cut-in-word", sev,
                          f"speech {'continues past' if side == 'out' else 'runs right up to'} the {side} point "
                          f"(src {edge:.3f}): burst {t[j0] - HOP / 2:.3f}-{t[j1] + HOP / 2:.3f} peaks {pk:.0f} dB "
                          f"within 60 ms {'after' if side == 'out' else 'before'} it; "
                          f"{f'real silence at the cut, {gap_ms:.0f} ms from the burst (tight edge)' if silent_at_edge else 'no silence at the cut'}, "
                          f"{ins:.0f} dB just inside (speech {S:.0f}, floor {F:.0f})", 1)

    # 2 fragments, false starts, repeats -------------------------------------------------------------------------
    def _beyond(self, l, side, F, S):
        edge = l.src_out if side == "out" else l.src_in
        t, e = energy(load_audio(l.path, edge - 0.15, edge + 0.15, l.chan), edge - 0.15)
        d = (t - edge) if side == "out" else (edge - t)
        m = (d >= 0.015) & (d <= 0.10)
        return bool(m.any() and e[m].max() > S - 10)

    def _zcr(self, l, a, b):
        x = load_audio(l.path, a, b, l.chan)
        return float(np.mean(np.abs(np.diff(np.signbit(x).astype(np.int8))))) if len(x) > 10 else 0.0

    def check_words(self):
        script = None
        if self.a.script:
            script = [norm(w) for w in open(self.a.script).read().split() if norm(w)]
        allw = []
        for l in self.lines:
            F, S = self.prof(l)
            t, e = energy(load_audio(l.path, l.src_in, l.src_out, l.chan), l.src_in)
            bs = bursts(t, e, F + 8)
            ws = [] if self.a.no_whisper else whisper_words(l.path, l.src_in, l.src_out, l.chan)
            l.words, l.bursts = ws, bs
            l.text = " ".join(w[0] for w in ws)
            allw += [(norm(w[0]), l) for w in ws if norm(w[0])]
            nw = [norm(w[0]) for w in ws]
            say = lambda k: " ".join(w[0] for w in (ws[:k] if k > 0 else ws[k:]))
            # --- in edge
            if bs and bs[0][0] - l.src_in < 0.12:
                b0 = bs[0]; nxt = bs[1] if len(bs) > 1 else None
                gap = (nxt[0] - b0[1]) if nxt else 9
                if b0[2] < S - 6 and gap >= 0.07:                      # isolated weak sound before the line
                    z = self._zcr(l, b0[0], b0[1]); voiced = z < 0.15
                    self.flag(l.start + (b0[0] - l.src_in), l, "false-start" if voiced else "breath-at-in",
                              "high" if voiced else "low",
                              f"{(b0[1] - b0[0]) * 1000:.0f} ms {'voiced mumble' if voiced else 'noisy (breath?)'} "
                              f"at the in (src {b0[0]:.3f}-{b0[1]:.3f}, peak {b0[2]:.0f} dB vs speech {S:.0f}, zcr "
                              f"{z:.2f}), {gap * 1000:.0f} ms before the line; whisper: \"{say(4)}...\"", 2)
                else:
                    k1 = np.where((t >= b0[0]) & (e > S - 6))[0]
                    lead = (t[k1[0]] - b0[0]) if len(k1) else 0
                    if lead >= 0.18:                                    # soft sound running into the first word
                        z = self._zcr(l, b0[0], b0[0] + lead); voiced = z < 0.15
                        self.flag(l.start + (b0[0] - l.src_in), l, "false-start" if voiced else "breath-at-in",
                                  "high" if voiced else "low",
                                  f"{lead * 1000:.0f} ms of {'voiced mumble' if voiced else 'noisy sound (breath?)'} "
                                  f"below speech level before the first word (src {b0[0]:.3f}-{b0[0] + lead:.3f}, "
                                  f"zcr {z:.2f}); whisper: \"{say(4)}...\"", 2)
                    elif b0[1] - b0[0] < 0.18 and gap >= 0.07:
                        self.flag(l.start + (b0[0] - l.src_in), l, "edge-fragment", "medium",
                                  f"{(b0[1] - b0[0]) * 1000:.0f} ms burst at the in (src {b0[0]:.3f}-{b0[1]:.3f}) then a "
                                  f"{gap * 1000:.0f} ms pause: tail of the previous word? whisper: \"{say(4)}...\"", 2)
            # --- out edge
            if len(bs) >= 2 and l.src_out - bs[-1][1] < 0.15:
                bl, bp = bs[-1], bs[-2]; gap = bl[0] - bp[1]
                if gap >= 0.07 and (bl[1] - bl[0] < 0.18 or bl[2] < S - 6):
                    last = nw[-1] if nw else ""
                    weak = bl[2] < S - 6
                    sev = "high" if last in DANGLING and not weak else ("low" if weak else "medium")
                    self.flag(self.tl(l, bl[0]), l, "edge-fragment", sev,
                              f"{(bl[1] - bl[0]) * 1000:.0f} ms {'weak ' if weak else ''}burst at the out "
                              f"(src {bl[0]:.3f}-{bl[1]:.3f}, peak {bl[2]:.0f} dB) after a {gap * 1000:.0f} ms pause: "
                              f"onset of the next word{' or a breath' if weak else ''}? whisper ends \"...{say(-4)}\"", 2)
            # stray syllable at the out: a short sound nucleus after the last word whisper heard (e.g. the onset of
            # "We've" after "...that we saw"); whisper's own end offsets are used, they are not late like DTW times
            words_alpha = [w for w in ws if re.search("[A-Za-z]", w[0])]
            if words_alpha:
                last_to = words_alpha[-1][3]
                if last_to < l.src_out - 0.05:
                    for n0, n1, pk in nuclei(t, e, F, S):
                        if n0 > last_to + 0.06 and n1 - n0 < 0.25 and pk > F + 0.5 * (S - F):
                            cont = self._beyond(l, "out", F, S)
                            self.flag(self.tl(l, n0), l, "stray-syllable", "high" if cont else "medium",
                                      f"{(n1 - n0) * 1000:.0f} ms sound (src {n0:.3f}-{n1:.3f}, peak {pk:.0f} dB) after the "
                                      f"last word whisper heard (\"{words_alpha[-1][0]}\" ends {last_to:.2f})"
                                      f"{'; speech continues right after the out, so this is the start of the next word' if cont else ''}", 2)
                            break
            if nw and nw[-1] in DANGLING and not ws[-1][0].rstrip().endswith((".", "?", "!")):
                nxt = next((m for m in self.lines if m.idx == l.idx + 1), None)
                if nxt is None or nxt.speaker != l.speaker or nxt.start - l.end > 0.6:
                    self.flag(l.end, l, "dangling-word", "low",
                              f"line ends on \"{ws[-1][0]}\" and no same-speaker line follows: unfinished phrase or a "
                              f"stray onset? (whisper may invent words to finish a clipped line) \"...{say(-5)}\"", 2)
            for k in range(1, len(nw)):
                if nw[k] and nw[k] == nw[k - 1] and nw[k] not in ("very", "really", "so", "no", "yeah", "bye"):
                    self.flag(self.tl(l, ws[k][2]), l, "repeated-word", "medium",
                              f"\"{ws[k - 1][0]} {ws[k][0]}\" inside the clip (stutter/doubled take?)", 2)
            for pos, w in ((0, nw[:1]), (-1, nw[-1:])):
                if w and w[0] in FILLERS:
                    self.flag(l.start if pos == 0 else l.end, l, "filler-at-edge", "low",
                              f"clip {'starts' if pos == 0 else 'ends'} on \"{w[0]}\"", 2)
            if not ws and not self.a.no_whisper and bs:
                self.flag(l.start, l, "no-words", "low", f"{len(bs)} speech bursts but whisper heard no words", 2)
        # doubled words across a cut: whisper the two lines JOINED as they play (whisper invents words to finish a
        # line heard alone, e.g. "...out of the rain next to the", so per-clip transcripts give false doubles)
        if not self.a.no_whisper:
            for p, n in zip(self.lines, self.lines[1:]):
                g = n.start - p.end
                if g < 0 or g > 1.0: continue
                y = np.concatenate([np.zeros(SR // 2), load_audio(p.path, p.src_in, p.src_out, p.chan),
                                    np.zeros(int(round(g * SR))), load_audio(n.path, n.src_in, n.src_out, n.chan),
                                    np.zeros(SR // 2)])
                join = 0.5 + (p.end - p.start) + g / 2           # join time on the joined clock
                jw = whisper_audio(y, 0.0)
                for k in range(1, len(jw)):
                    w0, w1 = norm(jw[k - 1][0]), norm(jw[k][0])
                    near = abs(jw[k][2] - join) < 1.2 or abs(jw[k][1] - join) < 1.2
                    if w0 and w0 == w1 and near:
                        self.flag(n.start, n, "doubled-across-cut", "high",
                                  f"#{p.idx}+#{n.idx} played together read \"...{' '.join(w[0] for w in jw[max(0, k - 4):k + 3])}...\"", 2)
                        break
                for k in range(2, len(jw)):                       # "we ... we" with one word between (false start)
                    w0, w2 = norm(jw[k - 2][0]), norm(jw[k][0])
                    if w0 and w0 == w2 and w0 in DANGLING and abs(jw[k][2] - join) < 1.2 and norm(jw[k - 1][0]) in FILLERS:
                        self.flag(n.start, n, "doubled-across-cut", "medium",
                                  f"#{p.idx}+#{n.idx} played together read \"...{' '.join(w[0] for w in jw[max(0, k - 4):k + 3])}...\"", 2)
                        break
        if script:
            import difflib
            got = [w for w, _ in allw]
            sm = difflib.SequenceMatcher(None, got, script, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag in ("insert", "equal"): continue
                run = allw[i1:i2]
                for l in dict.fromkeys(x[1].idx for x in run):           # one flag per clip per run of words
                    ws_ = [w for w, ll in run if ll.idx == l]; ln = next(x for x in self.lines if x.idx == l)
                    only_fill = all(w in FILLERS for w in ws_)
                    self.flag(ln.start, ln, "off-script", "low" if only_fill else "medium",
                              f"\"{' '.join(ws_)}\" not in the expected script"
                              + (f" (script has \"{' '.join(script[j1:j2])}\")" if tag == "replace" else ""), 2)

    # 3 on-camera talking with no audio --------------------------------------------------------------------------
    def topmost(self, t):
        vis = [v for v in self.video if v.start <= t < v.end and not self.ore.search(os.path.basename(v.path))
               and os.path.splitext(v.path)[1].lower() in (".mov", ".mp4", ".mxf", ".m4v", ".avi", ".mts")]
        return max(vis, key=lambda v: v.track) if vis else None

    def check_mouths(self):
        fps = self.a.fps; step = 1 / fps
        if not self.video: return
        end = max(v.end for v in self.video)
        covered = lambda t: any(l.start <= t < l.end for l in self.lines)
        # walk frames, collect runs where an interview camera is the top picture and no dialogue plays
        runs, cur = [], None
        for k in range(int(end * fps) + 1):
            t = (k + 0.5) / fps
            v = self.topmost(t)
            ok = v is not None and self.cam_re.search(os.path.basename(v.path)) and not covered(t)
            if ok and cur and cur[2] is v and abs(cur[1] - t) < step:
                cur[1] = t + step / 2
            elif ok:
                cur = [t - step / 2, t + step / 2, v]; runs.append(cur)
            else:
                cur = None
        for a, b, v in runs:
            nfr = round((b - a) * fps)
            if nfr < self.a.min_frames: continue
            src = lambda tt: v.src_in + (tt - v.start) * (abs(v.speed) or 1)
            who = f"V{v.track} {os.path.basename(v.path)}"
            # read the silent run plus up to 2 s of the same take on each side (reference: closed/talking mouth)
            res = lip_tracks(v.path, src(a) - 2.0, src(b) + 2.0)
            if res is None:
                self.flag(a, who, "silent-on-camera", "low", f"{nfr} frames of interview picture with no dialogue "
                          f"(src {src(a):.2f}-{src(b):.2f}); no face/lip tracking available, check by eye", 3)
                continue
            ts, faces = res
            sil = (ts >= src(a)) & (ts < src(b))
            if sil.sum() == 0:
                sil = np.abs(ts - (src(a) + src(b)) / 2) <= 0.5 / 12
            best = None
            for fx, o in faces:
                ok = ~np.isnan(o)
                if ok.sum() < 6: continue
                closed = float(np.nanpercentile(o, 10))
                d = np.abs(np.diff(o, prepend=np.nan))
                mov = sil & ok & ((o > closed + self.a.mouth_open) | (np.nan_to_num(d) > self.a.mouth_delta))
                rng = float(np.nanmax(o[sil]) - np.nanmin(o[sil])) if (sil & ok).sum() >= 2 else 0.0
                cand = (int(mov.sum()), rng, fx, closed, float(np.nanmedian(o[sil])) if (sil & ok).any() else float("nan"))
                if best is None or cand[:2] > best[:2]: best = cand
            if best is None:
                self.flag(a, who, "silent-on-camera", "low", f"{nfr} frames of interview picture with no dialogue "
                          f"(src {src(a):.2f}-{src(b):.2f}); face not tracked, check by eye", 3)
                continue
            nmov, rng, fx, closed, med = best
            ev = (f"{nfr} frames ({(b - a):.2f} s, src {src(a):.2f}-{src(b):.2f}) of interview picture with no "
                  f"dialogue; face at x={fx:.2f}: lip opening {med:.3f} (closed {closed:.3f}), range {rng:.3f}, "
                  f"{nmov}/{int(sil.sum())} samples moving")
            need = max(2, int(np.ceil(self.a.min_frames / fps * 12)))
            if nmov >= need:
                self.flag(a, who, "mouth-moves-no-audio", "high" if nmov >= need + 1 else "medium", ev, 3)
            else:
                self.flag(a, who, "silent-on-camera", "info" if nmov == 0 else "low", ev + " (mouth still)", 3)

    # 4 overlaps / double lav / wrong lav ------------------------------------------------------------------------
    def check_overlaps(self):
        L = self.lines
        for i, p in enumerate(L):
            for n in L[i + 1:]:
                if n.start >= p.end - 0.02: continue
                a, b = n.start, min(p.end, n.end)
                if b - a < 0.02: continue
                sp = [self._speech_in(x, a, b) for x in (p, n)]
                same = p.speaker == n.speaker
                kind = "double-lav" if same and p.path != n.path else ("doubled-audio" if same else "overlap")
                if p.path == n.path and p.chan != n.chan and abs(p.src_in - n.src_in) < 0.01:
                    kind = "two-channels-at-once"     # both lavs of one recording summed: comb-filter "echo"
                sev = "high" if all(sp) else "low"
                self.flag(a, n, kind, sev, f"#{p.idx} ({p.speaker}, {os.path.basename(p.path)}) and #{n.idx} "
                          f"({n.speaker}, {os.path.basename(n.path)}) play together for {(b - a) * 1000:.0f} ms"
                          f"{'; speech on both' if all(sp) else '; one side quiet'}", 4)
            for c in self.cam_audio:
                a, b = max(p.start, c.start), min(p.end, c.end)
                if b - a > 0.02:
                    self.flag(a, p, "camera-audio-under-lav", "high",
                              f"camera audio {os.path.basename(c.path)} on A{c.track} plays under #{p.idx} for "
                              f"{b - a:.2f} s (echo/comb filter)", 4)
            # wrong lav: same recording's other lav is louder at this line (you're hearing the other person's mic)
            for sib in siblings(p.path, re.compile(self.a.dialogue)):
                ex = self._lvl(p.path, p.chan, p.src_in, p.src_out); es = self._lvl(sib, 0, p.src_in, p.src_out)
                if es is not None and ex is not None and es - ex > 6:
                    self.flag(p.start, p, "wrong-lav", "medium",
                              f"speech is {es - ex:.0f} dB louder on {os.path.basename(sib)} than on this clip's "
                              f"{os.path.basename(p.path)}: is this {speaker_of(sib)} talking on {p.speaker}'s mic?", 4)

    def _speech_in(self, l, a, b):
        F, S = self.prof(l)
        sa, sb = l.src_in + (a - l.start), l.src_in + (b - l.start)
        t, e = energy(load_audio(l.path, sa - 0.02, sb + 0.02, l.chan), sa - 0.02)
        return bool(len(e)) and float(e.max()) > S - 12

    def _lvl(self, path, chan, a, b):
        t, e = energy(load_audio(path, a, b, chan), a)
        return float(np.percentile(e, 90)) if len(e) else None

    # 5 level jumps -----------------------------------------------------------------------------------------------
    def check_levels(self):
        last = {}
        for l in self.lines:
            F, S = self.prof(l)
            t, e = energy(load_audio(l.path, l.src_in, l.src_out, l.chan), l.src_in)
            sp = e[e > F + 0.5 * (S - F)]
            if len(sp) < 10: continue
            l.level = float(np.median(sp)) + (l.vol_db or 0.0)
            p = last.get(l.speaker)
            if p is not None and abs(l.level - p.level) > self.a.level_jump:
                self.flag(l.start, l, "level-jump", "medium" if abs(l.level - p.level) < 6 else "high",
                          f"{l.speaker} speech level {l.level:.1f} vs {p.level:.1f} on #{p.idx} "
                          f"({l.level - p.level:+.1f} dB; source median speech RMS + clip Volume "
                          f"{l.vol_db if l.vol_db is not None else 0:+.1f} dB)", 5)
            last[l.speaker] = l

    # 6 gaps ------------------------------------------------------------------------------------------------------
    def check_gaps(self):
        for p, n in zip(self.lines, self.lines[1:]):
            g = n.start - p.end
            if g < -0.02: continue
            sev = "low" if g < 0.08 or g > 0.9 else "info"
            note = " (tight: words may run together)" if g < 0.08 else (" (long: may feel draggy)" if g > 0.9 else "")
            self.flag(p.end, f"#{p.idx}->#{n.idx}", "gap", sev, f"{g:.3f} s between #{p.idx} {p.speaker} and "
                      f"#{n.idx} {n.speaker}{note}", 6)

    def run(self, checks):
        for c, f in ((1, self.check_edges), (2, self.check_words), (3, self.check_mouths), (4, self.check_overlaps),
                     (5, self.check_levels), (6, self.check_gaps)):
            if c in checks: f()
        return sorted(self.flags, key=lambda f: (f["t"], f["check"]))


_SIB = {}


def siblings(path, dre):
    """Other lav files of the same recording: same folder, same prefix before the first '_', same duration."""
    if path in _SIB: return _SIB[path]
    d, b = os.path.split(path); pre = b.split("_")[0]
    out = []
    try:
        dur = sf_dur(path)
        for f in sorted(os.listdir(d)):
            q = os.path.join(d, f)
            if f == b or not f.startswith(pre + "_") or not dre.search(f) or speaker_of(q) == speaker_of(path): continue
            if not f.lower().endswith((".wav", ".aif", ".aiff")) or abs(sf_dur(q) - dur) > 0.5: continue
            if any(speaker_of(o) == speaker_of(q) for o in out): continue
            out.append(q)
    except (OSError, ValueError):
        pass
    _SIB[path] = out
    return out


def sf_dur(p):
    o = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                       capture_output=True, text=True).stdout.strip()
    return float(o) if o else -1.0


# ----------------------------------------------------------------------------------------------- lip tracking
# OpenCV 5 in the venv ships no Haar cascades and downloading models is off the table, so faces + lip landmarks come
# from Apple's Vision framework through a tiny Swift helper, compiled once (~1 min) into ~/Library/Caches/flub_check.
LIPS_SWIFT = r"""
import Foundation
import Vision
import CoreGraphics
// face_lips W H N RAWFILE : gray8 frames back to back; prints "k x y w h inner outer" per face (normalized, y up)
let a = CommandLine.arguments
let W = Int(a[1])!, H = Int(a[2])!, N = Int(a[3])!
let data = try! Data(contentsOf: URL(fileURLWithPath: a[4]))
let cs = CGColorSpaceCreateDeviceGray()
for k in 0..<N {
    let sub = data.subdata(in: (k*W*H)..<((k+1)*W*H))
    let prov = CGDataProvider(data: sub as CFData)!
    let img = CGImage(width: W, height: H, bitsPerComponent: 8, bitsPerPixel: 8, bytesPerRow: W, space: cs,
                      bitmapInfo: CGBitmapInfo(rawValue: 0), provider: prov, decode: nil, shouldInterpolate: false,
                      intent: .defaultIntent)!
    let req = VNDetectFaceLandmarksRequest()
    try? VNImageRequestHandler(cgImage: img, options: [:]).perform([req])
    for f in (req.results ?? []) {
        let b = f.boundingBox
        func span(_ r: VNFaceLandmarkRegion2D?) -> Double {
            guard let p = r?.normalizedPoints, !p.isEmpty else { return -1 }
            let ys = p.map { Double($0.y) }; return ys.max()! - ys.min()!
        }
        print(String(format: "%d %.4f %.4f %.4f %.4f %.4f %.4f", k, b.origin.x, b.origin.y, b.size.width, b.size.height,
                     span(f.landmarks?.innerLips), span(f.landmarks?.outerLips)))
    }
}
"""
_LIPS = []


def lips_tool():
    if _LIPS: return _LIPS[0]
    import hashlib
    d = os.path.expanduser("~/Library/Caches/flub_check"); os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, "face_lips_" + hashlib.sha1(LIPS_SWIFT.encode()).hexdigest()[:10])
    if not os.path.exists(exe) and shutil.which("swiftc"):
        print("  compiling the Vision lip tracker once (~1 min)...", file=sys.stderr)
        with open(exe + ".swift", "w") as f: f.write(LIPS_SWIFT)
        subprocess.run(["swiftc", "-O", exe + ".swift", "-o", exe], capture_output=True)
    _LIPS.append(exe if os.path.exists(exe) else None)
    return _LIPS[0]


def lip_tracks(path, a, b, fps=12, width=960):
    """Inner-lip opening (fraction of face height) per face, sampled at `fps` over [a, b] s of a video file.
    Returns (times, [(face_x, openings with NaN where the face was missed)]) or None."""
    exe = lips_tool()
    if not exe: return None
    a = max(0.0, a)
    pr = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip().split(",")
    W, H = int(pr[0]), int(pr[1]); h = int(round(H * width / W / 2) * 2)
    tmp = tempfile.mkdtemp(prefix="flub_")
    try:
        raw = f"{tmp}/f.raw"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "quiet", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", path,
                        "-an", "-vf", f"fps={fps},scale={width}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", raw])
        n = os.path.getsize(raw) // (width * h) if os.path.exists(raw) else 0
        if n < 3: return None
        out = subprocess.run([exe, str(width), str(h), str(n), raw], capture_output=True, text=True).stdout
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    dets = [tuple(map(float, ln.split())) for ln in out.splitlines() if ln and ln[0].isdigit()]
    if not dets: return None
    # cluster faces by box centre x (interview framing is static)
    xs = sorted(d[1] + d[3] / 2 for d in dets)
    centres = []
    for x in xs:
        if not centres or x - centres[-1][-1] > 0.08: centres.append([x])
        else: centres[-1].append(x)
    centres = [float(np.median(c)) for c in centres if len(c) >= max(3, n // 4)]
    faces = []
    for cx in centres:
        o = np.full(n, np.nan)
        for k, x, y, w, hh, inner, outer in dets:
            if abs(x + w / 2 - cx) < 0.08 and inner >= 0: o[int(k)] = inner
        faces.append((cx, o))
    ts = a + (np.arange(n) + 0.5) / fps
    return ts, faces


# ----------------------------------------------------------------------------------------------- main
def tc(t, fps):
    fr = int(round(t * fps)); base = int(round(fps))
    return f"{fr // base // 60:02d}:{fr // base % 60:02d}:{fr % base:02d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?")
    ap.add_argument("--sequence", "-s")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--clip", nargs=3, action="append", metavar=("WAV", "IN", "OUT"))
    ap.add_argument("--json")
    ap.add_argument("--dialogue", default=r"(?i)lav|interview|dialog|_vo\b")
    ap.add_argument("--camera", default=r"(?i)interview")
    ap.add_argument("--overlay", default=r"(?i)overlay|lower|caption|title|graphic|logo|endcard|adjust|\.png$")
    ap.add_argument("--script")
    ap.add_argument("--checks", default="1,2,3,4,5,6")
    ap.add_argument("--no-whisper", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--fps", type=float, default=24000 / 1001)
    ap.add_argument("--min-frames", type=int, default=3)
    ap.add_argument("--mouth-open", type=float, default=0.03, help="inner-lip opening above closed = talking")
    ap.add_argument("--mouth-delta", type=float, default=0.02, help="sample-to-sample lip change = talking")
    ap.add_argument("--level-jump", type=float, default=3.0)
    ap.add_argument("--show-info", action="store_true", help="print info-level lines (gaps etc.) too")
    a = ap.parse_args()
    checks = {int(c) for c in a.checks.split(",") if c.strip()}
    if a.no_video: checks.discard(3)
    if a.clip:
        items, t = [], 0.0
        for p, i, o in a.clip:
            i, o = float(i), float(o)
            items.append(Item(kind="a", track=1, start=t, end=t + o - i, path=os.path.abspath(p), src_in=i, src_out=o,
                              speed=1.0, name=os.path.basename(p), chan=0, vol_db=None, disabled=False, muted=False))
            t += o - i
        a.dialogue = r".*"; checks.discard(3); checks.discard(6); title = "spot check"
    else:
        if not a.project: ap.error("project/XML or --clip needed")
        if a.list:
            for n in prproj_sequences(_prproj_root(a.project)): print(n)
            return
        if a.project.lower().endswith(".xml"):
            items = parse_fcp7(a.project, a.sequence)
        else:
            if not a.sequence: ap.error("--sequence NAME needed for a .prproj (see --list)")
            items = parse_prproj(a.project, a.sequence)
        title = a.sequence or os.path.basename(a.project)
    missing = sorted({i.path for i in items if i.path and i.kind == "a" and not os.path.exists(i.path)})
    for m in missing: print(f"offline media (skipped): {m}", file=sys.stderr)
    items = [i for i in items if not i.path or os.path.exists(i.path)]
    ck = Checker(items, a)
    if not ck.lines: sys.exit("no dialogue clips matched --dialogue")
    flags = ck.run(checks)
    print(f"flub_check: {title}: {len(ck.lines)} dialogue clips")
    for l in ck.lines:
        print(f"  #{l.idx:<2} {tc(l.start, a.fps)} {l.start:7.3f}-{l.end:7.3f}  {l.speaker:8s} src {l.src_in:9.3f}-"
              f"{l.src_out:9.3f}  {(l.vol_db or 0):+5.1f} dB  {(l.text or '')[:70]}")
    print()
    sevs = ["high", "medium", "low", "info"]
    for f in flags:
        if f["severity"] == "info" and not a.show_info: continue
        print(f"{tc(f['t'], a.fps)} {f['t']:7.3f}  {f['severity'].upper():6s} [{f['check']}] {f['kind']:22s} {f['clip']}")
        print(f"{'':25s}{f['evidence']}")
    cnt = {s: sum(f["severity"] == s for f in flags) for s in sevs}
    summ = (f"SUMMARY {title}: {cnt['high']} high, {cnt['medium']} medium, {cnt['low']} low, {cnt['info']} info "
            f"across {len(ck.lines)} dialogue clips")
    print("\n" + summ)
    if a.json:
        json.dump(dict(sequence=title, project=a.project, summary=summ, counts=cnt,
                       clips=[dict(idx=l.idx, speaker=l.speaker, start=l.start, end=l.end, path=l.path,
                                   src_in=l.src_in, src_out=l.src_out, tracks=l.tracks, vol_db=l.vol_db,
                                   text=l.text, level=l.level) for l in ck.lines],
                       flags=flags), open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
