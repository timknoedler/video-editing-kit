#!/usr/bin/env python3
# Align several takes of the same song to a reference take with chroma+onset DTW.
# Usage: vpy take_align.py OUT.json REF.wav:start:end TAKE.wav:start:end ...
# Prints, per take, take_time as a function of ref_time (every 0.5 s) and local tempo ratio.
import sys, json, numpy as np, librosa
SR=22050; HOP=512
def feats(path,a,b):
    y,_=librosa.load(path,sr=SR,mono=True,offset=a,duration=b-a)
    ch=librosa.feature.chroma_cqt(y=y,sr=SR,hop_length=HOP)
    on=librosa.onset.onset_strength(y=y,sr=SR,hop_length=HOP)
    on=(on/ (on.max()+1e-9))[None,:]
    n=min(ch.shape[1],on.shape[1])
    F=np.vstack([ch[:,:n],0.8*on[:,:n]])
    return F
out=sys.argv[1]; ref=sys.argv[2].split(':'); rp,ra,rb=ref[0],float(ref[1]),float(ref[2])
R=feats(rp,ra,rb); fr=HOP/SR
res={'ref':rp,'ref_start':ra,'ref_end':rb,'takes':{}}
for arg in sys.argv[3:]:
    p,a,b=arg.split(':'); a=float(a); b=float(b)
    T=feats(p,a,b)
    D,wp=librosa.sequence.dtw(X=R,Y=T,metric='cosine',subseq=True)
    wp=wp[::-1]
    rt=wp[:,0]*fr+ra; tt=wp[:,1]*fr+a
    grid=np.arange(ra,rb,0.5)
    # monotone interpolation: for each ref time take median take time
    m=[]
    for g in grid:
        sel=np.abs(rt-g)<fr*1.5
        m.append(float(np.median(tt[sel])) if sel.any() else float('nan'))
    m=np.array(m)
    slope=np.gradient(m,0.5)
    res['takes'][p]={'grid':grid.tolist(),'take_t':m.tolist(),'cost':float(D[-1,:].min()/len(wp))}
    print(p, 'take span %.2f-%.2f'%(np.nanmin(m),np.nanmax(m)), 'cost %.3f'%res['takes'][p]['cost'])
    for g,t,s in list(zip(grid,m,slope))[::4]:
        print('  ref %6.2f -> %7.2f  off %6.2f  rate %.2f'%(g,t,t-g,s))
json.dump(res,open(out,'w'),indent=1)
