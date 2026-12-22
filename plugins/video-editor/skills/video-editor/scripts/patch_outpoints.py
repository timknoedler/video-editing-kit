"""Repair stale out points in a CLOSED Premiere project: Out = In + timeline length for every clip of one sequence.
The bridge's set_clip_duration changes a clip's length on the timeline but can leave its source out point behind, and later tools
and XML exports then read the wrong range. Works on a copy; the source project is never written.
usage: vpy patch_outpoints.py SRC.prproj SEQ_NAME [DST.prproj]   (no DST = dry run, prints what it would fix)
Speed-changed clips are not handled: check the dry run and don't patch a sequence that has them."""
import gzip, re, sys, os
if len(sys.argv) < 3: sys.exit(__doc__)
SRC, SEQ = sys.argv[1:3]; DST = sys.argv[3] if len(sys.argv) > 3 else None
if DST and os.path.exists(DST): sys.exit(f"{DST} is already there: write to a new name")
K = 254016000000
s = gzip.open(SRC).read().decode('utf8'); ob = {}; cnt = {}
for m in re.finditer(r'\n\t<(\w+) Object(U?ID)="([^"]+)"[^\n]*', s):
    if m.group(0).rstrip().endswith('/>'): e = m.end()
    else: t = '\n\t</%s>' % m.group(1); e = s.index(t, m.start()) + len(t)
    k = m.group(3); cnt[k] = cnt.get(k, 0) + 1
    if k not in ob: ob[k] = s[m.start():e]
orig = dict(ob); refs = lambda t: re.findall(r'ObjectU?Ref="([^"]+)"', t)
F = [k for k, v in ob.items() if v.startswith('\n\t<Sequence') and '<Name>%s</Name>' % SEQ in v]

if len(F) != 1: sys.exit(f"{len(F)} sequences are called {SEQ!r}: need exactly one")
F = F[0]
grp = lambda kind: [r for r in refs(ob[F]) if ob[r].startswith('\n\t<%sTrackGroup' % kind)][0]
fixed = []; seen = set()
for kind in ('Video', 'Audio'):
    for ti, u in enumerate(re.findall(r'Track Index="\d+" ObjectURef="([^"]+)"', ob[grp(kind)])):
        for it in re.findall(r'TrackItem Index="\d+" ObjectRef="(\d+)"', ob[u]):
            x = ob[it]
            if 'ClipTrackItem' not in x[:120]: continue
            st = int((re.search(r'<Start>(-?\d+)</Start>', x) or [0, '0'])[1]); en = int(re.search(r'<End>(-?\d+)</End>', x).group(1))
            sc = re.search(r'<SubClip ObjectRef="(\d+)"', x).group(1); c = re.search(r'<Clip ObjectRef="(\d+)"', ob[sc]).group(1)
            assert c not in seen, ('shared clip', c); seen.add(c); assert cnt[c] == 1
            m_in = re.search(r'<InPoint>(-?\d+)</InPoint>', ob[c]); m_out = re.search(r'<OutPoint>(-?\d+)</OutPoint>', ob[c])
            inp = int(m_in.group(1)); want = inp + (en - st); cur = int(m_out.group(1))
            if abs(cur - want) > K // 1000:
                fixed.append((kind[0], ti + 1, round(st / K, 3), round(en / K, 3), round(cur / K, 3), round(want / K, 3)))
                ob[c] = re.sub(r'<OutPoint>-?\d+</OutPoint>', '<OutPoint>%d</OutPoint>' % want, ob[c], 1)
for f in fixed: print('%s%d  %8.3f-%8.3f  out %9.3f -> %9.3f' % f)
print('stale out points:', len(fixed))
if not DST: sys.exit()
out = []; pos = 0; nch = 0
for m in re.finditer(r'\n\t<(\w+) Object(U?ID)="([^"]+)"[^\n]*', s):
    if m.group(0).rstrip().endswith('/>'): e = m.end()
    else: t = '\n\t</%s>' % m.group(1); e = s.index(t, m.start()) + len(t)
    k = m.group(3); txt = s[m.start():e]
    if ob.get(k) != orig.get(k) and txt == orig[k]: assert cnt[k] == 1, k; txt = ob[k]; nch += 1
    out.append(s[pos:m.start()]); out.append(txt); pos = e
out.append(s[pos:]); gzip.open(DST, 'wb').write(''.join(out).encode('utf8')); print('objects changed', nch, 'wrote', DST)
