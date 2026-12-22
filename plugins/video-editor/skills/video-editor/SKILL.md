---
name: video-editor
description: The Sunday Cut, a video editing kit. Edit video with Claude in Premiere Pro, DaVinci Resolve or Final Cut Pro, end to end - inventory and transcribe footage, pull selects and bites, write paper edits, build the cut in the editor's app, QC, and learn from the editor's own polish pass. Use for any video editing job - social reels, interview cutdowns and testimonials, wedding films, recap videos, re-edits of an existing cut.
---

# Video Editor

A tested workflow for cutting real client footage with Claude Code in Premiere Pro, DaVinci Resolve or Final Cut Pro. It was developed and proven in Premiere; Resolve and Final Cut use the same workflow with their own build step. It was built over a run of paid jobs (social reels, interview reels, gala and camp promos, a full wedding film) and keeps the lessons from each one.

Files in this skill (`<skill dir>` is the folder this file is in):
- `recipes/` - one file per video type: `social-short.md`, `event-recap.md`, `interview-cutdown.md`, `wedding-film.md`, `ceremony-film.md`, `raw-selects-delivery.md`, plus `headroom-reframe.md` (a vertical-reframe pass for letterboxed films), `motion-match.md` (rebuild a graphic move from a reference video) and `performance-matchcut.md` (one song performed in several places, cut so the people stay in the same spot)
- `reference/premiere.md`, `reference/resolve.md`, `reference/final-cut.md` - how to build and revise the cut in each app, what works and the workarounds. **Read the one for the editor's app before Phase 3.** (The Premiere file also holds most of the kit's audio, color and QC techniques; skim it whatever the app.)
- `reference/wedding-film-structure.md` - measured wedding films and published guidance on structure, endings and song transitions.
- `scripts/` - helper scripts (section 8). Run Python ones through `scripts/vpy`. `presets/` - Media Encoder presets. `data/` - house benchmarks the QC and headroom scripts start from (your own copies go in the notebook).
- Sibling skills in this plugin: **`final-pass`** (the QC gate before anything goes out) and **`house-grade`** (the first color pass and camera/skin matching).
- `templates/` - project brief, handoff, and the starting files for the editor's notebook.

## 0. Two layers: this kit and the editor's notebook

This skill is shared and gets updated by its author, so **never edit files inside the skill folder** - an update replaces them. Everything that belongs to the person editing lives in their own notebook folder:

