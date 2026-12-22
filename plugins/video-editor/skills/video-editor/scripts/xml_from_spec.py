#!/usr/bin/env python3
"""Build an FCP7 XML (xmeml v4) of one or more rough-cut sequences from a JSON edit spec,
for import into Premiere (File > Import, or MCP import_media on the .xml).
Use when the Premiere bridge can't set source in/out points (Premiere 26.x CEP).

Usage: xml_from_spec.py SPEC.json OUT.xml
Spec:
{ "media_root": "/abs/footage/root", "fps": 23.976, "width": 2160, "height": 3840,
  "target_lufs": -19, "max_gain_db": 12,
  "sequences": { "NAME": {
     "dialogue": [ {"clip": "DAY 2/C3268.MP4", "in": 29.44, "out": 38.63, "scale": 100, "at": 0.6} ],
        # V1 + A1/A2 (spec "dialogue_channel": 1 puts source ch1 on both, for a camera whose ch2 is a scratch mic); "at" optional (default: butt against previous); per-bite gain auto-set to target_lufs
        # unless "gain_db" is set on the item or at spec level (fixed gain, e.g. 0 for a live band's camera audio)
     "broll": [ {"clip": "DAY 2/C3277.MP4", "in": 16.0, "start": 4.92, "end": 9.19} ],
        # V2 when dialogue exists, else V1 (montage). Video only.
     "vo": [ {"clip": "DAY 2/C3268.MP4", "in": 10.0, "out": 14.4, "at": 22.5} ],
        # audio-only bites (A1/A2) under a montage, gain auto-set to target_lufs
     "graphics": [ {"file": "/abs/logo.png", "start": 36.0, "end": 40.0, "scale": 100} ],
        # stills on the track above the picture (logo end cards). Optional: "track" (literal V number, 1-5),
        # "fade_in"/"fade_out" (s), "slide_in": {"from": [h, v], "secs": 0.4} (Position keyframes)
     "music": [ {"file": "/abs/song_edit.wav", "in": 0, "start": 0, "end": 63.4, "gain_db": 0} ],
        # stereo music pair on A1/A2 (A3/A4 when there is dialogue/VO)
     "audio_tracks": [ {"file": "/abs/stem.wav", "in": 0, "start": 0, "end": 600} ],
        # one audio track per entry ("track": n puts entries on the same stem track) (stacked stems: dialogue, room, music...)
        # sequence "stems_stereo": true (with "music_stereo" or "stereo_pairs") + "track" on every entry -> one true stereo track per
        # stem; there "enabled": false keeps a source on the timeline switched off. Music "lane": 1 -> a second music pair for crossfades
     "markers": [ {"t": 0, "name": "MUSIC START", "comment": "..."} ],
     "width": 3840, "height": 2160 } } }   # optional per-sequence frame size override
  b-roll items also take "xoff" (9:16 crop-centre shift in source px, 3840-wide reference, same as vcrop_strip.py),
  "center": [h, v] (raw FCP Basic Motion center), and "rot": degrees (level a crooked shot, + = clockwise), "enabled": false (clip placed but disabled: stacked multicam, angles above the chosen one switched off), "move": {"scale": [s0, s1], "center": [[h0, v0], [h1, v1]]} (linear post push/pan keyframes, KF_BASE note; or {"keys": [[frame in clip, scale, h, v], ...]} for N keyframes, written by matchcut_lock.py), "fade_in"/"fade_out" s (opacity keyframes), "track": 1-5 (stacked/split-screen layers; graphics then go on V3 unless they set their own "track"; empty tracks below the top used one are kept, e.g. an empty V2 for an adjustment layer).
  Clip paths may be absolute (e.g. slow-motion renders in _edit/).
  Dialogue items also take "xoff"/"center"/"move" (same as b-roll). Spec "fps" may be any NTSC rate (23.976/29.97/59.94).
  b-roll/dialogue items also take "scale" (default "broll_scale" at spec level; "auto" = fill the frame: horizontal
  source in a vertical sequence -> 177.78, rotated/vertical-native or matching orientation -> 100).
  Mixed-rate media (29.97 drone, 59.94 FX3) is placed with in/out counted at the sequence rate (what Premiere expects).
Prints a timeline report. Source media is only read (ffprobe/ffmpeg loudness)."""
import math, json, os, re, subprocess, sys, urllib.parse
from xml.sax.saxutils import escape

