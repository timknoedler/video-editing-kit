"""Shape audio fades in a CLOSED .prproj: Premiere draws a 0 -> level keyframe pair as a steep (dB-like) ramp, so 1.5 s music
crossfades sag 6-10 dB for about a second at every hand-off (measured Dec 2026). Adds equal-power points between them.
  vpy prproj_shape_fades.py SRC.prproj DST.prproj "SEQUENCE NAME" [min_fade_s=0.2]
Only the Level keyframes of that sequence's audio clips change; the clips, times and end levels stay."""
import gzip, math, os, re, sys
import xml.etree.ElementTree as E
TK = 254016000000; FR = (.08, .18, .32, .5, .72)
if len(sys.argv) < 4: sys.exit(__doc__)
src, dst, name = os.path.expanduser(sys.argv[1]), os.path.expanduser(sys.argv[2]), sys.argv[3]; mn = float(sys.argv[4]) if len(sys.argv) > 4 else .2

if os.path.exists(dst): sys.exit(f"{dst} is already there: write to a new name")
s = gzip.open(src).read().decode(); r = E.fromstring(s)
O = {e.get("ObjectID"): e for e in r if e.get("ObjectID")}; U = {e.get("ObjectUID"): e for e in r if e.get("ObjectUID")}
seq = [x for x in r.findall("Sequence") if x.findtext("Name") == name]; 
if len(seq) != 1: sys.exit(f"{len(seq)} sequences are called {name!r}: need exactly one")
g = [O[x.get("ObjectRef")] for x in seq[0].iter() if x.get("ObjectRef") in O and O[x.get("ObjectRef")].tag == "AudioTrackGroup"][0]
ids = []
for t in g.iter("Track"):
    for i in (U[t.get("ObjectURef")].iter("TrackItem") if t.get("ObjectURef") in U else ()):
        if not i.get("ObjectRef"): continue
        for x in O[O[i.get("ObjectRef")].find(".//Components").get("ObjectRef")].iter("Component"):
            if x.get("ObjectRef"): ids += [p.get("ObjectRef") for p in O[x.get("ObjectRef")].iter("Param") if O[p.get("ObjectRef")].findtext("Name") == "Level" and O[p.get("ObjectRef")].findtext("Keyframes")]
def shape(k):
    K = [x.split(",") for x in k.strip().split(";") if x]; out = []; n = 0
    for a, b in zip(K, K[1:] + [None]):
        out.append(",".join(a))
        if b is None: break
        t0, t1, v0, v1 = int(a[0]), int(b[0]), float(a[1]), float(b[1])
        if (v0 == 0) == (v1 == 0) or t1 - t0 < mn * TK: continue
        n += 1
        for f in (FR if v0 == 0 else [1 - x for x in reversed(FR)]):
            v = (v1 or v0) * math.sin(math.pi / 2 * (f if v0 == 0 else 1 - f)); out.append(",".join([str(round(t0 + f * (t1 - t0))), "%.12f" % v] + a[2:]))
    return ";".join(out) + ";", n
tot = 0
for i in set(ids):
    m = re.search(r'\n\t<AudioComponentParam ObjectID="%s".*?\n\t</AudioComponentParam>' % i, s, re.S); t = m.group(0)
    k = re.search(r"<Keyframes>(.*?)</Keyframes>", t, re.S); new, n = shape(k.group(1)); tot += n
    s = s[:m.start()] + t[:k.start(1)] + new + t[k.end(1):] + s[m.end():]
E.fromstring(s); gzip.open(dst, "wb").write(s.encode()); print("shaped", tot, "fades on", len(set(ids)), "clips ->", dst)
