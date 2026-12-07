"""Pauses, b-roll lengths and interview-shot lengths of a talking-head cut, read from a Premiere FCP XML export.
Use: vpy pause_report.py export.xml --dialogue Boom [--broll-track 4] [--cams 1,2,3] [--flag 1.2] [--thr -42]
Pauses come from the real dialogue audio on the timeline (20 ms frames over --thr dBFS), not from clip edges or whisper.
--thr suits a processed track with quiet gaps (boom gated/compressed); raise it for raw audio with a higher floor. Clip gain/fades are ignored."""
import argparse,subprocess,sys,urllib.parse,xml.etree.ElementTree as ET
import numpy as np
ap=argparse.ArgumentParser();ap.add_argument("xml");ap.add_argument("--dialogue",required=True);ap.add_argument("--broll-track",type=int,default=4)
ap.add_argument("--cams",default="1,2,3");ap.add_argument("--flag",type=float,default=1.2);ap.add_argument("--thr",type=float,default=-42);ap.add_argument("--fps",type=float,default=24000/1001)
o=ap.parse_args();F=1/o.fps;SR=16000;r=ET.parse(o.xml).getroot();s=r.find(".//sequence")
path={f.get("id"):urllib.parse.unquote(f.findtext("pathurl")).replace("file://localhost","").replace("file://","") for f in r.iter("file") if f.findtext("pathurl")}
def span(c):  # an edge under a transition reads -1: rebuild it from the source length
    a,b,x,y=(int(c.findtext(k)) for k in("start","end","in","out"))
    if a<0 and b>=0:a=b-(y-x)
    elif b<0 and a>=0:b=a+(y-x)
    return a,b,x
on=lambda c:c.findtext("enabled")!="FALSE"
D=[]
for t in s.findall("media/audio/track"):
    for c in t.findall("clipitem"):
        if o.dialogue in (c.findtext("name") or "") and on(c):
            f=c.find("file");D.append(span(c)+(path.get(f.get("id")) if f is not None else None,))
if not D or not all(d[3] for d in D): sys.exit("no dialogue clips matched, or their media path is missing")
E=max(d[1] for d in D);mix=np.zeros(int(E*F*SR)+SR,np.float32);C={}
for a,b,x,p in D:
    if p not in C:C[p]=np.frombuffer(subprocess.run(["ffmpeg","-nostdin","-v","error","-i",p,"-ac","1","-ar",str(SR),"-f","f32le","-"],capture_output=True).stdout,np.float32)
    g=C[p][int(x*F*SR):int(x*F*SR)+int((b-a)*F*SR)];j=int(a*F*SR);g=g[:len(mix)-j];mix[j:j+len(g)]=g
h=SR//50;e=10*np.log10((mix[:len(mix)//h*h].reshape(-1,h)**2).mean(1)+1e-12);i=np.flatnonzero(e>o.thr)
P=[(q*.02,(n-q)*.02) for q,n in zip(i,i[1:]) if (n-q)*.02>=.35]
tc=lambda t:"%d:%05.2f"%(t//60,t%60)
if P:
    g=np.array([p[1] for p in P]);print("dialogue clips %d, pauses >=0.35 s: %d, median %.2f, p90 %.2f, longest %.2f"%(len(D),len(P),np.median(g),np.percentile(g,90),g.max()))
    print("pauses over %.1f s:"%o.flag,", ".join("%s (%.2f)"%(tc(t),d) for t,d in P if d>=o.flag) or "none")
T=s.findall("media/video/track");B=sorted(span(c)[:2] for c in T[o.broll_track-1].findall("clipitem") if on(c)) if len(T)>=o.broll_track else []
if B:
    d=np.array([(b-a)*F for a,b in B]);print("b-roll: %d shots, %.0f%% of the dialogue span, median %.1f, min %.1f, max %.1f"%(len(B),100*d.sum()/(E*F),np.median(d),d.min(),d.max()))
    print("b-roll under 2 s:",", ".join("%s (%.2f)"%(tc(a*F),(b-a)*F) for a,b in B if (b-a)*F<2) or "none")
A=[span(c)[:2]+(k,) for k in map(int,o.cams.split(",")) if k<=len(T) for c in T[k-1].findall("clipitem") if on(c)]
runs=[];v0=min(a for a,_,_ in A) if A else 0
for f in range(v0,E):
    v="b" if any(a<=f<b for a,b in B) else max((k for a,b,k in A if a<=f<b),default=0)
    if runs and runs[-1][0]==v:runs[-1][2]=f+1
    else:runs.append([v,f,f+1])
L=[((b-a)*F,a*F,v) for v,a,b in runs if v not in("b",0)]
if L:
    print("interview shots: %d, median %.1f, longest %s"%(len(L),np.median([x[0] for x in L]),", ".join("%.1f at %s"%(x[0],tc(x[1])) for x in sorted(L)[:-4:-1])))
    print("interview shots under 1.5 s:",", ".join("%s (%.2f)"%(tc(t),q) for q,t,_ in L if q<1.5) or "none")
gap=[(a*F,(b-a)*F) for v,a,b in runs if v==0]
print("frames with no picture:",", ".join("%s (%.2f)"%(tc(a),d) for a,d in gap) or "none")
