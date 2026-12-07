# Recipe: Raw selects delivery (one long graded file the client cuts themselves)

Read this before Phase 2 when the client wants "everything usable" rather than an edit (a band filmed across a wedding cutting its own socials, a venue wanting a footage library). SKILL.md still applies; this file overrides it where they conflict.

- **Goal:** every usable second, in shoot order, on one 4K timeline, colour-corrected, as one file. No story, no music, no pacing decisions.
- **Proxies:** skip them. Scan the originals once with `scan_thumbs.py` (camera motion + sharpness + 1 fps thumbs in one decode); expect ~2x realtime on 10-bit 4K that won't hardware-decode.
- **Trim only junk, and loosely.** The first strict version (cut at motion > 35, soft frames, 2.5 s minimum) gave ~300 pieces, lost real moments and read "too cut up". `junk_keeps.py` cuts only motion-blur whips (motion > 40 px/frame at 320 w with sharpness under 0.5x the local ±5 s median, or motion > 80) lasting ≥ 1 s mid-take, black, and the swing at a take's head and tail. **Keep:** reframes, zooming in or out to reposition, moving from an instrument up to a face, people walking through frame while focus holds, shaky stretches around a cut. Nothing under 3 s: short scraps merge back into their neighbour. The loose version kept ~98% and halved the piece count.
- **Audio:** camera audio at 0 dB (`"gain_db": 0` in the spec, no per-clip levelling) and `"stereo_pairs": true` so the camera's stereo survives the XML. Hard cuts are fine; the client re-cuts.
- **Navigation:** a sequence marker at each clock gap over ~15 min, labelled by what the frames show (ceremony / cocktail hour / reception sets) plus the clock time.
- **Mixed resolutions:** 1080p clips at 200% (`scale: auto`); tell the client they have less punch-in room on those.
- **Delivery:** H.264 .mp4 at the timeline size, AAC 320, so it plays on any Windows PC or Mac with nothing to install (HEVC needs a paid extension on Windows). This overrides SKILL.md section 5's ~100 Mbps default: size it to the client's limit: bitrate (Mbps) ≈ target GB × 8000 / seconds − 0.32; about 35 Mbps gives ~19 GB for a 70 min file and keeps crowd and shadow detail for punch-ins. Premiere's HEVC exporter writes nothing through the bridge (26.5); H.264 works.

## When the selects file is also a showpiece (Nov 2026)
Expect these on a client file that the editor wants to look finished:
- **Slow the high-frame-rate clips:** 59.94p at 40% and 29.97p at 80% so they don't look choppy, with `scripts/xml_apply_speeds.mjs` on the fresh XML (Premiere's own Time Remap, so the speed survives import). Slowed clips have no camera audio.
- **Trim harder when asked:** shaky and repositioning moments out, minimum 5 s, maximum 25 s per piece. A second counted as bad at motion or jitter over 15 (drones: motion over 25); runs of 2 s+ were cut, or 1 s+ at a head or tail. Steadiest-section picks know nothing about moments.
- **Sort by category with a ~10 s timestamp card:** white, big bold title plus timestamps, small logo, no subtitle (it shouldn't read as lots of free extra work). Timestamps round down, so one can land under 1 s before its section.
- **Carry over the recap grade:** clips that are also in the recap take the editor's values, the rest get group values read from their pass. XML import drops Lumetri and `color_correct` fails without it: `apply_effect "Lumetri Color"` first.
- **Size:** a 41-minute file capped at 10 GB came out at 9.77 GB with `presets/H264_MatchSource_30Mbps_AAC320.epr` (30/38 Mbps).
- **Scan every frame of the export before delivery:** it caught up to 1.5 s of black where a stretch to the minimum length ran past the end of the media (cap every window at media duration when stretching), and camera whips on clip tails. Trim tails by split + ripple delete, which keeps the grade.
