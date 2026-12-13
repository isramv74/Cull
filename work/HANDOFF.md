# Handoff — Photo Cull

**Written:** 2026-11-26 · **Updated:** 2026-12-12 · **Repo:** `Cull-v1` · **State:** pipeline works end to end; first run on a second photo batch done and waiting for the user's review and picks; skill written, not installed

## Start here (end of 2026-12-12)

- A second batch ran from scratch with `run`, `label` and `serve` (about 10 minutes, excluding labelling). Its folder and details are in `NOTES.md` in that output folder, outside the repo.
- Next: the user reviews and picks, then `export`.
- Rules from the user: every batch starts from scratch (no comparing with or carrying over from earlier sets); long commands get a time limit and visible progress.
- Proposed, not yet approved: (1) progress counts inside each stage, (2) a quick check of the folder listing what will be skipped, (3) convert each photo once (make the thumbnail from the 1600px copy). Capture times in `episodes_cmd` are also read one at a time.
- Found today, not fixed: contact sheets show portrait photos sideways (`sheets_cmd` ignores the EXIF orientation tag; `ImageOps.exif_transpose` should fix it), and thumbnails are forced to 160×160, so they are stretched.
- No code changed today after the last commit; tests were not rerun. This file is not committed.
- No review server is running.

## Where this stands

Tasks 1–5 of `work/plans/2026-11-26-curation.md` are built. Export is implemented and has run on real picks. Everything below is the state needed to resume without re-deriving context.

**Done**
- Thumbnails: 1,942 photos → 160px JPEGs in `work/thumbs/`
- Features: `work/features.json` (dHash, HSV histogram, laplacian, brightness, saturation)
- Episode clustering (GPS + time): 265 stacks → posing split → **306 stacks** (252 non-posing + 54 `<place>-posing` sub-stacks), 279 posing photos in 54 sub-stacks, 69 solo stacks
- Ranking: every stack has a `suggestion` (sharpness/exposure/saturation)
- Labels: every stack has a scene-word label (`mosque`, `rocks`, `cafe`, `balloon`, …) — stored in `stacks.json` and preserved in `original_labels.json`
- Review page: `work/review.html`, multi-select, copy-picks button

**Done (Task 5)**
- `validate_picks` + `export` in `work/curate.py`. Export writes `work/output/<num>-<label>.jpg` (`<num>` from 1000, one per pick; ARW/HEIC via sips, JPG copied) and copies every unpicked original to `work/not-chosen/`. Both dirs regenerate on each run.
- Unit tests in `work/tests/test_curate.py` (21 passing on 2026-12-12).

**Done since (2026-12-02/03)**
- `faces`: 🥹 0–5 (0 = no emoji) on the 151 photos with a main subject (face copies now 1600px, `work/analysis/1600/`) (tightened rules, see Agreements). Haar smile is weak.
- `bursts`: 27 burst stacks (74 photos). Stack ids renumbered to 332 stacks.
- `name`: stacks labeled `<place>-<scene>` from offline GPS lookup (`reverse_geocoder`; 303 of 332 stacks have GPS, the rest inherit from neighbours in time).
- Review page: select all / clear / clear all, copy selected thumbnails to `work/selected/`, ratings ✨ sharpness, 🥹 expression, 📸 technical (each 0–5 emojis), double-click opens originals (helper).
- Manual edits in `stacks.json`: stack 18 → `eminoenue-food`; stack 254 suggestion → 1870.
- `work/requirements.txt` added (not yet tested in a fresh venv).

**Done (2026-12-12):** review page preselects suggested photos, has Select suggested, per-group and grand-total counters, and a visible copy banner. Export ran on real data: 632 picks (the suggestions, 566 HEIC / 65 ARW / 1 JPG) → `work/output/`, 1,310 → `work/not-chosen/`, 1,942 total; sizes spot-checked, images not eyeballed.

**Whole-branch review (2026-12-12, ponytail-review of `curate.py`)** — verdict: fix 1 before real picking.
1. ✅ **Picks lost on reload** — fixed: selections save to `localStorage` (key `cull-picks`, by stem) on every change and restore on load; first visit keeps the suggested defaults. Checked in headless Chrome (none → 632, saved one → 1, saved empty → 0).
2. ✅ fixed — **Any website can make photos open** — `serve_cmd` `do_GET` (`/open`) has no origin check (POST does). Fix: 403 unless `Sec-Fetch-Site == same-origin`. Matters if the screen is shared.
3. ✅ fixed — **Rating formula written twice** — `score_stack` and `quality_levels` both hold 0.5/0.3/0.2. Fix: `quality_levels` calls `score_stack` on all photos (≈ −8 lines).
4. ✅ fixed — **Review page untested** — one test: build the page from a tiny `stacks.json`; assert each cell's `data-stack` and that suggested cells start `picked`.
5. ✅ fixed — (nice) Half-written thumbnails/analysis images are never retried, and the 1600px cache ignores a size change. Write to a temp name and rename.
6. ✅ fixed — (nice) `import json` repeated 11× inside functions; one top import (keep `cv2`/`reverse_geocoder` lazy). Lean total ≈ −18 lines.
Not checked: page JS in a real browser; whether exported images are the right way up. Also: the first export (632 picks) was the untouched suggestions, so no real edits have been made yet.

