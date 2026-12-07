#!/usr/bin/env python3
# Visual sync of two angles of the same scene (no audio needed): per-frame motion energy xcorr.
# visual_sync.py REF START DUR OTHER START2 [maxlag_s]  -> prints offset: OTHER time = REF time + off
import sys, subprocess, numpy as np
from scipy.signal import fftconvolve
W,H=96,54
def motion(f,ss,dur):
    p=subprocess.run(["ffmpeg","-nostdin","-v","error","-hwaccel","videotoolbox","-ss",str(ss),"-i",f,"-t",str(dur),
        "-vf",f"scale={W}:{H},format=gray","-f","rawvideo","-"],capture_output=True)
    a=np.frombuffer(p.stdout,np.uint8).reshape(-1,H,W).astype(np.float32)
    m=np.abs(np.diff(a,axis=0)).mean((1,2))
    m=np.log(m+0.5); k=np.ones(48)/48; m=m-np.convolve(m,k,'same')
    return (m-m.mean())/(m.std()+1e-9)
ref,ss,dur,oth,ss2=sys.argv[1],float(sys.argv[2]),float(sys.argv[3]),sys.argv[4],float(sys.argv[5])
ml=float(sys.argv[6]) if len(sys.argv)>6 else 6
fps=24000/1001
a=motion(ref,ss,dur); b=motion(oth,ss2-ml,dur+2*ml)
c=fftconvolve(b,a[::-1],'valid')  # lag k: b[k:k+len(a)] ~ a
k=int(np.argmax(c)); srt=np.sort(c)[::-1]
mask=np.ones(len(c),bool); mask[max(0,k-12):k+13]=False
ratio=c[k]/max(c[mask].max(),1e-9)
off=(ss2-ml+k/fps)-ss
print(f"{oth.split('/')[-1]}: other_t = ref_t + {off:+.4f}s  ({off*fps:+.1f} fr)  peak/2nd {ratio:.2f}  corr {c[k]/len(a):.2f}")
