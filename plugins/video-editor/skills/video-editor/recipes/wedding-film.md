# Recipe: Wedding film (full film, 16:9)

Read this before Phase 2 on any wedding film or wedding re-edit. SKILL.md still applies; this file overrides it where they conflict, and the editor's `MY_PREFERENCES.md` overrides both. These are one working wedding studio's house rules, learned over many revision rounds on a real film. Treat them as strong defaults and ask the editor where their taste differs.

## Length and shape
- Sweet spot **5-8 min**, scaled to coverage hours. If the material supports a longer film, make it longer; cut weak or repetitive sections (dance floor), not good material.
- **Weight the front half**: establishing, details, anticipation, letters/vows, ceremony. Strong films reach the kiss 60-65% of the way through. Keep the dance floor short; no over-the-top dancing.
- Benchmarks: ask the editor for 2-4 of their favorite past films and measure them (`style_profile.py`, `tone_stats.py`). Reference numbers from one studio: ASL ~2.0 s overall, **2.0-2.8 s before the kiss**, ~1.2-1.7 s after, ~1.4 s in the last minute.

## Intro
- Build wide -> details -> people, holding establishing shots 2-6 s.
- It doesn't have to open on a drone (can be cliche); use one where it earns its place.
- Personal details beat generic ones (names on the welcome sign, monogram, rings, labelled bottles). Opening details should be about the couple, and every sign or label must read cleanly.
- Open with music building to a hit, or nat sound / a spoken line before the music; ask the editor. The opening shot itself is music only.
- Don't reuse a line in the intro that lands later unless deliberate.
- **Teaser opener (on trial, not a house default yet):** 25-40 s of glimpses from the whole day under one strong line, before the title and the chronological film. Hold back the kiss, the first-look reaction and the exit, and keep the teaser's clips out of later picks so nothing repeats. Offer it, don't assume it.
- **The names title sits on music alone:** no speech over it.

## Scene order and what to linger on
- **Set up the ceremony before the walk:** venue, parents, the partner and wedding party coming in, ring bearer or flower girl, the partner waiting. About 15-20 s with no speech. Then the entrance on the song's lift, held long (~10 s), then the waiting partner's face.
- **No officiant over the walk.** Their voice starts once the couple is together at the front.
- **Break scenes with a cutaway or an establishing shot** (drone, a venue detail, a door), so the film reads in chapters.
- **Linger only on emotion or action.** Someone sitting and watching gets 2 s, or gets cut.
- **First look: stay on the reaction for the whole moment,** in order. Some shake is fine there; don't cut to a wide from another time.
- **Leave breaths:** 6-18 s of music with no talking works well between scenes. Very long wordless stretches don't.
- Check the day's list of events (entrance, first dance, parent dances, cake) against the cut: one version missed every dance because those clips had no "best" range in the inventory.

## Cutting to music
- **Intro / builds:** cut on the beat, and land the drone or hero shot on the song's big hit (find it from loudness + onsets, not the section label).
- **Elsewhere:** don't cut on every beat; it gets predictable (a cut with 48% of shots on the beat vs ~20% by chance felt mechanical). Beat cuts in bursts; let shots ride across beats in emotional sections; land the big moments on the beat.
- **Fit the beat grid per section:** before the drums enter, the audible pulse can sit off the kick grid (an arpeggio a 16th ahead made cuts feel 5 frames late).
- Under the opening VO, merge 1-beat flashes into 2-beat holds; slow the final couple moment to 2+ s holds before the end.
- **Pace and beat pass, for "it cuts too fast" or "it's not on the beat":** once the shot list is built, merge shots under ~1.75 s into a neighbour (widen a cutaway that hides a jump instead), then move each free cut to the nearest beat within 0.5 s (0.22 s near dialogue). Leave story-timed scenes alone, and reject a move that lands on a camera move. On one film, shots under 1.5 s went from 19 to 3 and cuts on a beat from 46% to 72%. By chance alone it's about 45%, so measure before saying a film is on the beat.
- **A "hole" just before a drop can be the song's own break.** Measure the original song at the same spot, then roll the picture cut onto the drop instead of touching the music.
- Give vows, tears and laughs room; tighten only in high-energy sections. Quiet sky/venue shots that let the film breathe are wanted, not filler.

