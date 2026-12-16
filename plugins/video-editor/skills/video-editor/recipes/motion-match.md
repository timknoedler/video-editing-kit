# Recipe: Match a graphic move from a reference (reel, ad, motion design)

Tool: `scripts/motion_match.py` (reads a reference video, writes timing tables, element layers and an FCP XML; it
never touches a Premiere project by itself). Use it when the editor or a client points at a move ("make the card pop like
this", "same caption pop as that reel") and wants it rebuilt on the timeline.
Method: spec the motion, rebuild it, measure the rebuild against the reference, repeat (an idea from the open-source
web tool reanimate, MIT; no code from it, and nothing to install beyond the kit).

## Steps
1. **Get the reference** into a fresh folder (a download or screen recording the editor provides). Check the motion cadence: a reel in a 60p
   file is often 30p motion with every frame doubled (the tool reports it).
2. **Find the window and boxes.** Contact-sheet the moment at full fps; pick `start` (first frame of the move, after
   any cut), `end`, `settle` (every element at rest) and a `plate` (clean background frame, or `"black"`). Box each
   element on the settle frame in source pixels (threshold + connected components works for panels and icons).
   `method: blob` for solid panels, `template` for icons/words on a panel. An element inside a blob is its child.
3. **Measure:** `vpy motion_match.py measure cfg.json --out ref` gives `spec.md`: per element and channel (x, y,
   scale, opacity), start, duration, from -> to, the curve (a named preset when one fits within 1%: Linear, Easy Ease,
   ease-out cubic, back-out overshoot...), After Effects influence/speed, fit error, overshoot. Look at `strip.jpg` and
   sanity-check any surprising number against the raw `track.json` before trusting it.
4. **Self-test offline:** `rebuild` + `measure` + `compare` must PASS; if not, the fit or the boxes are wrong.
5. **Build for Premiere:** `vpy motion_match.py premiere cfg.json --fit ref/fit.json --out DIR --t0 <ref time at
   frame 0> --dur <s> --name <Seq>` writes one ProRes 4444 layer per element (V1 = largest) and `<Seq>.xml` with a
   keyframe on every frame (Opacity, Scale, Position). **Add `--nest` whenever elements sit on a panel** (icons on a
   card, words on a lower-third bar): the panel and its children go in a nested sequence, the panel's fade/scale/position
   go on the nest clip, children fade over the solid panel inside it (how a design tool groups them). Import the XML into the job project (confirm the open project
   first, ground rule 15), or a separate test project. The editor can retime or swap the layers; the keys stay editable.
6. **Verify:** export through AME, copy the cfg with `video` = the export, times in sequence time and
   `"time_offset": t0`, then `measure` + `compare --ref ref --clone <dir>`. The bar: each move reaches 10/50/90% of its
   travel within +-80 ms of the reference, no measured frame more than 10% of the move off, end values within 5%.

## Measured accuracy (a share-card pop from a social reel, Premiere 26.5.3, 29.97 sequence)
- Offline self-test: all 6 channels pass, timing within +-29 ms.
- **Premiere export with `--nest`: all 6 pass.** Card fade +-2 ms, card scale-in +-20 ms, bookmark rise +-20 ms,
  send rise +-35 ms, both icon fades +-3 ms; worst frame 4-8% of each move.
- Flat build (no `--nest`): 5 of 6 pass. Card fade +-2 ms, card scale-in (95 -> 100%, ease-out) +-20 ms, both
  icon rises with overshoot +-51 ms, send-icon fade +-4 ms. Bookmark fade fails on its first 2 frames only (16% low)
  because it fades in over a card that is still mid-fade (see the linear-light note).
- A planted wrong rebuild (fade 100 ms late, overshoot replaced by Easy Ease, scale-in dropped) failed all three.

## Premiere traps this hit (details in `reference/premiere.md`, linear-light note)
- **Linear-light blending:** a layer fading over another layer displays much weaker (dark on light) than its Opacity
  number. `premiere` converts child opacities automatically (`--no-linear` to turn it off). A child fading over a
  panel that is itself still fading stays ~15% off in a flat build; `--nest` fixes it (tested: 15% -> 6%, timing
  +-2 ms). In a nest the children also follow the panel's scale (95 -> 100% here), which is what a grouped design does.
- Panels with icons on them: the panel layer must be solid under the icons (the tool fills it); a brightness-based
  alpha punches icon-shaped holes that look like a second, static set of icons.
- `export_frame` PNGs keep alpha: flatten over black before judging by eye. `export_frame` needs the folder to exist.
- AME writes the extension the preset dictates (`.mov` for H264 Match Source), whatever name you pass.

## Limits
No rotation; one element per box; flat or known backgrounds (a talking head behind a panel needs a real plate);
position can't be read while an element is under ~15% opacity, so a rise that starts invisible is measured from where
it becomes visible; spring moves with several bounces are flagged, the per-frame keys carry them exactly. Not tried
yet: After Effects output, kinetic text (per-letter), moves over live footage.