**`~/Editing-Notes/`** (override with `EDIT_NOTES`)
- `MY_PREFERENCES.md` - this editor's style and rules. **Overrides the recipes and this file wherever they conflict.**
- `clients/<client>/CLIENT.md`, `STYLE.md`, `used-shots.md` - per-client profile, style benchmarks, shots already used
- `LESSONS.md` - new tool behavior and techniques found on jobs (worth sending back to the kit's author)
- `JOB_HISTORY.md` and `timing-log.csv` - one row per job / phase

If `~/Editing-Notes/` doesn't exist, run the `editor-setup` skill first (or create it from `templates/notebook/`).

**Every session:** if `~/Editing-Notes` is a git repo (editors who work on two machines), `git -C ~/Editing-Notes pull --rebase` before reading it, and commit + push whenever it changes. Then read `MY_PREFERENCES.md`.

**Job files** (probe, sheets, transcripts, specs, proxies, review frames, `REPORT.md`, `HANDOFF.md`, the project/library) live with the footage in `<FOOTAGE_ROOT>/_edit/` (or `EDIT_DIR`), never on an internal drive and never in the notebook. If the editor moves drives between a Mac and a PC, the drive must be exFAT.

## 1. Ground rules (every job)

1. Never modify, move, rename or delete source media. All outputs go in `_edit/`.
2. Never overwrite an existing project, timeline or library. Make new versioned ones (`<Project>_ClaudeEdit_v1`, `<Sequence>_v2`...).
3. Before any timeline change on a sequence that already has work in it, checkpoint or duplicate it first.
4. Nothing is exported for publishing, uploaded or sent anywhere unless the editor asks. Review frames and low-res review renders are fine.
5. Never download or license music. When the editor asks, suggest options from their licensing service and let them pick (check which license fits the job: some are wedding-only, others cover commercial and client social work). Music sites that render client-side need a scroll before reading the page; fetch song pages one at a time about 1.5 s apart, as rapid searching gets the browser rate-limited (HTTP 429). Once a track is in, cut on its beat grid (librosa) and make bar-aligned music edits as WAVs in `_edit/music/`; without one, cut to visual rhythm and leave a marker where the track starts.
6. Before sending any client audio or video to a cloud service (e.g. Adobe Enhance Speech), ask.
7. When something is ambiguous, make a reasonable call, log it in the report, keep going.
8. If the editing app isn't connected, do all the headless work anyway and say clearly that the build is waiting.
9. Always quote paths (drive names have spaces).
10. Keep `_edit/HANDOFF.md` current (template in `templates/`) so the job can resume in another session or on another machine.
11. The editor edits between sessions. Before building a new version, export their copy of the last version (`export_as_fcp_xml` exports the ACTIVE sequence: check its name), diff it against your last handoff copy (source ranges, transitions, levels, gain, enabled clips), carry every change forward and fix what it broke; never revert them. While they are working in a sequence, don't rename it, close it or build on top of it.
12. Never delete anything the editor hasn't asked you to delete by name: no files or folders (in `_edit/` or anywhere else), and no project items, bins, sequences, timelines or render/preview files in the editing app. When they do ask, list exactly what will go, back it up first (duplicate the project, or copy the files to `_edit/backup/`), and wait for their OK. The only exception is the temporary files the kit's own scripts create and clean up.
13. Check free space on the drive before proxies, renders or long transcodes. If the job would leave less than about 50 GB free, say so and ask before starting. Never free up space by removing anything.
14. **Report only what you actually checked.** Claude can't hear or watch. Say "transcribed", "measured", "one frame per shot", never "I listened" or "I watched" or "the loops are clean"; go through every flagged row before saying a check passed, re-run checks after the last change, and leave pacing and feel to the editor.
15. **Before any import, save, export or queue, ping in its own step and read both the open project and the active sequence.** The editing app can switch either on its own (after closing a tab, an XML export or a queue call); one version once landed in another job's open project. Never `pkill`/`killall` on the editing machine; stop your own command by its PID.

## 2. Environment

- **Required:** `ffmpeg`/`ffprobe`, whisper.cpp (`whisper-cli` + `ggml-large-v3-turbo.bin`, or set `WHISPER_MODEL`), Python 3 with the kit venv (`scripts/setup_venv.sh`), and the editor's app. `editor-setup` checks all of these.
- **Editing app:** read it from `MY_PREFERENCES.md` or the brief; ask if neither says. Connection per app is in `reference/<app>.md` (Premiere: `premiere-pro-mcp` bridge; Resolve: `davinci-resolve-mcp`; Final Cut: FCPXML files, optional `fcp-mcp`). Verify read-only first.
- **Mac:** first touch of `/Volumes` triggers a permission prompt for the terminal. Don't use `screencapture`; if the editing app seems blocked, ask the editor to look.
- **Windows:** use Git Bash for `.sh` scripts; `python3` may be `python` or `py`. All scripts accept `E:/...` and `E:\...` paths.
- **Shells:** zsh passes an unquoted `$VAR` list as one argument; pass lists via Python or `${=VAR}`.
- **Kit updates (check at the start of every job):** in `~/.claude/settings.json`, `extraKnownMarketplaces` → `sunday-strolls-editing-kit` should have `"autoUpdate": true`. If it's missing or false, fix it the way `editor-setup` step 7 does (back up, edit only that key, read it back) and tell the editor in one line. Then compare the `version` in `~/.claude/plugins/marketplaces/sunday-strolls-editing-kit/plugins/video-editor/.claude-plugin/plugin.json` with this kit's own `plugin.json`. If the marketplace copy is newer, say a kit update is waiting and arrives when they restart Claude.
- **Latest setup guide:** when the editor asks for the newest Sunday Cut guide (or wants to send it to someone), download it into their notes folder: `curl -fL -o ~/Editing-Notes/The-Sunday-Cut-Setup-Guide.pdf https://github.com/timknoedler/video-editing-kit/releases/latest/download/The-Sunday-Cut-Setup-Guide.pdf`, check that it's a PDF, then open it or tell them where it is. To share it, give the link instead of the file, since the link always serves the newest version.
- Talk the editor through any setup at the level of what to click and type, and run commands yourself whenever you can.

## 3. Footage defaults

Read the actual camera and format from `probe_media.py`; don't assume. Lessons that carry across cameras:
- **Sony sidecars:** `<clip>M01.XML` holds model, `captureFps` and `CreationDate`; `probe_media.py` reads them.
- **Rotation metadata can be wrong.** Vertical clips usually import correctly (2160x3840), but confirm every rotated clip in review frames; fix with Motion Rotation 270 + Scale 177.78.
- **Slow motion:** `captureFps` 59.94 in a 23.98 file is already 2.5x slow (S&Q). A 59.94p *file* plays real time - offer it as a slow-mo option. 59.94p drone at 40% (interpreted as 23.976) is clean slow motion.
- **Proxies:** read proxies for sheets and scans (~10x faster than 4K long-GOP). `make_proxies.py` makes missing ones outside the footage; attach to every master clip a sequence uses (`manage_proxies` attach, then `has_proxy`). **Timing (hard rule): proxy encodes and other heavy scans never overlap work in the editing app** (import, build, render, export) or the editor working in it. When they compete the app stalls and the bridge drops (five parallel ProRes encodes on an M1 crashed the Adobe background services). Make proxies in Phase 1 with the app closed or idle, only for the clips the scans need (big libraries: shortlisted clips via `--only`), or after the build is verified for the clips the cut uses. `make_proxies.py` runs at low priority with 2 workers by default.
- **59.94p left at real speed in a 23.976 timeline judders** (the app drops source frames 3-2-3-2; editors see it as "choppy" drone). `drone_cadence.py` shows it as a period-2 pattern (alternating diffs, e.g. 12/9) even when its verdict says smooth, so read the diff row. Fix: render every 2nd frame at 23.976 (0.8x: `-vf "select='not(mod(n\,2))',setpts=N/(24000/1001)/TB" -r 24000/1001`) or 0.4x with `render_slowmo.py`. Transcode 4K HEVC drone windows to ProRes so timeline playback doesn't stutter.
- **Vertical drone clips** (DJI rotation 90): `render_slowmo.py` (ffmpeg autorotate) writes upright 2160x3840 ProRes; place them at scale 100 in 9:16 sequences instead of cropping a horizontal shot.
- **Log footage:** don't grade rough cuts. Correct only if asked (see the editor's preferences and the `house-grade` skill). **Check, don't assume, that it's log:** read `CaptureGammaEquation` in each Sony `M01.XML` at Phase 1 (a whole shoot once came in `rec709`, so a log conversion layer would have been wrong) and say so in the report.
- **Audio recorders:** pair with camera clips by timestamp overlap. Multitrack 32-bit float recorders (e.g. Sound Devices MixPre) split long takes at 4 GB into files that join sample-exact; check which tracks actually carry signal, and boost very quiet ones (-46 LUFS) into a working WAV, since Premiere's clip gain stops at +15 dB. Camera-only interviews often record quiet (-25 to -31 LUFS).
- **Multi-day/location shoots:** sort clips by creation date first.
- **Don't infer events from clip order.** Sync recorder and camera clocks on a shared moment (a toast, a pronouncement) and check timestamps before naming a moment ("first look") to the editor.
- **Multi-camera / recorder sync by audio:** camera clocks can be off by tens of minutes (one camera was even in another time zone). Extract 16 kHz mono from every camera and recorder and run `audio_sync.py` against the longest-rolling camera; it prints each file's start on that camera's clock. Spot-check a lav against the nearest camera at several points for drift (a few ms is fine).

