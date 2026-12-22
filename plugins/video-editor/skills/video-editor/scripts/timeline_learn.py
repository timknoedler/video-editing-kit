#!/usr/bin/env python3
"""Read an editor's own finished Premiere timelines (.prproj, read only, no Premiere) and measure HOW the edit is built:
cut rhythm, layers, audio sources, clip gain, crossfades, J/L cuts, camera sound under picture, music edits.
Nested sequences are flattened into the parent's time. Run it on two or three films the editor is proud of and put the numbers in
their MY_PREFERENCES.md: they are a better build target than any house default. Sources are sorted into music / sfx / lav / camera
by file name (the MUSIC, SFX and REC patterns below): adjust them if the summary puts a recorder under music.
Usage: vpy timeline_learn.py PROJECT.prproj [--seq NAME] [--end SECONDS] [--json OUT.json] [--list]
       vpy timeline_learn.py --summary a.json b.json ...    (side by side)"""
import gzip, json, os, re, statistics as st, sys, xml.etree.ElementTree as ET
TICKS = 254016000000
MUSIC = re.compile(r"musicbed|artlist|soundstripe|epidemic|instrumental|\bfeat\b|-feat-|song|music|\bmix\b|master", re.I)
SFX = re.compile(r"sfx|whoosh|riser|impact|swoosh|hit|boom|ambience|room ?tone", re.I)
REC = re.compile(r"(^REC\d|DR\d|^ZOOM|^ZM|TASCAM|_D\.wav|\.wav$|\.WAV$|\.mp3$|\.m4a$)", re.I)


