# Photo Cull — Photobook stacking pipeline

Given a folder of trip photos, this tool clusters them into scene-based stacks, ranks photos within each stack, lets a human pick one (or more) per stack in an HTML review page, and exports the picks as JPGs for a photobook.

**Status:** Tasks 1–5 built. Export is implemented and unit-tested; it runs once `work/picks.json` exists (picks are made in the review page).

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
| `review` | Generates the static HTML review page (see below). |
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

Static HTML, relative thumbnail paths. One `<section>` per stack; every photo as a thumbnail; the suggested pick marked `suggested`. **Multi-select per stack**: click a thumbnail to toggle it as picked. Each stack has **Select all** and **Clear** buttons; **Clear all** in the top bar (asks first) clears every selection. **Copy selected thumbnails (N)** copies every selected thumbnail to `work/selected/` (needs the helper; the destination is fixed, so the page can't write elsewhere). **Double-click** a thumbnail to open the original in its default app (Preview/Photos) — this needs the local helper, so run `work/.venv/bin/python work/curate.py serve` and open `http://127.0.0.1:8765/review.html` (localhost only, read-only). A sort dropdown reorders stacks in the browser: chronological (default, by first photo's capture time), most photos, label A–Z, sharpest or softest suggestion. Sorting is client-side, so it needs no regeneration. Each photo shows a sharpness rating of ✨ 1–5: quintiles of Laplacian variance across all 1,942 photos, so 5 ✨ is the sharpest fifth of the library (not an absolute score). `review` takes ~40 s because it reads capture times with `sips`. A "Copy picks JSON" button serializes picks as:

```json
{"252": ["Turquia - 1002 of 1988", "Turquia - 1015 of 1988"]}
```

(stack id → array of photo stems; only stacks with ≥1 pick are included.) Solo stacks (1-photo) are grouped in a final "Solo" section. The user pastes this into `work/picks.json`.

## Labels

Stacks are labeled with a scene word (`mosque`, `rocks`, `cafe`, `balloon`, …) from inspecting thumbnails. Labels are stored in `work/stacks.json` and preserved in `work/original_labels.json` (the `episodes` re-run is deterministic — same input, same stacks — so labels can be re-applied by stack id).

## Current state

- **265 stacks** → after posing split: **306 stacks** (252 non-posing + 54 posing). 279 posing photos in 54 sub-stacks. 69 solo stacks. 1,942 photos accounted for.
- **306 stacks** in `work/review.html`; suggestions assigned for all; labels applied.
- **Export:** built (Task 5). Output named `<num>-<label>.jpg`, `<num>` starts at 1000 and increments per pick. Not-chosen originals are copied, not moved. Runs after `work/picks.json` is pasted in.
- **Tests:** 11 (dHash, episodes, scoring, posing split, export validation and output).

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
