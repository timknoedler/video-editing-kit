"""File project items into bins in a CLOSED .prproj (the bridge's bin moves froze Premiere 26.5.3 twice, 2026-12-21).
  vpy prproj_file_bins.py SRC.prproj DST.prproj "ITEM NAME=>BIN NAME" ...      "ROOT:audio=>BIN" files every loose root .wav/.mp3/.aif
  "ROOT:NAME=>BIN" matches only loose root items (checkpoint copies keep the name they were cloned with inside the file)
Moves only the <Item ObjectURef> lines; nothing else in the project changes. Premiere must not have SRC or DST open."""
import gzip, re, sys, os
import xml.etree.ElementTree as E
if len(sys.argv) < 4: sys.exit(__doc__)
src, dst, mv = os.path.expanduser(sys.argv[1]), os.path.expanduser(sys.argv[2]), sys.argv[3:]
if os.path.exists(dst): sys.exit(f"{dst} is already there: write to a new name")
s = gzip.open(src).read().decode("utf8"); r = E.fromstring(s)
U = {e.get("ObjectUID"): e for e in r if e.get("ObjectUID")}
name = lambda u: (U[u].findtext("ProjectItem/Name") or U[u].findtext(".//Name") or "") if u in U else ""
bins = {e.get("ObjectUID"): [i.get("ObjectURef") for i in e.findall("ProjectItemContainer/Items/Item")] for e in r if e.tag in ("RootProjectItem", "BinProjectItem")}
root = r.find("RootProjectItem").get("ObjectUID"); before = sorted(x for v in bins.values() for x in v)
def binid(n):
    m = [u for u in bins if u != root and name(u) == n]
    if len(m) != 1: sys.exit(f"{len(m)} bins are called {n!r}: need exactly one")
    return m[0]
def one(n, ids):
    if len(ids) != 1: sys.exit(f"{len(ids)} project items match {n!r}: need exactly one")
    return ids
touched = set()
for m in mv:
    it, b = m.split("=>"); b = binid(b)
    if it == "ROOT:audio": ids = [u for u in bins[root] if re.search(r"\.(wav|mp3|aiff?)$", name(u), re.I)]
    elif it.startswith("ROOT:"): ids = one(it, [u for u in bins[root] if name(u) == it[5:]])
    else: ids = one(it, [u for v in bins.values() for u in v if name(u) == it])
    for u in ids:
        o = [k for k, v in bins.items() if u in v][0]
        if o == b: continue
        bins[o].remove(u); bins[b].append(u); touched |= {o, b}; print("  ", name(u), "->", name(b))
assert sorted(x for v in bins.values() for x in v) == before
for b in touched:
    m = re.search(r'\n\t<(\w+) ObjectUID="%s".*?\n\t</\1>' % b, s, re.S); t = m.group(0)
    body = "".join('\n\t\t\t\t<Item Index="%d" ObjectURef="%s"/>' % (i, u) for i, u in enumerate(bins[b]))
    n, k = re.subn(r'<Items Version="1">.*?</Items>|<Items Version="1"\s*/>', lambda _: '<Items Version="1">' + body + "\n\t\t\t</Items>", t, count=1, flags=re.S)
    if not k: n, k = re.subn(r'(<ProjectItemContainer Version="1">)', lambda x: x.group(1) + '\n\t\t\t<Items Version="1">' + body + "\n\t\t\t</Items>", t, count=1)
    assert k == 1, name(b); s = s[:m.start()] + n + s[m.end():]
r2 = E.fromstring(s.encode())
assert {e.get("ObjectUID"): [i.get("ObjectURef") for i in e.findall("ProjectItemContainer/Items/Item")] for e in r2 if e.tag in ("RootProjectItem", "BinProjectItem")} == bins
gzip.open(dst, "wb").write(s.encode()); print("wrote", dst, "| root now:", [name(u) for u in bins[root]])
