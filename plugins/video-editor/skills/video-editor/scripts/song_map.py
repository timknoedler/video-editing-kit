#!/usr/bin/env python3
# Beat grid (straight-line fit), downbeat phase and per-bar energy/low-end/brightness/chroma for a song, to plan bar-aligned
# music edits (find intro/verse/chorus/breakdown from the energy column; compare chroma per 4-bar phrase to spot repeats).
# Usage: scripts/vpy song_map.py song.wav out.json   (out.json: bpm, period, beat0, downbeat_phase, bars, per_bar)
import sys, json, numpy as np, librosa, warnings
warnings.filterwarnings("ignore")
f = sys.argv[1]
y, sr = librosa.load(f, sr=22050, mono=True)
tempo, beats = librosa.beat.beat_track(y=y, sr=sr, start_bpm=float(sys.argv[3]) if len(sys.argv) > 3 else 120, units="time")
beats = np.array(beats)
# fit a straight grid
k = np.arange(len(beats)); p = np.polyfit(k, beats, 1); period, b0 = p[0], p[1]
print(f"bpm {60/period:.3f} period {period:.4f} first beat {b0:.3f} n {len(beats)} resid {np.std(beats-(b0+period*k))*1000:.1f} ms")
# downbeat phase: which of 4 phases has strongest low-end onset
onset = librosa.onset.onset_strength(y=y, sr=sr, fmax=200)
times = librosa.times_like(onset, sr=sr)
grid = b0 + period*np.arange(int((len(y)/sr - b0)/period))
str_ = np.interp(grid, times, onset)
ph = [str_[i::4].mean() for i in range(4)]
d = int(np.argmax(ph)); print("downbeat phase strengths", np.round(ph,2), "->", d)
bars = grid[d::4]
rms = librosa.feature.rms(y=y)[0]; rt = librosa.times_like(rms, sr=sr)
cent = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
S = np.abs(librosa.stft(y)); fr = librosa.fft_frequencies(sr=sr)
low = S[fr<150].mean(0)
chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
out=[]
for i in range(len(bars)-1):
    a, b = bars[i], bars[i+1]; m = (rt>=a)&(rt<b)
    if m.sum()==0: continue
    db = 20*np.log10(rms[m].mean()+1e-9); lowdb = 20*np.log10(low[m].mean()+1e-9)
    out.append(dict(bar=i, t=round(float(a),3), db=round(float(db),1), low=round(float(lowdb),1), bright=int(cent[m].mean()), chroma=chroma[:,m].mean(1).round(3).tolist()))
for o in out:
    print(f"bar {o['bar']:3d}  {o['t']:7.2f}s  {o['db']:6.1f} dB  low {o['low']:6.1f}  bright {o['bright']:5d}  " + "#"*max(0,int((o['db']+40)/1.2)))
json.dump(dict(bpm=60/period, period=period, beat0=b0, downbeat_phase=d, bars=[o['t'] for o in out], per_bar=out), open(sys.argv[2],"w"))
