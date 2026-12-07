# Usage: kokoro_sentences.py SCRIPT.txt OUT_DIR VOICE [EXTRA.json]
# Renders every sentence of every '--- ID TITLE' section to OUT_DIR/<ID>_<n>.wav (offline) and writes durations.json.
# EXTRA.json (optional): {"key": "text", ...} for extra phrases (e.g. part names) rendered as OUT_DIR/<key>.wav.
import sys, re, os, json
import soundfile as sf
from kokoro_onnx import Kokoro
here=os.path.expanduser('~/kokoro-tts/model')
src,out,voice=sys.argv[1],sys.argv[2],sys.argv[3]
k=Kokoro(f'{here}/kokoro-v1.0.onnx',f'{here}/voices-v1.0.bin')
lang='en-us' if voice[0]=='a' else 'en-gb'
items=[]
for m in re.finditer(r'^--- (\S+)[^\n]*\n(.+?)(?=\n--- |\Z)',open(src).read(),re.S|re.M):
    for n,s in enumerate([s.strip() for s in re.split(r'(?<=[.!?])\s+',m.group(2).strip()) if s.strip()],1):
        items.append((f'{m.group(1)}_{n}',s))
if len(sys.argv)>4: items+=list(json.load(open(sys.argv[4])).items())
durs={}
for key,text in items:
    a,sr=k.create(text,voice=voice,speed=1.0,lang=lang)
    sf.write(f'{out}/{key}.wav',a,sr); durs[key]={'text':text,'dur':round(len(a)/sr,3)}
json.dump(durs,open(f'{out}/durations.json','w'),indent=1); print(len(durs),'clips', round(sum(d['dur'] for d in durs.values()),1),'s')