## Story facts
- Verify moments (first look, getting ready) with synced clocks before naming them; don't infer from clip order.
- Letters/vows VO: check every recorder and lav; the cut often uses only part of the vows. A lav on the other partner picks up the vows quietly; plan Enhance Speech for it.

## Shot choices
- **Portraits:** use shots where the couple isn't talking (check mouths on a frame strip, not one frame). Check headroom at the start, middle and end in the film's own crop: a tilt cut a head off halfway through.
- **A rack focus** is judged on full-size frames at the start, middle and end. Thumbnails hid one that ended before the couple was sharp.
- **Photographer flashes** leave 1-2 frames with a hard white band. Run `film_flashes.py` on the render, look at each hit, and slip the clip past the flash.
- **Go easy on kissing:** keep the moments that matter (ceremony kiss, recessional, first dance, cake, the closer) plus one or two gentle ones; elsewhere use tender non-kiss beats from the same setups (head on shoulder, laughing, walking together). Count kisses across the film and never put two in a row. When a kiss shot is otherwise right, look at the seconds after it.
- Shots that just sit (holding hands, sitting on a porch) feel long past ~2 s: trim or split with a second angle. ~3.3 s per portrait shot.
- Two shots of the same setup type read as duplicates even from different clips.
- Put a detail next to the moment it belongs to, not in the intro.
- Portraits right after the recessional should show the couple; at most two cake-only shots; mix guys into the dance floor.
- **Reaction shots must come from the moment:** ceremony guests during the ceremony, actual listeners during speeches; hold ~2 s, split longer holds with a second listener. Never punch in on a guest for a reaction. After a toast's punchline, cut to the room laughing.
- Cut away from anyone on a phone; no phones in frame anywhere.
- If a speech has only one camera with whip pans, cut the whips out with non-sync cutaways and return in sync once the camera settles. Check locked-off second cameras first: over-the-shoulder reactions during vows are gold.
- Pick the steadiest part of a handheld walk (`bg_shake.py`), not just the first usable window.
- **Ending:** end on the couple looking at camera, linger, dissolve to black, then the studio's end card (~5 s, fading in and out on black). Not on a kiss.

## Audio
- All vows should sound like one recording and all speeches like another; quiet officiant lines (the pronouncement) need enhancing and lifting over the music. Profile with `dialogue_profile.py`.
- AI-enhanced dialogue sounds like a booth. **Blend the raw lav under the enhanced speech** (raw about −6 dB) and keep them on **separate tracks** (enhanced on A1, raw on A2, one gain curve per line) so the editor can ride the balance; this only works sample-aligned, so place both from the same timeline-aligned bus (see "Building from a script" below). Whispers and unscripted murmurs stay on the raw lav (`mumble_scan.py`).
- **Music under nearly the whole film, no near-silent gaps.** Under speech: about 8 dB under the voice (check the gap per line after the mix: ≥ 8 dB; loud song sections need a deeper duck). Scale the duck depth by the music's own level (full 9 dB at −24 dBFS, none at −34) and add a slow 3:1 leveller above the bed so choruses don't drive the limiter. Duck before speech starts, bridge pauses < 1.5 s (no pumping), don't duck crowd cheers over a musical hit, and **never let nat sound duck the music**; only dialogue does.
- Lift quiet toasts with gentle compression (2:1) before levelling; keep speech-to-room-tone ≥ ~14 dB.
- Even mix across the film: measure short-term loudness per section (one outside cut swung 12 dB between toasts and the dance floor). Level dialogue, then bring music-only sections to match.
- After removing a shot, check short-term loudness across the gap; the music bed can dip.
- One studio's loudness target: **-10 LUFS integrated**, sections within a few LU of each other (louder than the -14 streaming norm; YouTube turns it down, Vimeo/downloads don't). Confirm the editor's target.