spec = json.load(open(sys.argv[1])); OUT = sys.argv[2]
ROOT = (os.environ.get("MEDIA_ROOT") or spec["media_root"]).replace("\\", "/").rstrip("/")  # MEDIA_ROOT: same drive, other machine
_f = spec.get("fps", 23.976)   # NTSC rates (23.976, 29.97, 59.94) -> exact n*1000/1001 and ntsc TRUE
FPS = round(_f) * 1000 / 1001 if abs(_f - round(_f) * 1000 / 1001) < 0.01 else _f
TB, NTSC = round(FPS), ("TRUE" if abs(FPS - round(FPS)) > 0.001 else "FALSE")
RATE = f"<rate><timebase>{TB}</timebase><ntsc>{NTSC}</ntsc></rate>"
fr = lambda s: int(round(s * FPS))
_dur = {}; _info = {}

P = lambda clip: clip if clip.startswith("/") else f"{ROOT}/{clip}"  # absolute paths (renders in _edit/) pass through

def info(clip):
    """(fps, timebase, ntsc, rotated, w, h) of the clip's video stream."""
    if clip not in _info:
        j = json.loads(subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_streams", "-of", "json", P(clip)],
                                      capture_output=True, text=True).stdout)["streams"][0]
        a, b = map(int, j["r_frame_rate"].split("/")); f = a / b
        rot = j.get("tags", {}).get("rotate") or next((sd.get("rotation") for sd in j.get("side_data_list", []) if "rotation" in sd), 0)
        tb = round(f); ntsc = "TRUE" if abs(f - tb) > 0.001 else "FALSE"
        _info[clip] = (f, tb, ntsc, str(rot) in ("90", "-90", "270", "-270"), j["width"], j["height"])
    return _info[clip]

def crate(clip):
    f, tb, ntsc = info(clip)[:3]
    return f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"

def auto_scale(clip, W, H):
    f, tb, ntsc, rot, w, h = info(clip)
    if rot: w, h = h, w
    return round(max(W / w, H / h) * 100, 2)

def duration(clip):
    if clip not in _dur:
        o = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", P(clip)],
                           capture_output=True, text=True).stdout
        _dur[clip] = float(o)
    return _dur[clip]

def lufs(clip, a, b):
    o = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(a), "-t", str(b - a), "-i", P(clip), "-vn",
                        "-af", "pan=mono|c0=c0,ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", o)[-1])

done_files = set()
AUDIO_USED = set()   # files whose audio the timeline uses (dialogue, vo, music, audio_tracks); filled before building

def file_url(path):
    """file://localhost URL for Mac (/Volumes/...) or Windows (D:\\... -> /D%3a/...) paths, as Premiere writes them."""
    p = path.replace("\\", "/")
    if not p.startswith("/"): p = "/" + p
    # "&" stays literal (XML-escaped): Premiere 26.5.3 silently drops a whole XML import when 8+ files have "%26" in their
    # pathurl (Dec 2026: fewer files imported, so it looked like a shot-count limit)
    return "file://localhost" + urllib.parse.quote(p, safe="/&").replace("%3A", "%3a").replace("&", "&amp;")
_ach = {}
def audio_channels(clip):
    if clip not in _ach:
        o = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "a", "-show_entries", "stream=channels", "-of", "csv=p=0", P(clip)],
                           capture_output=True, text=True).stdout.split()
        _ach[clip] = sum(int(x) for x in o if x.strip().isdigit())
    return _ach[clip]

def has_video(clip):
    return bool(subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v", "-show_entries", "stream=index", "-of", "csv=p=0", P(clip)],
                               capture_output=True, text=True).stdout.strip())

def file_xml(clip):
    fid = "file-" + re.sub(r"[^A-Za-z0-9]", "_", clip)
    if fid in done_files:
        return f'<file id="{fid}"/>'
    done_files.add(fid)
    url = file_url(P(clip))
    return (f'<file id="{fid}"><name>{escape(clip.split("/")[-1])}</name><pathurl>{url}</pathurl>{RATE}'
            f'<duration>{fr(duration(clip))}</duration><media>' + ('<video/>' if has_video(clip) else '')
            + (f'<audio><channelcount>{min(2, audio_channels(clip))}</channelcount></audio>' if audio_channels(clip) and P(clip) in AUDIO_USED else '')  # silent DJI files go offline if audio is declared;
            # picture-only files declare no audio: 7+ shots whose files declare audio but have no audio clipitem made Premiere 26.5.3
            # drop the WHOLE XML import silently (Dec 2026, bisected: 6 shots import, 7 fail, the same 7 import with the audio declaration stripped)
            + '</media></file>')

