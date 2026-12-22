# Recipe: Performance match cut (one song, several locations)

The same performers play one song in several places, and the film cuts between the places on the music while the people stay in the same spot on screen. Read this for "match cut", "same spot in every room", "cut on the beat/strum" or "that room looks farther away". Tested on one job: a duo, two acoustic guitars and vocals, four rooms, vertical 4K. Treat the numbers as starting points.

## 1. Sync
- **Find the takes by sound, not words.** Whisper garbles sung lines and loops, so transcripts only give a rough window.
- **One take is the master clock and the song bed:** the one with the least clipping on its hot channel and a full ring-out at the end. End the film on that take's own picture, so the last chord is in exact sync.
- **Align the other takes to it:** `take_align.py OUT.json REF.wav:start:end TAKE.wav:start:end ...`. Players on a loop or click stay within ~20 ms, so one offset per take is enough; refine each piece with an onset cross-correlation. A clip's source in-point is then always the timeline frame plus its take's offset, so any room can cover any span.
- **Pick clean picture takes:** 1 fps strips of the background show people walking through.

## 2. Where the cuts go
- **On the frame nearest the strum,** found as the strongest onset within +-80 ms of a bar's downbeat.
- **Only on downbeats where a sung line enters.** Score each downbeat by vocal-band energy (1-3.5 kHz) in the next 0.3 s minus the 0.4 s before it. The cuts the editor liked scored +12 to +15; the ones that felt off scored -5 to +5 (in a gap, or mid-line).
- **Pace:** about 4 bars per shot as the base, 2 for a build, 1 for the final run, and hold the last chord. A 3-bar shot is fine when it lands a line.
- To move a cut to a line, move it by whole bars and keep each take's offset. Then re-check the framing at the new cut: handheld takes drift.
- Don't time cuts from whisper words: sung lines ran up to 1 s off.

## 3. Sound
- **Let each room be heard.** One perfectly synced song over every room felt "almost fake". Put each shot's own camera sound under the song, about 3-5 dB lower (`dialogue` items with a fixed `gain_db` and `"dialogue_channel": 1`, the song as `music`). The master take's own room adds to the song in phase, so keep it ~15 dB lower. Check the peak per shot after re-cutting.
- **Dual-mono doubles.** The same signal on two tracks adds up to 6 dB and can clip for several versions without anyone noticing: mute one, then measure the render.
- **If each room has its own polished mix,** play each shot's own mix and switch 1-2 frames BEFORE the picture cut, at least 25 ms ahead of the earlier take's hit, so no strum doubles. Hard switches were heard: use a 5-frame equal-power crossfade that ends at the switch (`reference/premiere.md` for the head extension and the keyframe offset).
- **AAC in a render reads 1024 samples late** (21.3 ms at 48 kHz). Drop them before comparing to the sources; it isn't a timeline error.

## 4. Lock the framing: `matchcut_lock.py`
```
vpy matchcut_lock.py measure SPEC SEQ meas.json                      # both heads in the SOURCE clips, every frame
vpy matchcut_lock.py solve SPEC SEQ meas.json out_spec.json NEW_SEQ  # Motion keys + the predicted jump at each cut
vpy xml_from_spec.py out_spec.json out.xml                           # import: the keys stay editable
vpy preview_matchcut_keys.py out_spec.json NEW_SEQ preview.mp4       # offline check, no Premiere needed
vpy matchcut_lock.py verify render.mp4 out_spec.json NEW_SEQ         # the measured jump at each cut
```
- Needs `mediapipe` (`EXTRAS=ai scripts/setup_venv.sh`) and exactly two performers. For one person or a band, match by hand with step 5.
- It aims at one duo midpoint and one size, taken from both face height and spacing, so a room shot from farther away is scaled up to match. One scale per shot (no zoom pumping), with Position keys only where the camera drifts.
- **Result on the test job** (4K pixels, worst person per cut, median): 68 with one static position per shot, 23 with this script.
- **Verify on the full-size render.** A small preview is only good to about +-15 px and may find no faces. A bystander near a performer can fool it, so look at a frame with a centre line before "fixing" a shot it flags.
- What's left after locking is pose (someone leaning or turned). Choose a different moment, by whole bars, rather than adding keys. A 50% blend of the two frames at each cut shows it at a glance.
- XML centre units are measured for rotated vertical 4K clips in a vertical 4K sequence. For anything else, import one keyed clip, read its Position back, and set `--hk` / `--vk`.

## 5. Matching by hand
- Read each clip's existing Motion first and build on it, or you overwrite the old framing.
- Judge the match at the CUT frames, not mid-shot. Centre the duo's midpoint in the frame.
- Edge rule: the largest Position offset at scale s is (s - 1) / 2.

## 6. Color between rooms
- Bring both performers' skin into one range per room with small Temperature/Tint moves, and measure a white wall at the same time: warming skin turns white walls peach, so split the difference.
- "A touch" of color means Temperature/Tint of 3-4 under a creative LUT. The LUT multiplies it: 6-8 was too much.

## 7. Lyrics on screen
**Claude doesn't write out, look up or transcribe song lyrics.** Ask the editor or client for the text at the start.
1. `lyric_align.py LYRICS.txt words.json cues.json` times their lines to the singing. Pasted sheets often include repeats this take never reaches: drop unmatched lines at the end.
2. `lyric_wordsync.py cues.json VOCALS.wav wordcues.json --plot strip.png` times every word on an isolated vocal (`stems.py`). Fix single words with `--set`.
3. `caption_layer.py wordcues.json OUT --reveal --pop 1 --lead 0` renders each word popping on as it's sung.
4. `lyric_check.py wordcues.json VOCALS.wav --layer LAYER.mov --render RENDER.mp4` must pass before anyone sees it. Then look at a still at each reveal in the fast lines.
- Every word pops on by itself, even in fast runs. Phrases of about 3 words read better than whole lines.
- Singers change words. When the check says the sheet and the singing differ, ask which one to show.
- Whisper's word times on singing were 0.3-0.7 s late and its line starts up to 0.3 s early; the script looks for the attack between them.