## Color
- **Correct, don't grade**, unless asked. "Too flat" usually means clip-level Lumetri Basic Correction (Highlights +15 to +45, except bright or white-draped scenes, see `recipes/ceremony-film.md`; Shadows 0 to +30, Tint/Temperature within ±3); the creative LUT lives on adjustment layers. `cc_match.py` matches untouched shots to the ones the editor already corrected.
- Split the creative adjustment layer by lighting: daytime/outdoor, indoor under window light (push blacks harder), evening and dance floor (go light), dusk portraits (lift highlights).
- Warm/pink uplighting (cake cutting, toasts) gets its own section correction; leave foliage greens and party-light colour alone. Uplit toast cameras often need Saturation ~80.
- Drone footage over haze reads desaturated next to the main camera: measure foliage chroma against nearby ground shots, then apply **one gentle value to the whole drone group** (~115-120), not per-shot values.

## Timeline the editor gets
- Main timeline in the editor's delivery size (one studio uses 3840x1900 letterbox from the 2160 frame), 23.976, **4K originals on the timeline with proxies attached**, not proxies as media.
- Flat timeline (no nests) for anything the editor will polish.
- Track layout: V1 ceremony & speeches, one b-roll track above, log-LUT layer, drone above the LUT, creative grade sections, title/end card. No hidden clips stacked underneath. Name the tracks.
- Expect the editor's own polish pass (clip Lumetri, straightening, 40% slow motion on twirls, tightening vow pauses) and keep it in later versions. A vow-pause cut can be covered with the wide tripod angle synced to the words after the cut.

## Documentary / sentimental films
- More room to breathe and raw audio. Build the spine from the private first-look vows or letters and raw moments (a parent's first look, ceremony mishaps, toasts). Handheld shooters: give long holds to sound-carried sync moments (reactions, vows), keep ~2 s for b-roll, and use slow push-ins rather than long static wides. Reference documentary films averaged ~2 s per shot but spent 26-37% of runtime in ≥ 4 s holds.
- **Scenes, not single shots:** 3+ shots per scene. Getting ready in scenes (details → bridal party → groomsmen → parent + dress); ~10 min is fine when the material is good.
- **Their people:** when the couple says friends and family matter most, put guest moments in every act (bridal party, cocktail greetings, arrivals, toasts, reception). Light on dancing when asked; always the send-off if it was filmed.
- Include the processional and a reaction from the partner at the altar as the other walks the aisle.
- **Toasts:** in full sentences, with b-roll over most of each line matched to the words (cover speeches with unused couple footage). A-roll fragments under ~2 s between cutaways read as choppy: let the cutaway cover them.
- **Repeat-after-me vows:** use only the couple's repeats (cut the officiant's prompts, cutaway over the join) and auto-mix the two lavs (gain sharing on 30 ms power) so each voice is on its own mic. With several lavs, measure each line on every mic and take the loudest; don't guess who wears which.
- Group decor and detail shots together as a breather instead of spreading them over sentimental speeches.
- **No photographers or videographers in frame:** check every portrait (veil toss, by the car) and the edges of wide shots.
- Names title: spaced serif caps (~92 px Baskerville at 3840 wide, 0.5 em tracking, ~87% white) as a PNG on the top track with opacity fades (`title_png.py`). End card fades up the moment the picture reaches black.
- Music: main song + a slower second song in the same key (first look) + a mellow party song into the reception; ask which sections the editor likes. MusicBed can be searched by key + BPM (`/songs?keys=e-major&bpm=70:95&moods=love`).