def png_size(path):   # real pixel size of a PNG still (was hard-coded 828x828 for the logo)
    import struct
    try:
        with open(path, "rb") as fh:
            h = fh.read(24)
        if h[:8] == b"\x89PNG\r\n\x1a\n": return struct.unpack(">II", h[16:24])
    except OSError: pass
    try:   # JPEG etc.: the old 828x828 fallback made Premiere render a 4K JPEG pure white (2026-11-05)
        o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
        w, h2 = o.strip().split(",")[:2]
        return (int(w), int(h2))
    except (OSError, ValueError): pass
    return (828, 828)

def still_xml(path, dur_frames):
    fid = "file-" + re.sub(r"[^A-Za-z0-9]", "_", path)
    if fid in done_files:
        return f'<file id="{fid}"/>'
    done_files.add(fid)
    url = file_url(path)
    return (f'<file id="{fid}"><name>{escape(path.split("/")[-1])}</name><pathurl>{url}</pathurl>{RATE}'
            f'<duration>{dur_frames}</duration><media><video><samplecharacteristics><width>{png_size(path)[0]}</width><height>{png_size(path)[1]}</height></samplecharacteristics></video></media></file>')

KF_BASE = os.environ.get("KF_BASE", "in")   # FCP7 keyframe <when>: "in" = source in-point frame based, "zero" = clip-local
def kfs(vals, w0, w1, fmt):
    return "".join(f"<keyframe><when>{w}</when><value>{fmt(v)}</value></keyframe>" for w, v in ((w0, vals[0]), (w1, vals[1])))
def motion(scale, center=None, move=None, si=0, dur=0, rot=0):
    """center: (h, v) offsets as FCP7 Basic Motion center (0,0 = centred; Premiere position x = 0.5 + h*media_w/seq_w).
    move: {"scale": [s0, s1], "center": [[h0, v0], [h1, v1]]} = linear keyframes from the clip's first to last frame
    (slow post push-in / pan on a still shot; the editor can edit them in Premiere). si/dur = source in frame / length in frames."""
    if move and move.get("keys"):   # "keys": [[frame in clip, scale, h, v], ...] (matchcut_lock.py): N linear keyframes
        b = si if KF_BASE == "in" else 0; K = move["keys"]
        kk = lambda f: "".join(f"<keyframe><when>{b + k[0]}</when><value>{f(k)}</value></keyframe>" for k in K)
        sc_ = (f'<parameter authoringApp="PremierePro"><parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax>'
               f'<value>{K[0][1]}</value>{kk(lambda k: k[1])}</parameter>')
        ce_ = ('<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name>'
               f'<value><horiz>{K[0][2]}</horiz><vert>{K[0][3]}</vert></value>{kk(lambda k: f"<horiz>{k[2]}</horiz><vert>{k[3]}</vert>")}</parameter>')
        return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory>'
                f'<effecttype>motion</effecttype><mediatype>video</mediatype>{sc_}{ce_}</effect></filter>')
    if move:
        w0 = si if KF_BASE == "in" else 0; w1 = w0 + max(dur - 1, 1)
        s0, s1 = move.get("scale", [scale, scale]); c = move.get("center") or [center or (0, 0), center or (0, 0)]
        sc_ = (f'<parameter authoringApp="PremierePro"><parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax>'
               f'<value>{s0}</value>{kfs([s0, s1], w0, w1, str)}</parameter>')
        ce_ = ('<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name>'
               f'<value><horiz>{c[0][0]}</horiz><vert>{c[0][1]}</vert></value>{kfs(c, w0, w1, lambda v: f"<horiz>{v[0]}</horiz><vert>{v[1]}</vert>")}</parameter>')
        return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory>'
                f'<effecttype>motion</effecttype><mediatype>video</mediatype>{sc_}{ce_}</effect></filter>')
    if scale == 100 and not center and not rot: return ""
    rt = ('<parameter authoringApp="PremierePro"><parameterid>rotation</parameterid><name>Rotation</name><valuemin>-8640</valuemin>'
          f'<valuemax>8640</valuemax><value>{rot}</value></parameter>') if rot else ""   # degrees, + = clockwise in Premiere (level crooked shots; scale >= 100*(1+1.78*tan|rot|))
    cen = ('<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name>'
           f'<value><horiz>{center[0]}</horiz><vert>{center[1]}</vert></value></parameter>') if center else ""
    return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory>'
            '<effecttype>motion</effecttype><mediatype>video</mediatype><parameter authoringApp="PremierePro">'
            f'<parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax><value>{scale}</value></parameter>{rt}{cen}</effect></filter>')

