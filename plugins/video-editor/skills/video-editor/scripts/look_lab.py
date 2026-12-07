#!/usr/bin/env python3
"""look_lab.py: build a creative .cube LUT from reference stills or a before/after pair, and preview it on frames.
  vpy look_lab.py match --src frame1.png ... --ref still1.png ... --out look.cube --title "Name" [--strength .8]
  vpy look_lab.py pair  --before a.png --after b.png --out look.cube       (same frame, same crop: near-exact copy)
  vpy look_lab.py sheet --cube A.cube B.cube --frames f1.png f2.png --out sheet.jpg
  vpy look_lab.py check --cube look.cube                                    (ramp, banding, range)
Frames and LUT are display Rec.709 (AFTER the log conversion layer and any creative look): put the LUT on its own layer on top.
Accuracy (5 known looks, 10 references, Nov 25 2026): no match dE 4-10; plain statistics (histogram/MKL) often worse than
nothing; match with 10 stills 4.6-7.0 (better on the 3 strong looks, level on Avondale, worse on subtle Ravenswood);
one still 6.0-8.3 (no better than doing nothing overall); before/after pair 0.7-1.9. Finish by eye on hero frames."""
import argparse
# reference look -> 3D LUT. All colour in display-referred Rec.709 (gamma 2.4-ish), worked in OKLab.
import numpy as np, cv2
from scipy.ndimage import map_coordinates, gaussian_filter1d
def rd(p):
    im=cv2.imread(p,-1)[:,:,:3][:,:,::-1]; return im.astype(np.float64)/(65535 if im.dtype==np.uint16 else 255)
M1=np.array([[.4122214708,.5363325363,.0514459929],[.2119034982,.6806995451,.1073969566],[.0883024619,.2817188376,.6299787005]])
M2=np.array([[.2104542553,.7936177850,-.0040720468],[1.9779984951,-2.4285922050,.4505937099],[.0259040371,.7827717662,-.8086757660]])
def lab(rgb): l=np.maximum(rgb,0)**2.4; return np.cbrt(l@M1.T)@M2.T
def rgb(L):
    l=(L@np.linalg.inv(M2).T)**3@np.linalg.inv(M1).T; return np.maximum(l,0)**(1/2.4)
def loadcube(p):
    r=[l.split() for l in open(p,errors='replace') if l.strip() and l.strip()[0] in '0123456789-.']; n=round(len(r)**(1/3)); return np.array(r,float).reshape(n,n,n,3)
def apply(x,C,inten=1.):
    n=C.shape[0]; s=x.reshape(-1,3); c=np.clip(s,0,1)*(n-1); co=[c[:,2],c[:,1],c[:,0]]
    o=np.stack([map_coordinates(C[...,k],co,order=1,mode='nearest') for k in range(3)],-1); return np.clip(s+inten*(o-s),0,1).reshape(x.shape)
def grid(n=33):
    v=np.linspace(0,1,n); b,g,r=np.meshgrid(v,v,v,indexing='ij'); return np.stack([r,g,b],-1)
def tocube(f,n=33): return np.clip(f(grid(n).reshape(-1,3)),0,1).reshape(n,n,n,3)
def save(C,p,title):
    n=C.shape[0]; open(p,'w').write('TITLE "%s"\nLUT_3D_SIZE %d\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n'%(title,n)+''.join('%.6f %.6f %.6f\n'%tuple(v) for v in C.reshape(-1,3)))
def skin(L):  # OKLab skin-ish mask
    C=np.hypot(L[:,1],L[:,2]); h=np.degrees(np.arctan2(L[:,2],L[:,1])); return (C>.03)&(C<.16)&(h>15)&(h<75)&(L[:,0]>.3)&(L[:,0]<.92)
def mean_de(a,b):
    from skimage.color import rgb2lab,deltaE_ciede2000
    return deltaE_ciede2000(rgb2lab(np.clip(a,0,1)[None]),rgb2lab(np.clip(b,0,1)[None]))[0]
from scipy.interpolate import PchipInterpolator
def stats(X):
    L=X[:,0]; C=np.hypot(X[:,1],X[:,2]); sk=skin(X); d=dict(k=np.percentile(L,.7),w=np.percentile(L,99.3),sk=None)
    if sk.mean()>.015: d['sk']=np.median(X[sk],0)
    d['neu']=[]
    for lo,hi in ((.0,.28),(.28,.5),(.5,.72),(.72,1.01)):
        m=(L>=lo)&(L<hi)&~sk&(C<.06)
        if m.sum()<.008*len(L): d['neu'].append(None); continue
        # mode of the a/b cloud
        H,xe,ye=np.histogram2d(X[m,1],X[m,2],bins=60,range=[[-.06,.06]]*2); H=cv2.GaussianBlur(H,(0,0),3); i=np.unravel_index(H.argmax(),H.shape); d['neu'].append(np.array([(xe[i[0]]+xe[i[0]+1])/2,(ye[i[1]]+ye[i[1]+1])/2]))
    return d