## Movement and cut edges
- **How many shots get a move depends on the film.** Recap-style films: almost every static shot (below). Story films: only some, on truly static shots of 1.8 s or more, never within 3 shots of the last one, none on the dance floor.
- **Post moves on almost every static shot (house default for recap-style films):** b-roll 100 → 108 (every third a slow pan at 108), A-roll 100 → 107/110/112 by length, alternating in/out on back-to-back segments of one camera; rings and flat lays 100 → 112-114. **Cap the speed, not the amount:** ~1.2 %/s for b-roll, 0.8 %/s for A-roll (a fixed +8% on a 1.5 s shot reads as a snap zoom).
- **Review every cut's edges by eye before hand-back:** `edge_review.py` (frames around each visible shot's in and out, plus camera-move and jump-cut flags). "Cutting too soon / starting too soon" was mostly: a hug or kiss cut before it lands or releases (one ceremony kiss was 1.3 s early), a payoff just after the out, a nat line about something not yet in picture, an out on the first frames of a whip, a foreground walk-in at the out, a shot starting mid-motion that skips the setup, a reaction blocked by someone's back. Automatic passes (gap fill, flash cleanup, fragment cover) can re-create these, so give each shot a latest-usable out and lock in-points the passes must not pull, then review again.
- **Flash cuts:** after building, compute the top visible layer per frame and kill anything on screen under 1 s (A-roll peeking between two cutaways reads as a glitch). Gap-fill first, then the flash pass, then fill again.
- **Don't shed good material between versions:** diff each version's shot list against v1 and the tag log (hero/good shots never used); when a section shrinks, check what fell out.
- Pick drones by measured smoothness (frame-to-frame similarity, low jerk, no back-and-forth) and take the window where the move starts, not a static hover.

## Music transitions
- Let a song resolve at its phrase end (per-bar energy), ring out over 4-5 s, carry the gap on location sound (a J-cut of the next scene, guests chatting), and bring the next song in late with a 3-5 s fade on a phrase start. Never butt two songs or overlap two tempos for more than ~1 s.
- **Make room in the music, not the picture:** start the song at its intro for the cold open, run to a later section end, use a breakdown that was being skipped, or repeat chroma-matched bars (bars n and n+k > 0.95).
- For a speech section, play the song straight from its intro and put the chorus on the biggest line instead of looping the intro. Under a looping bed, a chord-following pad on its own track (`chord_pad.py`; brighter: `pulse_pad.py`) ducked half as much as the song.

