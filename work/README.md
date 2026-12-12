# Photo Cull — Photobook stacking pipeline

Given a folder of trip photos, this tool clusters them into scene-based stacks, ranks photos within each stack, lets a human pick one (or more) per stack in an HTML review page, and exports the picks as JPGs for a photobook.

**Status:** Tasks 1–5 built. Export is implemented and unit-tested; it runs once `work/picks.json` exists (picks are made in the review page).

## Use on any photo folder

```sh
python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt
work/.venv/bin/python work/curate.py run --src <photo folder> --out <dir>   # build stacks and the review page
work/.venv/bin/python work/curate.py serve --out <dir>                      # pick at http://127.0.0.1:8765/review.html
# Copy picks JSON -> <dir>/picks.json
work/.venv/bin/python work/curate.py export --out <dir>                     # <dir>/output and <dir>/not-chosen
```

- `--out` defaults to `work/`. `--src` is remembered in `<dir>/source.txt`; one output folder belongs to one source.
- The source folder is never written to, and `--src` and `--out` may not contain each other.
- Photos: ARW, HEIC, JPG, JPEG. A RAW+JPG/HEIC pair counts as one photo and the RAW (ARW) is used; the other file is ignored, also by `not-chosen`. Other same-name files (HEIC+JPG) are refused.
- Labels are `<place>-<scene>` and end up in export file names. `run` gives the place and writes numbered contact sheets to `<dir>/sheets/`. Have Claude (or yourself) write `<dir>/sheets/words.json` as `{"<number>": "<scene word>"}`, then `curate.py label --out <dir>`. Contact sheets sent to a model leave your machine.
- **Rename** on the review page changes one stack's scene word. Names are saved in `<dir>/labels.json` by photo, so they survive re-numbering.
- `run` builds stacks once; later runs keep labels and manual edits. Delete `<dir>/stacks.json` to rebuild.
- Person/posing detection is not part of `run`.

## What it does, end to end

```
Source photos (READ-ONLY)        work/                         picks → output
/Users/israel/Downloads/ToDevelop-master
  394 ARW (Sony)               thumbnails/  (160px JPEG via sips)
  1543 HEIC (iPhone)    →      features.json (hash, HSV hist, laplacian,
   5 JPG                                    brightness, saturation)
                               stacks.json   (scene stacks)
                               review.html   (multi-select review page)
                               picks.json    (human picks)
                               output/       (picked photos as JPG)   [export]
                               not-chosen/   (unpicked copies)       [export]
```

`.aae` files in the source folder are Apple Camera adjustment sidecars, not photos — always excluded.

## The pipeline (work/curate.py)

One file, subcommands, all paths relative to `work/`:

| Subcommand | What it does |
|------------|--------------|
| `thumbnails` | Converts every source photo to a 160px JPEG in `work/thumbs/` (via `sips`, 8 workers). |
| `features` | Computes per-photo features into `work/features.json`: dHash (64-bit), HSV histogram (36 bins), mean RGB, Laplacian variance (sharpness), brightness, saturation. |
| `episodes` | Clusters photos into scene stacks (see below). Writes `work/stacks.json`. Deterministic. |
| `rank` | Per stack, normalizes laplacian / exposure / saturation and writes the best-ranked photo as `suggestion`. Score = 0.5·sharpness + 0.3·exposure + 0.2·saturation. |
| `posing` | Splits YOLO-detected, vision-verified posing photos out of place stacks into place-level sub-stacks (`<place>-posing`). Reads `work/posing.json`. |
| `faces` | Haar face detection on 1600px copies in `work/analysis/1600/`. A **main subject** is a face ≥12% of image width, centred (x 20–80%, y 15–85%), with at most 2 such faces in frame, and if there are 2 the main one is ≥1.5× the other's width (see `main_subject`). Only main-subject photos get a 🥹 0–5 rating from the smile (`smile_level`). Writes `work/faces.json` with `central`, `faces` (count of faces ≥12% wide) and `expr`. Haar smile is weak: the level grades detector confidence, not real emotion. |
| `bursts` | Moves bursts of central-subject shots (≤3 s apart, dHash distance ≤0.25) out of their stacks into their own stacks (same name, flagged `burst` in `stacks.json`). Skips posing and burst stacks, so re-runs are safe. Renumbers stack ids. |
| `name` | Labels each stack `<place>-<scene>`. Place = nearest populated place from GPS (offline GeoNames data via `reverse_geocoder`; nothing leaves the machine). Stacks without GPS take the nearest place in time. Caches GPS in `work/gps.json`. |
| `review` | Generates the static HTML review page (see below). |
| `serve` | Localhost helper for the review page: double-click opens originals, copy-selected writes thumbnails to `work/selected/`. |
| `export` | Reads `work/picks.json`, validates it against `stacks.json` (fails loudly on unknown stack/photo or duplicate pick), converts each pick to `work/output/<num>-<label>.jpg` (ARW/HEIC via `sips`, JPG copied as-is), and copies every unpicked original to `work/not-chosen/`. Regenerates both dirs each run. |