def slide_in(scale, sl):
    """"slide_in": {"from": [h, v], "secs": 0.4} on a graphic -> Center keyframes from an offset to rest (linear; ease in Premiere)."""
    if not sl: return ""
    w1 = fr(sl.get("secs", 0.4)); h, v = sl["from"]
    kx = (f'<keyframe><when>0</when><value><horiz>{h}</horiz><vert>{v}</vert></value></keyframe>'
          f'<keyframe><when>{w1}</when><value><horiz>0</horiz><vert>0</vert></value></keyframe>')
    return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory>'
            '<effecttype>motion</effecttype><mediatype>video</mediatype><parameter authoringApp="PremierePro">'
            f'<parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax><value>{scale}</value></parameter>'
            f'<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name><value><horiz>{h}</horiz><vert>{v}</vert></value>{kx}</parameter></effect></filter>')

def fades(b, si, dur):
    """"fade_in"/"fade_out" (s) on a b-roll item -> Opacity keyframes (from/to black on the bottom track)."""
    fi, fo = b.get("fade_in", 0), b.get("fade_out", 0)
    if not fi and not fo: return ""
    k = []
    if fi: k += [(si, 0), (si + fr(fi), 100)]
    if fo: k += [(si + dur - 1 - fr(fo), 100), (si + dur - 1, 0)]
    kx = "".join(f"<keyframe><when>{w}</when><value>{v}</value></keyframe>" for w, v in k)
    return ('<filter><effect><name>Opacity</name><effectid>opacity</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype>'
            f'<mediatype>video</mediatype><parameter authoringApp="PremierePro"><parameterid>opacity</parameterid><name>Opacity</name>'
            f'<valuemin>0</valuemin><valuemax>100</valuemax><value>{k[0][1]}</value>{kx}</parameter></effect></filter>')

def levels(lin, kf=None):
    lin = min(lin, 3.981); kf = [(w, min(v, 3.981)) for w, v in (kf or [])] or None   # Premiere's max is 3.98109 (+12 dB); 3.9811 rejects the whole XML import   # kf: [(source_frame, linear)] -> Volume keyframes written in the XML (Premiere reads them at the correct scale; the bridge's add_audio_keyframes is 15 dB hot)
    k = "".join(f"<keyframe><when>{w}</when><value>{v}</value></keyframe>" for w, v in (kf or []))
    return ('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory>'
            '<effecttype>audiolevels</effecttype><mediatype>audio</mediatype><parameter authoringApp="PremierePro">'
            f'<parameterid>level</parameterid><name>Level</name><valuemin>0</valuemin><valuemax>3.98109</valuemax><value>{lin}</value>{k}</parameter></effect></filter>')
def shp(t0, nf, lin, sg):   # equal-power points inside a fade: Premiere's own ramp from 0 is dB-steep, so plain crossfades sagged 6-10 dB (2026-12-21)
    return [(t0 + sg * round(f * nf), round(lin * math.sin(math.pi / 2 * f), 5)) for f in (.08, .18, .32, .5, .72)] if nf >= 14 else []
def fade_kf(m, si, so, lin):   # "fade_in"/"fade_out" seconds on an audio_tracks/music entry -> keyframes (at least 1 frame); "kf": [(src_s, dB)] -> extra keyframes
    kf = []
    if m.get("fade_in"): nf = max(1, round(m["fade_in"] * FPS)); kf += [(si, 0.0)] + shp(si, nf, lin, 1) + [(si + nf, lin)]
    for t, db in m.get("kf", []): kf.append((fr(t), round(10 ** (db / 20), 5)))
    if m.get("fade_out"): nf = max(1, round(m["fade_out"] * FPS)); kf += [(so - nf, lin)] + shp(so, nf, lin, -1) + [(so, 0.0)]
    return sorted(kf) or None

