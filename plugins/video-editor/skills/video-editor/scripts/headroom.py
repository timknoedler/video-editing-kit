#!/usr/bin/env python3
"""Headroom / vertical reframe proposals for letterboxed timelines (3840x1900 sequence, 3840x2160 sources).

READ ONLY: parses an FCP XML export and the job's proxies, writes proposals (CSV/JSON/contact sheet). It never touches
Premiere, project files or source media. Apply the proposals yourself (Premiere bridge, see recipes/headroom-reframe.md).

  learn   BEFORE.xml AFTER.xml [--proxies DIR] [--job NAME] [--out DIR]
          Diff two exports of the same timeline (before / after the editor's reframing pass), measure where heads sit before and
          after each of their vertical moves, append the samples to ~/Editing-Notes/headroom/headroom_samples.csv and refit
          ~/Editing-Notes/headroom/headroom_rule.json (starts from the kit house rule). --dry-run measures without writing.
  propose XML [--proxies DIR] [--out DIR] [--tracks 1,2] [--compare EDITOR.xml] [--all-sheet]
          Measure every V1/V2 shot, propose a Center vert (and bridge Position y) per shot, flag the ones that need a
          move. --compare scores the proposals against a later export where the editor reframed by hand.

Geometry (measured 2026-11-27 on a wedding film: a clip at Scale 106, Center vert 0.088 rendered 190 px low = 0.088*2160):
  FCP XML Motion Center is normalised by the SOURCE size, (0,0) = centred, +vert = down:
      offset_px = (horiz * src_w, vert * src_h)       (independent of Scale)
  Premiere bridge Motion > Position is normalised by the SEQUENCE size:
      pos_x = 0.5 + horiz * src_w / seq_w,  pos_y = 0.5 + vert * src_h / seq_h
  Keyframe <when> values are source frames (between the clip's <in> and <out>).

Subject measurement: Apple Vision (faces + landmarks, human bodies) through a small Swift helper compiled once into
~/Library/Caches/headroom (OpenCV 5 in the venv ships no cascades; no model downloads).
"""
import argparse, csv, glob, hashlib, json, os, shutil, subprocess, sys, tempfile, urllib.parse
import xml.etree.ElementTree as ET
import numpy as np

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_DATA = os.path.join(KIT, "data")   # house rule + samples shipped with the kit (read-only)
REF = os.path.join(os.path.expanduser(os.environ.get("EDIT_NOTES") or "~/Editing-Notes"), "headroom")   # the editor's own, written by `learn`
SAMPLES = os.path.join(REF, "headroom_samples.csv")
RULE = os.path.join(REF, "headroom_rule.json")
if not os.path.exists(RULE) and os.path.exists(os.path.join(KIT_DATA, "headroom_rule.json")): RULE_READ = os.path.join(KIT_DATA, "headroom_rule.json")
else: RULE_READ = RULE
DEFAULT_RULE = {  # refit by `learn`; fractions of sequence height, 0 = top edge, head top = Vision face box top - 0.35 box
    "gap_flag": 0.07, "gap_target": 0.08, "max_move": 0.05, "up_mode": "suggest", "up_flag": 1.0, "up_target": 0.17, "up_max_face": 0.12,
    "max_up": 0.06, "min_px": 15, "min_face": 0.035}

# ------------------------------------------------------------------------------------------------ Vision helper
SWIFT = r"""
import Foundation
import Vision
import CoreGraphics
// faces W H N RAWFILE : gray8 frames back to back. Prints, per frame k (normalized, y DOWN, 0..1):
//   F k x y w h eyeY roll conf      (face box, mean eye y; eyeY -1 if no landmarks)
//   B k x y w h conf                (human body box, full body)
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
    let fr = VNDetectFaceLandmarksRequest()
    let hr = VNDetectHumanRectanglesRequest()
    hr.upperBodyOnly = false
    try? VNImageRequestHandler(cgImage: img, options: [:]).perform([fr, hr])
    for f in (fr.results ?? []) {
        let b = f.boundingBox
        var ey = -1.0
        var pts: [CGPoint] = []
        if let l = f.landmarks?.leftEye?.normalizedPoints { pts += l }
        if let r = f.landmarks?.rightEye?.normalizedPoints { pts += r }
        if !pts.isEmpty {
            let my = pts.map { Double($0.y) }.reduce(0, +) / Double(pts.count)
            ey = 1.0 - (Double(b.origin.y) + my * Double(b.size.height))
        }
        let roll = f.roll?.doubleValue ?? 0
        print(String(format: "F %d %.4f %.4f %.4f %.4f %.4f %.3f %.3f", k, b.origin.x, 1.0 - b.origin.y - b.size.height,
                     b.size.width, b.size.height, ey, roll, f.confidence))
    }
    for h in (hr.results ?? []) {
        let b = h.boundingBox
        print(String(format: "B %d %.4f %.4f %.4f %.4f %.3f", k, b.origin.x, 1.0 - b.origin.y - b.size.height,
                     b.size.width, b.size.height, h.confidence))
    }
}
"""
_EXE = []


def vision_tool():
    if _EXE: return _EXE[0]
    d = os.path.expanduser("~/Library/Caches/headroom"); os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, "faces_" + hashlib.sha1(SWIFT.encode()).hexdigest()[:10])
    if not os.path.exists(exe):
        if not shutil.which("swiftc"): sys.exit("needs swiftc (Xcode command line tools) for Apple Vision")
        print("  compiling the Vision face helper once (~1 min)...", file=sys.stderr)
        with open(exe + ".swift", "w") as f: f.write(SWIFT)
        r = subprocess.run(["swiftc", "-O", exe + ".swift", "-o", exe], capture_output=True, text=True)
        if r.returncode: sys.exit(r.stderr)
    _EXE.append(exe)
    return exe


