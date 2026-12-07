# Usage: say_section.py SCRIPT.txt SECTION_ID OUT_DIR voice[,voice...]  (runs offline)
# Speaks one sentence at a time (long passages can drop words) with a short pause between sentences.
import sys, re, os, time
import numpy as np, soundfile as sf
from kokoro_onnx import Kokoro
here=os.path.expanduser('~/kokoro-tts/model')
src,sec,out,voices=sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4].split(',')
txt=open(src).read()
m=re.search(r'^--- '+re.escape(sec)+r'[^\n]*\n(.+?)(?=\n--- |\Z)',txt,re.S|re.M)
sents=[s.strip() for s in re.split(r'(?<=[.!?])\s+',m.group(1).strip()) if s.strip()]
k=Kokoro(f'{here}/kokoro-v1.0.onnx',f'{here}/voices-v1.0.bin')
for v in voices:
    t=time.time(); parts=[]
    for s in sents:
        a,sr=k.create(s,voice=v,speed=1.0,lang='en-us' if v[0]=='a' else 'en-gb')
        parts+= [a, np.zeros(int(sr*0.35),dtype=a.dtype)]
    a=np.concatenate(parts[:-1])
    p=f'{out}/kokoro_{sec}_{v}.wav'; sf.write(p,a,sr); print(v, f'{len(a)/sr:.1f}s audio in {time.time()-t:.1f}s', flush=True)
