#!/usr/bin/env python3
"""Rank song_listen.py results for a job. Mode "opener" (Nov 2026): over the first 2 minutes the song should keep
moving - no flat stretch over ~25 s, no big open that falls back, reaches full-ish level (>=6) by ~1:45, doesn't sit near
silence for long - and sound warm/emotional rather than dark, electronic or bouncy. The brief score (CLAP) breaks ties.
Usage: scripts/vpy song_rank.py DIR_OF_.listen.json [--mode opener] [--names list.txt id|name|...] [--top 15]"""
import sys, json, glob, os, numpy as np
A = sys.argv[1:]; D = A[0]; TOP = int(A[A.index("--top") + 1]) if "--top" in A else 15
names = {}
if "--names" in A:
    for l in open(A[A.index("--names") + 1]):
        p = l.strip().split("|")
        if len(p) >= 2: names[p[0]] = p[1]
GOOD = {"warm and intimate", "emotional and sentimental", "uplifting and hopeful", "joyful and celebratory", "nostalgic"}
BAD = {"dark and tense", "playful and bouncy"}
rows = []
for f in glob.glob(os.path.join(D, "*.listen.json")):
    R = json.load(open(f)); lv = [int(c) for c in R["level_per_bar"]]; bar = 4 * 60 / R["bpm"]
    if R["bpm"] > 140: bar *= 2                                   # double-time read: real bars are twice as long
    n2 = max(4, int(120 / bar)); L = np.array(lv[:n2]); third = max(1, len(L) // 3)
    run = best = 1                                                # longest quiet/mid (<=5) stretch that doesn't move, first 2 min
    for i in range(1, len(L)):
        run = run + 1 if abs(int(L[i]) - int(L[i - 1])) <= 1 and L[i] <= 5 else 1; best = max(best, run)
    flat = round(best * bar); dip = R["opener"]["big_open_then_dip"]
    reach = next((i * bar for i, v in enumerate(lv) if v >= 6), 999)
    silent = sum(1 for v in L if v <= 1) * bar
    rise = L[-third:].mean() - L[:third].mean()
    early = [s for s in R["sections"] if s["t0"] < 120]
    feel = [x for s in early for x in s["feel"]]; inst = [x for s in early for x in s["sounds"]]
    brief = np.mean([s.get("brief", 0) for s in early]) if early else 0
    score = (rise / 9) * 1.0 - max(0, flat - 25) / 30 - (0.8 if dip else 0) - max(0, reach - 105) / 60 - max(0, silent - 15) / 30 \
        + 0.15 * sum(x in GOOD for x in feel) / max(1, len(feel)) * 4 - 0.3 * sum(x in BAD for x in feel) / max(1, len(feel)) * 4 \
        - (0.3 if "electronic beat" in inst[:6] else 0) + (brief - 0.45) * 4 - (0.5 if R["dur"] < 150 else 0)
    sid = R["file"].split(".")[0]
    rows.append((round(float(score), 2), sid, names.get(sid, sid), R, flat, dip, round(reach), round(silent), round(float(rise), 1), round(float(brief), 3)))
rows.sort(key=lambda r: -r[0])
for s, sid, nm, R, flat, dip, reach, silent, rise, brief in rows[:TOP]:
    bpm = R["bpm"] / 2 if R["bpm"] > 140 else R["bpm"]
    print(f"{s:5.2f} {nm[:34]:34s} {int(R['dur']//60)}:{int(R['dur']%60):02d} {bpm:4.0f}bpm {R['key']:9s} first2min {R['opener']['first_2min_levels']:22s} flat {flat:3d}s reach6 {reach:3d}s rise {rise:+.1f} brief {brief}{'  DIP' if dip else ''}")
json.dump([{"score": r[0], "id": r[1], "name": r[2]} for r in rows], open(os.path.join(D, "rank.json"), "w"), indent=1)
