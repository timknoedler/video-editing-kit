---
name: house-grade
description: The Sunday Cut's first color pass in Premiere - the kit's house grade (a log-to-Rec.709 conversion layer plus an optional creative look layer, with per-clip Lumetri Basic Correction on Highlights, Shadows, Temperature, Tint and rarely Exposure), plus camera and skin matching. Use for any color pass, "too flat / too dark / too warm" notes, or matching cameras, especially on S-Log3 Sony + DJI footage. Includes house_grade.py, which proposes per-shot values from measured frames and writes a table and a before/after contact sheet without applying anything.
---

# House grade (first color pass)

Goal: hand the editor a first pass that already sits close to where they would put it, so their own color pass is a few nudges instead of a full regrade. The numbers below are **house defaults**, measured from the kit author's own slider values on finished films. The editor's `~/Editing-Notes/MY_PREFERENCES.md` (and a client's `STYLE.md`) override them. Scripts live in the `video-editor` skill's `scripts/` folder (`<video-editor>/scripts`, run Python through `scripts/vpy`).

**Correct, don't grade.** The look comes from layers; clips only get a correction. Never grade rough cuts unless asked.

## 1. The stack (set once per film)

| Layer | What | House value |
|---|---|---|
| Top track | Adjustment layer, Lumetri Creative Look (the editor's creative LUT, if any) | Look Intensity ~40% |
| Track below | Adjustment layer, Lumetri Look = the camera's log -> Rec.709 conversion LUT | 100-115% (read it from the editor's last project) |
| Clips | Their own Lumetri, Basic Correction only | the per-shot values below |

- The percentages are Look Intensity, not opacity. LUT files live in Premiere's LUT folder (`~/Library/Application Support/Adobe/Common/LUTs/Creative` on a Mac).
- **Turn the conversion layer off over shots that aren't log** (DJI drones in normal color, Rec.709 cameras). The creative look stays on. **Check the gamma, don't assume:** read `CaptureGammaEquation` in each Sony `M01.XML` sidecar at Phase 1 (a whole shoot once came in `rec709`, so an S-Log3 layer would have been wrong) and say so in the report.
- The clip Lumetri runs **before** the layers, on log. So Blacks is weak there and Shadows is strong, and Highlights moves look bigger after the LUT than the number suggests.
- Adjustment layers can't be made by script on Premiere 26.5 (`add_adjustment_layer` fails): build the sequence XML with `"empty_top_tracks": 2`, ask the editor to make one (File > New > Adjustment Layer), then `overwrite_clip` it onto the empty track and `set_clip_duration`. Effects can't be copied across sequences, so the editor pastes the layer's Lumetri. Never put the creative look on clips.

## 2. Sliders the house grade uses, and the ones it doesn't

- **No Contrast, no Whites.** Contrast = Highlights up + Shadows down (Blacks only for the floor).
- **Exposure only for a big move** on a really dark shot (+0.3..+0.6).
- **Clip Saturation stays 100.** Cameras are matched with Temperature + Tint only. Drones are the exception (Saturation ~115-120, one value for every drone shot).
- **Every clip gets some move**, even a small Highlights lift. A clip with only Temperature/Tint is unfinished.
- Editors drag sliders (non-round values like 36.63). Whole numbers in a project are probably Claude's. Before any pass, export a fresh XML and read the current values: the editor may be grading in parallel.

## 3. The numbers (house defaults, from 93 hand-set shots on a wedding film)

Measured on the frame through the look layers with no clip correction ("look-only frame", 0-255 luma).

| Move | Rule | Typical range |
|---|---|---|
| **Highlights** by scene | getting ready **50**, day **40**, night/reception **52**; a little less (-0.15 per p95 point) on shots already bright; cap at 20 if >3% of the frame already clips (white drapes, sky) | 28-65; day exteriors 40-55, night 55-85 on hero shots |
| **Shadows** from the black floor | **-0.9 per point of look-only p5 above 24**, floor -42; nothing when p5 <= 24 | p5 35-50 -> about -25; hazy/backlit/flare (p5 > 50) -> -34..-42; backlit outdoor A-roll -25..-30 |
| Shadows lift | only for a truly dark day shot (p50 < 30): +10. **Backlit silhouettes** (subject dark against a bright background) get a hard lift instead of a swap (12 -> 72 kept one such shot); check the black floor after | big lifts read washed out otherwise |
| **Temperature** | skin very warm (skin R-B > 48) -> **-6**; daylight skin reads blue (skin R-B < 24, shade after sunset) -> **+8** | tungsten/night skin -6..-18; cocktail-hour shade +8..+11 |
| Getting ready | **cooler and less magenta**: Temp -4..-10, Tint -2..-4.5 on the group | warm window shots -10..-18 |
| **Tint** | only magenta casts (neutral G-M < -4): 0.4 x G-M toward green, max 3 | night -2..-3 |
| Exposure | +0.3 only when look-only p50 < 30 outside night | |
| Drones (conversion layer off) | Highlights **85**, Shadows **-62**, Saturation 115, one value for all | 80-100 / -62..-78 |

Uniformity:
- **One value per source file** wherever it is reused.
- **One Temperature/Tint per camera + scene group**, matched by skin tone, not by white drapes or grass. Only single out a shot that is clearly off its group. Small Tint steps (+-1..3).
- **Tint is one value per camera for the whole film**, disabled angles included. Only exposure and temperature may follow the light.

**Measure, then match, in fast-cut multicam sections** (toasts, speeches, vows with 2-3 cams): pick the main cam, measure p90/p95 luma and R-B on look-only frames of each cam over the section, and shift the others' Highlights/Temperature to land on the main cam (`house_grade.py --match`: 0.6 Highlights per p95 point, 0.5 Temperature per R-B point). It did not beat the plain rules on average, so check the cams side by side on the contact sheet and use it only where they visibly differ.

Calibration on this kind of stack: Highlights +50 took a flat hall's p95 129 -> 177; Shadows -15..-35 brings milky blacks (p5 80-100) to ~66; under the LUT, Blacks -10 moves graded p1 only 2-3 points. Lumetri Temperature is gentle (~+0.45 R-B per unit on Rec.709 footage); Tint -1 moves skin about +1.6 degrees toward the skin line (vectorscope ~123 degrees), while Temperature mostly adds saturation. Measure skin as the median hue in a hand-placed cheek box, never a generic centre mask (walls and hair pull it).

## 4. Workflow

1. Export a fresh FCP XML of the sequence (never work from an old snapshot).
2. Propose (reads only: XML, proxies, LUT files):
   ```bash
   scripts/vpy house_grade.py propose --xml SEQ.xml --job "<job root>" --out "<job>/_edit/color/house_grade" \
       --convert-lut "<conversion>.cube" --neutral 110 --look-lut "<creative>.cube" --belmont 40 --gr-before 15:10 --night-after 18:30
   ```
   - `--convert-lut` / `--look-lut`: .cube names in Premiere's LUT folder or full paths; leave either out to skip that layer. `--neutral` / `--belmont` are their intensities in %.
   - `--gr-before` / `--night-after`: camera-clock times (M01.XML CreationDate) where getting ready ends and the reception light starts. Without them, night = look-only p50 < 70 and warm. `--scenes file.csv` overrides per clip prefix (`C06,night`). Proxies default to `<job>/_edit/proxies`.
   - Output: `proposal.csv` / `proposal.md` (per shot: stats and proposed Highlights/Shadows/Temperature/Tint/Exposure) and `contact_sheet.jpg` (left = look layers only, right = + proposal through an approximate Lumetri model; a preview, not Premiere's math).
3. Look at the contact sheet. Override by eye: content warmth (red shirts, golden light, candles) stays; moody interiors meant to be dark stay dark; bright backgrounds (white drapes, overcast sky) get Highlights 0-20.
4. Apply only with the editor's OK: `set_effect_property` "Lumetri Color" with `Highlights`, `Shadows`, `Temperature`, `Tint`, `Exposure` (first match = Basic Correction). If the clip has no Lumetri, `apply_effect "Lumetri Color"` first. `color_correct` sets several Basic sliders in one call once Lumetri is applied. **Don't `copy_effect_values` Lumetri** (duplicate property names let a later default overwrite an earlier value); set each clip directly, or `paste_clip_attributes` with components `['Lumetri Color']` inside one sequence.
5. Re-measure graded frames (`export_sequence_clip_review_frames` -> `scopes.py` / `scope_check.py`): blacks p1 ~9-13 (not crushed), no new clipping, skin on the line. Report the values used so the editor can correct them.
6. After the editor's pass: diff their XML against yours and run `house_grade.py eval` to see where the rules miss; write what you learn to their `MY_PREFERENCES.md` (with their OK), not into this file:
   ```bash
   scripts/vpy house_grade.py eval --final EDITOR_AFTER.xml --start OURS_BEFORE.xml --pass-pair OURS_BEFORE.xml:EDITOR_AFTER.xml --job "<job root>" --out DIR
   ```

**The stopwatch trap.** Lumetri that arrives through FCP XML has keyframing ON for every parameter, so when the editor drags a slider it becomes a keyframe and later drags make ramps they never see. And FCP XML export drops Lumetri keyframes. Before handing over an XML-built timeline, run `scripts/lumetri_unkeyframe.py` on the closed `.prproj` (flattens single-value keyframes, turns keyframing off on all Lumetri params, leaves Motion/Opacity animation alone), or apply fresh Lumetri. Read the editor's values with `get_keyframes`, not from an XML.

## 5. How close it lands

On the source film (`house_grade.py eval`, hand-set shots n=93): Highlights MAE 13.4 (doing nothing: 44), Shadows 3.8 (88% within +-10), Temperature 3.3, Tint 1.2, Exposure 0.15. Cross-checked on random halves of the clips (Highlights 14.2, Shadows 2.7), so the rules are not just memorising one film.
- Highlights is the big win; Shadows is reliable (it follows the black floor).
- Temperature and Tint barely beat leaving them at 0: warmth choices depend on content the stats can't see (golden vs tungsten). Treat the proposed Temperature as a hint and judge by eye.
- Misses by scene (Highlights MAE): day 10, getting ready 17, night 17.

## 6. Interviews: match skin across cameras

- Measure the **exported** frame of every visible interview shot on a hand-placed cheek box (skin detectors grab blond or white hair): `scripts/skin_match_measure.py`. A natural target was skin Y ~160, R-B ~70, G-M ~-14 through the look layers.
- Calibrated on S-Log3 under the look layers: **Exposure +0.1 ~ +12-17 skin Y**, Temperature +1 ~ +1.6 R-B, Tint +1 ~ -1.6 G-M. **Any negative Exposure drops skin 10-20 Y even at -0.02** (not linear around 0): lift with Shadows first, darken by tiny steps and re-measure.
- Two passes (apply, export, re-measure, secant per clip) took skin Y from 126-173 (sd 11) to 145-157 (sd 3.4).
- **Compare angles at the SAME moment** (disable the upper angle, `export_frame`, re-enable): matching across a cut lets head turns fake a 15-25 L face difference.
- **Match on the subject, not the set.** The other angle sees a differently lit stretch of wall, so background patches aren't comparable. Measure face p5/p50/p95 and the body (dark clothing) at the same moment; a two-ended spread difference is a Contrast job.
- **A second camera that reads "brighter" is often lifted lows, not exposure** (faces within 2 L, but dark furniture 28 vs 12). What an editor accepted on an FX30 B-cam next to an FX3 A-cam: Contrast -15, Highlights +3, Shadows -20, Blacks -15, Saturation 84, Temperature -3. **If skin and a neutral wall deviate in opposite hue directions, it's saturation**, not tint: a Tint move fixes one and breaks the other.
- Measure on Premiere `export_frame` stills through the real layers, never offline LUT renders (they lack the layer's own sliders). `export_frame` matches the H.264 export within ~2 Y. Crop letterbox bars before using frame-fraction boxes.
- **Sun through the windows mid-interview:** with one grade on every clip, some shots read brighter and warmer behind the speaker. Find them with per-segment frame stats (face L, top-left and top-right thirds, b) against the same camera's cloudy shots. Even them out with a per-clip Lumetri **Vignette** (amount -1..-1.5, midpoint 35, feather 75) plus a small Shadows lift, NOT Highlights: Highlights darkens the face as much as the window.
- A blown window does not come down with clip Highlights; it needs a mask (the editor).
- **Interview angles on the master clip** (one correction for every piece): the bridge has no master-clip effect tool. Calibrate Temp/Tint on a scratch sequence, export it as FCP XML (Premiere writes Lumetri as named params), then `scripts/xml_inject_filters.py export.xml stack.xml out.xml Lumetri "<new seq name>"` copies the correction onto every matching clipitem of the edit; import that as the next version (512 pieces imported fine; a 5 MB XML can time out on the first import, retry once).
- HSL Secondary, Hue-vs-Sat and curves live in the Lumetri blob and can't be set by script (`apply_effect "Change Color"` reports success and adds nothing on 26.5.3): ask the editor to set a secondary once per camera on a scratch clip, then inject it everywhere.

## 7. Event and recap footage (Rec.709, no LUT)

When the camera's look is baked in (Rec.709 profiles), grade per light group from measured exported frames (p1/p50/p95 Y, crush %, R-B / G-M on neutrals) with clip Lumetri:
- Histogram pass: `scripts/scope_check.py framesdir names lights` flags LOW-HIGHLIGHTS (p99 < 200 and p95 < 175), LIFTED-SHADOWS (p5 > 22) and FLAT (p95-p5 < 140). Fix with Highlights first, Shadows/Blacks for the floor; compare white balance to the section's median, not a global target. Night shots will still peak lower than day, which is correct.
- **Blacks on Rec.709 night shots is very strong:** -5..-12 took p5 from 10-20 to 0. On dark clips leave Blacks at 0 and use Shadows -5; measure after every pass.
- Drones (DJI normal, 10-bit 709) read lifted (p1 12-15 vs 2-4) and flat next to Rec.709 cameras. Match the black floor and neutral white balance per light group; don't chase saturation across different scenes. Use one set of drone numbers for every drone shot.
- Green lot-light cast -> Tint +2..+4 (positive = less green); magenta dusk -> Tint -10..-12; indoor tungsten skin ~10 warmer than outdoor -> Temp down 8-10. Two re-measure passes were enough.
- **Reference grades from a public reel without downloading it:** open it in a browser, seek the `<video>` element and read pixels through a canvas in page JS (luma percentiles, chroma, neutral casts).
- **An XML rebuild drops every clip Lumetri** and the bridge can't carry it across sequences. Keep each clip's grade values in the build notes (and HANDOFF), re-apply Lumetri to all and `color_correct` each after a rebuild (~100 calls for 47 shots; batch them).

## 8. Custom looks from references (`scripts/look_lab.py`, offline)

- A film screenshot alone can't be matched by maths: plain histogram/MKL copies the scene's content and usually lands farther away than doing nothing. Matching skin, blacks, whites and neutrals across ~10 stills helps on strong looks (dE 8-10 -> 5-7). A **before/after pair of the same frame** copies a look almost exactly (dE 0.7-1.9). So ask for 5-10 stills of one film in similar light, or a before/after, build a first LUT, then finish by eye on hero frames.
- A LUT is global: a dark or moody look usually also needs light shaping (darken windows and edges, keep the face), per locked-off angle.
- The custom LUT goes in a Look slot on its own adjustment layer ABOVE the conversion and creative layers; keep exposure and white balance on the clips.
- Film grain: `scripts/grain35.py` makes a 35mm-style plate (independent RGB layers, blue strongest), mid-grey, blended with Overlay; uniform single-size noise looks coarse and video-like.

## Limits

- One film's worth of hand-set data plus notes from several event, recap and interview jobs. After each of the editor's passes, re-run `eval` and keep their own numbers in `MY_PREFERENCES.md`.
- The contact-sheet preview approximates Lumetri (S-Log3 domain). Judge final values in the editing app.
- Frames come from proxies; titles and stills are skipped; only V1/V2 are graded (V2 hides V1).
- The scene rules assume event footage under a conversion + creative layer stack.
