#!/usr/bin/env python3
# Skin brightness/hue per interview shot from hand-placed cheek boxes (2026-12-01).
# Usage: vpy skin_match_measure.py segs.json boxes.json FRAMES_DIR sheet.jpg out.json
#   segs.json: [{t, clip, src, f}], boxes.json: {"<t>": [x0,x1,y0,y1] as frame fractions}. Prints Y (BT.709 luma), R-B, G-M medians.
import cv2, numpy as np, json, sys
segs=json.load(open(sys.argv[1])); boxes=json.load(open(sys.argv[2])); frames=sys.argv[3] if len(sys.argv)>3 else None
out=[]; ims=[]
for o in segs:
  k=str(o['t'])
  if k not in boxes: continue
  f=o['f'] if not frames else f"{frames}/f_{o['t']:07.2f}.png"
  im=cv2.imread(f); H,W=im.shape[:2]; x0,x1,y0,y1=boxes[k]
  X0,X1,Y0,Y1=int(x0*W),int(x1*W),int(y0*H),int(y1*H)
  p=im[Y0:Y1,X0:X1].reshape(-1,3).astype(float); B,G,R=p[:,0],p[:,1],p[:,2]
  Y=0.2126*R+0.7152*G+0.0722*B
  cr=0.5*R-0.4187*G-0.0813*B
  k2=(Y>np.percentile(Y,20))&(Y<np.percentile(Y,97))&(cr>8)
  Yall=0.2126*im[...,2]+0.7152*im[...,1]+0.0722*im[...,0]
  r=dict(t=o['t'],clip=o['clip'],src=o['src'],Y=round(float(np.median(Y[k2])),1),RB=round(float(np.median(R[k2]-B[k2])),1),GM=round(float(np.median(G[k2]-(R[k2]+B[k2])/2)),1),n=int(k2.sum()),p50=round(float(np.percentile(Yall,50)),1),p95=round(float(np.percentile(Yall,95)),1))
  out.append(r)
  v=im.copy(); cv2.rectangle(v,(X0,Y0),(X1,Y1),(0,0,255),2); v=cv2.resize(v,(320,int(320*H/W)))
  cv2.putText(v,f"{o['t']} Y{r['Y']:.0f} RB{r['RB']:.0f} GM{r['GM']:.0f}",(4,14),cv2.FONT_HERSHEY_SIMPLEX,0.42,(0,255,255),1); ims.append(v)
while len(ims)%6: ims.append(np.zeros_like(ims[0]))
cv2.imwrite(sys.argv[4] if len(sys.argv)>4 else 'meas.jpg',np.vstack([np.hstack(ims[i:i+6]) for i in range(0,len(ims),6)]))
json.dump(out,open(sys.argv[5] if len(sys.argv)>5 else 'meas.json','w'),indent=0)
for r in out: print(r)
