# 35mm-style grain plate: independent R/G/B dye layers (blue coarsest + strongest), several grain sizes, new every frame.
# Scaled through a 48 um aperture (Kodak's rms granularity method) on a Super 35 width (24.9 mm = 3840 px -> 6.5 um/px).
import numpy as np
from scipy.ndimage import gaussian_filter
PX=24.9e3/3840; AP=48/PX
yy,xx=np.mgrid[-5:6,-5:6]; disk=(np.hypot(yy,xx)<=AP/2).astype(np.float32); disk/=disk.sum()
def field(r,h,w,k):      # dye clouds + clumps, k scales size
    a=sum(c*(lambda g:g/g.std())(gaussian_filter(r.standard_normal((h,w)).astype(np.float32),s*k,mode='wrap')) for c,s in((.80,.75),(.50,1.35),(.22,2.6))); return a/a.std()
TGT={'R':.0037,'G':.0046,'B':.0088}   # 48 um sigma in overlay units (about 70 percent of 500T after neg/print gamma)
import cv2
def ap(a): return cv2.filter2D(a,-1,disk,borderType=cv2.BORDER_WRAP if False else cv2.BORDER_REFLECT).std()
GAIN=None
def plate35(h,w,seed,mono=.35,amt=1.):
    global GAIN
    r=np.random.default_rng(seed); m=field(r,h,w,1.); o=[]
    for c,k in(('R',1.),('G',.95),('B',1.35)): o.append(np.sqrt(1-mono)*field(r,h,w,k)+np.sqrt(mono)*m)
    if GAIN is None: GAIN=[TGT[c]/ap(x) for c,x in zip('RGB',o)]; print('pixel sigma',[round(float(g*x.std()),4) for g,x in zip(GAIN,o)])
    return np.stack([x*g*amt for x,g in zip(o,GAIN)],-1)
