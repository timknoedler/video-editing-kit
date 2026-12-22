---
name: final-pass
description: The Sunday Cut's final-pass QC gate before any film goes out (wedding films, testimonials, corporate pieces, social reels). Runs final_pass.py on the exported file (file specs, truncation, loudness, true peak, dialogue balance, music holes and held ducks, black/flash/frozen frames, shake, color jumps between neighbouring shots, shot-length and structure stats), compares it with benchmark films, then walks the manual checklist. Use when the editor says "final pass", "is it ready", "check the export", before every delivery, and after every re-export.
---

# Final pass: the bar a film has to hit before it goes out

Why this exists: the last round of problems on a wedding film was caught by hand, late: a music duck left down 3 s after a line, a music hole where a clip gain dip plus a duck with no speech under it left a walk-up at -31 dB, black gaps after a trim, uneven vow levels, warm shots in a cool scene. Every one of those is measurable on the export. This gate measures them every time; the manual list covers what a script can't see.

Scripts are in the `video-editor` skill's `scripts/` folder; run them through `scripts/vpy`.

**Rules for the gate**
- Read-only: the script only reads the export (and optionally the saved `.prproj`). It never opens the editing app, never re-exports, never deletes. Its report folder goes in the job's `_edit/qa/` (or `--out`).
- **Report what was checked, by name.** The script measures; it does not watch or listen, and neither does Claude. Never write "I listened" or "I watched": say "transcribed", "measured", "one frame per shot". Every flag is a timecode for the editor to look at or listen to, not a verdict.
- Run it on the file that will be delivered (after the last export), not on a preview, and again after every re-export.
- A film ships with **zero blockers**. Every **fix** is fixed or explicitly waved through by the editor. **Notes** are listed for the editor; they decide.

## How to run

```bash
scripts/vpy final_pass.py check "<exports>/<Client>/<Film>.mp4" --type wedding --out "<job>/_edit/qa/final_pass_<version>"
```
- `--type` wedding | testimonial | corporate | social (guessed from size and length if left out).
- `--project <proj>.prproj --sequence "<timeline>"`: also checks the export is as long as the sequence (truncation) by reading the saved project (read-only). Or `--expect-duration 8:37.1`.
- Exports in progress: add `--wait-stable 10`. Media Encoder pauses for minutes on Warp/Gyroflow shots (one export sat with no moov atom for ~3 min, then finished), so only call a render stalled after 10 min without growth.
- `--no-sheets` skips the frame sheets (use it when the machine is busy). `--no-whisper` skips the speech checks.
- Takes about 1.2x the film's length on an M1 Max (4K decode at 480 px + whisper in parallel).
- Output: `final_pass.md` (the report), `final_pass.json` (every number), `shots.jpg` (one tile per detected shot, for the eye checks), `flags.jpg` (frames around each picture/color flag), `whisper.json`.

The report opens with **"In plain words"**: a one-line verdict and the few timecodes to look at or listen to. That part is for the editor; everything under the line is detail for Claude. **The editor's ear overrides a flag:** when they say a flagged moment is fine, note it in `MY_PREFERENCES.md` so the threshold can be loosened next time (for example, 1.6-1.8 s dips right after a line sounded fine, so held-duck dips under 2.5 s are only notes; a real held duck measured 3.9 s).

Then, in this order: read the blockers and fixes, look at `flags.jpg` and `shots.jpg`, have the editor listen to every audio flag's timecode, do the manual list, and write a short summary: verdict, the fixes with timecodes, what was not checked.