def anchor(src,ref,k_col=.8,face=True):
    S,R=lab(src),lab(ref); s,r=stats(S),stats(R)
    xs=[s['k'],s['w']]; ys=[.15*s['k']+.85*r['k'],.15*s['w']+.85*r['w']]
    if face and s['sk'] is not None and r['sk'] is not None: xs.insert(1,s['sk'][0]); ys.insert(1,np.clip(.35*s['sk'][0]+.65*r['sk'][0],s['sk'][0]-.1,s['sk'][0]+.1))
    xs=[0]+xs+[1.0001]; ys=[ys[0]*.75]+ys+[min(1,ys[-1]+.01)]
    ys=np.maximum.accumulate(np.array(ys)+np.arange(len(ys))*1e-4); P=PchipInterpolator(np.array(xs)+np.arange(len(xs))*1e-6,ys)
    ctr=np.array([.15,.39,.61,.85]); off=[(b-a)*k_col if a is not None and b is not None else np.zeros(2) for a,b in zip(s['neu'],r['neu'])]
    off=np.clip(np.array(off),-.03,.03); off=gaussian_filter1d(off,.6,axis=0,mode='nearest')
    sat=1.; dsk=np.zeros(2)
    if s['sk'] is not None and r['sk'] is not None:
        sat=np.clip(np.hypot(*r['sk'][1:])/np.hypot(*s['sk'][1:]),.6,1.35); sat=1+.6*(sat-1); dsk=np.clip(r['sk'][1:]-sat*s['sk'][1:],-.015,.015)*.4
    def f(x):
        X=lab(x); L=P(np.clip(X[:,0],0,1)); o=np.stack([np.interp(L,ctr,off[:,k]) for k in(0,1)],-1); e=np.clip(L/.06,0,1)*np.clip((1.02-L)/.06,0,1)
        Y=np.empty_like(X); Y[:,0]=L; Y[:,1:]=X[:,1:]*sat+(o+dsk*0)*e[:,None]; return rgb(Y)
    return f
def feat(x):
    r,g,b=x.T; return np.stack([np.ones_like(r),r,g,b,r*r,g*g,b*b,r*g,r*b,g*b,r**3,g**3,b**3,r*r*g,r*r*b,g*g*r,g*g*b,b*b*r,b*b*g,r*g*b],-1)
def pair(a,b):
    W=np.linalg.solve(feat(a).T@feat(a)+1e-3*np.eye(20),feat(a).T@b); return lambda x:feat(x)@W
def check(C):
    r=apply(np.repeat(np.linspace(0,1,1024)[:,None],3,1),C); y=r@[.2126,.7152,.0722]; d=np.diff(y)*1023
    print('ramp monotonic',bool((d>-1e-3).all()),'| black %.0f white %.0f (8 bit)'%(y[0]*255,y[-1]*255),'| steepest %.2f flattest %.2f'%(d.max(),d[10:-10].min()),'| NaN',bool(np.isnan(C).any()))
def sheet(cubes,frames,out,w=480):
    from PIL import Image; F=[rd(p) for p in frames]; rows=[]
    for im in F:
        c=[im]+[apply(im,C) for C in cubes]; h=round(w*im.shape[0]/im.shape[1]); rows.append(np.hstack([cv2.resize(x,(w,h),interpolation=cv2.INTER_AREA) for x in c]))
    Image.fromarray((np.vstack([cv2.resize(r,(rows[0].shape[1],rows[0].shape[0])) for r in rows])*255+.5).astype(np.uint8)).save(out,quality=93)
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('mode',choices=['match','pair','sheet','check']); 
    for k in('src','ref','cube','frames'): p.add_argument('--'+k,nargs='+',default=[])
    for k in('before','after','out','title'): p.add_argument('--'+k)
    p.add_argument('--strength',type=float,default=.8); a=p.parse_args(); px=lambda L:np.concatenate([rd(q)[::4,::4].reshape(-1,3) for q in L])
    if a.mode=='sheet': sheet([loadcube(c) for c in a.cube],a.frames,a.out)
    elif a.mode=='check': [check(loadcube(c)) for c in a.cube]
    else:
        f=anchor(px(a.src),px(a.ref)) if a.mode=='match' else pair(px([a.before]),px([a.after]))
        s=a.strength if a.mode=='match' else 1.; C=tocube(lambda x:x+s*(np.clip(f(x),0,1)-x)); save(C,a.out,a.title or 'look'); check(C)
