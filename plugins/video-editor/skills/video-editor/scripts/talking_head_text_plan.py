#!/usr/bin/env python3
"""Two-camera talking head with on-screen text: picks the angles so a text graphic never changes side.
Text beside the speaker sits in the empty part of ONE angle's frame. Cut to the other angle under it and the text is on the
speaker's face, or jumps across the screen. So text and full-screen cards are written in SOURCE time, next to the keeps, and
this maps them to edit time and chooses the angles around them.
Usage: vpy talking_head_text_plan.py PLAN.json OUTDIR
   -> OUTDIR/cut_spec.json (for xml_from_spec.py) + OUTDIR/text_<SEQ>.json (edit times for whatever draws the graphics)
PLAN: {"media_root", "fps" (23.976), "width" (1920), "height" (1080),
  "looks": {"A": {"scale": 50}, "P": {"scale": 70, "center": [0, 0.06]}, "B": {"scale": 50}},      A = main camera, P = A punched in, B = second camera
  "videos": {SEQ: {"a", "b", "b_offset" (B time = A time + b_offset), "gain_db", "wav" (16 kHz mono 16-bit WAV of the A clip),
     "keeps": [[in, out], ...] (source s), "max_pause" (0.9), "pause_keep" (0.5), "every" (10),
     "text": [{"name", "side": "L"|"R", "in", "out", "rows": [[text, style, time], ...]}],     L = A/P angles only, R = B angle only
     "cards": [{"file", "in", "out"}],                                                         full-screen graphics (cuts below them are free)
     "fixed": SPEC.json (optional: an approved cut; keeps its shots and only fits the text)}}}
Angles come from a small dynamic program: audio cuts must change the angle, picture-only cuts sit in breaths, no picture-only
cut inside a text, shots aim for `every` seconds. It stops with a message when no plan fits (move a text or a keep)."""
import json,sys,os,wave,numpy as np
plan=json.load(open(sys.argv[1]));OUT=sys.argv[2];os.makedirs(OUT,exist_ok=True);_r=float(plan.get("fps",23.976));F=round(_r)*1000/1001 if abs(_r-round(_r)*1000/1001)<.01 else _r
LK=plan["looks"];snap=lambda s:round(s*F)/F
def quiet(w,a,b,mn,rel=12):
    f=wave.open(w);f.setpos(int(a*16000));x=np.frombuffer(f.readframes(int((b-a)*16000)),np.int16)/32768.
    e=10*np.log10((x[:len(x)//160*160].reshape(-1,160)**2).mean(1)+1e-12);sp=e>np.percentile(e,5)+rel
    sp=np.convolve(sp.astype(int),np.ones(9),"same")>0;out=[];j=0
    while j<len(sp):
        if sp[j]: j+=1;continue
        s=j
        while j<len(sp) and not sp[j]: j+=1
        if (j-s)*.01>=mn and s>0 and j<len(sp): out.append((a+s*.01,a+j*.01))
    return out
spec={"media_root":plan["media_root"],"fps":plan.get("fps",23.976),"width":plan.get("width",1920),"height":plan.get("height",1080),"dialogue_channel":1,"empty_top_tracks":1,"sequences":{}}
for name,v in plan["videos"].items():
    if v.get("skip"): continue
    P=[];maxp,keep=v.get("max_pause",.9),v.get("pause_keep",.5);every=v.get("every",10)
    for a,b,*_ in v["keeps"]:
        st=a
        for s,e in quiet(v["wav"],a,b,maxp):
            if s+keep*.6-st<.8 or b-(e-keep*.4)<.8: continue
            P.append([st,s+keep*.6]);st=e-keep*.4
        P.append([st,b])
    shots=None
    if v.get("fixed"):   # an approved cut: keep its shots, only fit the text ("fixed": its spec file)
        q=json.load(open(v["fixed"]))["sequences"][name];st=[x["start"] for x in q["broll"]];P=[];shots=[];t=0
        for d in q["dialogue"]:
            L=d["out"]-d["in"];shots.append((t,t+L,"R" if any(abs(t-x)<.05 for x in st) else "L"));t+=L;P.append([d["in"],d["out"]])
    else: P=[[snap(a),snap(b)] for a,b in P]
    off=[];t=0
    for a,b in P: off.append(t);t+=b-a
    dur=t
    def ed(s,lab=""):   # source -> edit; a time in a removed gap goes to the nearest kept edge
        best=None
        for (a,b),o in zip(P,off):
            if a-.001<=s<=b+.001: return o+s-a
            for q,z in ((abs(a-s),o),(abs(s-b),o+b-a)):
                if best is None or q<best[0]: best=(q,z)
        if best[0]<1.5: return best[1]
        raise SystemExit(f"{name}: source time {s} ({lab}) is not in the cut")
    tx=[];cards=[]
    for g in v.get("text",[]):
        h=json.loads(json.dumps(g));h["in"]=round(ed(g["in"],g["name"]),4);h["out"]=round(ed(g["out"],g["name"]),4)
        for r in h["rows"]: r[2]=round(max(h["in"],ed(r[2],g["name"])),4)
        assert h["out"]-h["in"]>1.4,(name,g["name"]);h.setdefault("scrim",.62);tx.append(h)
    for c in v.get("cards",[]): cards.append({"file":c["file"],"in":round(ed(c["in"]),4),"out":round(ed(c["out"]),4)})
    sp=sorted([(x["in"],x["out"]) for x in tx+cards])
    for (a,b),(c,d) in zip(sp,sp[1:]): assert c>=b-.001,(name,"graphics overlap",a,b,c,d)
    side=[(x["in"]-.05,x["out"]+.05,x["side"]) for x in tx];cov=[(c["in"]+.6,c["out"]-.6) for c in cards]
    if shots:
        for x,y,z in side:
            for a,b,k in shots:
                if min(b,y-.05)-max(a,x+.05)>.02: assert k==z,(name,"text over the wrong angle",round(x,2),round(y,2),z,(round(a,2),round(b,2),k))
        json.dump({"duration":dur,"pieces":P,"cards":cards,"graphics":tx},open(f"{OUT}/text_{name}.json","w"),indent=1,ensure_ascii=False);print(f"{name}: approved cut kept, {len(tx)} texts, {len(cards)} cards");continue
    C=[(0,"cut",9)]
    for i,((a,b),o) in enumerate(zip(P,off)):
        if i: C.append((o,"cut",9))
        for s,e in quiet(v["wav"],a,b,.1):
            m=snap(o+(s+e)/2-a)
            if m-o>.5 and o+b-a-m>.5 and not any(x<m<y for x,y,_ in side): C.append((m,"pic",e-s))
    side.sort();tx.sort(key=lambda x:x["in"])
    for g,h in zip(tx,tx[1:]):   # neighbours on opposite sides need a cut between them: the quietest instant there
        if g["side"]==h["side"] or any(g["out"]<=c[0]<=h["in"] for c in C) or any(g["out"]<=c["out"]<=h["in"]+1 for c in cards): continue
        q=None
        for (a,b),o in zip(P,off):
            x,y=max(o+.3,g["out"]-.45),min(o+b-a-.3,h["in"]+.45)
            if y-x<.1: continue
            w=wave.open(v["wav"]);w.setpos(int((a+x-o)*16000));z=np.frombuffer(w.readframes(int((y-x)*16000)),np.int16)/32768.
            e=np.convolve((z[:len(z)//160*160].reshape(-1,160)**2).mean(1),np.ones(7)/7,"valid");i=int(e.argmin())
            if q is None or e[i]<q[0]: q=(e[i],snap(x+(i+3.5)*.01))
        m=q[1];C.append((m,"pic",.2));g["out"]=round(min(g["out"],m),4);h["in"]=round(max(h["in"],m),4)
        for r in h["rows"]: r[2]=max(r[2],h["in"])
        print(f"   {name}: cut at {m:.2f} between {g['name']} and {h['name']} ({10*np.log10(q[0]+1e-12):.0f} dB)")
    side=[(x["in"]-.001,x["out"]+.001,x["side"]) for x in tx]
    C=[c for c in C if c[1]=="cut" or not any(x+.01<c[0]<y-.01 for x,y,_ in side)]
    C=sorted(C);C.append((dur,"end",9));n=len(C);L="APB"
    def seg(i,j,l):
        a,b=C[i][0],C[j][0];d=b-a;c=0
        for x,y,s in side:
            if min(b,y)-max(a,x)>.02 and (l=="B")!=(s=="R"): return 1e6
        hid=any(x<=a and b<=y for x,y in cov)
        if d<2.2 and not hid: c+=40*(2.2-d)
        if d>16: c+=(d-16)*2
        return c+((d-every)/4)**2+(.6 if l=="P" else 0)
    best={(0,l):(0 if l=="A" else 8,None) for l in L}
    for j in range(1,n):
        for l in L:
            b=None
            for i in range(j-1,-1,-1):
                if C[j][0]-C[i][0]>34: break
                for k in ([None] if i==0 else L):
                    if i==0: base=best[(0,l)][0];pk=(0,l);tr=0
                    else:
                        if (i,k) not in best: continue
                        base=best[(i,k)][0];pk=(i,k);hid=any(x<=C[i][0]<=y for x,y in cov);tr=0
                        if k==l: tr=0 if hid else 1e5
                        elif C[i][1]=="pic": tr=max(0,.35-C[i][2])*6+(4 if "B" not in (k,l) else 0)
                        else: tr=1 if "B" not in (k,l) else 0
                    s=base+tr+seg(i,j,l)
                    if b is None or s<b[0]: b=(s,pk,i,l)
                if C[i][1]=="cut" and i and not any(x<=C[i][0]<=y for x,y in cov): break
            if b: best[(j,l)]=(b[0],b[1])
    if not any((n-1,l) in best for l in L):
        r=max(j for j,_ in best);print(name,"no route past",round(C[r][0],2),"next cut points",[(round(c[0],2),c[1]) for c in C[r+1:r+4]],"texts",[(round(a,1),round(b,1),z) for a,b,z in side if b>C[r][0]-5][:4]);raise SystemExit(1)
    st=min(((best[(n-1,l)][0],l) for l in L if (n-1,l) in best));path=[];k=(n-1,st[1])
    while k[0]>0: pk=best[k][1];path.append((pk[0],k[0],k[1]));k=pk
    path.reverse();dl=[];br=[]
    for i,j,l in path:
        a,b=C[i][0],C[j][0]
        for (pa,pb),o in zip(P,off):   # covered shots may span several pieces
            x,y=max(a,o),min(b,o+pb-pa)
            if y-x<.02: continue
            q=LK["A" if l=="B" else l];d={"clip":v["a"],"in":round(pa+x-o,4),"out":round(pa+y-o,4),"gain_db":v["gain_db"],"scale":q["scale"]}
            if q.get("center"): d["center"]=q["center"]
            dl.append(d)
            if l=="B": br.append({"clip":v["b"],"in":round(pa+x-o+v["b_offset"],4),"start":round(x,4),"end":round(y,4),"scale":LK["B"]["scale"]})
    spec["sequences"][name]={"dialogue":dl,"broll":br,"markers":[]}
    json.dump({"duration":dur,"pieces":P,"cards":cards,"graphics":tx},open(f"{OUT}/text_{name}.json","w"),indent=1,ensure_ascii=False)
    ln=[C[j][0]-C[i][0] for i,j,_ in path]
    print(f"{name}: {dur:.1f}s, {len(P)} audio pieces, {len(path)} shots {min(ln):.1f}-{max(ln):.1f}s, cost {st[0]:.0f}  "+" ".join(f"{l}{x:.0f}" for (_,_,l),x in zip(path,ln)))
json.dump(spec,open(f"{OUT}/cut_spec.json","w"),indent=1)