## How a finished house timeline is built
Measured on three finished films by one studio with `timeline_learn.py`. **Run it on two or three films your editor is proud of** (`vpy timeline_learn.py PROJECT.prproj`, read only) and build to their numbers instead.
- **Music is levelled in blocks, not with keyframes:** 2-4 songs razor-cut into 20-30 pieces, each with one clip gain (-10 to -15 dB under voice, -3 to 0 dB when it's up), joined by 1-2 s Constant Power crossfades. The film breathes: 10-35 s of voice, then 5-20 s of music up.
- **Lav lines run back to back** and cover 45-63% of the film, 70-93% of the first 60%. Clip gain sets the level.
- **Camera sound is for moments** (a laugh, a cheer, a reaction): ~20% of the runtime, ~3 s each, faded 1-1.5 s in and out. Not a bed under everything.
- **Median shot 1.8-1.9 s,** speeding up from ~2.2 s in the first fifth to ~1.4 s in the last. 36-51% of picture cuts land inside a spoken line, so don't wait for a line to end.
- **60-100 s of music after the last spoken line.**

## Building from a script
- **Check bites for overlap in SOURCE time before building.** The same file with overlapping in/out in two bites plays a line twice (one bite's tail was also its own bite).
- **Quiet words inside a line:** a level set on the loud words leaves the quiet ones 7-9 LU low. Split the clip at word gaps and lift only the quiet pieces.
- **Check a preview's sound without the editing app:** `mix_from_spec.py SPEC.json SEQUENCE OUT.wav` mixes the spec offline (holes, dropouts, levels; not a delivery mix).
- Build the film as a script, not by hand: one `build_vN.py` holds every bite (lav file + in/out + camera sync offset → A-roll on V1 with its camera audio as room), every b-roll shot (V2), music segments with timeline anchors (put the song's hit on the moment) and markers; it writes the spec for `xml_from_spec.py` and a mix plan for an offline stem mix (dialogue / nat+room / music, one true-peak limiter on the sum). Then a fresh stereo import of the stems. Leave V3 + V4 empty for the editor's adjustment layers; `"move"` keyframes import as editable push/pan keys and `"fade_in"` gives a fade from black.
- **Cut every dialogue line from its words, not times:** write the line's text in the build and let `line_cut.py` find the edges (it re-transcribes a window with whisper DTW token times, snaps to pauses and verifies the cut by transcribing it alone). Whisper word times are word *starts* and drift 0.3-0.6 s between windows (up to ~10 s on a lav with long silences), so never use them as out points; `window_words.py` re-transcribes any window on the file's clock. When whisper can't time a spot (overlapping talkers), pass candidate edges to `verify()` in `line_cut.py` (it transcribes just the cut and reports missing words).
- **Fill picture gaps between bites:** extend the clip that ends before the gap (in-point unchanged, so sync holds) and check source length; `blackdetect` on the review render.
- **Dialogue chain:** gentle 2:1 above −30 dBFS and a crest cap (peaks ≤ RMS + 12 dB) per bite before the sum; one EQ target for all voices (1/3-octave match ±6 dB). FX3-style shotgun audio is often left-only: when one side is > 4 dB weaker, fill both sides with the louder one.
- **Enhance the whole film in one job:** dump the timeline-aligned dialogue bus (HPF + per-bite level only, mono, full length), upload once, rebuild each bite from the result at its timeline position. Re-edits find bites in the existing job by correlating raw audio against the uploaded bus: floor the energy normaliser and reject matches outside 0.8-1.05, and print every score (a silent mismatch dropped lines and the editor heard "toasts cutting out"). Adobe Enhance Speech result links expire about 3 h after the job finishes: download at once with `curl -f` and check each stem's length; if expired, re-run on the same asset (no new upload). Ask before uploading client audio (ground rule 6).
- Covering a shaky sync shot: keep the audio, cover only the shaky part (`bg_shake_slide.py` on the bite window) with a related cutaway.

## Structure research and the headroom pass
- **Structure and pacing numbers:** `reference/wedding-film-structure.md` (measured house films: 6-9 min, ~2 s median shot, open on the couple's words, voice-led front, faster music finale; plus published guidance on structure, endings and song transitions). Read it before building a wedding film.
- **Headroom pass (3840x1900 letterbox):** heads get moved DOWN when the top-most head is near or over the top edge (landing ~10% below it, usually 50-100 px); some wides go UP, listed as optional. Run `scripts/headroom.py propose` with stabilizers off, show the editor the flagged list, apply, re-enable Gyroflow/Warp. Full steps: `recipes/headroom-reframe.md`.

## Lessons from a 14-round documentary wedding film (Nov 2026)
- **Check the WHOLE shot, not just its edges.** "Some of them are really shaky or they're repositioning and you used the wrong portion": `edge_review.py` reads only the cut edges and `bg_shake.py`'s 1 s smoothing hides slow reframes. Run `shot_motion_review.py` + `motion_sheets.py` on every cut before hand-off and judge flags by eye: about a third are real (drift on group line-ups, a whip at a shot's head, a pan to follow a dog at the tail, a guest walking through a toast, a dutch angle levelling at a head); the rest are dance-floor energy, gimbal walk-backs and colour-cycling uplights the tracker reads as motion. Keep slot lengths when re-picking so music sync holds, shift the clip's nat sound with it, and re-run the review on the new window (a moved window can be worse).
- **Look at stills of EVERY shot**, not only the flagged ones: `motion_sheets.py --all` on 185 shots found headless starts, people blocking the lens and a vendor in frame that no number flagged. On long-lens ceremony shots take head, middle and tail stills (3 per shot): they found photographer and phone intrusions a one-still sheet missed. The tracker also misses roll.
- **Second look on the render, not the proxies:** decode the export at 640 px, 5 frames per shot, score motion on the rendered pixels and check for dead edges from Gyroflow; it caught a whip and repeated setups.
- **Gyroflow zooms up to ~130%**: on a shot whose head already sits at the top edge it cuts the face off; check framing after applying.
- **Colour caps:** automatic Tint on warm toasts past about -4 goes yellow-green; exposure pulls over -0.2 on the vows got heavy. Look at graded frames before rendering. Drones contrasted, never flat, with identical colour numbers across all drone shots.
- **Taste notes that carried:** an artsy serif subtitle for the first line; ceremony music gentle, the big song only at the kiss; people's real sounds (a cheer, a grandparent's "I love you") but no clapping or nat beds under montage; music under toasts low (~13 dB under the voice); never start a line so tight it feels stepped on (1.0 s duck in, 1.5 s out); no speaker's lips moving without sound; post zooms on toasts and first dances too.
- **"Dialogue stepped on" was the music, not the timing:** the toast speakers already had 0.4-0.7 s between them (measure silences in the summed dialogue stems before adding pauses). The fix was in the mix: a 1-4 kHz pocket in the music under speech plus ONE steady extra dip per line (80th percentile of what each 100 ms needs; word-by-word dips pump). Buried speech went 17 s -> 6 s.
- **Song transitions:** never crossfade two songs over a line, or fade one fully out before the next fades in (one version had a 1 s hole and a -61 dB dip). Let a song end on its own outro or last chord and start the next on its downbeat at a picture cut. Replace a too-dramatic build with 4-bar loops of the breakdown so the kiss hit keeps its place. Beat grids can be 150-200 ms off on rubato songs: check edits against real onsets.
- **Swapping the opening song on a locked cut:** keep dialogue and picture anchors, find one offset where several song moments land on film moments (chorus on a parent's line, drums on the title drone, a lift on the bridge), end on the song's own breakdown with one bar-aligned jump hidden under a line (chroma before/after >= 0.99 at a 4-bar multiple), ride the quiet verse up, then move each montage cut to the nearest beat by changing only shot ends (keep in-points).
- **Adobe Enhance can lift an off-mic mumble to full level between lines:** transcribe the joins of the summed dialogue stems, not only each line (`mumble_scan.py` finds these).
- **Real-file audio in the editor's timeline:** editors may want the ACTUAL files on the timeline (Enhance output, lav WAVs, camera audio, songs) with the mix as adjustable levels, not baked stems. Have the mix script record each element's source file and per-frame gain curve, write an FCP XML with one clip per element (base level + Volume keyframes, smoothed and simplified: ~3.5k keys for 173 clips, within ~1.3 dB of the offline mix on 90% of windows), import it, then swap its audio tracks into a duplicate of the graded timeline by `.prproj` patch (`reference/premiere.md`, "Patching the .prproj").
- **Lip sync for a b-roll angle of a speaker:** cross-correlate its camera audio with the lav (offset held to 1 ms at two points), slip the clip, then rewrite its Motion keys (slips leave keys at the old source times).
- **Level crooked shots** by fitting the strongest near-vertical edges (Hough angles are fooled by perspective), and preview candidate angles with plumb lines.
- **Camera zoom at a clip tail:** an ORB affine track per 0.125 s finds the frame a zoom starts; end the shot before it.
- **Multicam match:** compare whites (top 8% luma) and skin a/b on exported frames, not whole-frame means (one ceremony cam was green with lifted blacks; Tint +7, Shadows -22..-30 matched it). See the `house-grade` skill.
- **Sweep every clip's Motion keys after slips and trims:** a key left on the last frame reads as a glitch or "jitter" at the cut. Extending a shot's tail can run into a whip pan: export stills across the new tail before rendering.
- **Ingest layout:** one folder `YYYY-MM-DD <Name> & <Name> Wedding` with one subfolder per card (`FX3`, `FX30-1`, `FX30-2`, `LAV1`, `LAV2`, `DRONE`, `DJ AUDIO`...). Confirm name spellings with the editor.
- **Final deliveries** at the sequence frame size (Match Source keeps 3840x1900; never force 3840x2160). Before anything goes out, run the `final-pass` skill.
