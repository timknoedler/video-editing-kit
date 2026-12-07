# Recipe: Event recap (high-energy highlight reel, 9:16 + 16:9)

Read this with `recipes/social-short.md` (format, captions, vertical-first; this file's pacing overrides its shot lengths) before Phase 2 on festival, premiere, launch and party recaps. This file covers the "over the top but polished" style and the craft lessons behind it; SKILL.md still applies and the editor's `MY_PREFERENCES.md` overrides both. House defaults came from one studio's festival recap (two reels, each 9:16 + 16:9, about 16 versions).

## Benchmarks (measure the editor's own references)
Ask for 3-5 recaps they love and measure them (`style_profile.py` for cuts, `audio_tags.py` for sound, `tone_stats.py` for picture). Numbers from one set of pro event recaps:
- Median shot ~0.75 s (shortest ~0.2 s); bursts of 2-4 quick cuts, then a 3-7 s hero hold. Hook under 1.4 s.
- Ends on a wide establishing shot with a small logo or wordmark.
- Picture: warm and contrasty, but the black floor never hits true black (p1 luma ~9-13 full range, under 2% of pixels below 8). Chroma (max−min) ~22-24 for daytime, 50-66 only for neon night events.
- Sound: soundbites ducked hard; booms at section changes; camera shutters featured on flash moments; air swishes only on real whip cuts.

## Picture
- **Post pushes on every static shot (house default):** ~9% over the shot (about 6-9%/s), alternating in and out on neighbours; ~4% is too timid to read at 1-1.5 s cuts. **Skip shots where the camera already pushes in ≥ 7%** (measure ORB scale between the shot's first and last frame): a post zoom on a dolly-in doubles the speed and reads rushed. Leave stacks, crash zooms and title/end-card shots alone. Key Scale at source time (`reference/premiere.md`).
- **Crash / punch zoom:** Transform effect on the shot itself, not a baked overlay (overlays never match the camera clip's decode). Settings and the anchor maths are in `reference/premiere.md`. Land it on an impact frame (a hit, a pop, a flash).
- **Whip between shots:** Directional Blur keyed 0→100 over the outgoing shot's last 4 frames and 100→0 over the incoming's first 5, plus a ~8% Scale push, with a soft recorded swish under the cut.
- **Flash frames:** one 2-frame white pop (opacity 60→15) on a real photo moment. Editors found triple flashes and stutter punch-ins on people too much ("too revealing"); use one flash, and keep stutters for objects or performers.
- **Logo / detail shots:** pick the sharpest moment (Laplacian variance on the logo region; a static sign shot can sit in a focus hunt).
- **Re-takes inside one clip:** run `camera_moves.py` before picking an in-point on any moving shot; cut from the end of the hold before the move, not mid-move.
- **9:16 reframes of 16:9 shots:** `reframe_916.py` with a specific subject per shot ("bottles held by hands", not "main subject"); check its sheet and never batch-apply it.

## Colour
- **Black floor:** when an editor says a cut looks "a hair too dark", measure p1 and the share below luma 8. p1 0-5 with 4%+ crushed is the usual cause. Lift at the top look adjustment layer (its Blacks −15 → 0 gave p1 0 → 7-8, mean +3, colour intact), not per clip.
- **Dull daylight shots:** check the black point before adding saturation; midday haze lifts p5 luma to 30-80 (shots that read well sit at 0-30). On clip Lumetri under the look layers: Blacks −35, Contrast +10, Vibrance +15 (skip vibrance where saturation is already high; cap Blacks ~−80). Removing the creative look made things flatter, not richer.
- **Shadows lifts grey the blacks:** on log footage under a LUT stack, Shadows is the strong control and Blacks is weak (Blacks −10 moved graded p1 only 2-3 points; Shadows −20 moved it ~20). When lifting a dark shot, pair Shadows + with Blacks −30. Aim for p5 ~25-30 after the grade on people and day exteriors, and keep p1 above the black floor (~9-13).
- **Saturation:** compare chroma (max−min), not HSV S, which drops whenever the blacks lift.
- **Drones next to the main camera:** DJI footage reads flat (blacks 11-16 IRE, half the saturation). Contrast +20-25 and Blacks −40..−65 per clip until blacks sit at 1-7 IRE, and one Saturation value for the whole drone group (~125-130 here; weddings over haze needed only ~115-120); check grey neutrality after warming (Temperature drifts magenta; Tint −6). Match on grass RGB, low-saturation greys and Y p5/p95, not global averages.
- Run `scopes.py` on review frames for every colour pass.

## Stabilization
- **Gyroflow first** on cameras with embedded gyro data (Sony FX3 and similar): it fixes rolling-shutter wobble too. Light setting ≈ Smoothness 0.15, max zoom 110 (~9-10% crop); `presets/gyroflow_light_default.gyroflow` (copy to Gyroflow's `lens_profiles/default.gyroflow` and every scripted apply uses it). Default settings crop ~24%.
- **Not on slid or stacked clips in 9:16 timelines:** the plugin only renders the region a centred crop would show, so a clip slid with Position comes out with a transparent strip. 16:9 timelines: Gyroflow freely. 9:16: only centred full-height clips; everything else stays on Warp (Smoothness 2).
- Any clip with Rotation needs Scale ≥ cos(r) + (W/H)·sin(r) under Gyroflow (2° in 16:9 → 106.2). Sweep frames for alpha < 250 after a stabilizer swap.
- Timelines with ~40 Gyroflow instances can crash exports; queue them in Media Encoder (`reference/premiere.md`).

## Drone openers
- Speed ramps on drone pushes: `speed_ramp_lock.py` tracks one rigid, distant target (a facade, a sign) and keeps it on a smooth path; `--pin-end` keeps the landing composition. Pick a short, straight, steady flight range (vmax drops, side-to-side jitter fell from ~10 px to ~2 px). A drone that yaws at speed can't be rescued.
- Check the source's last second: pilots often stop and tilt up at the end of a push, and the slow end of a ramp stretches that into a visible pan-up.
- An ease to 0.8x at the end of a far approach reads as a stall; for a 2 s opener under a title, a constant 2x target-locked push was the most even.
- In the 16:9, make sure the closer isn't the same flight or view as the opener, and that end-card text sits on sky, not on the building.

## Sound
- **Subtle and in the background (house default):** effects ~7-20 dB under the music, no music dips just to feature a sound (only to avoid peaking). Synth whooshes, risers and sub booms read "corny, not high end"; one soft reverse-cymbal swell into a big cut (`reverse_cymbal.py`) and real camera pops are fine.
- **Recorded effects beat synthesized ones.** Freesound CC0 picks that worked: Canon DSLR click (167556), Leica M11 burst (720702), Canon AF double beep (851925), reverse cymbal (23127; it decays, so reverse it), bamboo swoosh (59988; layer a 0.84x copy 0.11 s later for a whip). Cut each to its transient, match the old file's body RMS and peak position so placements stay in sync.
- **Event camera audio is mostly crowd and PA bleed.** Find usable pops by spectral flux, not loudness (an axe thud, drumline hits, a cymbal crash and a helicopter rotor were clean; pours, corks and bells were chatter). Run `audio_tags.py` on any nat pick first; Demucs (`stems.py`) can pull a cheer out from under PA music, but DJ bleed usually won't separate.
- **Shutter clicks clip a hot master:** the spike sits ~15 dB above the body. Soft-clip the spike (tanh, knee at 0.16 × peak) and restore the body RMS rather than limiting the whole click.
- Songs peaking near −1 dBFS: test-mix offline at the planned gains and read the peaks before placing effects. No crowd chatter under an end card.
- **Starting a song later under a cut picture:** shift its in-point by a whole number of beats so every cut stays on the beat; place the drop on a meaningful cut; end on the song's last hit before its own breakdown, not a mid-phrase fade.

## Both ratios
Edit and finish the 9:16 first, then mirror it (`reference/premiere.md`, "Mirroring a graded 9:16 to 16:9"). Swap vertical-only pieces: native-vertical drones → the matching horizontal drone, a short stack → its main wide, a long stack → its panels one after another; a vertical-only drone can give a 16:9 by a time-varying crop that follows the subject, baked.

## Delivery
One file per video serves archive, client and social: 4K H.264 at ~100 Mbps from a ProRes 422 HQ master (SKILL.md section 5). 40 Mbps smeared grain in dark, high-contrast shots. −14 LUFS, true peak ≤ −1 dBTP.

## Music-only recaps (no dialogue), from a church fall-festival recap (Nov 2026)
- **Build:** picture as b-roll items only (no camera audio), cuts as beat counts from the song grid (a shot list of (clip, in, beats)), `camera_moves.py` on every window first (moves in the last 0.5 s = bad out-points), ~9% alternating pushes on hold shots, one warm 4-frame flash on each photo-booth change, lowercase PNG titles on V2. 59.94p clips get slow-motion renders or Time Remap, never real speed.
- **Pacing:** 1-beat shots (~0.5 s at 112 BPM) are "super quick, hard to make out": keep recap shots >= 2 beats (~1 s) unless a deliberate flurry was asked for, and hold one wide crowd shot ~3 s mid-video to break the pacing. Title drone ~3 s, closing drone ~2 s on the final hit.
- **Scenes beat a stream:** keep related shots together (basketball, pumpkins...) as long as the light still runs day -> night. Keep it a mix: don't load up on one activity.
- **Order by camera clock, then check by eye:** clocks can be off and tags say DAY for dusk shots. Pull `created` for every shot and look at one frame each before locking the light arc.
- **"Music stays down too long":** cut the verse to its last 4 bars (the build into the hit) and give the time to the last chorus.
- **Find the drop from drums, not the bar grid:** percussive onsets (HPSS) can put the drop a beat after the grid's bar 0. Cut the first big change on that onset.
- **Time a flip or jump on the music:** frame-step the action at 1/12-1/15 s, find the apex, and set the in-point so the apex lands on a musical hit.
- **End the song on its own drop-down** (a bar whose downbeat hits and then falls >= 10 dB, e.g. a chorus into a breakdown) and fade the dropped tail over ~1.5 s; playing build -> chorus -> drop as one continuous piece beats splicing to the song's outro, even if the video goes under 60 s.
- **Cutting a song down to stay high energy:** `song_map.py` gives the grid and per-bar energy; compare mean chroma+MFCC per 4-bar phrase to see which sections are the same material (an intro that IS the chorus loop means chaining hooks back to back sounds like a loop). Join on 8-bar phrase lines, splice on the fitted grid (not detected onsets), cut ~12 ms before the downbeat, start each incoming piece one crossfade length early, and verify by fitting one grid to the whole edit. Prefer cutting inside a repeating section (a chorus that cycles every 4 bars, removing exactly 4) over shortening a build: a mid-build jump sounds unnatural even when similarity scores like it.
- **Give the editor the song as editable clips** of the original file, never one stitched WAV (`reference/premiere.md`, "Song pieces").
- **Find the fun shots in long clips:** frame sheets every 2-4 s across action clips, then 0.5 s sheets around the peaks; a long clip can hide the best two moments outside its tag window. **Missed-shots pass:** one contact sheet of every unused hero/good shot at its best-range midpoint; swap like for like at the same length so the beat map holds. A best-unused sheet (4 columns, 2 frames per clip + one-line note) lets the editor or client pick extras themselves.
- **Overnight prep without a song:** a selects stringout (best windows from the tags + shake-checked windows, +-0.75 s handles, one marker per shot, grouped by story block, plus a ranked drone stringout) lets the editor scrub the best material in minutes.
- **Drone picks:** measure `bg_shake` on 1.6 s windows (jitter < ~0.4% reads smooth; 0.7-1.2% read "jittery"). A closer that pulls back off a sign to reveal the crowd beat a reversed push-in and a lateral track.
- **SFX stem:** render all effects into one stem placed by each file's transient, levels set against the local music RMS (shutters 13-14 dB under, reverse cymbal 14, whip 15); bring music and stem down together when the song peaks at 0 dBFS. **One click per photo means one transient:** trim any recorded shutter with trailing clacks to its first ~80 ms; no bursts.
- **The editor edits between rounds:** before every rebuild, read the live timeline and diff it against your spec (trimmed tails, added fades, touched grades); carry each change into the build (trim -> fewer beats, fill freed beats elsewhere so the music grid and ending hold). Never rebuild from your own spec alone.

## Stabilization, measured
- **Pick shots to stabilize from numbers:** `bg_shake.py` on the final windows; stabilize handheld shots over ~0.9% jitter, Gyroflow applied BEFORE Lumetri and only after placements are final (rebuilds drop it). Skip shots whose shake is the look (photo booth), drones and renders. Inlier ratios < 0.35 make the number unreliable: judge by eye.
- **Measure without a render:** `export_frame` ~14 consecutive frames of the stabilized shot, then `scripts/stab_measure.py framesdir proxies NAME:t0:src0` compares residual jitter against the same source frames. Gyroflow Light cut real camera shake 60-75%; it does nothing when the "shake" is the subject or a bouncing set filling the frame (swap that shot instead).
- **Finished shake from the editor's preview renders:** high-frequency jitter (residual after a 7-frame average, which separates shake from intended pans) <= 0.15% reads clean; 0.2-0.35% visibly handheld; > 0.5% shaky.
- **Stronger Gyroflow by script:** `gyroflow CLIP.MP4 --export-project 1 --preset "{ 'version': 2, 'stabilization': { 'max_zoom': 115.0, 'smoothing_params': [ {'name':'smoothness','value':0.6} ] } }"` writes `CLIP.gyroflow` beside the source, and a FRESHLY applied plugin instance loads it (existing instances keep their settings). Warp 5% (Position, Scale, Rotation) measured clearly better on some short handheld shots, except with a foreground passer-by. House rule: Warp never above 5% smoothness and never stacked on Gyroflow.
- **Moving a job between machines can silently change Gyroflow framing** (instances may ignore the default preset on the other OS, and a sidecar with the other machine's paths does nothing): measure one frame per stabilized shot against the last review before trusting anything; type Smoothness and Zoom limit by hand in Effect Controls if needed (a scripted `set_effect_property` reads back but doesn't change the render).
