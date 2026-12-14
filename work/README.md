# Photo Cull — Photobook stacking pipeline

Given a folder of trip photos (and videos), this tool clusters the photos into scene-based stacks, ranks photos within each stack, lets a human pick one (or more) per stack in an HTML review page, and copies the picked originals out for a photobook.

Project history and current state are in [HANDOFF.md](HANDOFF.md). Run all commands from the repo root.

## Use on any photo folder

```sh
python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt
work/.venv/bin/python work/curate.py run --src <photo folder> --out <dir>   # build stacks and the review page
work/.venv/bin/python work/curate.py serve --out <dir>                      # pick at http://127.0.0.1:8765/review.html
# "Copy picks JSON" copies the picks, then offers to save <dir>/picks.json and export. Or by hand:
work/.venv/bin/python work/curate.py export --out <dir>                     # <dir>/output and <dir>/not-chosen
```

- `--out` is required. `--src` is remembered in `<dir>/source.txt`; one output folder belongs to one source.
- The source folder is never written to, and `--src` and `--out` may not contain each other.
- Videos (MOV, MP4) and PNGs are not stacked or ranked: they are listed at the end of the review page, unselected (videos show their length, place and time; under 3 s is marked "very short"), and export treats them like photos. A video named like a photo (a Live Photo clip) is left out.
- Photos: ARW, HEIC, JPG, JPEG. A RAW+JPG/HEIC pair counts as one photo and the RAW (ARW) is used; the other file is ignored, also by `not-chosen`. Other same-name files (HEIC+JPG) are refused.
- Labels are `<place>-<scene>` and end up in export file names. `run` gives the place and writes numbered contact sheets to `<dir>/sheets/`. Have Claude (or yourself) write `<dir>/sheets/words.json` as `{"<number>": "<scene word>"}`, then `curate.py label --out <dir>`. Contact sheets sent to a model leave your machine.
- **Rename** on the review page changes one stack's scene word. Names are saved in `<dir>/labels.json` by photo, so they survive re-numbering.
- `run` builds stacks once; later runs keep labels and manual edits. Delete `<dir>/stacks.json` to rebuild.

## What it does, end to end

```
<photo folder> (read-only)  →  <out>/thumbs, features.json, stacks.json, review.html
                               <out>/picks.json (your picks)  →  <out>/output, <out>/not-chosen
```

`.aae` files are Apple adjustment sidecars, not photos, and are ignored.

## The pipeline (work/curate.py)

One file with subcommands. `run` covers `thumbnails` to `sheets` except `rank`. Paths below are inside `<out>`:

| Subcommand | What it does |
|------------|--------------|
| `thumbnails` | Converts every source photo to a JPEG with a 160px longest edge in `thumbs/` (via `sips`, 8 workers). Shape is kept. Existing files are skipped: delete `thumbs/` to remake them. |
| `extras` | Makes `thumbs/` images for videos (first frame) and PNGs. |
| `features` | Computes per-photo features into `features.json`: HSV histogram (36 bins), mean RGB, Laplacian variance (sharpness), brightness, saturation. |
| `episodes` | Clusters photos into scene stacks (see below). Writes `stacks.json`. Deterministic. |
| `smiles` | Writes `smiles.json`: a photo is `true` when Apple Core Image finds at least one face and every face it finds is smiling with both eyes open. The review page marks it 🥹. `rank` suggests the best 🥹 photo of each different look in a stack. `run` does it before `rank`; on an older output folder run `smiles`, `rank`, then `review`. |
| `rank` | Per stack, scores photos (0.5·sharpness + 0.3·exposure + 0.2·saturation, the first two normalized per stack) and writes `suggestion` (the best) and `suggestions`: first the best 🥹 photo of every different look (no limit), then at most one more per 8 photos, rounded up, taken best first, skipping any that looks like one already taken (Apple Vision feature-print distance ≤ 0.8). The solo section is treated as one group. On an older output folder run `smiles`, `rank`, then `review`; in a browser that saved selections, press Clear all, then Select suggested (this drops hand picks). |
| `name` | Labels each stack `<place>-<scene>`. Place = the name in `locations.json` in the photo folder (`[{"file": ..., "location": ...}]`, most common in the stack) if present; else the nearest populated place from GPS (offline GeoNames data via `reverse_geocoder`; nothing leaves the machine). Stacks without GPS take the nearest place in time. Caches GPS in `gps.json`. |
| `merge` | Moves each solo photo into the group at the same place nearest in time, if within 15 minutes, then renumbers by date and re-ranks. `run` does it after `name`. |
| `review` | Generates the static HTML review page (see below). |
| `serve` | Localhost helper for the review page: double-click opens originals, copy-selected writes thumbnails to `selected/`, the copy button can save the picks and export. |
| `export` | Reads `picks.json`, validates it against `stacks.json` (fails loudly on unknown stack/photo or duplicate pick), copies each pick unchanged to `output/<num>-<label>.<its extension>`, and copies every unpicked original to `not-chosen/`. Regenerates both dirs each run. |

