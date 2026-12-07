#!/usr/bin/env python3
"""music_mood_scan.py - rank candidate songs by how bright/dark they sound (2026-12-03).
Usage: vpy music_mood_scan.py [--ref liked.wav] song1.wav song2.wav ...   (--ref adds a "sounds like" distance to a song the editor liked)   (any format ffmpeg/soundfile reads; mono 22.05 kHz is plenty)
Per song: key + major-minor margin (Krumhansl on CQT chroma), brightness (median spectral centroid of the louder 70%),
low% (<250 Hz share), air% (>4 kHz share), percussive share (HPSS), time to reach within 3 dB of the loudest tenth,
and the energy arc in tenths (dB vs loudest). The editor's 'too dark and serious' on one song = major key but centroid
~670 Hz, 0% air, slow build; brighter picks sat at 1200-1700 Hz. Numbers describe tone and shape, not instruments
or feel: audition before choosing."""
import sys, os, numpy as np, soundfile as sf, librosa, warnings
warnings.filterwarnings("ignore")
MAJ = np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88]); MIN = np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17])
NOTES = ['C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B']
args = sys.argv[1:]; ref = None
if args and args[0] == '--ref': ref, args = args[1], args[2:]
def timbre(y, sr):
    m = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20); e = librosa.feature.rms(y=y)[0][:m.shape[1]]; m = m[:, e > np.percentile(e, 30)]
    c = librosa.feature.spectral_contrast(y=y, sr=sr); return np.concatenate([m.mean(1), m.std(1), c.mean(1)])
if ref: yr, _ = librosa.load(ref, sr=22050, mono=True); tr = timbre(yr, 22050); feats = {}
print(f"{'song':24} {'len':>5} {'key':9} {'maj-min':>7} {'bright':>6} {'low%':>4} {'air%':>4} {'perc%':>5} {'full':>5}  arc (dB vs loudest tenth)")
rows = []
for p in args:
    y, sr = librosa.load(p, sr=22050, mono=True); dur = len(y) / sr
    ch = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=2048).mean(1)
    cm = [np.corrcoef(np.roll(MAJ, k), ch)[0, 1] for k in range(12)]; cn = [np.corrcoef(np.roll(MIN, k), ch)[0, 1] for k in range(12)]
    km, kn = int(np.argmax(cm)), int(np.argmax(cn)); mm = cm[km] - cn[kn]
    key = f"{NOTES[km]} maj" if mm > 0 else f"{NOTES[kn]} min"
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=1024)); P = S ** 2; f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    cen = librosa.feature.spectral_centroid(S=S, sr=sr)[0]; e = P.sum(0); loud = e > np.percentile(e, 30)
    H, Pc = librosa.decompose.hpss(S); perc = (Pc ** 2).sum() / ((H ** 2).sum() + (Pc ** 2).sum())
    arc = [20 * np.log10(np.sqrt((s ** 2).mean()) + 1e-9) for s in np.array_split(y, 10)]; pk = max(arc)
    full = next(i for i, a in enumerate(arc) if a > pk - 3) * dur / 10
    if ref: feats[p] = timbre(y, sr)
    print(f"{os.path.splitext(os.path.basename(p))[0][:24]:24} {int(dur//60)}:{int(dur%60):02d} {key:9} {mm:+7.2f} {np.median(cen[loud]):6.0f} "
          f"{P[f<250].sum()/P.sum()*100:4.0f} {P[f>4000].sum()/P.sum()*100:4.1f} {perc*100:5.0f} {int(full//60)}:{int(full%60):02d}  " + ' '.join(f"{a-pk:+.0f}" for a in arc))
if ref:
    X = np.array([tr] + [feats[p] for p in args]); sd = X.std(0) + 1e-9; d = np.sqrt((((X[1:] - X[0]) / sd) ** 2).mean(1))
    print(f"\nsounds like {os.path.basename(ref)} (timbre distance, lower = closer):")
    for i in np.argsort(d): print(f"  {d[i]:.2f}  {os.path.splitext(os.path.basename(args[i]))[0]}")