## 4. Standard workflow

Log start and end time of every phase (section 6).

**Phase 0: Setup.** Pull and read the notebook (section 0). Confirm the editing app and read `reference/<app>.md`. Identify the video type and read the matching `recipes/<type>.md` (ask if unclear). Create or read `_edit/HANDOFF.md`. Ping Premiere, confirm ffmpeg/whisper. Read the client profile if one exists; first job for a client with past exports → build `STYLE.md` with `style_profile.py`. **Ask who the client is (the person who hired the editor) so they're never in frame.** Set `EDIT_DIR`.

**Phase 1: Inventory (headless).** `probe_media.py` → `contact_sheets.py` (view the 4-clip stacks, mapping rows by the red dividers). In the background: `transcribe_all.sh` (interviews first via `ONLY=`), and under ~150 clips `shot_quality.py scan --all --skip <interviews>` (on big libraries scan only shortlisted clips). Tag every clip one line in `_edit/work/tags.txt`; for 300+ clips split into ~80-110-clip batches and run parallel tagging agents with a shared guide. Describe people by look, not name, until the editor confirms. Output `_edit/inventory.md`.

**Phase 2: Selects + paper edits.**
- **Dialogue:** read the *whole* transcript. Shortlist every strong line, `bites.py score` them (LUFS, noise floor, SNR, fillers). Find a 2-3 s hook and a punchy closer. Snap edges with `bites.py snap`, check against `bites.py words`. An out-point needs a real pause after the last word; if the next word follows with no gap, extend the bite. Confirm final edges by re-transcribing the trimmed audio - whisper word times are word *starts* and can be 0.3-0.5 s off (seconds, on sparse speech). On long films cut each line from its text with `line_cut.py`, and re-transcribe any window with `window_words.py`. Aim for ~0.6 s from one bite's last word to the next bite's first.
- **Story, pacing, music:** follow the recipe.
- **Never in frame:** the client who hired the editor, crew, crew hands - check the whole window, not just the midpoint. Check it for passers-by in the foreground too (a guest crossed the lens for 1.4 s right in one chosen window).
- **Dialogue- or reaction-driven cuts (bloopers, BTS):** find the moments in the audio, not the frames. Transcribe every clip and add per-clip loudness peaks (ebur128 momentary), then re-transcribe a short window around each candidate for real word times (clip-level whisper timestamps drift by seconds when speech is sparse, and can loop-hallucinate). Transcribe the review render too: it catches clipped line endings.
- **No repeated shots** within a video unless asked; across a set of reels, compare source *windows*, not just clip names (the same moment in 4 of 5 reels is what viewers notice). Count faces too: the same kid in consecutive shots reads as a repeat.
- **B-roll: cut on action.** Name the action each shot exists to show (step out of the car, pour, clink) and make the window contain all of it; cut into the next shot mid-motion. A steady window where nothing happens is the wrong pick. Use `action_scan.py` (subject motion with camera motion removed) joined with a shake scan; `bg_shake.py` is the tie-breaker for shake (bar: jitter <= 0.8%, peak <= 2%; drone <= ~0.3 px); `bg_shake_slide.py` finds the steadiest window of a given length that still has the action.
- **9:16 crops of 16:9 shots:** the crop shows only 31.6% of the frame width, so shake looks about 3x worse than `bg_shake` reports (a 0.76% window that "passed" looked shaky on the vertical): use a bar of about 0.3-0.4% for cropped shots. Before building, grid candidate frames with the crop box drawn (centre ± 0.158 of the width) and check the action is inside it (the pour, the landing, whole sign letters); shift with `xoff` = (crop centre - 0.5) x 3840. Text wider than ~56% of the frame can't fit a 9:16 crop; a subject that crosses the frame needs a compromise centre checked at both ends of the shot.
- **Nat sound and SFX picks:** check what's actually in the audio with `audio_tags.py` before placing it (event "laughing" and "champagne pop" clips turned out to be PA bleed and chatter). `footage_search.py` finds shots by description and `shot_check.py` compares takes for focus and blinks (optional AI extras, `EXTRAS=ai scripts/setup_venv.sh`).
- Write `_edit/selects.md` and `_edit/paper_edits.md`. If a concept isn't viable, say so and build the strongest alternate.