## How stacks are built (the core)

Scene-based episode clustering — the photos carry the signal, pixels can't:

- Every photo has a creation timestamp (via `sips`).
- HEIC + JPG photos carry GPS (via `pillow-heif`); the 394 ARW photos have no GPS — they cluster by time alone.
- Sort by time. Walk the list: a photo joins the current stack if it's within **15 minutes** of the previous photo AND within **100m** of the stack's first photo (haversine, GPS-anchored). Otherwise it starts a new stack.
- Thresholds: `gap_minutes=15`, `radius_m=100` (recorded in the plan ledger).

This produced **265 stacks (56 solo)**. Visually verified coherent (mosque interiors together, balloon flight together, etc.). The earlier approach (dHash + HSV histogram + average linkage) was rejected — it merged unrelated photos (flat sky and flat mosque ceilings produce identical features).

## Posing detection

Photos where people are the subject get their own stacks (`<place>-posing`):

1. **Detect:** YOLO (yolov8n, 6MB, local model in `work/yolov8n.pt`) on the 160px thumbnails → 595 photos with person(s) detected → `work/people.json`.
2. **Verify:** every flagged photo was eyeballed by the agent. **279 are posing** (people as subject); the rest are people-in-scene (crowds, candid shots) and stay in place stacks → `work/posing.json`.
3. **Split:** posing photos are re-clustered into place-level sub-stacks (54 sub-stacks, e.g. `rocks-posing`, `cafe-posing`). Empty place stacks are dropped; `<place>-posing` labels are preserved.

## Ranking (suggested pick per stack)

Per stack, normalize: sharpness (laplacian variance), exposure (`1 − min(1, |brightness − 0.5|·2)`), saturation. Score = 0.5·sharp + 0.3·exposure + 0.2·sat. Tie → higher laplacian. The suggestion is a *suggestion* — the human overrides at pick time.

## Review page (work/review.html)

Static HTML, relative thumbnail paths. One `<section>` per stack; every photo as a thumbnail; the suggested pick marked `suggested`. **Multi-select per stack**: click a thumbnail to toggle it as picked. Suggested photos start selected, and selections are saved in the browser (`localStorage`, by photo stem), so a reload or a regenerated page keeps them. A list of stacks on the right shows a thumbnail (the top suggestion) and selected/total for each, jumps to it on click, highlights the current one, and has place headers in chronological order; a reload starts at the top. Each stack has **Select all** and **Clear** buttons; **Clear all** in the top bar (asks first) clears every selection. **Copy selected thumbnails (N)** copies every selected thumbnail to `work/selected/` (needs the helper; the destination is fixed, so the page can't write elsewhere). **Double-click** a thumbnail to open the original in its default app (Preview/Photos) — this needs the local helper, so run `work/.venv/bin/python work/curate.py serve` and open `http://127.0.0.1:8765/review.html` (localhost only, read-only). A sort dropdown reorders stacks in the browser: chronological (default, by first photo's capture time), most photos, label A–Z, sharpest or softest suggestion. Sorting is client-side, so it needs no regeneration. Each photo shows three ratings as 0–5 emojis: ✨ sharpness (0 = worst 10% of Laplacian variance, too blurry, no emoji; 1–5 = quintiles of the rest), 🥹 expression (central faces only, see `faces`; 0 = no smile found, so no emoji; 1 = faint, 5 = strong smile), and 📸 technical rating (same scheme: worst 10% = 0; quintiles of the rank weights: sharpness, exposure, saturation). 📸 is technical only; it can't judge content or composition, so the human pick decides. `review` takes ~40 s because it reads capture times with `sips`. A "Copy picks JSON" button serializes picks as:

```json
{"252": ["Turquia - 1002 of 1988", "Turquia - 1015 of 1988"]}
```

(stack id → array of photo stems; only stacks with ≥1 pick are included.) Solo stacks (1-photo) are grouped in a final "Solo" section. The user pastes this into `work/picks.json`.

## Labels

Stacks are labeled with a scene word (`mosque`, `rocks`, `cafe`, `balloon`, …) from inspecting thumbnails. Labels are stored in `work/stacks.json` and preserved in `work/original_labels.json` (the `episodes` re-run is deterministic — same input, same stacks — so labels can be re-applied by stack id).

## Current state

- **265 stacks** → after posing split: **306 stacks** (252 non-posing + 54 posing). 279 posing photos in 54 sub-stacks. 69 solo stacks. 1,942 photos accounted for.
- **332 stacks** after bursts (306 + 27 burst stacks, 74 photos). Every stack is labeled `<place>-<scene>` (e.g. `eminoenue-mosque`, `goereme-balloon`). Suggestions assigned for all. Stack ids were renumbered by `bursts`, so run structural steps before making picks.
- **Suggestions:** `rank` groups look-alike photos (dHash ≤0.4, single linkage) and suggests the best of each group plus one more per 10 photos in it (`suggestions` list in `stacks.json`; `suggestion` stays the single best). 695 of 1942 photos suggested.
- **Manual edits:** labels and suggestions edited by hand in `work/stacks.json` persist until `rank` or `bursts` runs (`rank` resets suggestions; `name` keeps the `scene` field). Current manual edits: stack 18 relabelled `eminoenue-food` (was cafe); stack 254 suggestion set to 1870 (technical rating preferred 1869 by a hair).
- **Known issue:** some source photos are stored sideways with no EXIF orientation tag. The analysis copies, and possibly the thumbnails, show them rotated, and Haar misses rotated faces. Not fixed yet.
- **Export:** built (Task 5). Output named `<num>-<label>.jpg`, `<num>` starts at 1000 and increments per pick. Not-chosen originals are copied, not moved. Runs after `work/picks.json` is pasted in.
- **Tests:** 15 (dHash, episodes, scoring, posing split, export validation and output, bursts, smile level, place fill, slugs).
- **Environment:** venv now has `opencv-python-headless<5` (the 5.x build lacks the face detector) and `reverse_geocoder`. Face cascades are in `work/models/` (committed, BSD licence).

## File map

| File | Role |
|------|------|
| `work/curate.py` | The pipeline (~330 lines) |
| `work/tests/test_curate.py` | Tests (7) |
| `work/thumbs/` | 1,942 160px JPEGs (generated) |
| `work/features.json` | Per-photo features (generated) |
| `work/stacks.json` | Current stacks (generated) |
| `work/original_labels.json` | Labels by stack id (committed) |
| `work/people.json` | YOLO person detections (committed) |
| `work/posing.json` | Vision-verified posing set (committed) |
| `work/review.html` | Review page (generated) |
| `work/picks.json` | Human picks (NOT created yet — user action) |
| `work/design.md` | Short design doc (approved) |
| `work/plans/2026-11-26-curation.md` | Implementation plan (Tasks 1–4 done) |
| `work/yolov8n.pt` | YOLO model (gitignored, 6MB, re-downloads) |
