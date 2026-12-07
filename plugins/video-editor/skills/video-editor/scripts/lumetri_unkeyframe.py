#!/usr/bin/env python3
# Turn OFF keyframing (stopwatch) on every Lumetri Color parameter in a .prproj, keeping each value (2026-12-01).
# XML-imported Lumetri has every param time-varying, so every slider move makes a keyframe. Single-value keyframes are
# flattened into the static value (StartKeyframe holds the OLD value, so copy the keyframe value in); multi-value ramps are kept.
# Only Lumetri params are touched (Motion/Opacity animation stays). Usage: close the project in Premiere, then
#   gunzip -c X.prproj > x.xml && python3 lumetri_unkeyframe.py x.xml X_fixed.prproj   (back up X first; reopen; verify frames).
# Verified on a testimonial: 34 rendered frames pixel-identical before/after.
import sys,re,gzip,collections
src,dst=sys.argv[1],sys.argv[2]
s=open(src,encoding='utf-8').read()
refs=set()
for m in re.finditer(r'<VideoFilterComponent ObjectID="\d+"[^>]*>(.*?)</VideoFilterComponent>',s,re.S):
  if '<MatchName>AE.ADBE Lumetri</MatchName>' in m.group(1):
    refs.update(re.findall(r'<Param Index="\d+" ObjectRef="(\d+)"/>',m.group(1)))
stats=collections.Counter(); kept=[]
def fix(m):
  b=m.group(0); oid=m.group(1)
  if oid not in refs or '<IsTimeVarying>true</IsTimeVarying>' not in b: return b
  name=(re.search(r'<Name>(.*?)</Name>',b) or [None,'?'])[1]
  k=re.search(r'\s*<Keyframes>(.*?)</Keyframes>',b,re.S)
  if k:
    vals=[e.split(',')[1] for e in k.group(1).split(';') if e.strip()]
    if len(set(float(v) for v in vals))>1:
      kept.append((oid,name,vals)); stats['multi_kept']+=1; return b
    v=vals[0]
    b=re.sub(r'(<StartKeyframe>[^,]*,)[^,<]*',lambda x:x.group(1)+v,b,count=1)
    b=b.replace(k.group(0),'')
    stats['keyed_flattened']+=1; stats['kf:'+name]+=1
  else: stats['static_off']+=1
  return b.replace('<IsTimeVarying>true</IsTimeVarying>','<IsTimeVarying>false</IsTimeVarying>')
out=re.sub(r'<VideoComponentParam ObjectID="(\d+)"[^>]*>.*?</VideoComponentParam>',fix,s,flags=re.S)
print('lumetri params',len(refs),dict(stats)); print('kept multi-key:',kept)
with gzip.open(dst,'wt',encoding='utf-8') as f: f.write(out)
