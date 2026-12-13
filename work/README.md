# Photo Cull — Photobook stacking pipeline

Given a folder of trip photos (and videos), this tool clusters the photos into scene-based stacks, ranks photos within each stack, lets a human pick one (or more) per stack in an HTML review page, and exports the picks as JPGs for a photobook.

Project history and current state are in [HANDOFF.md](HANDOFF.md). Run all commands from the repo root.

## Use on any photo folder

```sh
python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt
work/.venv/bin/python work/curate.py run --src <photo folder> --out <dir>   # build stacks and the review page
work/.venv/bin/python work/curate.py serve --out <dir>                      # pick at http://127.0.0.1:8765/review.html
# Copy picks JSON -> <dir>/picks.json
work/.venv/bin/python work/curate.py export --out <dir>                     # <dir>/output and <dir>/not-chosen
```

- `--out` defaults to ``. `--src` is remembered in `<dir>/source.txt`; one output folder belongs to one source.
- The source folder is never written to, and `--src` and `--out` may not contain each other.
- Videos (MOV, MP4) and PNGs are not stacked or ranked: they are listed at the end of the review page, unselected, and export copies them unchanged. A video named like a photo (a Live Photo clip) is left out.
- Photos: ARW, HEIC, JPG, JPEG. A RAW+JPG/HEIC pair counts as one photo and the RAW (ARW) is used; the other file is ignored, also by `not-chosen`. Other same-name files (HEIC+JPG) are refused.
- Labels are `<place>-<scene>` and end up in export file names. `run` gives the place and writes numbered contact sheets to `<dir>/sheets/`. Have Claude (or yourself) write `<dir>/sheets/words.json` as `{"<number>": "<scene word>"}`, then `curate.py label --out <dir>`. Contact sheets sent to a model leave your machine.
- **Rename** on the review page changes one stack's scene word. Names are saved in `<dir>/labels.json` by photo, so they survive re-numbering.
- `run` builds stacks once; later runs keep labels and manual edits. Delete `<dir>/stacks.json` to rebuild.
- Person/posing detection is not part of `run`.

## What it does, end to end

```
<photo folder> (read-only)  →  <out>/thumbs, features.json, stacks.json, review.html
                               <out>/picks.json (your picks)  →  <out>/output, <out>/not-chosen
```

`.aae` files are Apple adjustment sidecars, not photos, and are ignored.

## The pipeline (work/curate.py)

One file with subcommands. `run` covers `thumbnails` to `sheets` except `posing` and `rank` (`bursts` ranks). Paths below are inside `<out>` (default ``):

| Subcommand | What it does |
|------------|--------------|
| `thumbnails` | Converts every source photo once to a 1600px copy in `analysis/1600/`, then shrinks that to a JPEG with a 160px longest edge in `thumbs/` (via `sips`, 8 workers). Shape is kept. Existing files are skipped: delete `thumbs/` to remake them. |
| `extras` | Makes `thumbs/` images for videos (first frame) and PNGs. |
| `features` | Computes per-photo features into `features.json`: dHash (64-bit), HSV histogram (36 bins), mean RGB, Laplacian variance (sharpness), brightness, saturation. |
| `episodes` | Clusters photos into scene stacks (see below). Writes `stacks.json`. Deterministic. |
| `rank` | Per stack, normalizes laplacian / exposure / saturation and writes the best-ranked photo as `suggestion`. Score = 0.5·sharpness + 0.3·exposure + 0.2·saturation. |
| `posing` | Splits YOLO-detected, vision-verified posing photos out of place stacks into place-level sub-stacks (`<place>-posing`). Reads `posing.json`. |
| `faces` | Haar face detection on 1600px copies in `analysis/1600/`. A **main subject** is a face ≥12% of image width, centred (x 20–80%, y 15–85%), with at most 2 such faces in frame, and if there are 2 the main one is ≥1.5× the other's width (see `main_subject`). Only main-subject photos get a 🥹 0–5 rating from the smile (`smile_level`). Writes `faces.json` with `central`, `faces` (count of faces ≥12% wide) and `expr`. Haar smile is weak: the level grades detector confidence, not real emotion. |
| `bursts` | Moves bursts of central-subject shots (≤3 s apart, dHash distance ≤0.25) out of their stacks into their own stacks (same name, flagged `burst` in `stacks.json`). Skips posing and burst stacks, so re-runs are safe. Renumbers stack ids. |
| `name` | Labels each stack `<place>-<scene>`. Place = the name in `locations.json` in the photo folder (`[{"file": ..., "location": ...}]`, most common in the stack) if present; else the nearest populated place from GPS (offline GeoNames data via `reverse_geocoder`; nothing leaves the machine). Stacks without GPS take the nearest place in time. Caches GPS in `gps.json`. |
| `merge` | Moves each solo photo into the group at the same place nearest in time, if within 15 minutes (not into bursts or posing), then renumbers by date and re-ranks. `run` does it after `name`. |
| `review` | Generates the static HTML review page (see below). |
| `serve` | Localhost helper for the review page: double-click opens originals, copy-selected writes thumbnails to `selected/`. |
| `export` | Reads `picks.json`, validates it against `stacks.json` (fails loudly on unknown stack/photo or duplicate pick), converts each pick to `output/<num>-<label>.jpg` (ARW/HEIC via `sips`, JPG copied as-is), and copies every unpicked original to `not-chosen/`. Regenerates both dirs each run. |

