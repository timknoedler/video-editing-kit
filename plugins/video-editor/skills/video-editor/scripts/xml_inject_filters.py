#!/usr/bin/env python3
# Copy per-source-clip effect filters (e.g. a Lumetri correction) from a Premiere FCP XML export into every matching clipitem of another FCP XML.
# Usage: xml_inject_filters.py PREMIERE_EXPORT.xml TARGET.xml OUT.xml [EffectId=Lumetri] [NEW_SEQ_NAME]
# Make the export from a scratch sequence holding one instance of each source clip with the effect set; clip names must match.
import re, sys
src, tgt, out = sys.argv[1:4]; eff = sys.argv[4] if len(sys.argv) > 4 else "Lumetri"; newname = sys.argv[5] if len(sys.argv) > 5 else None
s = open(src).read(); seq = s[s.index("<media>", s.index("<sequence")):]; seq = seq[seq.index("<video>"):]
filt = {}
for m in re.finditer(r'<clipitem\b[^>]*>(.*?)</clipitem>', seq, re.S):
    c = m.group(1)
    if f"<effectid>{eff}</effectid>" not in c: continue
    name = re.search(r'<name>([^<]*)</name>', c).group(1)
    j = c.index(f"<effectid>{eff}</effectid>"); i = c.rfind("<filter>", 0, j); k = c.index("</filter>", j) + len("</filter>")
    filt.setdefault(name, c[i:k])
t = open(tgt).read()
if newname:
    old = re.search(r'<sequence[^>]*>\s*<name>([^<]*)</name>', t).group(1); t = t.replace(f"<name>{old}</name>", f"<name>{newname}</name>")
n = {}
def rep(m):
    c = m.group(0); name = re.search(r'<name>([^<]*)</name>', c).group(1)
    if name in filt and "<file" in c and f"<effectid>{eff}</effectid>" not in c and "<mediatype>audio</mediatype>" not in c[:400]:
        n[name] = n.get(name, 0) + 1; return c[:-len("</clipitem>")] + filt[name] + "</clipitem>"
    return c
open(out, "w").write(re.sub(r'<clipitem\b[^>]*>.*?</clipitem>', rep, t, flags=re.S))
print("filters from export:", sorted(filt)); print("injected:", n, "total", sum(n.values()))