**Phase 3: Build.** Write the cuts as a JSON spec (`scripts/example_spec.json`); the same spec builds for every app. Premiere and Resolve: `xml_from_spec.py` → FCP7 XML. Final Cut: `fcpxml_from_spec.py` → FCPXML 1.10. Both give frame-exact in/outs, b-roll above the dialogue, per-bite gain to -19 LUFS, punch-ins and markers. Then follow `reference/<app>.md` to import, revise and read back. The rest of this phase is written for Premiere; the app files say what changes. Premiere: new project, bins by location plus Audio/Sequences/Graphics, `import_media` the .xml. Read back every sequence (`get_timeline_summary`, `audit_timeline_health`), export review frames, save. **On the first review render of every XML-built video, check the audio is stereo and in range** (side channel `pan=mono|c0=c0-c1,volumedetect` well above -90 dB, plus ebur128): without `"stereo_pairs": true` in the spec Premiere renders XML-built music and camera audio as mono, and a music master at 0 dB lands far too hot (see `reference/premiere.md`). Captions only when the editor asks; then build an audio-anchored burned-in layer (`recipes/social-short.md`), never a raw whisper SRT. Name sequences `<Letter>_<Concept>_<length>_v1`; revisions are new `_v2` sequences.
**Keep the project findable every round:** a `01 LATEST` bin holds only the current version of each video (distinct label colour); older ones go to `02 Previous versions/<video>`; subclips go in a `Subclips` bin. **After every version import, close every other timeline tab** and make the new cut active, so the editor only sees the newest one.
**Track order (Premiere):** after any scripted placement, `get_track_info` every track and confirm clip starts only increase with index; a track out of time order plays nothing after its first backwards step, and a sequence duplicate fixes it (`reference/premiere.md`). If a version will need the editor's look layers, build it with `"empty_top_tracks": 2` (the bridge can only add tracks underneath).
**Restructures go offline:** a client re-order or a revision while the app is busy is faster as one fresh spec + XML (preview it with `xml_preview.py`) than as live bridge edits; bring it back as a paste next to the graded sequence.

**Handoff snapshot (end of Phase 3, required):** save each finished sequence as XML to `_edit/snapshots/<seq>_handoff.xml` (Premiere: `export_as_fcp_xml`; Resolve: export the timeline; Final Cut: the file you built), and in Premiere/Resolve keep a `[handoff] <seq>` duplicate in a `_handoff copies (do not edit)` bin. The editor edits the original.

**Phase 4: QC, report, closeout.** Render every video and check automatically before calling it done: loudness and true peak (`ebur128=peak=true`), `blackdetect`, `freezedetect`, shots under 0.3 s, single black frames, Warp Stabilizer "analyzing" banners (`render_qc.py`), drone judder, flash cuts (anything on screen under 1 s), and an eye review of every cut's edges with `edge_review.py` (shots cut before a hug or kiss lands, outs on the start of a whip). Before hand-back without a render, check loudness from an XML export with `xml_audio_mixdown.py`, but trust a real render over it (they have disagreed by 3 dB, and audio keyframes written through the Premiere bridge play 15 dB hot). Then:
- **Dialogue:** `flub_check.py` on the saved project (cut-in-word, stray syllables, false starts, doubled words, a mouth moving with no audio, double lavs, level jumps, gaps) and `edge_check.py` on the dialogue layout (they miss different things), `join_check.py` pictures for anything doubtful, `pause_report.py` for pauses and short flashes. Fix every HIGH; list the timecodes the editor should listen to.
- **Talking heads and testimonials, also:** `burst_check.py` on every render (repeats and restarts that a clean transcript hides, pops, flash frames), and `join_loss_check.py` on the saved project after every pause-tightening pass (words a cut took away, which no check of the render can show). For a set of videos, `level_match.py measure` on all of them. Details: `recipes/interview-cutdown.md`.
- **On-screen text:** shading never comes up before the text, rows land on their words, nothing lingers (same recipe).
- **After live edits in Premiere:** `patch_outpoints.py` dry run on the closed project (lengthened dialogue can play silent although renders are fine).
- **Picture:** `shot_motion_review.py` + `motion_sheets.py` on every cut (whole-shot reframes, whips and drift that edge checks miss), and look at stills of EVERY shot (`motion_sheets.py --all`) for heads cut off, people blocking the lens, crew in frame.
- **Before anything goes out:** the `final-pass` skill on the delivered file (zero blockers; every fix fixed or waved by the editor). Re-run after every re-export.
Then the report (section 7).

