#!/usr/bin/env python3
# Render a cut-check preview straight from an FCP7 XML timeline (no Premiere): picture stack with static Motion, alpha overlay clips, all audio with Level keyframes, burned TC + label.
# Usage: scripts/vpy xml_preview.py SEQ.xml OUT.mp4 "v2 PREVIEW" [interp_regex]   (interp_regex: 29.97 clips that Premiere interprets as 23.976 and the XML doesn't say so, e.g. 'DJI_|Cam3-')
# Ignored on purpose: Lumetri/LUT/adjustment layers, blur, Warp, Motion keyframes (first value is used). Handles 23.976 sequences and constant Time Remap speeds.
import sys,os,re,json,subprocess,tempfile,urllib.parse,xml.etree.ElementTree as ET,numpy as np,cv2
from concurrent.futures import ThreadPoolExecutor
XML,OUT,LABEL=sys.argv[1:4]; INT=re.compile(sys.argv[4]) if len(sys.argv)>4 else None
FPS=24000/1001; W,H=720,1280
r=ET.parse(XML).getroot(); s=r.find('sequence'); sw=int(s.findtext('media/video/format/samplecharacteristics/width')); k=W/sw
files={f.get('id'):f for f in r.iter('file') if f.find('pathurl') is not None}
def path(c):
    f=c.find('file')
    if f is None or f.get('id') not in files: return None
    return re.sub(r'^file://(localhost)?','',urllib.parse.unquote(files[f.get('id')].findtext('pathurl')))
def I(c,t): return int(c.findtext(t))
def info(c):
    d=dict(name=c.findtext('name'),a=I(c,'start'),b=I(c,'end'),i=I(c,'in'),path=path(c),scale=100.,cx=0.,cy=0.,rot=0.,speed=1.)
    for e in c.findall('filter/effect'):
        for p in e.findall('parameter'):
            key=p.findtext('parameterid'); v=p.find('keyframe/value') if p.find('keyframe') is not None else p.find('value')
            if e.findtext('effectid')=='basic' and v is not None:
                if key=='scale': d['scale']=float(v.text)
                if key=='rotation': d['rot']=float(v.text)
                if key=='center': d['cx'],d['cy']=float(v.findtext('horiz')),float(v.findtext('vert'))
            if e.findtext('effectid')=='timeremap' and key=='speed': d['speed']=float(p.findtext('value'))/100
    if INT and d['path'] and d['speed']==1 and INT.search(os.path.basename(d['path'])): d['speed']=.8
    return d