def grab(path, times, width=1920):
    """Gray frames (n, h, w) at the given media times (s) and the frame size."""
    pr = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip().split(",")
    W0, H0 = int(pr[0]), int(pr[1]); w = min(width, W0); h = int(round(H0 * w / W0 / 2) * 2)
    out = []
    for t in times:
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "quiet", "-ss", f"{max(0, t):.3f}", "-i", path, "-frames:v", "1",
                            "-an", "-vf", f"scale={w}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True)
        b = r.stdout
        out.append(np.frombuffer(b[:w * h], np.uint8).reshape(h, w) if len(b) >= w * h else np.zeros((h, w), np.uint8))
    return np.stack(out), w, h


def detect(frames):
    """Vision on each frame -> list per frame of {'faces': [...], 'bodies': [...]} (normalized, y down)."""
    n, h, w = frames.shape
    tmp = tempfile.mkdtemp(prefix="headroom_")
    try:
        raw = os.path.join(tmp, "f.raw"); frames.tofile(raw)
        txt = subprocess.run([vision_tool(), str(w), str(h), str(n), raw], capture_output=True, text=True).stdout
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res = [{"faces": [], "bodies": []} for _ in range(n)]
    for ln in txt.splitlines():
        p = ln.split()
        if not p: continue
        if p[0] == "F":
            k = int(p[1]); x, y, fw, fh, ey, roll, c = map(float, p[2:])
            res[k]["faces"].append(dict(x=x, y=y, w=fw, h=fh, eye=ey if ey >= 0 else y + 0.42 * fh, roll=roll, conf=c))
        elif p[0] == "B":
            k = int(p[1]); x, y, bw, bh, c = map(float, p[2:])
            res[k]["bodies"].append(dict(x=x, y=y, w=bw, h=bh, conf=c))
    return res


# ------------------------------------------------------------------------------------------------ FCP XML
def _f(x, d=0.0):
    try: return float(x)
    except (TypeError, ValueError): return d


def load_xml(path):
    root = ET.parse(path).getroot()
    seq = root.find(".//sequence")
    rate = seq.find("rate"); tb = int(rate.findtext("timebase")); fps = tb * 1000 / 1001 if rate.findtext("ntsc") == "TRUE" else tb
    sc = seq.find("media/video/format/samplecharacteristics")
    SW, SH = int(sc.findtext("width")), int(sc.findtext("height"))
    files = {}
    for f in root.iter("file"):
        fid = f.get("id")
        if fid and f.find("pathurl") is not None:
            s = f.find("media/video/samplecharacteristics")
            files[fid] = dict(path=urllib.parse.unquote(f.findtext("pathurl").replace("file://localhost", "")),
                              w=int(s.findtext("width")) if s is not None else 0, h=int(s.findtext("height")) if s is not None else 0)
    clips = []
    for ti, tr in enumerate(seq.find("media/video").findall("track")):
        for c in tr.findall("clipitem"):
            s, e = int(c.findtext("start")), int(c.findtext("end"))
            fe = c.find("file")
            if s < 0 or e < 0 or fe is None or fe.get("id") not in files: continue
            fi = files[fe.get("id")]
            d = dict(track=ti + 1, start=s, end=e, i=int(c.findtext("in")), o=int(c.findtext("out")), name=c.findtext("name"),
                     enabled=c.findtext("enabled") != "FALSE", path=fi["path"], sw=fi["w"], sh=fi["h"], id=c.get("id"),
                     scale=[(None, 100.0)], center=[(None, (0.0, 0.0))], rot=[(None, 0.0)], fps=fps)
            for flt in c.findall("filter"):
                if flt.findtext("effect/effectid") != "basic": continue
                for p in flt.findall("effect/parameter"):
                    pid = p.findtext("parameterid")
                    if pid not in ("scale", "center", "rotation"): continue
                    def val(v):
                        return (_f(v.findtext("horiz")), _f(v.findtext("vert"))) if pid == "center" else _f(v.text, 100.0 if pid == "scale" else 0.0)
                    kf = [(int(_f(k.findtext("when"))), val(k.find("value"))) for k in p.findall("keyframe")]
                    if not kf and p.find("value") is not None: kf = [(None, val(p.find("value")))]
                    if kf: d[{"scale": "scale", "center": "center", "rotation": "rot"}[pid]] = kf
            clips.append(d)
    return dict(clips=clips, SW=SW, SH=SH, fps=fps)


def at(kf, src_frame):
    """Value of a keyframed param at a source frame (linear)."""
    if len(kf) == 1 or kf[0][0] is None: return kf[0][1]
    ws = [k[0] for k in kf]
    if src_frame <= ws[0]: return kf[0][1]
    if src_frame >= ws[-1]: return kf[-1][1]
    for (w0, v0), (w1, v1) in zip(kf, kf[1:]):
        if w0 <= src_frame <= w1:
            u = (src_frame - w0) / max(1, w1 - w0)
            return tuple(a + (b - a) * u for a, b in zip(v0, v1)) if isinstance(v0, tuple) else v0 + (v1 - v0) * u
    return kf[-1][1]


def to_seq(px, py, c, S, rot, cen, SW, SH):
    """Source px (y down) -> sequence px."""
    a = np.radians(rot); k = S / 100.0
    dx, dy = (px - c["sw"] / 2) * k, (py - c["sh"] / 2) * k
    x = dx * np.cos(a) - dy * np.sin(a); y = dx * np.sin(a) + dy * np.cos(a)
    return SW / 2 + x + cen[0] * c["sw"], SH / 2 + y + cen[1] * c["sh"]


def covers(c, S, rot, cen, SW, SH):
    """True if the transformed source covers the whole sequence frame (no black edges)."""
    a = np.radians(rot); k = S / 100.0
    for X, Y in ((0, 0), (SW, 0), (0, SH), (SW, SH)):
        x, y = X - SW / 2 - cen[0] * c["sw"], Y - SH / 2 - cen[1] * c["sh"]
        u = (x * np.cos(a) + y * np.sin(a)) / k; v = (-x * np.sin(a) + y * np.cos(a)) / k
        if abs(u) > c["sw"] / 2 + 0.5 or abs(v) > c["sh"] / 2 + 0.5: return False
    return True