## How stacks are built (the core)

Stacks are built from capture time and GPS, not from pixels:

- Every photo has a creation timestamp (via `sips`).
- GPS is read where present; photos without it (often RAW) cluster by time alone.
- **Camera clock:** if a file type with no GPS (a separate camera) is hours off the GPS photos (phone), the offset is found by matching the two, printed, saved in `<out>/clock.json` and applied to stacking and order. `run` leaves originals unchanged. Whole hours only, one offset per file type.
- **Fixing the originals (optional):** `curate.py fixdates --out <out>` shows what would change; `--apply` rewrites the date and time-zone text inside those files (same size, modified time kept) and sets their Finder Created date to when the photo was taken and logs every change in `<out>/datefix.jsonl`; `--undo` restores them. It is the only command that writes into the photo folder.
- Sort by time. Walk the list: a photo joins the current stack if it's within **15 minutes** of the previous photo AND within **100m** of the stack's first photo (haversine, GPS-anchored). Otherwise it starts a new stack.
- Thresholds: `gap_minutes=15`, `radius_m=100`.

## Ranking (suggested pick per stack)

Per stack, normalize: sharpness (laplacian variance), exposure (`1 − min(1, |brightness − 0.5|·2)`), saturation. Score = 0.5·sharp + 0.3·exposure + 0.2·sat. Tie → higher laplacian. The suggestion is a *suggestion* — the human overrides at pick time.

## Review page (work/review.html)

Static HTML, relative thumbnail paths. One `<section>` per stack; every photo as a thumbnail; the suggested pick marked `suggested`. **Multi-select per stack**: click a thumbnail to toggle it as picked. Suggested photos start selected, and selections are saved in the browser (`localStorage`, by photo stem), so a reload or a regenerated page keeps them. A list of stacks on the right shows a thumbnail (the top suggestion) and selected/total for each, jumps to it on click, highlights the current one, and has place headers in chronological order; a reload starts at the top. Each stack has **Select all** and **Clear** buttons; **Clear all** in the top bar (asks first) clears every selection. **Copy selected thumbnails (N)** copies every selected thumbnail to `selected/` (needs the helper; the destination is fixed, so the page can't write elsewhere). **Double-click** a thumbnail to open the original in its default app (Preview/Photos) — this needs the local helper, so run `.venv/bin/python work/curate.py serve` and open `http://127.0.0.1:8765/review.html` (localhost only, read-only). A sort dropdown reorders stacks in the browser: chronological (default, by first photo's capture time), most photos, label A–Z, sharpest or softest suggestion. Sorting is client-side, so it needs no regeneration. Each photo shows two ratings as 0–5 emojis: ✨ sharpness (0 = worst 10% of Laplacian variance, too blurry, no emoji; 1–5 = quintiles of the rest), and 📸 technical rating (same scheme: worst 10% = 0; quintiles of the rank weights: sharpness, exposure, saturation). 📸 is technical only; it can't judge content or composition, so the human pick decides. 🥹 means every face found is smiling with eyes open (missed or covered faces are not counted). The first `review` is slow because it reads capture times with `sips`. Messages stay until clicked, Esc or the next one. A "Copy picks JSON" button copies the picks, then asks whether to save `picks.json` and run `export` (needs the helper). It serializes picks as:

```json
{"12": ["IMG_0001", "IMG_0002"]}
```

(stack id → array of photo stems; only stacks with ≥1 pick are included.) Solo stacks (1-photo) are grouped in a final "Solo" section. The user pastes this into `picks.json`.

## Known limits

- Photos saved sideways with no EXIF orientation tag show rotated.