**Latest export (2026-12-12):** the user's own 15 picks (13 stacks) → `work/output/1000–1014`, 1,927 in `work/not-chosen/`; the user says it looks good.

**Done (2026-12-12, toward a skill):** `--src`/`--out`, `run` command, title from source folder, saved selections per output folder, guards (source never written, export deletes only folders it made, duplicate stems refused). Fresh-venv install + 40-photo end-to-end run passed after dropping `ultralytics` and `scikit-learn` (unused; `ultralytics` pulled OpenCV 5, which broke face detection). Posing detection is not part of `run`.

**Since (2026-12-12):** review page has a stack list on the right (thumbnail = top suggestion, selected/total, place headers in time order, current-row highlight) and reloads at the top. RAW+JPG/HEIC pairs use the RAW. Added root `README.md` and `LICENSE` (MIT). Code is on GitHub: `origin` = https://github.com/isramv74/Cull (public).

**Published metadata:** decided — no per-project metadata on GitHub. `people.json`, `posing.json`, `original_labels.json` were removed from all history (2026-12-12); they exist only locally and are gitignored.

**Labels (built):** `run`/`sheets` write numbered contact sheets to `<out>/sheets/`; Claude writes `sheets/words.json`; `label` applies them; the page has Rename. Names live in `<out>/labels.json` by photo stem and are used in export names. User OKs thumbnails going to the model. The current trip keeps its hand-made labels (no relabel).

**GitHub:** the old commits with per-project JSON are still reachable by ID until the repo is deleted and recreated (or GitHub Support purges them). Backup of the old history: `work/tmp/before-rewrite.bundle`.

**Selection restarted:** the old `output/`, `not-chosen/`, `selected/`, `picks.json` were deleted; the page starts again from the suggestions.

**Clean-start test (2026-12-12):** pi with `deepseek-v4-pro` on a fresh clone and 40 photos passed setup, run, export and serve; labelling untested (no image input). It killed our server on a busy port → added `serve --port`. Report: `work/tmp/pi-clean-start-report.md`. `work/README.md` now holds instructions only.

**Not done**
- **Skill (done, untested with an agent):** `skills/photo-cull/SKILL.md`. Install: `ln -s <repo>/skills/photo-cull ~/.claude/skills/photo-cull`.
- **Final picks:** the user has not redone their selection; no `picks.json` or export exists.
- **Sideways photos:** some source photos have no EXIF orientation tag and show rotated; Haar misses those faces. Needs a look at the source metadata before fixing.

## Agreements (decided with the user)