V=[[info(c) for c in t.findall('clipitem') if c.findtext('enabled')!='FALSE' and path(c)] for t in s.findall('media/video/track')]
ends=[c['b'] for t in V for c in t]; TOT=max(ends)
dims={}
def dim(p):
    if p not in dims:
        o=json.loads(subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,pix_fmt','-of','json',p],capture_output=True,text=True).stdout)['streams'][0]
        dims[p]=(o['width'],o['height'],o['pix_fmt'])
    return dims[p]
tmp=tempfile.mkdtemp(dir=os.environ.get('TMPDIR'))
def isalpha(p): return 'a' in dim(p)[2].replace('gray','').replace('yuva','a') and 'yuva' in dim(p)[2]
jobs=[]
for ti,t in enumerate(V):
    for c in t: c['alpha']=isalpha(c['path']); c['track']=ti; c['f']=os.path.join(tmp,f"{ti}_{c['a']}.{'mov' if c['alpha'] else 'mkv'}"); jobs.append(c)
def rend(c):
    w,h,_=dim(c['path']); mw,mh=[max(2,round(x*c['scale']/100*k/2)*2) for x in (w,h)]
    x=round(W/2-mw/2+c['cx']*w*k); y=round(H/2-mh/2+c['cy']*h*k); n=c['b']-c['a']
    t0=c['i']*c['speed']/FPS
    vf=f"setpts=PTS/{c['speed']},fps=24000/1001:start_time=0,scale={mw}:{mh}:flags=fast_bilinear"
    # crop the visible part, pad to canvas
    cx0,cy0=max(0,-x),max(0,-y); cw,ch=min(mw-cx0,W-max(0,x)),min(mh-cy0,H-max(0,y))
    vf+=f",crop={cw}:{ch}:{cx0}:{cy0}"
    if c['alpha']:
        vf+=f",format=rgba,pad={W}:{H}:{max(0,x)}:{max(0,y)}:color=black@0"; enc=['-c:v','qtrle']
    else:
        c['box']=(max(0,x),max(0,y),cw,ch); vf+=",format=yuv420p" if cw%2==0 and ch%2==0 else ",format=yuv444p"; enc=['-c:v','libx264','-preset','ultrafast','-crf','16']
    p=subprocess.run(['ffmpeg','-v','error','-y','-hwaccel','videotoolbox','-ss',f"{max(0,t0-0.002):.4f}",'-i',c['path'],'-an','-vf',vf,'-frames:v',str(n),*enc,c['f']],capture_output=True,text=True)
    if p.returncode or not os.path.exists(c['f']): print('RENDER FAIL',c['name'],p.stderr[-300:])
with ThreadPoolExecutor(5) as ex: list(ex.map(rend,jobs))
# ---- audio
SR=48000; mix=np.zeros((int(TOT/FPS*SR)+SR,2),np.float32); cache={}
def wav(p):
    if p not in cache:
        raw=subprocess.run(['ffmpeg','-v','error','-i',p,'-ac','2','-ar',str(SR),'-f','f32le','-'],capture_output=True).stdout; cache[p]=np.frombuffer(raw,np.float32).reshape(-1,2)
    return cache[p]
for ti,t in enumerate(s.findall('media/audio/track')):
    for c in t.findall('clipitem'):
        p=path(c)
        if c.findtext('enabled')=='FALSE' or not p: continue
        a,b,i=I(c,'start'),I(c,'end'),I(c,'in'); x=wav(p)[int(i/FPS*SR):int(i/FPS*SR)+int((b-a)/FPS*SR)]
        ch=int(c.findtext('sourcetrack/trackindex') or 1)-1; stereo_pair=c.get('premiereChannelType')=='stereo' # Premiere plays 'mono' clips centre-panned (-3 dB each side), so a dual-mono pair is +3 dB over L/R
        g=np.ones(len(x),np.float32)
        for pr in c.iter('parameter'):
            if pr.findtext('name')=='Level':
                ks=[(int(q.findtext('when')),float(q.findtext('value'))) for q in pr.findall('keyframe')]
                if ks:
                    tt=i+np.arange(len(x))/SR*FPS; g=np.interp(tt,[q[0]+1e-4*n for n,q in enumerate(ks)],[q[1] for q in ks]).astype(np.float32)
                else: g*=float(pr.findtext('value') or 1)
        o=int(a/FPS*SR); n=len(x)
        if stereo_pair: mix[o:o+n,ch%2]+=x[:,ch%2]*g
        else: mix[o:o+n]+=(x[:,ch%2]*g)[:,None]*.7071
mix=mix[:int(TOT/FPS*SR)]; mix.astype(np.float32).tofile(os.path.join(tmp,'a.f32'))
# ---- composite
caps={}
def frame(c,f):
    if c['f'] not in caps:
        if c['alpha']:
            caps[c['f']]=subprocess.Popen(['ffmpeg','-v','error','-i',c['f'],'-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE)
        else: caps[c['f']]=cv2.VideoCapture(c['f'])
    z=caps[c['f']]
    if c['alpha']:
        raw=z.stdout.read(W*H*4); return np.frombuffer(raw,np.uint8).reshape(H,W,4) if len(raw)==W*H*4 else None
    ok,im=z.read(); return im if ok else c.get('last')
enc=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{W}x{H}','-r','24000/1001','-i','-','-f','f32le','-ar',str(SR),'-ac','2','-i',os.path.join(tmp,'a.f32'),'-c:v','libx264','-preset','veryfast','-crf','21','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-shortest','-movflags','+faststart',OUT],stdin=subprocess.PIPE)
black=0
for f in range(TOT):
    im=np.zeros((H,W,3),np.uint8)
    for t in V:
        for c in t:
            if c['a']<=f<c['b']:
                q=frame(c,f)
                if q is None: continue
                if c['alpha']:
                    al=q[...,3:4].astype(np.float32)/255
                    if al.any(): im=(im*(1-al)+q[...,:3]*al).astype(np.uint8)
                else:
                    c['last']=q; x,y,_,_=c['box']; im[y:y+q.shape[0],x:x+q.shape[1]]=q
    if im.mean()<2: black+=1
    ff=f; tc=f"{ff//1440%60:02d}:{ff//24%60:02d}:{ff%24:02d}"
    for txt,x in ((LABEL,14),(tc,W-150)):
        cv2.putText(im,txt,(x,34),cv2.FONT_HERSHEY_SIMPLEX,.75,(0,0,0),5,cv2.LINE_AA);cv2.putText(im,txt,(x,34),cv2.FONT_HERSHEY_SIMPLEX,.75,(255,255,255),2,cv2.LINE_AA)
    enc.stdin.write(im.tobytes())
enc.stdin.close();enc.wait();print('frames',TOT,'black frames',black,'peak',float(np.abs(mix).max()),OUT)