**Phase 5: Learn from the editor's finish** (a later session, when the editor says they're done polishing). The most valuable learning in the workflow:
1. Get each finished sequence as XML (per `reference/<app>.md`) and diff it against the handoff snapshot (`xml_stack_diff.py`, or `diff_sequence_snapshots` in Premiere).
2. Translate the diff into editing patterns, not a change log ("replaced 3 of 4 opening shots with tighter details", "cut every bite over 8 s to under 6 s").
3. **Show the editor the proposed lessons and wait for their OK.** A diff shows what changed, not why.
4. Write confirmed lessons to `~/Editing-Notes/MY_PREFERENCES.md` (or the client's `STYLE.md`), add a row to `JOB_HISTORY.md`, commit if the notebook is a git repo.

## 5. Delivery defaults (override in MY_PREFERENCES.md)

- Social / vertical: about -14 LUFS integrated, true peak <= -1 dBTP, for every reel in a set (interview reels at -19 read as quiet next to montage reels).
- Long-form films: no kit default; match the editor's past films (one studio: wedding films -10 LUFS, ceremony films -16).
- Dialogue bites levelled to -19 LUFS before the final mix; music bed ~15 dB under dialogue in interview pieces, ~8 dB under speech in wedding films.
- Fade music out over ~1 s at the end; trim adjustment layers to the last clip (longer layers leave black at the end).
- **One file per video serves archive, client and social (house default):** H.264 at the sequence frame size, ~100 Mbps, AAC 320, encoded from a ProRes 422 HQ master: `ffmpeg -i master.mov -c:v libx264 -preset slow -profile:v high -level 5.2 -b:v 100M -maxrate 120M -bufsize 200M -x264-params aq-mode=3 -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -c:a aac -b:a 320k -movflags +faststart out.mp4`. 40 Mbps smeared grain in dark, high-contrast shots. File size in MB is about Mbps x seconds / 8; when the client only gets a size-capped copy, export that size directly instead of re-encoding a big one. For films over ~30 min, ~50-60 Mbps keeps the size sane. In Premiere, export through Media Encoder with the matching preset: `presets/H264_MatchSource_100Mbps_AAC320.epr` (short pieces), `..._75Mbps_...` (a ~3-4 min film at ~2 GB), `..._40Mbps_...` (long films), `..._30Mbps_...` (long selects files under a size cap), `..._50Mbps_...` (clean, lightly graded corporate pieces), `..._20Mbps_...` and `..._12Mbps_...` (1080p talking heads for the web, or a small client copy); `add_to_render_queue` then `start_batch_encode`, and keep the target sequence active until the file is written (AME renders whatever is active when it starts). Always ffprobe the delivered video bitrate.
- Before calling a delivery done: the `final-pass` skill (it covers loudness, true peak, black/flash/frozen frames, music holes, dialogue balance and the bitrate), plus the side-channel stereo check.

## 6. Timing log

Append one row per phase per job to `~/Editing-Notes/timing-log.csv`:
`date,project,phase,minutes,footage_gb,clip_count,notes`
At closeout, compare against past jobs and name the bottleneck phase.

## 7. Report and closeout

Every job ends with `_edit/REPORT.md`: what got built (names, durations); concepts swapped and why; judgment calls; markers left (music, speed ramps, text, weak shots); footage gaps; suggested 15-20 s cutdown points; blockers; tools and techniques (what worked, what failed and the workaround, what was slow); phase timings.

Then:
1. New tool behavior or technique → append to `~/Editing-Notes/LESSONS.md` with the date, the app and its version.
2. Style rules the editor confirmed → `MY_PREFERENCES.md` or the client's `STYLE.md`. Update `used-shots.md` for clients with recurring work.
3. A reusable helper script written this job → save it, generalized, to `~/Editing-Notes/scripts/` with a one-line usage comment at the top.
4. Show the editor a short summary of what changed in their notebook. If they reject a lesson, remove it.
5. **Space cleanup with the editor:** after delivery, list every render, preview, check file and duplicate stem set the job made (sizes, total, keep/delete suggestion) and go through it with them. They delete, or name the exact files for you to remove (ground rule 12).
6. **Offer to share (once, lightly).** If step 1 added general lessons this job and `MY_PREFERENCES.md` doesn't say `Sharing lessons: don't ask`, end with one line, for example: *"You picked up N new lessons on this job. Sharing them helps everyone's Claude get better at editing: Tim reviews them and adds the best to the next kit update. Want me to package them for Tim? (yes / not now / don't ask again)"*. "Yes" runs the `share-lessons` skill. "Not now": drop it until the next job with new lessons. "Don't ask again": add `Sharing lessons: don't ask` under "Every video" in `MY_PREFERENCES.md` and never bring it up again. They can still say "share my lessons" any time.

## 8. Script index

| Script | What it does |
|---|---|
| `setup_venv.sh` / `vpy` | Create the kit venv (`~/.editing-kit/venv`); run a script with it: `scripts/vpy shot_quality.py scan ...` |
| `probe_media.py` | ffprobe + Sony XML sidecars → `_edit/work/probe.json` (camera, orientation, capture fps, date) |
| `contact_sheets.py` | 12-frame sheet per clip + 4-clip review stacks with red dividers |
| `transcribe_all.sh` | whisper.cpp word-level JSON/SRT/TXT per clip, skips done ones (`ONLY="C1 C2"` to prioritize) |
| `make_proxies.py` | ProRes Proxy 1080p for clips without proxies, written outside the footage; low priority, 2 workers, `--only` for a clip list. Never alongside work in the editing app |
| `shot_quality.py` | `scan` per-second shake/sharpness, `pick` best steady window, `grid` annotated frame grid |
| `action_scan.py` | Subject motion + camera jitter per 0.25 s; best steady action windows (cut on action) |
| `bg_shake.py` | Background-only shake (border-ring tracking); the shake tie-breaker. Measure proxies, not graded renders |
| `bites.py` | `words` timestamped transcript, `snap` cuts to quiet frames, `score` bites |
| `audio_sync.py` | Audio-sync cameras and recorders to a reference (speech-band envelope cross-correlation, refined on raw audio); prints each file's start on the reference clock |
| `cam_scan.py` / `cam_flags.py` | 6 fps camera motion + sharpness per clip or proxy, then flagged seconds (whips, focus pulls, blockages) on a shared clock, for multicam angle plans |
| `proxy_scan.py` | Per-frame action, jitter, pan and sharpness (12 fps) + an 8-frame labelled strip per clip from proxies in any folder; feeds tagging agents |
| `scan_summary.py` | One line per clip of per-second action/jitter/sharpness from a `proxy_scan.py` output folder, for tagging agents |
| `bg_shake_slide.py` | Sliding-window `bg_shake`: the steadiest windows of a given length that still have action (same bar) |
| `reel_repeats.py` | Cross-reel repeat check: frame-matches every planned shot's whole source clip (9:16 crop candidates) against delivered exports and reports where it already aired and whether it's the same window. Expect about one false positive per two real hits at 0.85-0.9; confirm with side-by-side frames before swapping |
| `speech_regions.py` | Per-shot speech onsets and offsets from the final mix, for caption timing |
| `caption_layer.py` | Cues JSON → bold burned-in caption PNGs → one frame-exact ProRes 4444 alpha layer (lead, wrap, 2-line check; `--reveal` pops each word on at its own time) |
| `mumble_scan.py` | Finds Enhance Speech artefacts (enhanced stem loud where the raw lav is quiet: whispers, unscripted chatter) so those stretches can use the raw lav |
| `splice_find.py` | Best join for a trim inside live music (chroma + mel match of the 3 s before each side), for a harmony-matched crossfade |
| `chord_pad.py` | Chord-following ambient pad from a chords JSON (each chord swells and crossfades into the next, soft detuned voices, long dark reverb); use instead of `pad_synth.py` when a static drone sounds like an organ |
| `pad_synth.py` | Static ambient pad in a key (open root + fifth, detuned voices, slow filter, `--cents` tuning to match live music) |
| `piano_synth.py` | Soft felt-piano part from a notes JSON, fully synthetic (no samples needed) |
| `piano_sampler.py` | Felt-piano part from a notes JSON using Logic Pro's factory Steinway sampler; sounds far more like a real piano. **macOS with Logic Pro installed only** (else use `piano_synth.py`) |
| `harp_synth.py` | Plucked-harp part from a notes JSON (Karplus-Strong, body resonances, `--env` gain automation); blends with a live harp |
| `music_profile.py` | Length, BPM, onset density, build and brightness of music files, to describe a client's music taste |
| `xml_from_spec.py` | JSON edit spec → FCP7 XML sequences for Premiere and Resolve (frame-exact incl. mixed rates and any NTSC rate, auto gain, punch-ins, 9:16 reframe with `xoff` crop offsets, stacked layers via `track`, disabled clips via `"enabled": false` (stacked multicam), post push/pan keyframes via `move`, `fade_in`/`fade_out`, Premiere stereo via `"stereo_pairs": true`, fixed `gain_db`, a music track, one track per stem via `audio_tracks`, absolute-path renders, markers; new in 1.3: `rot` to level a crooked shot, `slide_in` and `track` on graphics, `"empty_top_tracks": n` for adjustment-layer tracks, `"dialogue_channel": 1` for cameras with a scratch ch2, fixed `gain_db` on `vo`/dialogue, `music_stereo` with `lane` + `kf` volume rides, `fade_in`/`fade_out` and `track` on `audio_tracks`, every track written in time order) |
| `fcpxml_from_spec.py` | The same spec → FCPXML 1.10 for Final Cut (validated against Apple's DTD; doesn't read the newer `music`, `track`, `xoff`, `enabled`, `audio_tracks`, `move`, `fade_in`/`fade_out` and `stereo_pairs` fields yet) |
| `preview_from_spec.py` | Low-res review MP4 of a spec sequence via ffmpeg, no editing app needed; frame-exact (segments by frame count, gaps as black), accepts absolute paths; mux the music or mix yourself |
| `render_slowmo.py` | Frame-exact slow-motion ProRes from a high-fps window (59.94 → 40% at 23.976), keeps orientation (upright vertical drone) |
| `speed_ramp.py` | Baked speed ramp (fast → eased → slow, motion blur) from high-fps source → ProRes, for apps whose speed tools can't be scripted |
| `pan_crop.py` | Baked moving 9:16 crop (pans, subject tracking) over a 16:9 source → ProRes |
| `stabilize.py` | OpenCV path smoothing for genuinely handheld pushes (not gimbal drones) → ProRes |
| `drone_cadence.py` | Judder/stutter check of a rendered range (duplicate frames, every-Nth-frame spikes) |
| `vcrop_strip.py` | Frame strip of a window as a 9:16 crop, to check vertical reframes before picking |
| `style_profile.py` | Shot-length / hook / tail benchmarks from finished reels, for a client `STYLE.md` |
| `tone_stats.py` | Black/mid/white points, contrast, saturation of finished films, to compare a cut against past exports |
| `lut_apply.py` | Applies a .cube LUT to a frame offline at a given intensity (e.g. 115%), to measure colour in the graded domain without a render |
| `cc_match.py` | Propose Lumetri Basic Correction values that match ungraded shots to the ones the editor corrected |
| `dialogue_profile.py` | Per-region level, noise floor and tone of a voice stem; flags dialogue that won't sit together |
| `burst_check.py` | Fast check of a finished talking-head render (~30 s): transcribes each burst of speech alone, so hidden repeats and restarts show; also long gaps, run-together sentences, flash frames, 1 ms pops, missing end fade: `vpy burst_check.py RENDER --edits 63.4,106.3` |
| `join_loss_check.py` | What every dialogue cut threw away, checked against the full recording: transcribes the removed piece and measures both edges. Run after any pause-tightening pass: `vpy join_loss_check.py PROJ.prproj --sequence NAME` (or an FCP7 XML, or `--list`) |
| `talking_head_qc.py` | Slower second look at a render: word-for-word pass, extra words, pauses, eyes dropping at a cut (Mac; uses `head_pose.swift`), contact sheet of every edit |
| `level_match.py` | Same loudness across a set: `measure` prints LUFS per file and the spread; `match` levels each voice track to one target through a model of your clip gain, pan law and limiter (writes new files) |
| `talking_head_text_plan.py` | Two-camera talking head with on-screen text in one plan: picks the angles so text never changes side; writes the cut spec and the text times |
| `take_align.py` | Aligns takes of one song to a reference take: `vpy take_align.py out.json REF.wav:a:b TAKE.wav:a:b ...` |
| `matchcut_lock.py` / `preview_matchcut_keys.py` | *(AI extras)* Keeps two performers in the same spot across cuts: `measure` heads in the source, `solve` editable Motion keys, `verify` on a render; the preview renders the keyed spec offline (`recipes/performance-matchcut.md`) |
| `lyric_align.py` / `lyric_wordsync.py` / `lyric_check.py` | On-screen lyrics from text the editor supplies: time the lines, time every word on the vocal, then check words, pace and frames before showing anyone |
| `mix_from_spec.py` | Offline audio mix of a spec sequence (levels, holes, dropouts), to go with `preview_from_spec.py` |
| `timeline_learn.py` | Reads an editor's own finished `.prproj` timelines and measures how they build (shot lengths, audio layers, clip gain, crossfades, J/L cuts), for `MY_PREFERENCES.md` |
| `film_flashes.py` | Finds photographer-flash frames in a render |
| `warp_bend.py` / `warp_worth.py` | Is a stabilizer bending the picture, and does it earn its place? Compares each render frame with the same source frame, then shake and wobble before and after |
| `patch_outpoints.py` / `prproj_shape_fades.py` / `prproj_file_bins.py` | Repairs on a CLOSED `.prproj`, always written to a new file: stale out-points, sagging music fades, filing items into bins |
| `jello_check.py` | Warp Stabilizer jello detector (before/after renders) |
| `render_qc.py` | Final-render QC: per-shot tone, tint, chroma, stabilizer banners, held frames |
| `xml_stack_diff.py` | Frame-by-frame layer-stack and effect diff of two FCP XML exports |
| `line_cut.py` | Cut a dialogue line from its text: re-transcribes a window with whisper DTW token times, aligns the words, snaps to pauses; `verify()` re-transcribes the cut alone |
| `window_words.py` | Re-transcribe short windows of any media and print word@time on the file's clock (fixes whole-file drift) |
| `edge_review.py` | Cut-edge review of a spec: frames around each visible shot's in and out, plus camera-move and jump-cut flags |
| `camera_moves.py` | Splits a clip into holds / camera moves / resets (re-takes back to the mark): each move's real start, direction, evenness, best take |
| `scan_thumbs.py` / `junk_keeps.py` | One decode per clip (6 fps motion + sharpness, 1 fps thumbs, no proxies), then keep ranges that cut only real junk (raw selects) |
| `scopes.py` | Waveform, RGB parade, vectorscope and black/white-point numbers for graded review frames |
| `xml_audio_mixdown.py` | Offline mixdown of an exported FCP XML (positions, in-points, levels, keyframes) to check what the editing app will actually play |
| `title_png.py` | Frame-size transparent title PNG (tracked serif caps, hairline rule, shadow, optional scrim) |
| `pulse_pad.py` | Brighter chord-following pad with an 8th-note pulse and optional riser, for under a song's quiet intro |
| `reverse_cymbal.py` / `whoosh_synth.py` | Synthesized reverse-cymbal swell / filtered-noise whoosh when no recorded effect fits (recorded effects sound better) |
| `speed_ramp_lock.py` | Target-locked speed ramp for drone pushes: tracks one rigid distant target and keeps it on a smooth path |
| `whip_in.py` / `zoom_hit.py` | Baked whip-in and crash-zoom overlays, for when the shot itself can't carry the move |
| `flub_check.py` | Offline audio flub check of a saved .prproj / FCP7 XML sequence: cut-in-word, stray syllables, false starts, doubled words, a mouth moving with no audio (Apple Vision, Mac), double lavs, level jumps, gaps: `vpy flub_check.py PROJ.prproj -s SEQ [--json out]` (`--list` names sequences), or `--clip WAV IN OUT` spot checks. Save first; run before every hand-off |
| `edge_check.py` | Cut-short word ends / late starts in a dialogue layout: floor-relative decay + the tail past each cut transcribed alone (EXTEND / RUN-ON / BREATH): `vpy edge_check.py layout.json R1=a.wav R3=b.wav --json out.json` |
| `join_check.py` | A verdict (FIX / LISTEN / OK) and a picture (spectrogram, level, 5 frames) for every dialogue edge: `vpy join_check.py layout.json R1=a16.wav --spec spec.json --root DIR --pics DIR --json out.json` |
| `pause_report.py` | Pauses (from the real dialogue audio), b-roll and interview-shot lengths, frames with no picture, from an FCP XML export: `vpy pause_report.py export.xml --dialogue Boom` |
| `shot_motion_review.py` / `motion_sheets.py` | Whole-shot camera review of a spec (shake, mid-shot reframes, whips) with a clean-window search nearby; `motion_sheets.py` draws 8-frame strips (current vs closest clean), `--all` for every shot. Run before every hand-off |
| `shake_test.py` | B-roll shake per shot as used in a spec (px at 1920; under ~5 reads steady); `score(path, in, dur, interp)` to compare in-points |
| `headroom.py` | Headroom pass for letterboxed films: flags shots whose top-most head is near or over the top edge and proposes a vertical move; `learn` refits the rule from the editor's own reframes (`recipes/headroom-reframe.md`). Mac (Apple Vision). Read-only |
| `final_pass.py` | The final-pass gate on a delivered file (`final-pass` skill): file specs, truncation, loudness, true peak, dialogue balance, music holes and held ducks, black/flash/frozen frames, shake, colour jumps, shot stats vs benchmark films; `bench` adds your films |
| `house_grade.py` | First-pass clip grade (`house-grade` skill): `propose` per-shot Highlights/Shadows/Temperature/Tint/Exposure from proxy frames through your LUT layers + a before/after contact sheet (applies nothing); `eval` against the editor's own values |
| `skin_match_measure.py` | Skin brightness and hue per interview shot from hand-placed cheek boxes, for matching cameras |
| `scope_check.py` | Per-shot luma percentiles, highlight/shadow shares, neutral and skin balance with LOW-HIGHLIGHTS / LIFTED-SHADOWS / FLAT flags |
| `stab_measure.py` | Residual jitter of stabilized timeline frames vs the same source frames (does Gyroflow/Warp actually help this shot?) |
| `look_lab.py` | Creative .cube from reference stills (`match`) or a before/after pair (`pair`), preview sheet and ramp check (Rec.709 in and out) |
| `motion_match.py` | Rebuild a graphic move from a reference video (reel, ad, motion design): `measure` (timing/easing table per element: x, y, scale, opacity), `premiere` (ProRes 4444 layers + FCP XML, a key on every frame, linear-light opacity fix, `--nest` for panels with children), `compare` (10/50/90% timing + worst frame vs the reference). Recipe: `recipes/motion-match.md` |
| `grain35.py` | 35mm-style grain plate (independent RGB layers, blue strongest) for an Overlay layer |
| `lumetri_unkeyframe.py` | Turns off Lumetri keyframing (the XML stopwatch trap) in a closed .prproj, keeping every value |
| `xml_inject_filters.py` | Copies per-source-clip effects (a Lumetri correction) from one Premiere FCP XML export into every matching clipitem of another XML |
| `xml_preview.py` | Cut-check preview straight from an FCP7 XML timeline, no editing app: picture stack, alpha overlays, audio with Level keyframes, burned timecode + label |
| `xml_apply_speeds.mjs` | Slows (or speeds) clips in a fresh `xml_from_spec.py` XML with Premiere's own Time Remap filter, so speeds survive import: `node xml_apply_speeds.mjs seq.xml speeds.json` |
| `visual_sync.py` | Syncs an angle with NO audio to another angle by motion-energy cross-correlation (matched audio sync within 1 frame) |
| `talking_head_assemble.py` / `talking_head_preview.py` | Two-camera talking head with no b-roll: keep ranges -> a spec that tightens pauses and hides every audio cut with a look change; review render with the stacked angles and dialogue |
| `song_map.py` | Beat/bar grid and per-bar energy of a song (a starting grid; `music_seam.py` fits it properly) |
| `music_seam.py` | Song edits on the bar grid, to the sample: `analyze` (neural beats -> one fitted grid), `check` joins (phase, chord), `fix` all pieces, `render` + `verify` (needs `EXTRAS=ai`) |
| `music_bar_edit.py` | Bar-range song edits with downbeat-snapped crossfades and join scores vs an adjacent-bar baseline |
| `song_listen.py` / `song_rank.py` | A written "listen" of a song (sections, loudness per bar, which stems play, instrument/feel tags, events, an opener check) and a ranking of candidates (`EXTRAS=ai`) |
| `music_mood_scan.py` | Ranks candidate songs by how bright or dark they sound (key, brightness, air, build); `--ref liked.wav` adds a "sounds like" distance |
| `premiere_queue.py` | Optional one-at-a-time Premiere lock + waiting line for several Claude chats and the editor (`templates/premiere_queue_hooks.json`; `status`, `wait`, `editor-hold`, `editor-release`) |
| `kokoro_say.py` / `kokoro_sentences.py` | Optional offline AI voiceover (Kokoro-82M, own install in `~/kokoro-tts`), one sentence at a time |
| `audio_tags.py` | *(AI extras)* Sound-event labels over time (PANNs) + CLAP text queries: what's really in a clip's audio |
| `stems.py` | *(AI extras)* Demucs stem split: pull a crowd cheer out from under PA music |
| `footage_search.py` | *(AI extras)* Text search over every clip ("close-up of a wine pour") with a contact sheet of hits |
| `reframe_916.py` | *(AI extras)* Best Position X for a 16:9 clip on a 9:16 timeline from a described subject + whole faces |
| `shot_check.py` | *(AI extras)* Per-sample sharpness, faces and blinks, to compare takes |

All scripts honour `EDIT_DIR`; `xml_from_spec.py` / `preview_from_spec.py` honour `MEDIA_ROOT` (same drive, other machine's path); `transcribe_all.sh` honours `WHISPER_MODEL`.
