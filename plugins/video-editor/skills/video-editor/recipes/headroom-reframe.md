# Recipe: Headroom / vertical reframe pass (letterboxed 4K films)

For films cut in a **3840x1900** sequence from **3840x2160** sources: each shot has ~130 px of spare picture above and below at Scale 100 (more when scaled up), so heads can be moved down without zooming. Editors often reframe headroom by hand on dozens of shots; this pass proposes those moves and learns from the editor's own.

Tool: `scripts/headroom.py` (read-only: FCP XML + proxies in, proposals out; never touches the editing app, projects or media). Needs a Mac (Apple Vision face detection through a small Swift helper it compiles once; Xcode command line tools).

## What the house rule does (learned from 2 wedding films, 41 moves)
- **DOWN when the top-most head is near or over the top edge.** Head top before a down move: median 0.02-0.09 of frame height; shots left alone sit around 0.14. Moves land about 0.10 below the edge. Typical move 50-100 px; the largest 160 px (at Scale 120). Even on cut-off close-ups the editor rarely took all the room.
- **UP on some wide / full-length shots** (aisle walks, line-ups, full-length portraits; largest face < ~12% of frame height), head top ~0.20 -> ~0.17. Head position does NOT predict which wides get lifted (it's composition, probably what sits at the bottom of the frame), so the tool lists these as **optional UP** suggestions and never flags them.
- Not headroom: pushes and composition moves at Scale 130; shots with no visible face (backs of heads, hugs, details) aren't measured. The tool keeps each clip's Scale/Rotation and only moves vertically.
- Fitted rule (`data/headroom_rule.json`): DOWN when head top < 0.093 -> 0.103, capped at 0.047 Center vert (102 px) and at the spare picture. It caught 62% of the editor's down moves over both films and left 90% of untouched shots alone. On one film all 6 headroom moves were flagged in the right direction, within ~20 px; 9 more shots were flagged that the editor left alone: show them, don't apply blind.

## Run it
1. **Stabilizers OFF while reframing** (Gyroflow and Warp), re-enable after. Gyroflow only renders the sequence-sized band, so any Position offset shows its edges (black bar); Warp keeps the full frame but its own scale changes how much room there is. The XML doesn't contain either effect, so the tool assumes no stabilizer crop.
2. Export the sequence as FCP XML (`export_as_fcp_xml`), then:
   ```
   scripts/vpy headroom.py propose "<XML>" --proxies "<job>/_edit/proxies" --out "<job>/_edit/work/headroom"
   ```
   ~1.5 min for a 9-minute film (3 frames per shot on the proxies). Prints flagged DOWN moves and optional UP suggestions; writes `headroom_<xml>.csv/.json` (every V1/V2 shot) and `headroom_<xml>_sheet*.jpg` (flagged shots: now vs proposed; orange line = top of the highest head, green ticks = target). `--all-sheet` draws every shot.
3. Check the sheet. Reject shots where the face picked isn't the subject (a crowd behind the couple, reflections).
4. Apply, after the editor agrees to the list (it's their framing):
   - Static Center: bridge `set_effect_property` Motion > Position = the `pos_new` column, e.g. `[0.5, 0.5682]` (floats normalized to the sequence; never pixels).
   - **Keyframed Center (pushes/drifts):** `set_effect_property` reads back "verified" but renders nothing when Position is time-varying. Shift every keyframe by the same delta (`pos_new` lists one value per keyframe; `add_keyframe` times are media time) or patch the `.prproj`, then check a frame. Or shift framing with Anchor Point instead (anchor y 0.6 moves the image up).
   - Verify with `export_frame` on two shots before doing the rest.
5. Re-enable Gyroflow/Warp, then check framing again: Gyroflow zooms up to ~110-130% around the centre and can push a head back to the edge.

## Teaching it your taste
Your own rule and samples live in `~/Editing-Notes/headroom/` (the kit's house rule is the starting point).

**From a hand pass on a live job:** after the editor reframes a timeline by hand, export before/after XMLs and run
```
scripts/vpy headroom.py learn BEFORE.xml AFTER.xml --proxies "<proxies>" --job <client-job> --out "<job>/_edit/work/headroom"
```
It lists which clips moved (and by how much), measures head positions before/after, writes `headroom_learn_sheet.jpg`, appends the samples and refits the rule. `--dry-run` measures without saving. Score a rule against a hand pass: `propose BEFORE.xml --compare AFTER.xml`.

**From a finished film** (only the project and its final export at sequence size):
```
scripts/vpy headroom.py learn-render PROJECT.prproj FINAL_EXPORT.mp4 --sequence "<sequence name>" --job <client-job> --out <dir>
```
A vertical move is a pure shift, so "before" = head position in the export minus the Position offset. The export must match the project version (check the dates). Clips with keyframed Position/Scale are skipped. Old projects may hold no sequences (look in an Auto-Save copy).

## Geometry (measured)
- FCP XML Center is normalized by the **source** size: offset px = (horiz * src_w, vert * src_h), +vert = down, independent of Scale (Scale 106, vert 0.088 rendered 190 px low = 0.088 * 2160).
- Bridge Position is normalized by the **sequence**: pos_y = 0.5 + vert * src_h / seq_h (2160/1900 here), pos_x = 0.5 + horiz * src_w / seq_w.
- Room at Scale 100: +-0.060 vert (130 px). Rotation eats into it; the tool checks all four corners per sample frame. Scale needed for a rotation theta on 4K media in a 3840x1900 sequence is only cos + 0.495 sin (2 degrees -> 101.7%); at 16:9 a 2 degree rotation needs >= 106.2 (check the corner pixels).
- Head top = Vision face box top - 0.35 box heights (the box starts at the brows). Faces under 3.5% of frame height are ignored; the highest head among faces >= 40% of the largest counts.
