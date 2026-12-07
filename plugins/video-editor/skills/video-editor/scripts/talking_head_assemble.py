#!/usr/bin/env python3
"""Two-camera talking-head assembler: keep ranges (A-cam time) -> xml_from_spec.py spec with pauses tightened and
every audio cut hidden by a look change (A wide / P = A punch-in / B = second angle on V2), plus picture-only angle
changes on long stretches. Dialogue always comes from the A clip (channel 1 levelled with a fixed gain_db).
Usage: vpy talking_head_assemble.py PLAN.json OUT_SPEC.json
PLAN: {"media_root", "fps", "width", "height",
       "videos": {"SEQ": {"a": "A CAM/C1.MP4", "b": "B CAM/C2.MP4", "b_offset": -0.13,   # B time = A time + b_offset (audio_sync.py)
                          "gain_db": 10, "keeps": [[in, out], [in, out, "B", "note"]],    # optional forced look + marker note
                          "max_pause": 0.9, "pause_keep": 0.5, "switch_every": 11, "switch_pause": 0.22,
                          "looks": {"A": {"scale": 50}, "P": {"scale": 70, "center": [0, 0.06]}, "B": {"scale": 50}}}}}
Keep edges should already sit in quiet (bites.py snap). Prints each piece and the look plan."""
import json, subprocess, sys
import numpy as np

plan = json.load(open(sys.argv[1])); FPS = plan["fps"]; FPS = round(FPS) * 1000 / 1001 if abs(FPS - round(FPS) * 1000 / 1001) < 0.01 else FPS
ROOT = plan["media_root"].rstrip("/"); HOP = 0.01
snap = lambda s: round(s * FPS) / FPS
_aud = {}

def energy(clip):
    if clip not in _aud:
        raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", f"{ROOT}/{clip}", "-vn", "-af", "pan=mono|c0=c0", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True).stdout
        x = np.frombuffer(raw, dtype=np.float32); n = int(16000 * HOP); m = len(x) // n
        _aud[clip] = 10 * np.log10((x[:m * n].reshape(m, n) ** 2).mean(1) + 1e-12)
    return _aud[clip]

def silences(clip, a, b, min_len, rel=12):
    """Quiet runs >= min_len inside [a, b]: energy below floor+rel dB (speech dilated by 60 ms)."""
    e = energy(clip); i0, i1 = int(a / HOP), int(b / HOP); seg = e[i0:i1]
    floor = np.percentile(seg, 5); sp = seg > floor + rel
    k = 6; spd = np.convolve(sp.astype(int), np.ones(2 * k + 1), "same") > 0
    out, j = [], 0
    while j < len(spd):
        if not spd[j]:
            s = j
            while j < len(spd) and not spd[j]: j += 1
            if (j - s) * HOP >= min_len and s > 0 and j < len(spd): out.append(((i0 + s) * HOP, (i0 + j) * HOP))
        else: j += 1
    return out

spec = {"media_root": ROOT, "fps": plan["fps"], "width": plan.get("width", 1920), "height": plan.get("height", 1080), "sequences": {}}
for name, v in plan["videos"].items():
    looks = v.get("looks", {"A": {"scale": 50}, "P": {"scale": 70, "center": [0, 0.06]}, "B": {"scale": 50}})
    maxp, keep, every = v.get("max_pause", 0.9), v.get("pause_keep", 0.5), v.get("switch_every", 11)
    tail = keep * 0.6; lead = keep - tail
    pieces = []   # [src_in, src_out, forced_look, note, seam_kind]
    for k in v["keeps"]:
        a, b = k[0], k[1]; forced = k[2] if len(k) > 2 else None; note = k[3] if len(k) > 3 else None
        cuts = [(s, e) for s, e in silences(v["a"], a, b, maxp)]
        st = a; first = True
        for s, e in cuts:
            pieces.append([st, s + tail, forced, note if first else None, "edit" if first else "pause"]); first = False; st = e - lead
        pieces.append([st, b, forced, note if first else None, "edit" if first else "pause"])
    # never leave a flash shot: undo a pause cut on either side of a piece shorter than min_shot (keep the real pause)
    mins = v.get("min_shot", 1.4); i = 1
    while i < len(pieces):
        if pieces[i][4] == "pause" and (pieces[i - 1][1] - pieces[i - 1][0] < mins or pieces[i][1] - pieces[i][0] < mins):
            pieces[i - 1][1] = pieces[i][1]; del pieces[i]
        else: i += 1
    # picture segments: split long pieces at internal short pauses near every `every` seconds
    segs = []   # (piece_idx, src_in, src_out, new_audio_cut)
    for i, (a, b, f, n, kind) in enumerate(pieces):
        a, b = snap(a), snap(b); pts = [a]
        if b - a > every * 1.5:
            q = [((s + e) / 2) for s, e in silences(v["a"], a, b, v.get("switch_pause", 0.22))]   # "switch_pause": shortest breath (s) a picture-only angle change may sit on
            t = a + every
            while t < b - every * 0.6:
                c = [x for x in q if abs(x - t) < every * 0.4 and x - pts[-1] > every * 0.5]
                if c:
                    x = min(c, key=lambda x: abs(x - t)); pts.append(snap(x)); t = x + every
                else: t += 1
        pts.append(b)
        for j in range(len(pts) - 1): segs.append((i, pts[j], pts[j + 1], j == 0))
    # look plan: every segment differs from the one before; forced looks win
    order = ["A", "B", "P", "B"]; oi = 0; prev = None; plan_looks = []
    for i, a, b, cut in segs:
        f = pieces[i][2]
        if f: lk = f
        else:
            lk = order[oi % len(order)]; oi += 1

            while lk == prev: lk = order[oi % len(order)]; oi += 1
        plan_looks.append(lk); prev = lk
    for k in range(1, len(plan_looks)):   # forced look may collide with its predecessor
        if plan_looks[k] == plan_looks[k - 1]:
            plan_looks[k - 1] = next(x for x in ("P", "A", "B") if x != plan_looks[k] and (k < 2 or x != plan_looks[k - 2]))
    dlg, br, mk = [], [], []; t = 0
    for (i, a, b, cut), lk in zip(segs, plan_looks):
        d = {"clip": v["a"], "in": round(a, 4), "out": round(b, 4), "gain_db": v.get("gain_db", 0)}
        L = looks["A"] if lk == "B" else looks[lk]
        d["scale"] = L["scale"]
        if L.get("center"): d["center"] = L["center"]
        dlg.append(d); fl = round((b - a) * FPS)
        if lk == "B":
            Lb = looks["B"]; x = {"clip": v["b"], "in": round(a + v["b_offset"], 4), "start": round(t / FPS, 4), "end": round((t + fl) / FPS, 4), "scale": Lb["scale"]}
            if Lb.get("center"): x["center"] = Lb["center"]
            br.append(x)
        if cut and pieces[i][3]: mk.append({"t": round(t / FPS, 3), "name": "COVER", "comment": pieces[i][3]})
        print(f"{name}: {t/FPS:7.2f}  {lk}  src {a:8.2f}-{b:8.2f}  {'CUT ' + pieces[i][4] if cut else 'angle'}")
        t += fl
    spec["sequences"][name] = {"dialogue": dlg, "broll": br, "markers": mk}
    print(f"{name}: {t/FPS:.1f} s, {len(pieces)} audio pieces, {len(segs)} shots\n")
json.dump(spec, open(sys.argv[2], "w"), indent=1)