def load(path):
    raw = open(path, "rb").read()
    r = ET.fromstring(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    O = {x.get("ObjectID"): x for x in r if x.get("ObjectID")}; U = {x.get("ObjectUID"): x for x in r if x.get("ObjectUID")}
    ref = lambda e: None if e is None else (O.get(e.get("ObjectRef")) if e.get("ObjectRef") else U.get(e.get("ObjectURef")))
    seq_by_uid = {s.get("ObjectUID"): s for s in r.findall("Sequence")}

    def media_of(src):
        """Source object -> (kind, name/path)."""
        if src is None: return ("?", "?")
        if "SequenceSource" in src.tag:
            s = src.find(".//Sequence"); s = ref(s) if s is not None else None
            return ("seq", s.get("ObjectUID") if s is not None else "?")
        m = src.find(".//Media"); m = ref(m) if m is not None else None
        if m is None: return ("?", "?")
        return ("file", m.findtext("FilePath") or m.findtext("ActualMediaFilePath") or m.findtext("Title") or "?")

    def xfade(e, tag):
        h = e.find(".//" + tag); t = ref(h) if h is not None else None
        if t is None: return None
        ti = t.find(".//TrackItem")
        return dict(name=t.findtext(".//MatchName") or t.findtext(".//DisplayName"),
                    dur=(int(ti.findtext("End") or 0) - int(ti.findtext("Start") or 0)) / TICKS)

    def item(I, kind):
        ti = I.find(".//TrackItem"); sc = ref(I.find(".//SubClip"))
        if ti is None or sc is None: return None
        clip = ref(sc.find("Clip")); src = ref(clip.find(".//Source")) if clip is not None and clip.find(".//Source") is not None else None
        mk, mp = media_of(src)
        d = dict(kind=kind, start=int(ti.findtext("Start") or 0) / TICKS, end=int(ti.findtext("End") or 0) / TICKS,
                 name=sc.findtext("Name") or "?", src_kind=mk, src=mp,
                 cin=int(clip.findtext(".//InPoint") or 0) / TICKS if clip is not None else 0.0,
                 head=xfade(I, "HeadTransition"), tail=xfade(I, "TailTransition"))
        if kind == "a" and clip is not None:
            g = clip.findtext("Gain"); d["gain_db"] = round(20 * __import__("math").log10(float(g)), 1) if g else 0.0
            co = ref(I.find(".//Components")); kf = 0; fx = []
            if co is not None:
                for c in co.iter("Component"):
                    C = ref(c)
                    if C is None: continue
                    fx.append(C.findtext(".//DisplayName") or C.findtext(".//MatchName") or C.tag)
                    for p in C.iter():
                        q = ref(p) if p.get("ObjectRef") else None
                        if q is not None and "Param" in q.tag and (q.findtext("Keyframes") or "").count(";") > 1: kf += 1
            d["vol_kf"] = kf; d["fx"] = fx
        if kind == "v":
            dis = I.find(".//Disabled"); d["disabled"] = (dis is not None and dis.text == "true")
        return d

    seqs = {}
    for s in r.findall("Sequence"):
        tr = {"v": [], "a": []}
        for g in s.iter("Second"):
            G = ref(g)
            if G is None: continue
            k = "v" if "VideoTrackGroup" in G.tag else "a" if "AudioTrackGroup" in G.tag else None
            if not k: continue
            for t in G.iter("Track"):
                T = ref(t)
                if T is None: continue
                items = []
                for it in T.iter("TrackItem"):
                    I = ref(it)
                    if I is None or ("ClipTrackItem" not in I.tag) or "Transition" in I.tag: continue
                    x = item(I, k)
                    if x: items.append(x)
                tr[k].append(dict(muted=(T.findtext(".//IsMuted") == "true"), items=items))
        seqs[s.get("ObjectUID")] = dict(name=s.findtext("Name"), tracks=tr)
    return seqs


def flatten(seqs, uid, kind, t0=0.0, a=0.0, b=1e9, depth=0, prefix=""):
    """Items of `kind` in sequence uid between its times a..b, mapped to parent time t0 + (t - a). Track ids get the nest path."""
    out = []
    if uid not in seqs or depth > 6: return out
    for ti, T in enumerate(seqs[uid]["tracks"][kind]):
        for x in T["items"]:
            s, e = max(x["start"], a), min(x["end"], b)
            if e <= s: continue
            if x["src_kind"] == "seq":
                inner_a = x["cin"] + (s - x["start"]); inner_b = inner_a + (e - s)
                out += flatten(seqs, x["src"], kind, t0 + s - a, inner_a, inner_b, depth + 1, f"{prefix}{ti + 1}>")
            else:
                y = dict(x); y["start"], y["end"] = t0 + s - a, t0 + e - a; y["cin"] = x["cin"] + (s - x["start"])
                y["track"] = f"{prefix}{ti + 1}"; y["muted"] = T["muted"]; out.append(y)
    return out


def classify(x):
    n = os.path.basename(x["src"]) if x["src"] not in ("?", None) else x["name"]
    if MUSIC.search(n): return "music"
    if SFX.search(n): return "sfx"
    if REC.search(n): return "lav"
    if re.search(r"\.(mp4|mov|mxf)$", n, re.I): return "camera"
    return "other"


def pick_film(seqs):
    best = None
    for uid, s in seqs.items():
        v = flatten(seqs, uid, "v");
        if not v: continue
        dur = max(x["end"] for x in v)
        nm = s["name"].lower()
        score = (len(v) >= 40) * 10000 + (("film" in nm) * 2 + (240 < dur < 900)) * 1000 + len(v)   # a 1-item "film" sequence is usually the export dropped back in
        if any(w in nm for w in ("nested", "ceremony", "full", "reel", "teaser", "toast", "speech", "multicam")): score -= 5000
        if best is None or score > best[0]: best = (score, uid)
    return best[1] if best else None


def visible_shots(v):
    """Top-most enabled video item per moment -> list of (start, end, src, cin) shots (merging same-source continuous runs)."""
    pts = sorted({round(t, 3) for x in v for t in (x["start"], x["end"])})
    shots = []
    for p, q in zip(pts, pts[1:]):
        m = (p + q) / 2
        on = [x for x in v if x["start"] <= m < x["end"] and not x.get("disabled") and not re.search(r"\.(png|jpg|psd|aep|mogrt|prtl)$|Graphic|Adjustment|Title|Color Matte|Black Video", x["src"] + x["name"], re.I)]
        if not on: continue
        top = max(on, key=lambda x: str(x["track"]).split(">")[-1].zfill(3) + str(x["track"]))
        if shots and shots[-1][2] == top["src"] and abs(shots[-1][1] - p) < 1e-3 and abs((shots[-1][3] + (p - shots[-1][0])) - (top["cin"] + (p - top["start"]))) < 0.05:
            shots[-1] = (shots[-1][0], q, top["src"], shots[-1][3])
        else:
            shots.append((p, q, top["src"], top["cin"] + (p - top["start"])))
    return [s for s in shots if s[1] - s[0] > 0.03]


def analyse(path, seq=None, end=None):
    seqs = load(path)
    uid = next((u for u, s in seqs.items() if s["name"] == seq), None) if seq else pick_film(seqs)
    v = flatten(seqs, uid, "v", b=end or 1e9); a = [x for x in flatten(seqs, uid, "a", b=end or 1e9) if not x["muted"]]   # --end: stop at the export length (material parked after the film)
    shots = visible_shots(v); L = max(s[1] for s in shots); d = [s[1] - s[0] for s in shots]
    a = [dict(x, end=min(x["end"], L)) for x in a if x["start"] < L - 0.05]   # audio left past the last picture is not in the film
    fifth = [st.median([s[1] - s[0] for s in shots if k * L / 5 <= (s[0] + s[1]) / 2 < (k + 1) * L / 5] or [0]) for k in range(5)]
    for x in a: x["cls"] = classify(x)
    res = dict(project=os.path.basename(path), sequence=seqs[uid]["name"], length=round(L, 1), shots=len(shots),
               median_shot=round(st.median(d), 2), holds_4s=round(sum(x for x in d if x >= 4) / L * 100), under_1s=round(sum(1 for x in d if x < 1) / len(d) * 100),
               fifth_median=[round(x, 2) for x in fifth], video_layers=sorted({x["track"] for x in v}), audio_items=len(a))
    # audio by class
    def cover(xs):
        iv = sorted((x["start"], x["end"]) for x in xs); tot = 0; cur = None
        for s, e in iv:
            if cur and s <= cur[1]: cur[1] = max(cur[1], e)
            else:
                if cur: tot += cur[1] - cur[0]
                cur = [s, e]
        return tot + (cur[1] - cur[0] if cur else 0)
    A = {}
    for c in ("music", "lav", "camera", "sfx", "other"):
        xs = [x for x in a if x["cls"] == c]
        if not xs: continue
        heads = [x["head"] for x in xs if x["head"]]; tails = [x["tail"] for x in xs if x["tail"]]
        xf = heads + tails
        A[c] = dict(items=len(xs), cover_pct=round(cover(xs) / L * 100), median_len=round(st.median([x["end"] - x["start"] for x in xs]), 2),
                    gain_db=dict(median=st.median([x["gain_db"] for x in xs]), min=min(x["gain_db"] for x in xs), max=max(x["gain_db"] for x in xs)),
                    xfade_pct=round(len({id(x) for x in xs if x["head"] or x["tail"]}) / len(xs) * 100),
                    xfade_s=round(st.median([t["dur"] for t in xf]), 2) if xf else None,
                    xfade_types=sorted({t["name"] for t in xf if t["name"]}), vol_kf_items=sum(1 for x in xs if x["vol_kf"]),
                    fx=sorted({f for x in xs for f in x["fx"] if f not in ("AudioFader", "AudioMeter", "Volume", "Channel Volume", "Panner")}),
                    tracks=sorted({x["track"] for x in xs}))
    res["audio"] = A
    # camera sound under picture: share of shots (by time) with a camera-audio item from the same source overlapping
    cam = [x for x in a if x["cls"] == "camera"]
    nat_t = sum(min(s[1], x["end"]) - max(s[0], x["start"]) for s in shots for x in cam if os.path.basename(x["src"]) == os.path.basename(s[2]) and x["start"] < s[1] and x["end"] > s[0])
    res["own_sound_under_picture_pct"] = round(nat_t / L * 100)
    # any sound under picture at all (silence check): fraction of time with >=1 unmuted audio item
    res["audio_cover_pct"] = round(cover(a) / L * 100)
    # J/L: for camera audio whose source also is the visible shot nearby, offset of audio edges vs picture edges
    jl = []
    for x in cam:
        for s in shots:
            if os.path.basename(s[2]) == os.path.basename(x["src"]) and x["start"] < s[1] and x["end"] > s[0]:
                jl.append((round(s[0] - x["start"], 2), round(x["end"] - s[1], 2))); break
    if jl:
        res["camera_audio_lead_s"] = dict(median=st.median([j[0] for j in jl]), pct_lead_gt_0_2=round(sum(1 for j in jl if j[0] > 0.2) / len(jl) * 100))
        res["camera_audio_tail_s"] = dict(median=st.median([j[1] for j in jl]), pct_tail_gt_0_2=round(sum(1 for j in jl if j[1] > 0.2) / len(jl) * 100))
    # dialogue (lav) vs cuts: do lines start/end on picture cuts?
    lav = [x for x in a if x["cls"] == "lav"]
    cuts = [s[0] for s in shots[1:]]
    if lav and cuts:
        near = lambda t: min(abs(t - c) for c in cuts)
        res["lav_start_on_cut_pct"] = round(sum(1 for x in lav if near(x["start"]) < 0.1) / len(lav) * 100)
        res["cuts_inside_lav_pct"] = round(sum(1 for c in cuts if any(x["start"] + 0.1 < c < x["end"] - 0.1 for x in lav)) / len(cuts) * 100)
    mus = sorted([x for x in a if x["cls"] == "music"], key=lambda x: x["start"])
    res["music_edits"] = dict(pieces=len(mus), songs=len({os.path.basename(x["src"]) for x in mus}),
                              overlaps=sum(1 for p, q in zip(mus, mus[1:]) if q["start"] < p["end"] - 0.05))
    res["last_lav_end"] = round(max((x["end"] for x in lav), default=0), 1); res["music_after_last_lav"] = round(L - res["last_lav_end"], 1)
    return res, dict(shots=shots, audio=a)


def main():
    ar = sys.argv[1:]
    if ar and ar[0] == "--summary":
        R = [json.load(open(p))["summary"] for p in ar[1:]]
        keys = ["sequence", "length", "shots", "median_shot", "holds_4s", "under_1s", "fifth_median", "audio_cover_pct", "own_sound_under_picture_pct", "lav_start_on_cut_pct", "cuts_inside_lav_pct", "music_after_last_lav", "music_edits"]
        for k in keys: print(f"{k:28s}", " | ".join(str(r.get(k)) for r in R))
        for c in ("music", "lav", "camera", "sfx", "other"):
            print(f"-- {c}"); [print("   ", r["project"][:28], r["audio"].get(c)) for r in R]
        return
    if "--list" in ar:
        for u, s in load(ar[0]).items(): print(s["name"])
        return
    seq = ar[ar.index("--seq") + 1] if "--seq" in ar else None
    end = float(ar[ar.index("--end") + 1]) if "--end" in ar else None
    res, raw = analyse(ar[0], seq, end)
    print(json.dumps(res, indent=1))
    if "--json" in ar: json.dump(dict(summary=res, raw=raw), open(ar[ar.index("--json") + 1], "w"), indent=1)


if __name__ == "__main__":
    main()