n = [0]
def item(clip, st, en, src_in_s, track=None, extra="", enabled=True, links=None):
    """st/en in sequence frames; source in given in seconds. Premiere 26.5 reads clipitem in/out in the
    sequence timebase whatever <rate> says (tested 2026-10-05: 29.97/59.94 media landed 1.25x/2.5x late),
    so source frames are counted at the sequence rate for every clip."""
    n[0] += 1
    si = fr(src_in_s); so = si + en - st
    src = f"<sourcetrack><mediatype>audio</mediatype><trackindex>{track}</trackindex></sourcetrack>" if track else ""
    if links:   # stereo_pairs: Premiere's own stereo layout (masterclipid + V/A1/A2 link group + premiereChannelType)
        mc = "mc-" + re.sub(r"[^A-Za-z0-9]", "_", clip)
        lk = "".join(f"<link><linkclipref>ci-{cid}</linkclipref><mediatype>{mt}</mediatype><trackindex>{ti}</trackindex><clipindex>{ci}</clipindex>"
                     + ("<groupindex>1</groupindex>" if mt == "audio" else "") + "</link>" for cid, mt, ti, ci in links)
        attr = ' premiereChannelType="stereo"' if track else ""
        return (f'<clipitem id="ci-{n[0]}"{attr}><masterclipid>{mc}</masterclipid><name>{escape(clip.split("/")[-1])}</name><enabled>{"TRUE" if enabled else "FALSE"}</enabled><duration>{fr(duration(clip))}</duration>{RATE}'
                f'<start>{st}</start><end>{en}</end><in>{si}</in><out>{so}</out>{file_xml(clip)}{src}{extra}{lk}</clipitem>')
    return (f'<clipitem id="ci-{n[0]}"><name>{escape(clip.split("/")[-1])}</name><enabled>{"TRUE" if enabled else "FALSE"}</enabled><duration>{fr(duration(clip))}</duration>{RATE}'
            f'<start>{st}</start><end>{en}</end><in>{si}</in><out>{so}</out>{file_xml(clip)}{src}{extra}</clipitem>')

def still(path, st, en, scale, g=None):
    n[0] += 1
    return (f'<clipitem id="ci-{n[0]}"><name>{escape(path.split("/")[-1])}</name><enabled>TRUE</enabled><duration>{en - st}</duration>{RATE}'
            f'<start>{st}</start><end>{en}</end><in>0</in><out>{en - st}</out>{still_xml(path, en - st)}{slide_in(scale, (g or {}).get("slide_in")) or motion(scale)}{fades(g or {}, 0, en - st)}</clipitem>')

track = lambda items: "<track>" + "".join(items) + "<enabled>TRUE</enabled><locked>FALSE</locked></track>" if items else ""
def strack(items, ch):   # one half of a Premiere stereo track pair (as Premiere exports it): keeps L/R instead of two centre-panned mono tracks
    if not items: return ""
    return (f'<track PannerCurrentValue="0.5" PannerIsInverted="true" PannerName="Balance" currentExplodedTrackIndex="{ch - 1}" totalExplodedTrackCount="2" premiereTrackType="Stereo">' + "".join(items)
            + f'<enabled>TRUE</enabled><locked>FALSE</locked><outputchannelindex>{ch}</outputchannelindex></track>')
EMPTY_TRACK = "<track><enabled>TRUE</enabled><locked>FALSE</locked></track>"   # sequence "empty_top_tracks": n -> n empty video tracks above the picture (for the editor's LUT adjustment layers; the bridge can only add tracks underneath)
def vtracks(ts):   # keep empty tracks below the highest used one (e.g. an empty V2 reserved for an adjustment layer)
    top = max([i for i, t in enumerate(ts) if t] or [0])
    return "".join("<track>" + "".join(t) + "<enabled>TRUE</enabled><locked>FALSE</locked></track>" for t in ts[:top + 1])