**Benchmarks.** The kit ships house benchmarks (`data/final_pass_benchmarks.json`: the kit author's delivered films and two reference films from another studio, names removed). Add your own delivered films and the report compares against yours instead:
`scripts/vpy final_pass.py bench "<film>.mp4" --type wedding --role mine` (or `--role reference` for other studios' films). They go in `~/Editing-Notes/final_pass_benchmarks.json`. Films no longer on disk can still give shot stats from a `style_profile.py` cuts file: `final_pass.py bench-cuts X.cuts.json --type wedding --role mine`.

## The bar

Severity: **blocker** = can't go out. **fix** = fix before delivery unless the editor waves it. **note** = tell the editor.
"Script" = measured by `final_pass.py`; "eye/ear" = manual, with the tool that helps.

### 1. Technical file

| Check | How | Threshold | Sev |
|---|---|---|---|
| Plays end to end | script: frames decoded vs duration x fps; decoder errors | all frames decode | blocker |
| Not truncated | script: video vs audio length; ends on black (film: end card + fade); `--project/--sequence` or `--expect-duration`; sibling exports in the folder | streams within 0.1 s; length = sequence | blocker |
| Resolution / fps | script | wedding 3840x1900 letterbox (house default) or the sequence size; 16:9 pieces 3840x2160 or 1920x1080; social 2160x3840 / 1080x1920 | fix |
| Codec / size | script | H.264 (or HEVC if asked), never ProRes to a client. Long films ~40 Mbps (~0.3 GB/min); short pieces ~75-100 Mbps (section 5 of the video-editor skill) | fix |
| Audio stream | script | AAC 48 kHz stereo, 320 kbps | fix / note |

### 2. Audio

| Check | How | Threshold | Sev |
|---|---|---|---|
| Integrated loudness | script (ebur128) | wedding -14.5..-10 LUFS; social -14 +-1; testimonial/corporate -16..-12 (or the editor's own targets) | fix |
| True peak | script | > 0 dBTP = fix; > -1.0 = note (a -1.5..-2 limiter ceiling leaves AAC room) | fix / note |
| Clipping, dropouts | script: full-scale samples; >= 30 ms of digital silence inside the film | none | fix / blocker |
| L/R | script: balance, correlation | within 3 dB (a left-only shotgun must fill both sides); correlation > 0 | fix |
| **Dialogue evenly levelled** | script: gated loudness of every transcribed line vs the median line | within +-4 LU; +-6 = fix | note / fix |
| **Music never dips with nothing under it** (held ducks, gain dips, holes at song changes) | script: 1 s loudness of every non-speech stretch >= 1.5 s vs the film's music-only median | not >= 6 dB under for >= 1.5 s ("duck held after speech", "duck starts early", "music dip with no speech") | fix |
| Music depth under speech | script estimate (exact only with stems: `dialogue_profile.py`, `xml_audio_mixdown.py`) | weddings ~8 dB under the voice; testimonials ~10-11 dB under in verses, 6-9 in the big section | note |
| Even mix across sections | script: 10 s blocks vs the film median | within 6 LU | fix |
| Nat never ducks the music | ear | cheers, applause, reactions sit on the music, no dip | fix |
| Word edges, stray syllables, inhales at cuts | `flub_check.py` + `edge_check.py` on the saved project, `join_check.py` pictures for doubtful joins | no HIGH rows left | fix |
| Hidden repeats, restarts, pops (talking heads) | `burst_check.py` on the export | every flag listened to; none left | fix |
| Words lost in a cut | `join_loss_check.py` on the saved project, after any pause-tightening | removed pieces hold no speech | fix |
| Same loudness across a set | `level_match.py measure` on all the exports | spread within ~0.5 LU | fix |
| Song changes | ear + script holes | a song ends on its own outro, the next starts on a downbeat at a picture cut, no hole | fix |

### 3. Picture and glitches

| Check | How | Threshold | Sev |
|---|---|---|---|
| Black flashes / gaps | script: frames with luma < 10 and p98 < 26 | 1-3 black frames = blocker; a hard cut into >= 1.2 s of black = fix (a trim gap); deliberate short blackouts on the beat = note | blocker / fix / note |
| Flash shots | script: an isolated shot <= 3 frames between two cuts; 4-6 frames = fix | none (stray clip ends, 1-frame overlaps); strobes / camera flashes = note | blocker / fix |
| Single-frame outliers | script | none; light flashes listed as notes | fix |
| Frozen picture | script: identical frames >= 0.5 s | inside a moving shot = fix (Warp freezes the end of slowed clips; stale scale keys); in a still or title = note | fix / note |
| Held frames / stutter | script: >= 3 duplicated frames within 1 s while the picture moves | none | fix |
| Shake | script: jitter per shot, px at 640 wide (< 0.4 steady, 0.4-1 handheld OK, > 1 shaky) | notes: shots above the benchmark films' p90, long holds (>= 4 s) above 1.5 px; drones <= ~0.3 px. Subject motion counts too, so look | note |
| Warp/Gyroflow artefacts | eye: `jello_check.py`, `render_qc.py` banner test, corners | no "analyzing" banners, no black corners | fix |
| People in frame | eye on `shots.jpg` | no crew, photographers, phones, the hiring client | fix |
| Repeats | eye / `reel_repeats.py` | no shot used twice unless asked | fix |
| Headroom, horizons | `headroom.py propose`; eye | top-most head >= ~0.09 of frame height from the top; horizons level | note |
| On-screen text timing | word times vs the text | shading starts with the first row; rows land on their words; gone ~2 s after the last row; never changes side | fix |
| Titles, end card, MOGRTs | eye on the export | every graphic renders full length (MOGRTs break after ripples) | fix |

### 4. Color

| Check | How | Threshold | Sev |
|---|---|---|---|
| Warm/cool jumps between neighbouring shots | script: Lab b* of near-neutral pixels vs the 3 shots each side | note above a typical film's p95 (~6.8); fix far above it | note / fix |
| Exposure jumps | script: mid luma vs neighbours | above the benchmarks' p95: look | note |
| Black floor, whites | script: per-shot p2/p98 | floor p1 ~9-13, mids ~100, whites ~220; lifted blacks p2 > 40 = look | note |
| Gentle, uniform grade | eye + `house_grade.py eval` | one value per same-source group (`house-grade` skill) | note |

### 5. Edit, pacing, structure (wedding numbers: `recipes/wedding-film.md`)

| Check | How | Threshold | Sev |
|---|---|---|---|
| Length | script | wedding 6-9 min; social per platform | note |
| Median shot, pace by fifth | script vs benchmarks | wedding ~1.9-2.0 s, finale 1.0-1.5 s; testimonial b-roll >= 2 s except an upbeat open | note |
| Flash cuts | script: shots < 1 s | above the benchmark range = fix | note / fix |
| Long holds | script: share of runtime in >= 4 s shots | 18-35% | note |

### 6. Story and content (eye/ear; the script gives the numbers)

| Check | How | Threshold | Sev |
|---|---|---|---|
| Opens on their words | script: first transcribed line | wedding films usually open on the couple's words near 0:00 | note |
| Voice-led front, music finale | script: spoken share by fifth | spoken falls through the film; last fifth mostly music | note |
| Reactions from the moment | eye | crowd/listener shots from the same moment | fix |
| Context | ear | every name, program and pronoun has its referent (testimonials) | fix |
| Names and spellings | eye | confirmed with the client before the cards were built | blocker |

### 7. Delivery

| Check | How | Threshold | Sev |
|---|---|---|---|
| Right file in the right place | eye | delivered file in the client folder, older versions moved aside | note |
| Report honest | the summary | lists the checks run (by name), open flags with timecodes, and what was not checked | blocker |
| Cleanup | video-editor skill, section 7 | list renders, previews and check files with sizes; never delete without the editor naming them | note |

## What the script cannot see (say so in the summary)
- Anything about meaning: story, which moments are in, whether a hole is a deliberate breath, faces.
- Dissolves (read as one shot); fast whips can read as cuts. Shake includes subject motion.
- Whisper misses quiet or overlapped speech and invents phrases over music; the speech mask (and so the hole and line-level checks) is only as good as it.
- Color jumps are measured on near-neutral pixels; a deliberate change of light also jumps.

## Is the gate itself thorough? (recall test)

`scripts/vpy final_pass.py validate TRUTH.json [...] --out DIR` re-checks films with KNOWN defects and prints hit / weak (note only) / miss per defect. A truth file lists the film, its expected duration and each defect's kind and time (see `MATCH` in the script). Add one every time a problem is found by hand that the gate passed.

Result on the author's films (Nov 2026): 9 of 17 checkable defects flagged as fix/blocker, 5 more as notes, 3 missed. Trust the gate for **truncation, black/flash frames, freezes, dropouts, loudness and true peak, and music holes / held ducks**. Treat it as a pointer only for **color casts, shake and small level differences between speakers** (< ~3 dB): those still need eyes and ears, or stems.
