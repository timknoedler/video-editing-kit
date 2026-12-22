#!/usr/bin/env python3
"""Offline review render of a match-cut spec whose dialogue clips carry Motion keyframes ("move": {"keys": ...}, from
matchcut_lock.py), for when Premiere is busy. Frame-exact: per-frame Premiere Motion maths (Scale about the clip
centre, Position in sequence fractions, linear between keys), song + each shot's own camera ch1 at the spec gains,
loudness-matched to -16.7 LUFS. Matched Premiere's static-framing render within 1.5 px.
Usage: vpy preview_matchcut_keys.py SPEC SEQ OUT.mp4 [--w 1080] [--hk 3 --vk 8]   (hk/vk: XML center units -> Position)"""
import json, os, subprocess, sys, tempfile, argparse
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(__file__)); from matchcut_lock import stream, _dims, set_rate
ap = argparse.ArgumentParser(); ap.add_argument('spec'); ap.add_argument('seq'); ap.add_argument('out')
ap.add_argument('--w', type=int, default=1080); ap.add_argument('--hk', type=float, default=3); ap.add_argument('--vk', type=float, default=8)
a = ap.parse_args(); spec = json.load(open(a.spec)); S = spec['sequences'][a.seq]; root = spec['media_root']
F = set_rate(spec); SR = 48000; SW, SH = S.get('width', spec['width']), S.get('height', spec['height']); ow = a.w; oh = round(ow * SH / SW / 2) * 2; k = ow / SW
D = sorted(S['dialogue'], key=lambda d: d['at']); tmp = tempfile.mkdtemp(); vid = f'{tmp}/v.mp4'
enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{ow}x{oh}', '-r', f'{round(F * 1001)}/1001' if abs(F - round(F)) > 1e-6 else str(round(F)), '-i', '-',
                        '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p', vid], stdin=subprocess.PIPE)
for d in D:
    a0 = round(d['at'] * F); n = round((d['at'] + d['out'] - d['in']) * F) - a0; path = f"{root}/{d['clip']}"; W, H = _dims(path)
    K = (d.get('move') or {}).get('keys') or [[0, d.get('scale', 100), *(d.get('center') or (0, 0))]]
    K = [[x[0], x[1], 0.5 + x[2] / a.hk, 0.5 + x[3] / a.vk] for x in K]
    for f, im in enumerate(stream(path, d['in'], n, W, H)):
        lo = max([x for x in K if x[0] <= f], key=lambda x: x[0], default=K[0]); hi = min([x for x in K if x[0] >= f], key=lambda x: x[0], default=K[-1])
        u = 0 if hi[0] == lo[0] else (f - lo[0]) / (hi[0] - lo[0]); s, X, Y = [(1 - u) * lo[j] + u * hi[j] for j in (1, 2, 3)]
        g = s / 100 * k; M = np.float32([[g, 0, X * SW * k - W / 2 * g], [0, g, Y * SH * k - H / 2 * g]])
        enc.stdin.write(cv2.warpAffine(np.ascontiguousarray(im[:, :, ::-1]), M, (ow, oh), flags=cv2.INTER_AREA).tobytes())
    print('placed', d['clip'], f'{d["at"]:.2f}', flush=True)
enc.stdin.close(); enc.wait()
m0 = S['music'][0]; T = m0['end']; N = int(round(T * SR))
ld = lambda p, ss, dur: np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{ss:.4f}', '-t', f'{dur:.4f}', '-i', p, '-f', 'f32le', '-ac', '2', '-ar', str(SR), '-'],
                                                     capture_output=True).stdout, np.float32).reshape(-1, 2)[:, 0].astype(float)
song = ld(m0['file'], m0['in'], T)[:N]; song = np.pad(song, (0, N - len(song))) * 10 ** (m0.get('gain_db', 0) / 20)
fo = int(m0.get('fade_out', 0) * SR)
if fo: song[N - fo:] *= np.linspace(1, 0, fo)
for d in D:
    s0 = int(round(round(d['at'] * F) / F * SR)); s1 = int(round(round((d['at'] + d['out'] - d['in']) * F) / F * SR))
    x = ld(f"{root}/{d['clip']}", d['in'], (s1 - s0) / SR)[:s1 - s0]; song[s0:s0 + len(x)] += x * 10 ** (d.get('gain_db', 0) / 20)
import soundfile as sf; sf.write(f'{tmp}/a.wav', np.stack([song, song], 1).astype(np.float32), SR)
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', vid, '-i', f'{tmp}/a.wav', '-map', '0:v', '-map', '1:a', '-c:v', 'copy',
                '-af', 'loudnorm=I=-16.7:TP=-1.5:LRA=20:linear=true', '-ar', '48000', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', a.out], check=True)
print('wrote', a.out)