out = ['<?xml version="1.0" encoding="UTF-8"?>', "<!DOCTYPE xmeml>", '<xmeml version="4">']
for _s in spec["sequences"].values():
    AUDIO_USED.update(P(d["clip"]) for k in ("dialogue", "vo") for d in _s.get(k, []))
    AUDIO_USED.update(P(m["file"]) for k in ("music", "audio_tracks") for m in _s.get(k, []))
for name, s in spec["sequences"].items():
    PAIRS = spec.get("stereo_pairs") or s.get("music_stereo")
    v1, v2, v3, v4, v5, a1, a2, a3, a4, a5, a6, rep = [], [], [], [], [], [], [], [], [], [], [], []
    t = 0
    W, H = s.get("width", spec["width"]), s.get("height", spec["height"])
    def sc(x):
        v = x.get("scale", spec.get("broll_scale", 100))
        return auto_scale(x["clip"], W, H) if v == "auto" else v
    def xcen(x, S):   # "xoff" crop-centre shift -> FCP center (see b-roll note below); "center" wins
        if x.get("center") is not None or not x.get("xoff"): return x.get("center")
        mw = info(x["clip"])[4]; X = 0.5 - x["xoff"] * (mw / 3840) * (S / 100) / W; return (round((X - 0.5) * 3, 4), 0)
    for d in s.get("dialogue", []):
        st = fr(d["at"]) if "at" in d else t
        en = st + fr(d["out"] - d["in"])
        if "gain_db" in d or "gain_db" in spec:   # fixed gain (live music / nat sound): skip per-bite LUFS levelling
            L = float("nan"); db = d.get("gain_db", spec.get("gain_db"))
        else:
            L = lufs(d["clip"], d["in"], d["out"])
            db = min(spec.get("max_gain_db", 12), spec.get("target_lufs", -19) - L)
        lin = round(10 ** (db / 20), 4)
        lk = None
        if spec.get("stereo_pairs"):
            b0 = n[0]; ci = len(v1) + 1; lk = [(b0 + 1, "video", 1, ci), (b0 + 2, "audio", 1, ci), (b0 + 3, "audio", 2, ci)]
        v1.append(item(d["clip"], st, en, d["in"], extra=motion(sc(d), xcen(d, sc(d)), d.get("move"), fr(d["in"]), en - st), links=lk))   # "move" works on dialogue too
        a1.append(item(d["clip"], st, en, d["in"], 1, levels(lin), links=lk))
        a2.append(item(d["clip"], st, en, d["in"], spec.get("dialogue_channel") or 2, levels(lin), links=lk))   # "dialogue_channel": 1 = both tracks play the mic on ch1 (camera ch2 = scratch)
        rep.append(f"{st/FPS:6.2f}-{en/FPS:6.2f}  DLG {d['clip'].split('/')[-1]} {d['in']}-{d['out']}  {L:.1f} LUFS -> {db:+.1f} dB  scale {sc(d)}%")
        t = en
    for d in s.get("vo", []):
        st = fr(d["at"]); en = st + fr(d["out"] - d["in"])
        if "gain_db" in d:   # fixed gain, e.g. measured on both channels when a 2-lav camera puts one speaker per channel
            L = float("nan"); db = d["gain_db"]   # (lufs() reads channel 1 only, which under-reads the other speaker by ~10 dB)
        else:
            L = lufs(d["clip"], d["in"], d["out"])
            db = min(spec.get("max_gain_db", 12), spec.get("target_lufs", -19) - L)
        lin = round(10 ** (db / 20), 4)
        a1.append(item(d["clip"], st, en, d["in"], 1, levels(lin))); a2.append(item(d["clip"], st, en, d["in"], spec.get("dialogue_channel") or 2, levels(lin)))   # "dialogue_channel": 1 for mono lav files
        rep.append(f"{st/FPS:6.2f}-{en/FPS:6.2f}  VO  {d['clip'].split('/')[-1]} {d['in']}-{d['out']}  {L:.1f} LUFS -> {db:+.1f} dB")
    vt = {1: v1, 2: v2, 3: v3, 4: v4, 5: v5}
    # Clips on one track must be written in time order: Premiere 26.5 imports an out-of-order track but does not
    # composite the clips after the first backwards step (Nov 2026).
    for b in sorted(s.get("broll", []), key=lambda b: b["start"]):
        st, en = fr(b["start"]), fr(b["end"])
        S = sc(b); cen = b.get("center")
        if cen is None and b.get("xoff"):   # crop-centre shift in source px (3840-wide reference), as vcrop_strip/preview_from_spec
            # Wanted Premiere Position X = 0.5 - xoff*(media_w/3840)*(S/100)/seq_w. Premiere 26.5 maps FCP center h to
            # Position X = 0.5 + h/3 (measured 2026-10-13: 3840 media at 177.78% in 2160x3840; h -0.1157 -> X 0.4614). Verify by frame.
            mw = info(b["clip"])[4]; X = 0.5 - b["xoff"] * (mw / 3840) * (S / 100) / W; cen = (round((X - 0.5) * 3, 4), 0)
        tr = b.get("track") or (2 if s.get("dialogue") else 1)   # "track": put stacked layers on V1-V3
        ex = motion(S, cen, b.get("move"), fr(b["in"]), en - st, b.get("rot", 0)) + fades(b, fr(b["in"]), en - st)
        vt[tr].append(item(b["clip"], st, en, b["in"], extra=ex, enabled=b.get("enabled", True)))
        rep.append(f"{b['start']:6.2f}-{b['end']:6.2f}  V{tr}  {b['clip'].split('/')[-1]} @ {b['in']}  scale {S}%" + ("" if b.get("enabled", True) else "  (disabled)") + (f" center {cen}" if cen else "") + f"  ({info(b['clip'])[0]:.3f} fps src)")
    for m in s.get("music", []):   # {"file": abs path, "in": src s, "start": t, "end": t, "gain_db": 0} -> stereo pair on A3/A4 (A1/A2 if no dialogue/VO)
        st, en = fr(m["start"]), fr(m["end"]); lin = round(10 ** (m.get("gain_db", 0) / 20), 4)
        si = fr(m.get("in", 0)); lv = levels(lin, fade_kf(m, si, si + en - st, lin))   # "kf": [(source s, dB)] works on music too
        if s.get("music_stereo"):   # "music_stereo": true + "lane" 0/1 on each entry -> true stereo tracks A1 and A2 (overlapping crossfades on alternate lanes)
            ln = m.get("lane", 0); ta, tb = ((a1, a2), (a3, a4))[ln]; ci = len(ta) + 1; i0 = n[0] + 1
            lk = [(i0, "audio", 2 * ln + 1, ci), (i0 + 1, "audio", 2 * ln + 2, ci)]
            ta.append(item(m["file"], st, en, m.get("in", 0), 1, lv, links=lk)); tb.append(item(m["file"], st, en, m.get("in", 0), 2, lv, links=lk))
        else:
            ta, tb = (a3, a4) if (s.get("dialogue") or s.get("vo")) else (a1, a2)
            if m.get("lane") == 1: ta, tb = a5, a6   # "lane": 1 -> second music pair after A3/A4 (A5/A6) so per-shot takes can overlap for crossfades
            ta.append(item(m["file"], st, en, m.get("in", 0), 1, lv)); tb.append(item(m["file"], st, en, m.get("in", 0), 2, lv))
        rep.append(f"{m['start']:6.2f}-{m['end']:6.2f}  MUSIC {m['file'].split('/')[-1]} @ {m.get('in', 0)}  {m.get('gain_db', 0):+.1f} dB")
    xs = []; xa = []   # "audio_tracks": [{"file", "in", "start", "end", "gain_db"}] -> one track each (A5+, or after the used A1-A4), e.g. stacked stems.
    for m in sorted(s.get("audio_tracks", []), key=lambda m: m["start"]):   # time order per track (see b-roll note); Premiere reads these as mono: re-place each with a fresh import (overwrite_clip) for stereo.
        st, en = fr(m["start"]), fr(m["end"]); lin = round(10 ** (m.get("gain_db", 0) / 20), 4)
        si = fr(m.get("in", 0)); lv = levels(lin, fade_kf(m, si, si + en - st, lin))
        if s.get("stems_stereo"):   # "stems_stereo": true + "track" n on every entry -> one true stereo track per stem (needs music_stereo or stereo_pairs for the outputs); "enabled": false keeps a stem as switched-off source
            k = m["track"] - 1; base = sum(bool(x) for x in (a1, a3, a5))
            while len(xs) <= k: xs.append(([], []))
            ta, tb = xs[k]; ci = len(ta) + 1; i0 = n[0] + 1; ti = 2 * (base + k) + 1; on = m.get("enabled", True)
            lk = [(i0, "audio", ti, ci), (i0 + 1, "audio", ti + 1, ci)]
            ta.append(item(m["file"], st, en, m.get("in", 0), 1, lv, enabled=on, links=lk)); tb.append(item(m["file"], st, en, m.get("in", 0), 2, lv, enabled=on, links=lk))
            rep.append(f"{m['start']:6.2f}-{m['end']:6.2f}  A-STEM {m['file'].split('/')[-1]}" + ("" if on else "  (disabled)")); continue
        it = item(m["file"], st, en, m.get("in", 0), 1, lv)
        if m.get("track"):   # "track": n -> share stem track n (e.g. several takes of one recorder on one track)
            while len(xa) < m["track"]: xa.append([])
            xa[m["track"] - 1].append(it)
        else: xa.append([it])
        rep.append(f"{m['start']:6.2f}-{m['end']:6.2f}  A-STEM {m['file'].split('/')[-1]}")
    for g in sorted(s.get("graphics", []), key=lambda g: g["start"]):
        st, en = fr(g["start"]), fr(g["end"])
        gt = g.get("track") or (3 if (s.get("dialogue") or any(b.get("track") for b in s.get("broll", []))) else 2)   # "track": 1-4 for the still
        vt[gt].append(still(g["file"], st, en, g.get("scale", 100), g))
        rep.append(f"{g['start']:6.2f}-{g['end']:6.2f}  GFX {g['file'].split('/')[-1]}")
    total = max([t] + [fr(b["end"]) for b in s.get("broll", [])] + [fr(g["end"]) for g in s.get("graphics", [])] + [fr(m["end"]) for m in s.get("music", [])])
    mk = "".join(f"<marker><name>{escape(m['name'])}</name><comment>{escape(m.get('comment',''))}</comment><in>{fr(m['t'])}</in><out>-1</out></marker>" for m in s.get("markers", []))
    out.append(f'<sequence id="seq-{escape(name)}"><name>{escape(name)}</name><duration>{total}</duration>{RATE}'
               f'<timecode>{RATE}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>'
               f'<media><video><format><samplecharacteristics>{RATE}<width>{W}</width><height>{H}</height>'
               f'<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics></format>'
               f'{vtracks([v1, v2, v3, v4, v5])}{EMPTY_TRACK * int(s.get("empty_top_tracks", 0))}</video><audio><numOutputChannels>2</numOutputChannels>{"<outputs><group><index>1</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>1</index></channel></group><group><index>2</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>2</index></channel></group></outputs>" if PAIRS else ""}{(strack(a1, 1) + strack(a2, 2)) if PAIRS else (track(a1) + track(a2))}{(strack(a3, 1) + strack(a4, 2)) if PAIRS else (track(a3) + track(a4))}{((strack(a5, 1) + strack(a6, 2)) if PAIRS else (track(a5) + track(a6))) if a5 else ""}{"".join(strack(x, 1) + strack(y, 2) for x, y in xs)}{"".join(track(x) for x in xa)}</audio></media>{mk}</sequence>')
    from collections import Counter
    for i, tk in enumerate([v1, v2, v3, v4, v5], 1):   # overlapping clips on one track import badly too
        sp = sorted((int(re.search(r"<start>(-?\d+)</start>", c).group(1)), int(re.search(r"<end>(-?\d+)</end>", c).group(1))) for c in tk)
        ov = [(a, b) for (a, b), (c, d) in zip(sp, sp[1:]) if c < b]
        if ov: print(f"   WARNING V{i}: {len(ov)} overlapping clip(s), first at {ov[0][0] / FPS:.2f}s")
    dup = [c for c, n in Counter(b["clip"] for b in s.get("broll", [])).items() if n > 1]
    print(f"== {name}  {total / FPS:.2f}s" + (f"  WARNING repeated b-roll: {dup}" if dup else "")); print("\n".join("   " + r for r in rep))
out.append("</xmeml>")
open(OUT, "w").write("\n".join(out))
print("wrote", OUT)