## How stacks are built (the core)

Stacks are built from capture time and GPS, not from pixels:

- Every photo has a creation timestamp (via `sips`).
- GPS is read where present; photos without it (often RAW) cluster by time alone.
- **Camera clock:** if a file type with no GPS (a separate camera) is hours off the GPS photos (phone), the offset is found by matching the two, printed, saved in `<out>/clock.json` and applied to stacking and order. `run` leaves originals unchanged. Whole hours only, one offset per file type.
- **Fixing the originals (optional):** `curate.py fixdates --out <out>` shows what would change; `--apply` rewrites the date and time-zone text inside those files (same size, modified time kept) and sets their Finder Created date to when the photo was taken and logs every change in `<out>/datefix.jsonl`; `--undo` restores them. It is the only command that writes into the photo folder.
- Sort by time. Walk the list: a photo joins the current stack if it's within **15 minutes** of the previous photo AND within **100m** of the stack's first photo (haversine, GPS-anchored). Otherwise it starts a new stack.
- Thresholds: `gap_minutes=15`, `radius_m=100`.

`run` does not do posing detection. The `posing` command only splits photos listed in `<out>/posing.json`, which you have to create yourself.

## Ranking (suggested pick per stack)

Per stack, normalize: sharpness (laplacian variance), exposure (`1 − min(1, |brightness − 0.5|·2)`), saturation. Score = 0.5·sharp + 0.3·exposure + 0.2·sat. Tie → higher laplacian. The suggestion is a *suggestion* — the human overrides at pick time.

## Review page (work/review.html)

Static HTML, relative thumbnail paths. One `<section>` per stack; every photo as a thumbnail; the suggested pick marked `suggested`. **Multi-select per stack**: click a thumbnail to toggle it as picked. Suggested photos start selected, and selections are saved in the browser (`localStorage`, by photo stem), so a reload or a regenerated page keeps them. A list of stacks on the right shows a thumbnail (the top suggestion) and selected/total for each, jumps to it on click, highlights the current one, and has place headers in chronological order; a reload starts at the top. Each stack has **Select all** and **Clear** buttons; **Clear all** in the top bar (asks first) clears every selection. **Copy selected thumbnails (N)** copies every selected thumbnail to `selected/` (needs the helper; the destination is fixed, so the page can't write elsewhere). **Double-click** a thumbnail to open the original in its default app (Preview/Photos) — this needs the local helper, so run `.venv/bin/python work/curate.py serve` and open `http://127.0.0.1:8765/review.html` (localhost only, read-only). A sort dropdown reorders stacks in the browser: chronological (default, by first photo's capture time), most photos, label A–Z, sharpest or softest suggestion. Sorting is client-side, so it needs no regeneration. Each photo shows three ratings as 0–5 emojis: ✨ sharpness (0 = worst 10% of Laplacian variance, too blurry, no emoji; 1–5 = quintiles of the rest), 🥹 expression (central faces only, see `faces`; 0 = no smile found, so no emoji; 1 = faint, 5 = strong smile), and 📸 technical rating (same scheme: worst 10% = 0; quintiles of the rank weights: sharpness, exposure, saturation). 📸 is technical only; it can't judge content or composition, so the human pick decides. The first `review` is slow because it reads capture times with `sips`. A "Copy picks JSON" button serializes picks as:

```json
{"252": ["Turquia - 1002 of 1988", "Turquia - 1015 of 1988"]}
```

(stack id → array of photo stems; only stacks with ≥1 pick are included.) Solo stacks (1-photo) are grouped in a final "Solo" section. The user pastes this into `picks.json`.

## Known limits

- Photos saved sideways with no EXIF orientation tag show rotated, and face detection misses them.
- The smile rating is weak: it grades detector confidence, not emotion.