def vert_range(c, S, rot, cen, SW, SH):
    """Allowed Center vert range keeping the frame covered (horiz fixed)."""
    vs = [v for v in np.arange(-0.25, 0.25001, 0.0005) if covers(c, S, rot, (cen[0], v), SW, SH)]
    return (min(vs), max(vs)) if vs else (cen[1], cen[1])


def find_proxy(c, proxies):
    stem = os.path.splitext(os.path.basename(c["path"]))[0]
    if proxies:
        g = sorted(glob.glob(os.path.join(glob.escape(proxies), "**", stem + "_Proxy.mov"), recursive=True))
        if g: return g[0]
    return c["path"] if os.path.exists(c["path"]) else None


# ------------------------------------------------------------------------------------------------ measuring
def sample_frames(c):
    """Source frames to measure: the keyframes of Center/Scale if animated, else 25/50/75 %."""
    lo, hi = c["i"], c["o"] - 1
    ws = sorted({w for kf in (c["center"], c["scale"]) for w, _ in kf if w is not None})
    if len(ws) >= 2:
        a, b = max(lo, ws[0]), min(hi, ws[-1]); pad = max(1, int((b - a) * 0.08))
        return [a + pad, (a + b) // 2, b - pad]
    return [int(lo + (hi - lo) * u) for u in (0.25, 0.5, 0.75)]


def subject(det, c, S, rot, cen, SW, SH, min_face):
    """Subject in sequence fractions (0 = top edge): eye-line of the main faces (largest + faces >= 60 % of it) and the
    top of the highest head among faces >= 40 % of the largest (the editor reframes for the top-most head)."""
    faces = [f for f in det["faces"] if f["h"] * c["sh"] * S / 100 / SH >= min_face and f["conf"] > 0.4]
    if not faces: return None
    big = max(f["h"] for f in faces)
    eyes, tops = [], []
    for f in faces:
        if f["h"] < 0.4 * big: continue
        # Vision's face box starts at the brows; the top of the head sits ~0.35 box heights above it
        _, ty = to_seq((f["x"] + f["w"] / 2) * c["sw"], (f["y"] - 0.35 * f["h"]) * c["sh"], c, S, rot, cen, SW, SH)
        tops.append(ty / SH)
        if f["h"] >= 0.6 * big:
            _, ey = to_seq((f["x"] + f["w"] / 2) * c["sw"], f["eye"] * c["sh"], c, S, rot, cen, SW, SH)
            eyes.append(ey / SH)
    return dict(eye=float(np.mean(eyes)), top=float(min(tops)), face=big * c["sh"] * S / 100 / SH, n=len(tops))


def measure(c, proxies, SW, SH, rule, cache):
    """Per sample frame: detections (cached per proxy+frame) -> subject positions under the clip's own motion."""
    p = find_proxy(c, proxies)
    if not p: return None
    fr = sample_frames(c)
    key = (p, tuple(fr))
    if key not in cache:
        frames, w, h = grab(p, [f / c["fps"] for f in fr])
        cache[key] = (detect(frames), frames)
    dets, frames = cache[key]
    out = []
    for f, d in zip(fr, dets):
        S, rot, cen = at(c["scale"], f), at(c["rot"], f), at(c["center"], f)
        out.append(dict(frame=f, S=S, rot=rot, cen=cen, sub=subject(d, c, S, rot, cen, SW, SH, rule["min_face"]), det=d))
    return dict(proxy=p, samples=out, frames=frames)


def room(c, m, SW, SH):
    """(lo, hi): Center vert deltas every sample can take without showing an edge (same shift on every keyframe)."""
    lo, hi = -1.0, 1.0
    for s in m["samples"]:
        a, b = vert_range(c, s["S"], s["rot"], s["cen"], SW, SH)
        lo, hi = max(lo, a - s["cen"][1]), min(hi, b - s["cen"][1])
    return (lo, hi) if lo <= hi else (0.0, 0.0)


def propose_shot(c, m, SW, SH, rule):
    """Two-sided head-room rule learned from the editor (Center vert delta, same shift on every keyframe):
    DOWN when the top-most head is closer than gap_flag to the top edge (or cut): to gap_target, at most max_move.
    UP on wide/full-length shots (largest face < up_max_face) whose head top sits lower than up_flag: to up_target,
    at most max_up. Both limited by the spare picture."""
    subs = [s for s in m["samples"] if s["sub"]]
    lo, hi = room(c, m, SW, SH)
    base = dict(delta=0.0, conf=0.0, need=False, eye=None, top=None, face=None, room_px=round(hi * c["sh"]),
                room_up_px=round(-lo * c["sh"]), clamped=False, want=None)
    if not subs: return {**base, "why": "no face"}
    hit = len(subs) / len(m["samples"])
    top = float(np.median([s["sub"]["top"] for s in subs]))
    eye = float(np.median([s["sub"]["eye"] for s in subs])); face = float(np.median([s["sub"]["face"] for s in subs]))
    spread = float(np.std([s["sub"]["top"] for s in subs])) if len(subs) > 1 else 0.0
    why, want, cap = [], 0.0, 0.0
    if top < rule["gap_flag"]:
        want = (rule["gap_target"] - top) * SH / c["sh"]; cap = min(hi, rule["max_move"])
        delta = float(min(max(want, 0.0), cap)); tgt = rule["gap_target"]
    elif top > rule["up_flag"] and face < rule["up_max_face"]:
        want = (rule["up_target"] - top) * SH / c["sh"]; cap = min(-lo, rule["max_up"])
        delta = float(max(min(want, 0.0), -cap)); tgt = rule["up_target"]
    else:
        delta, tgt = 0.0, None
    clamped = abs(want) > cap + 1e-4 and tgt is not None
    need = abs(delta) * c["sh"] >= rule["min_px"]
    if need and delta < 0 and rule.get("up_mode", "suggest") != "flag":
        need = False; why.append("optional UP: the editor lifts some wides like this, not most")
    conf = hit * min(1.0, face / 0.06) * max(0.0, 1 - spread / 0.1)
    if need and clamped: why.append(f"capped at {round(abs(delta) * c['sh'])} px; Scale would be the editor's call")
    if tgt is not None and not need: why.append("wants a move but no room")
    if spread > 0.05: why.append("subject moves a lot")
    if hit < 1: why.append(f"face in {len(subs)}/{len(m['samples'])} samples")
    return {**base, "delta": round(delta, 4), "conf": round(conf, 2), "need": need, "why": "; ".join(why), "eye": eye,
            "top": top, "face": face, "clamped": clamped, "want": tgt}


# ------------------------------------------------------------------------------------------------ helpers
def ts(frames, fps):
    s = frames / fps
    return f"{int(s // 60)}:{s % 60:05.2f}"


def visible(clips, c):
    """False if a higher enabled video clip covers this one for its whole span."""
    for o in clips:
        if o["track"] > c["track"] and o["enabled"] and o["start"] <= c["start"] and o["end"] >= c["end"] and o["sw"] >= 1920:
            return False
    return True


def candidates(X, tracks):
    out = []
    for c in X["clips"]:
        if c["track"] not in tracks or not c["enabled"]: continue
        if c["sw"] < c["sh"] or c["sw"] < 1920: continue                  # vertical/rotated or graphics
        if not os.path.splitext(c["path"])[1].lower() in (".mp4", ".mov", ".mxf"): continue
        out.append(c)
    return out


def match(A, b):
    """Clip in A matching clip b of B (same source, same track, same sync offset, overlapping)."""
    for a in A:
        if a["name"] == b["name"] and a["track"] == b["track"] and abs((a["i"] - a["start"]) - (b["i"] - b["start"])) <= 1 \
                and a["start"] < b["end"] and b["start"] < a["end"]:
            return a
    return None


def vdiff(a, b):
    """Mean vertical Center change between two versions of a clip (over b's keyframes)."""
    ws = [w for w, _ in b["center"] if w is not None] or [(b["i"] + b["o"]) // 2]
    return float(np.mean([at(b["center"], w)[1] - at(a["center"], w)[1] for w in ws]))


def draw_frame(m, c, si, cen_shift, SW, SH, rule, width=640, label=""):
    """Render one sample as it sits in the sequence frame (proxy -> letterbox) with an optional vertical shift."""
    import cv2
    s = m["samples"][si]; fr = m["frames"][si]; fh, fw = fr.shape
    k = width / SW; Hh = int(round(SH * k))
    S = s["S"] / 100 * c["sw"] / fw * k
    a = np.radians(s["rot"]); cen = (s["cen"][0], s["cen"][1] + cen_shift)
    tx = SW / 2 * k + cen[0] * c["sw"] * k; ty = SH / 2 * k + cen[1] * c["sh"] * k
    M = np.array([[S * np.cos(a), -S * np.sin(a), 0], [S * np.sin(a), S * np.cos(a), 0]])
    M[:, 2] = [tx, ty] - M[:, :2] @ np.array([fw / 2, fh / 2])
    img = cv2.cvtColor(cv2.warpAffine(fr, M, (width, Hh), borderValue=0), cv2.COLOR_GRAY2BGR)
    for f in (1 / 3, ):
        cv2.line(img, (0, int(Hh * f)), (width, int(Hh * f)), (90, 90, 90), 1)
    if s["sub"]:  # orange = top of the highest head after the shift
        y = int((s["sub"]["top"] + cen_shift * c["sh"] / SH) * Hh)
        cv2.line(img, (0, y), (width, y), (0, 160, 255), 1)
    yt = int(rule["gap_target"] * Hh)  # green ticks = learned head-room target (down); blue = up target
    yu = int(rule["up_target"] * Hh)
    cv2.line(img, (0, yu), (16, yu), (255, 160, 0), 2); cv2.line(img, (width - 16, yu), (width, yu), (255, 160, 0), 2)
    cv2.line(img, (0, yt), (16, yt), (0, 255, 0), 2); cv2.line(img, (width - 16, yt), (width, yt), (0, 255, 0), 2)
    cv2.putText(img, label, (6, Hh - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def sheet(rows, path, cols=3):
    import cv2
    if not rows: return
    w = max(sum(im.shape[1] + 10 for im in imgs) for _, imgs in rows)
    out = []
    for title, imgs in rows:
        band = np.full((22, w, 3), 30, np.uint8)
        cv2.putText(band, title, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
        line = np.full((imgs[0].shape[0], w, 3), 30, np.uint8); x = 0
        for im in imgs:
            line[:, x:x + im.shape[1]] = im; x += im.shape[1] + 10
        out += [band, line, np.full((8, w, 3), 30, np.uint8)]
    cv2.imwrite(path, np.vstack(out), [cv2.IMWRITE_JPEG_QUALITY, 85])


def load_rule(path=None):
    p = path or RULE_READ
    if os.path.exists(p):
        with open(p) as f: return {**DEFAULT_RULE, **json.load(f)}
    return dict(DEFAULT_RULE)


# ------------------------------------------------------------------------------------------------ learn
def cmd_learn(a):
    A, B = load_xml(a.before), load_xml(a.after)
    SW, SH = B["SW"], B["SH"]; rule = load_rule(a.rule); cache = {}
    os.makedirs(a.out, exist_ok=True)
    moved, kept = [], []
    for b in candidates(B, a.tracks):
        o = match(A["clips"], b)
        if not o: continue
        dv = vdiff(o, b)
        (moved if abs(dv) > 0.003 else kept).append((o, b, dv))
    print(f"{len(moved)} shots moved vertically, {len(kept)} untouched")
    rows, recs, sheet_rows = [], [], []
    for o, b, dv in moved + kept:
        mb = measure(b, a.proxies, SW, SH, rule, cache)
        if not mb: continue
        ma = measure(o, a.proxies, SW, SH, rule, cache)
        sa = [s["sub"] for s in ma["samples"] if s["sub"]]; sb = [s["sub"] for s in mb["samples"] if s["sub"]]
        if not sa or not sb:
            if abs(dv) > 0.003: print(f"  {b['name']:14} V{b['track']} {ts(b['start'], B['fps'])}: moved {dv:+.3f}, no face measured")
            continue
        r = dict(job=a.job, clip=b["name"], track=b["track"], tl=round(b["start"] / B["fps"], 2), moved=int(abs(dv) > 0.003),
                 dv=round(dv, 4), eye_before=round(np.median([s["eye"] for s in sa]), 4), eye_after=round(np.median([s["eye"] for s in sb]), 4),
                 top_before=round(float(np.median([s["top"] for s in sa])), 4), top_after=round(float(np.median([s["top"] for s in sb])), 4),
                 room_before_px=round(room(o, ma, SW, SH)[1] * o["sh"]), room_after_px=round(room(b, mb, SW, SH)[1] * b["sh"]),
                 face=round(np.median([s["face"] for s in sb]), 4), n_faces=max(s["n"] for s in sb),
                 scale_after=round(float(np.median([s["S"] for s in mb["samples"]])), 1),
                 rot_after=round(float(np.median([s["rot"] for s in mb["samples"]])), 1))
        recs.append(r)
        if r["moved"]:
            print(f"  {b['name']:14} V{b['track']} {ts(b['start'], B['fps']):>8}  dv {dv:+.4f}  eye {r['eye_before']:.3f} -> {r['eye_after']:.3f}"
                  f"  head-top {r['top_before']:+.3f} -> {r['top_after']:+.3f}  face {r['face']:.3f}  S{r['scale_after']} R{r['rot_after']}")
            mid = len(mb["samples"]) // 2
            sheet_rows.append((f"{b['name']} V{b['track']} {ts(b['start'], B['fps'])}  the editor moved {dv:+.3f}",
                               [draw_frame(ma, o, mid, 0, SW, SH, rule, label="before"),
                                draw_frame(mb, b, mid, 0, SW, SH, rule, label="the editor")]))
    mv = [r for r in recs if r["moved"]]; kp = [r for r in recs if not r["moved"]]
    if mv:
        ea = np.array([r["eye_after"] for r in mv]); fa = np.array([r["face"] for r in mv])
        print(f"\nafter the editor's moves: eye-line median {np.median(ea):.3f} (IQR {np.percentile(ea, 25):.3f}-{np.percentile(ea, 75):.3f}),"
              f" head-top median {np.median([r['top_after'] for r in mv]):.3f}")
        print(f"before them:       eye-line median {np.median([r['eye_before'] for r in mv]):.3f}, head-top median {np.median([r['top_before'] for r in mv]):.3f}")
    if kp:
        print(f"untouched shots:   eye-line median {np.median([r['eye_after'] for r in kp]):.3f} "
              f"(IQR {np.percentile([r['eye_after'] for r in kp], 25):.3f}-{np.percentile([r['eye_after'] for r in kp], 75):.3f}, n={len(kp)})")
    with open(os.path.join(a.out, "headroom_learn.csv"), "w", newline="") as f:
        if recs:
            w = csv.DictWriter(f, fieldnames=list(recs[0])); w.writeheader(); w.writerows(recs)
    sheet(sheet_rows, os.path.join(a.out, "headroom_learn_sheet.jpg"))
    print(f"wrote {a.out}/headroom_learn.csv and headroom_learn_sheet.jpg")
    if a.dry_run:
        print("dry run: rule this job alone would give ->"); globals()["RULE"] = os.path.join(a.out, "headroom_rule_dry.json")
        fit([{k: str(v) for k, v in r.items()} for r in recs]); return
    save_samples(a.job, recs)


def save_samples(job, recs):
    """Append samples (replacing this job's earlier rows) and refit the rule."""
    old = []
    os.makedirs(REF, exist_ok=True)
    if not os.path.exists(SAMPLES) and os.path.exists(os.path.join(KIT_DATA, "headroom_samples.csv")):
        import shutil; shutil.copy(os.path.join(KIT_DATA, "headroom_samples.csv"), SAMPLES)
    if os.path.exists(SAMPLES):
        with open(SAMPLES) as f: old = [r for r in csv.DictReader(f) if r["job"] != job]
    allr = old + [{k: str(v) for k, v in r.items()} for r in recs]
    keys = list(dict.fromkeys(k for r in allr for k in r))
    with open(SAMPLES, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, restval=""); w.writeheader(); w.writerows(allr)
    fit(allr)


def _threshold(pos, neg, grid, below=True):
    """Threshold on head-top that best separates moved (pos) from untouched (neg) shots (balanced accuracy)."""
    best = None
    for th in grid:
        tp = sum((x < th) if below else (x > th) for x in pos) / len(pos)
        tn = sum((x >= th) if below else (x <= th) for x in neg) / max(1, len(neg))
        if best is None or tp + tn > best[0] + 1e-9: best = (tp + tn, float(th), tp, tn)
    return best


def fit(rows):
    """Refit the two-sided rule from all samples (~/Editing-Notes/headroom/headroom_samples.csv).
    Targets = median head top after the editor's moves that didn't hit the frame limit; flags = head-top thresholds that best
    separate the shots the editor moved from the ones they left alone (that had room to move); caps = their largest move."""
    rule = load_rule()
    g = lambda r, k, d=0.0: float(r[k]) if r.get(k) not in (None, "") else d
    dn = [r for r in rows if str(r["moved"]) == "1" and g(r, "dv") > 0]
    up = [r for r in rows if str(r["moved"]) == "1" and g(r, "dv") < 0]
    kept = [r for r in rows if str(r["moved"]) == "0"]
    rep = {}
    if len(dn) >= 4:
        free = [r for r in dn if g(r, "room_after_px", 999) >= rule["min_px"]] or dn
        rule["gap_target"] = round(float(np.median([g(r, "top_after") for r in free])), 3)
        b = _threshold([g(r, "top_before") for r in dn], [g(r, "top_before") for r in kept if g(r, "room_before_px", 999) >= rule["min_px"]],
                       np.arange(0.0, 0.151, 0.005))
        rule["gap_flag"] = round(max(b[1], rule["gap_target"] - 0.01), 3)
        hr = [g(r, "dv") for r in dn if g(r, "top_before") < rule["gap_flag"]]
        if hr: rule["max_move"] = round(float(np.percentile(hr, 75)), 3)   # their typical big move, not the outlier
        rep["down"] = dict(moves=len(dn), caught=round(float(b[2]), 2), left_alone=round(float(b[3]), 2))
    if len(up) >= 4:
        rule["up_max_face"] = round(float(np.percentile([g(r, "face") for r in up], 90)) + 0.01, 3)
        free = [r for r in up if g(r, "room_up_px", 999) - abs(g(r, "dv")) * 2160 >= rule["min_px"]] or up
        rule["up_target"] = round(float(np.median([g(r, "top_after") for r in free])), 3)
        neg = [g(r, "top_before") for r in kept if g(r, "face") < rule["up_max_face"] and g(r, "room_up_px", 999) >= rule["min_px"]]
        b = _threshold([g(r, "top_before") for r in up], neg, np.arange(0.12, 0.401, 0.005), below=False)
        rule["up_flag"] = round(max(b[1], rule["up_target"] + 0.01), 3)
        rule["max_up"] = round(float(np.percentile([abs(g(r, "dv")) for r in up], 75)), 3)
        rep["up"] = dict(moves=len(up), caught=round(float(b[2]), 2), left_alone=round(float(b[3]), 2))
        # head position alone doesn't predict the editor's UP moves unless it leaves most similar shots alone
        rule["up_mode"] = "flag" if b[3] >= 0.8 else "suggest"
    rule["fit"] = dict(jobs=sorted({r["job"] for r in rows}), samples=len(rows), **rep)
    with open(RULE, "w") as fh: json.dump(rule, fh, indent=1)
    print(f"rule -> {RULE}:\n  DOWN when head top < {rule['gap_flag']} -> {rule['gap_target']} (max {rule['max_move']} vert) {rep.get('down')}"
          f"\n  UP when head top > {rule['up_flag']} and face < {rule['up_max_face']} -> {rule['up_target']} (max {rule['max_up']}) {rep.get('up')}")
    return rule


# ------------------------------------------------------------------------------------------------ learn from a finished film
TICKS = 254016000000  # Premiere ticks per second


def load_prproj(path, seq_name=None):
    """Video clips of one sequence in a .prproj (read only): track, start/end s, name, Motion Position/Scale/Rotation
    (normalized Position as stored; lists of values when keyframed)."""
    import gzip
    raw = open(path, "rb").read()
    r = ET.fromstring(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    O = {x.get("ObjectID"): x for x in r if x.get("ObjectID")}; U = {x.get("ObjectUID"): x for x in r if x.get("ObjectUID")}
    ref = lambda e: O.get(e.get("ObjectRef")) if e.get("ObjectRef") else U.get(e.get("ObjectURef"))

    def vals(q):
        k = (q.findtext("Keyframes") or "").strip(";")
        if k: return [e.split(",")[1] for e in k.split(";") if "," in e]
        st = q.findtext("StartKeyframe") or ""
        return [st.split(",")[1]] if "," in st else []
    seqs = []
    for sq in r.findall("Sequence"):
        g = [ref(t) for t in sq.iter("Second") if ref(t) is not None and "VideoTrackGroup" in ref(t).tag]
        if not g: continue
        fr = g[0].find("FrameRect")
        if fr is None: continue
        SW, SH = map(int, fr.text.split(",")[2:])
        clips = []
        for ti, t in enumerate(g[0].iter("Track")):
            T = ref(t)
            if T is None: continue
            for it in T.iter("TrackItem"):
                I = ref(it)
                if I is None or "VideoClipTrackItem" not in I.tag: continue
                ti_ = I.find(".//TrackItem"); sc = I.find(".//SubClip"); co = I.find(".//Components")
                if ti_ is None or sc is None or co is None or ref(sc) is None or ref(co) is None: continue
                d = dict(track=ti + 1, start=int(ti_.findtext("Start")) / TICKS, end=int(ti_.findtext("End")) / TICKS,
                         name=ref(sc).findtext("Name") or "?", pos=[(0.5, 0.5)], scale=[100.0], rot=[0.0])
                for k in ref(co).iter("Component"):
                    m = ref(k)
                    if m is None or m.findtext("MatchName") != "AE.ADBE Motion": continue
                    for pr in m.iter("Param"):
                        q = ref(pr)
                        if q is None: continue
                        nm, v = q.findtext("Name"), vals(q)
                        try:
                            if nm == "Position" and v: d["pos"] = [tuple(map(float, x.split(":"))) for x in v]
                            elif nm == "Scale" and v: d["scale"] = [float(x) for x in v]
                            elif nm == "Rotation" and v: d["rot"] = [float(x) for x in v]
                        except ValueError: pass
                clips.append(d)
        seqs.append(dict(name=sq.findtext("Name"), SW=SW, SH=SH, clips=clips))
    if seq_name: seqs = [q for q in seqs if q["name"] == seq_name]
    else: seqs = sorted([q for q in seqs if q["SW"] >= 3000], key=lambda q: -len(q["clips"]))[:1]
    if not seqs: sys.exit("sequence not found")
    return seqs[0]


def subject_frame(det, min_face):
    """Subject straight from a rendered frame (fractions of the frame, 0 = top)."""
    faces = [f for f in det["faces"] if f["h"] >= min_face and f["conf"] > 0.4]
    if not faces: return None
    big = max(f["h"] for f in faces)
    tops = [f["y"] - 0.35 * f["h"] for f in faces if f["h"] >= 0.4 * big]
    eyes = [f["eye"] for f in faces if f["h"] >= 0.6 * big]
    return dict(top=float(min(tops)), eye=float(np.mean(eyes)), face=big, n=len(tops))


def cmd_learn_render(a):
    """The editor's finished film: project + its final export. A vertical move is a pure shift, so the head position before
    the move = position in the render minus the Position offset. Static Position clips only (keyframed ones are skipped)."""
    Q = load_prproj(a.project, a.sequence); SW, SH = Q["SW"], Q["SH"]; rule = load_rule(a.rule)
    vid = [c for c in Q["clips"] if os.path.splitext(c["name"])[1].lower() in (".mp4", ".mov", ".mxf")]
    print(f"sequence '{Q['name']}' {SW}x{SH}: {len(vid)} camera clips")
    os.makedirs(a.out, exist_ok=True)
    recs, sheet_rows, skipped = [], [], 0
    src = dict(sw=3840, sh=2160)                      # FX3/FX30 4K 16:9 assumed (proxies scale to frame)
    for n, c in enumerate(sorted(vid, key=lambda c: c["start"])):
        if len(set(c["pos"])) > 1 or len(set(c["scale"])) > 1: skipped += 1; continue
        ts_ = [c["start"] + (c["end"] - c["start"]) * u for u in (0.25, 0.5, 0.75)]
        top_at = lambda t: max((o for o in vid if o["start"] <= t < o["end"]), key=lambda o: o["track"], default=None)
        ts_ = [t for t in ts_ if top_at(t) is c]
        if not ts_ or c["end"] - c["start"] < 0.4: continue
        frames, w, h = grab(a.render, ts_)
        subs = [subject_frame(d, rule["min_face"]) for d in detect(frames)]
        sb = [x for x in subs if x]
        if not sb: continue
        dy = (c["pos"][0][1] - 0.5) * SH; dx = (c["pos"][0][0] - 0.5) * SW
        S, rot = c["scale"][0], c["rot"][0]
        cen = (dx / src["sh"] * 0 + dx / src["sw"], dy / src["sh"])
        lo, hi = vert_range(src, S, rot, (cen[0], 0.0), SW, SH)
        top_a = float(np.median([x["top"] for x in sb])); eye_a = float(np.median([x["eye"] for x in sb]))
        r = dict(job=a.job, clip=c["name"], track=c["track"], tl=round(c["start"], 2), moved=int(abs(dy) > 3),
                 dv=round(dy / src["sh"], 4), eye_before=round(eye_a - dy / SH, 4), eye_after=round(eye_a, 4),
                 top_before=round(top_a - dy / SH, 4), top_after=round(top_a, 4),
                 room_before_px=round(hi * src["sh"]), room_after_px=round((hi - cen[1]) * src["sh"]),
                 face=round(float(np.median([x["face"] for x in sb])), 4), n_faces=max(x["n"] for x in sb),
                 scale_after=round(S, 1), rot_after=round(rot, 1), room_up_px=round(-lo * src["sh"]))
        recs.append(r)
        if r["moved"]:
            print(f"  {c['name']:14} V{c['track']} {ts(c['start'], 1):>8}  {'DOWN' if dy > 0 else 'UP  '} {abs(dy):4.0f}px  head-top "
                  f"{r['top_before']:+.3f} -> {r['top_after']:+.3f}  eye {r['eye_before']:.3f} -> {r['eye_after']:.3f}  face {r['face']:.3f}  S{S:g} R{rot:g}")
            import cv2
            k = len(ts_) // 2; im = cv2.cvtColor(cv2.resize(frames[k], (640, int(640 * SH / SW))), cv2.COLOR_GRAY2BGR)
            for yy, col in ((top_a, (0, 160, 255)), (top_a - dy / SH, (80, 80, 255))):
                cv2.line(im, (0, int(yy * im.shape[0])), (640, int(yy * im.shape[0])), col, 1)
            sheet_rows.append((f"{c['name']} V{c['track']} {ts(c['start'], 1)} {'DOWN' if dy > 0 else 'UP'} {abs(dy):.0f}px "
                               f"(orange = head now, red = before)", [im]))
    print(f"{skipped} clips with keyframed Position/Scale skipped")
    mv = [r for r in recs if r["moved"]]
    for lab, sel in (("moved DOWN", [r for r in mv if r["dv"] > 0]), ("moved UP", [r for r in mv if r["dv"] < 0]),
                     ("untouched", [r for r in recs if not r["moved"]])):
        if sel:
            tb = [r["top_before"] for r in sel]; tA = [r["top_after"] for r in sel]
            print(f"{lab:11} n={len(sel):3}  head-top before median {np.median(tb):.3f} (IQR {np.percentile(tb, 25):.3f}-{np.percentile(tb, 75):.3f})"
                  f"  after {np.median(tA):.3f}")
    base = os.path.join(a.out, f"headroom_learn_{a.job}")
    with open(base + ".csv", "w", newline="") as f:
        if recs: w = csv.DictWriter(f, fieldnames=list(recs[0])); w.writeheader(); w.writerows(recs)
    for k in range(0, len(sheet_rows), 16): sheet(sheet_rows[k:k + 16], f"{base}_sheet{k // 16 + 1}.jpg")
    print(f"wrote {base}.csv + sheets")
    if not a.dry_run: save_samples(a.job, recs)

# ------------------------------------------------------------------------------------------------ propose
def cmd_propose(a):
    X = load_xml(a.xml); SW, SH = X["SW"], X["SH"]; rule = load_rule(a.rule); cache = {}
    T = load_xml(a.compare) if a.compare else None
    os.makedirs(a.out, exist_ok=True)
    shots = [c for c in candidates(X, a.tracks) if visible(X["clips"], c)]
    rows, sheet_rows, cmp = [], [], []
    for n, c in enumerate(shots):
        m = measure(c, a.proxies, SW, SH, rule, cache)
        if not m: continue
        p = propose_shot(c, m, SW, SH, rule)
        cen_now = [v for _, v in c["center"]]
        new = [(round(h, 4), round(v + p["delta"], 4)) for h, v in cen_now]
        pos = [(round(0.5 + h * c["sw"] / SW, 4), round(0.5 + v * c["sh"] / SH, 4)) for h, v in new]
        r = dict(shot=n + 1, clip=c["name"], track=c["track"], tc=ts(c["start"], X["fps"]), clip_id=c["id"],
                 scale="/".join(f"{v:g}" for _, v in c["scale"]), rot="/".join(f"{v:g}" for _, v in c["rot"]),
                 vert_now="/".join(f"{v:.4f}" for _, v in cen_now), vert_new="/".join(f"{v:.4f}" for _, v in new),
                 delta=p["delta"], delta_px=round(p["delta"] * c["sh"]), eye=None if p["eye"] is None else round(p["eye"], 3),
                 head_top=None if p["top"] is None else round(p["top"], 3), face=None if p["face"] is None else round(p["face"], 3),
                 target=p["want"], room_px=p["room_px"], room_up_px=p["room_up_px"],
                 need=int(p["need"]), conf=p["conf"], pos_new=" ".join(f"[{x:.4f}, {y:.4f}]" for x, y in pos),
                 keyframes="/".join(str(w) for w, _ in c["center"]) if c["center"][0][0] is not None else "", note=p["why"])
        if T:
            t = match(T["clips"], c)
            r["tim_delta"] = round(vdiff(c, t), 4) if t else None
            if t: cmp.append((r, c, m, t))
        rows.append(r)
        if p["need"] or p["delta"] < 0 or a.all_sheet or (T and r.get("tim_delta") and abs(r["tim_delta"]) > 0.003):
            mid = len(m["samples"]) // 2
            imgs = [draw_frame(m, c, mid, 0, SW, SH, rule, label="now"),
                    draw_frame(m, c, mid, p["delta"], SW, SH, rule, label=f"proposed {p['delta']:+.3f}")]
            if T and r.get("tim_delta") is not None and abs(r["tim_delta"]) > 0.003:
                imgs.append(draw_frame(m, c, mid, r["tim_delta"], SW, SH, rule, label=f"the editor {r['tim_delta']:+.3f}"))
            sheet_rows.append((f"#{n + 1} {c['name']} V{c['track']} {r['tc']}  head top {r['head_top']}  conf {p['conf']}"
                               + ("  NEEDS MOVE" if p["need"] else ""), imgs))
        print(f"\r  measured {n + 1}/{len(shots)}", end="", file=sys.stderr)
    print(file=sys.stderr)
    base = os.path.join(a.out, "headroom_" + os.path.splitext(os.path.basename(a.xml))[0])
    with open(base + ".csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    with open(base + ".json", "w") as f:
        json.dump(dict(xml=a.xml, rule=rule, seq=[SW, SH], shots=rows), f, indent=1)
    # sheet in pages of 12 rows
    for k in range(0, len(sheet_rows), 12):
        sheet(sheet_rows[k:k + 12], f"{base}_sheet{k // 12 + 1}.jpg")
    need = [r for r in rows if r["need"]] + [r for r in rows if not r["need"] and r["delta"] < 0]
    print(f"{len(rows)} shots measured, {sum(1 for r in rows if r['eye'] is not None)} with faces, "
          f"{sum(r['need'] for r in rows)} flagged, {sum(1 for r in rows if not r['need'] and r['delta'] < 0)} optional UP")
    print(f"{'#':>3} {'clip':14} {'V':2} {'tc':>8} {'vert now':>16} {'proposed':>16} {'px':>5} {'top':>6} {'conf':>5}  note")
    for r in need:
        print(f"{r['shot']:>3} {r['clip']:14} {r['track']:<2} {r['tc']:>8} {r['vert_now']:>16} {r['vert_new']:>16} {r['delta_px']:>+5} "
              f"{r['head_top']:>6} {r['conf']:>5}  {r['note']}")
    if T:
        tm = [x for x in cmp if x[0]["tim_delta"] is not None and abs(x[0]["tim_delta"]) > 0.003]
        print(f"\nvs the editor's pass: they moved {len(tm)} of these shots")
        hit = 0
        for r, c, m, t in tm:
            agree = r["need"] and np.sign(r["delta"]) == np.sign(r["tim_delta"])
            hit += agree
            print(f"  {r['clip']:14} V{r['track']} {r['tc']:>8}  the editor {r['tim_delta']:+.4f}  proposed {r['delta']:+.4f}"
                  f"{' (flagged)' if r['need'] else ' (not flagged)'}  head top {r['head_top']}  room {r['room_px']} px  {r['note']}")
        fl = [r for r in rows if r["need"]]
        extra = [r for r in fl if not (r.get("tim_delta") and abs(r["tim_delta"]) > 0.003)]
        print(f"  flagged and same direction as the editor: {hit}/{len(tm)}; flagged shots the editor left alone: {len(extra)}")
    print(f"wrote {base}.csv/.json and {len(range(0, len(sheet_rows), 12))} sheet page(s)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("learn", "learn-render", "propose"):
        p = sp.add_parser(name)
        if name == "learn": p.add_argument("before"); p.add_argument("after"); p.add_argument("--job", required=True)
        elif name == "learn-render":
            p.add_argument("project"); p.add_argument("render"); p.add_argument("--job", required=True)
            p.add_argument("--sequence", help="sequence name (default: the largest 4K-wide one)")
        else: p.add_argument("xml"); p.add_argument("--compare"); p.add_argument("--all-sheet", action="store_true")
        p.add_argument("--proxies"); p.add_argument("--out", default="."); p.add_argument("--rule")
        p.add_argument("--tracks", default="1,2", type=lambda s: [int(x) for x in s.split(",")])
        p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    {"learn": cmd_learn, "learn-render": cmd_learn_render, "propose": cmd_propose}[a.cmd](a)


if __name__ == "__main__":
    main()