- **Picks:** multi-select per stack; "Copy picks JSON" → `work/picks.json` as `{"<stack_id>": ["<photo stem>", ...]}`.
- **Export names:** `<num>-<label>.jpg`, `<num>` from 1000, one per pick, in stack-id order. ARW/HEIC via `sips`; JPG copied as-is.
- **Not-chosen:** copied, never moved. The source folder is read-only.
- **Structure before picks:** run `bursts`/`name`/`posing` before picks, because they renumber stack ids.
- **Stack labels:** `<place>-<scene>`. Place comes from offline GeoNames data, so no GPS coordinates leave the machine.
- **Ratings (0–5 emojis; 0 = no emoji):** ✨ sharpness = worst 10% → 0 (too blurry), then quintiles of Laplacian variance. 🥹 expression = smile grade of the main subject only. 📸 technical = same 0–5 scheme on the rank weights (50% sharpness, 30% exposure, 20% saturation). 📸 is technical only; the human pick decides content.
- **Main subject (🥹):** face ≥12% of image width, centred (x 20–80%, y 15–85%), at most 2 such faces, and with 2 the main one ≥1.5× the other's width.
- **Bursts:** consecutive central-subject shots ≤3 s apart with dHash distance ≤0.25 → their own stack, flagged `burst`; "burst" is not part of the name. Posing and burst stacks are skipped on re-runs.
- **Copy selected:** always to `work/selected/` (fixed, so the page can't write elsewhere). The helper only accepts requests from its own origin.
- **Git:** commit each finished feature on `master` with the Co-Authored-By line. Tests must pass first.
- **Tests:** new non-trivial logic gets a unit test. Browser checks use headless Chrome screenshots (no Playwright yet).
- **Reference docs:** `work/README.md` describes how things work; this file says where things stand.

## Missing / open

- **TODO: videos and PNGs.** `.mov` (including Live Photo clips) and `.png` are ignored; decide whether to show, export or keep skipping them.
- **Browser behaviour is not automated.** Copy picks JSON is confirmed by the user's clicks. Copy-selected, double-click (now needs `Sec-Fetch-Site`), clear-all, select-suggested and reload-restore have not been clicked in a real browser.
- **🥹 accuracy is unvalidated.** Haar smile is weak, and the tighter rules dropped the badge from 1870 in stack 254 (a similar-sized person sits beside it). The user's preference for 1870 is only a manual suggestion override.
- **Manual edits are fragile.** Stack 18's label and stack 254's suggestion live only in `stacks.json` (git-ignored). `rank` and `bursts` will reset suggestions. No overrides file exists yet.
- **Ratings aren't in the sort menu,** and there's no taste model. ⚙️/📸 measures technical quality only.
- **Place names are nearest populated place** (e.g. "Eminoenue" for Sultanahmet). Neighbourhood names would need an online lookup, which needs approval because it sends coordinates out.
- **Thresholds are not flags:** 15 min / 100 m (episodes), 3 s / 0.25 (bursts), 12% / 1.5× (faces) are constants in `curate.py`.
- **Skill vs plugin:** decided, skill (see below).
- **Branch:** only `master`, tracking `origin/master`.

## How to resume

1. `work/.venv/bin/python work/curate.py serve --out <output folder>` (add `--port` if 8765 is busy), then open `http://localhost:<port>/review.html`.
2. Pick photos, click **Copy picks JSON**, save it as `<output folder>/picks.json`.
3. `work/.venv/bin/python work/curate.py export --out <output folder>`.
4. Check that the output count matches the picks and that a converted ARW/HEIC opens.

## Known gaps / caveats

- **Labels are one-shot.** If the source folder changes (new photos, re-cluster), stacks are re-generated with empty labels — re-inspect and re-apply. `original_labels.json` covers this trip only.
- **Posing detection is one-shot** (YOLO + agent vision). Re-running on a new folder needs the same human review.
- **The pipeline assumes one trip.** It's tuned for this folder, not generic.
- **Thresholds** (15 min, 100m) are recorded in the ledger but not exposed as flags — changing them means editing `curate.py`.
- **Posing sub-stacks inherit `<place>-posing` labels** from their original stack — a `selfie-posing` stack is slightly redundant but harmless.
- `yolov8n.pt` is gitignored (6MB) — re-downloads on first YOLO run.

## Long-term direction: this becomes a skill / plugin

Goal: a day-to-day, runnable tool — not a one-shot script for this trip.

**What it is today:** a ~330-line pipeline in `work/curate.py` + static HTML review page + data files, hardcoded to one source folder.

**What it should become — a `photo-cull` skill (or pi plugin):**
- **Parameterize the pipeline.** `SRC` is hardcoded to the ToDevelop-master folder; `work/` is the fixed output dir. Make both CLI flags (`photo-cull <source-folder> --out <dir>`). Make the YOLO model path configurable; make person detection optional (skip if the model isn't available — the place-stack pipeline works without it).
- **Package as a skill.** Write `SKILL.md` with a `Use when…` description ("Use when: culling a folder of trip photos into scene stacks for a photobook/album, reviewing picks, and exporting chosen photos as JPGs"), pointing at the CLI. Follow the writing-skills process: baseline test (does an agent without the skill do this badly?), then write minimal skill, then verify. That is the *skill* — the pipeline is the *tool* it references.
- **Plugin packaging (optional).** If this is meant to run as a pi plugin, the skill wraps the CLI; no need to re-implement. Keep the pipeline in the repo, skill in the runtime skills directory.
- **What stays manual:** labeling (scene words from thumbnail inspection — a human or agent judgment call), posing verification (vision check). Automate everything else.
- **What does NOT belong in the skill:** the specific 306-stack/279-posing data — that's trip-specific output. The skill should work on any folder.

**Sequencing:** Task 5 (export) is built. Next, after the user's picks are exported and verified, decide skill vs plugin with the user, then write the skill + verify. Do not skip the export: the skill's value is the full pick → JPG flow.

## Git / repo state

- Branch: `master` (user's explicit choice, no worktree).
- Commits: see `git log`. Generated and per-project files in `work/` are gitignored, including `original_labels.json`, `people.json`, `posing.json` (thumbs, features, stacks, review, picks, output, not-chosen, venv, model).
- Ledger: `.superpowers/sdd/2026-11-26-curation/progress.md` (gitignored) — has the rulings; treat the last entry as current state.
