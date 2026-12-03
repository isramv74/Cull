# Handoff — Photo Cull

**Written:** 2026-11-26 · **Updated:** 2026-12-02 · **Repo:** `Cull-v1` · **State:** Tasks 1–5 built; waiting on the user's picks

## Where this stands

Tasks 1–5 of `work/plans/2026-11-26-curation.md` are built. Export is implemented and unit-tested, and the review page is open in the user's browser for picking. Everything below is the state needed to resume without re-deriving context.

**Done**
- Thumbnails: 1,942 photos → 160px JPEGs in `work/thumbs/`
- Features: `work/features.json` (dHash, HSV histogram, laplacian, brightness, saturation)
- Episode clustering (GPS + time): 265 stacks → posing split → **306 stacks** (252 non-posing + 54 `<place>-posing` sub-stacks), 279 posing photos in 54 sub-stacks, 69 solo stacks
- Ranking: every stack has a `suggestion` (sharpness/exposure/saturation)
- Labels: every stack has a scene-word label (`mosque`, `rocks`, `cafe`, `balloon`, …) — stored in `stacks.json` and preserved in `original_labels.json`
- Review page: `work/review.html`, multi-select, copy-picks button

**Done (Task 5)**
- `validate_picks` + `export` in `work/curate.py`. Export writes `work/output/<num>-<label>.jpg` (`<num>` from 1000, one per pick; ARW/HEIC via sips, JPG copied) and copies every unpicked original to `work/not-chosen/`. Both dirs regenerate on each run.
- 15 tests passing (`work/tests/test_curate.py`).

**Done since (2026-12-02)**
- `faces`: 🥹 1–5 on the 553 photos with a central subject (Haar smile, weak; see README).
- `bursts`: 27 `<scene>-burst` stacks (74 photos). Stack ids renumbered to 332 stacks.
- `name`: stacks labeled `<place>-<scene>` from offline GPS lookup (`reverse_geocoder`; 303 of 332 stacks have GPS, the rest inherit from neighbours in time).
- Review page: select all / clear / clear all, copy selected thumbnails, sharpness ✨ 1–5.

**Not done**
- **User's picks** — `work/picks.json` does not exist yet. Export has not been run on real data.
- **Sideways photos:** some source photos have no EXIF orientation tag and show rotated; Haar misses those faces. Needs a look at the source metadata before fixing.

## How to resume

1. Run `work/.venv/bin/python work/curate.py serve`, then open `http://127.0.0.1:8765/review.html`. Pick one (or more) thumbnail per stack — clicking toggles multi-select; double-click opens the original. Suggested picks are marked `suggested`.
2. Click **Copy picks JSON**. Paste into `work/picks.json` (overwrite if exists). Format: `{"<stack_id>": ["<photo stem>", ...]}`.
3. Run `work/.venv/bin/python work/curate.py export`.
4. Verify: output count == picked count; not-chosen count == 1,942 − picked; spot-check a converted ARW/HEIC renders.
5. Commit the code and docs on `master`. Then the whole-branch review (fresh-context), then `finishing-a-development-branch`.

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
- Commits: see `git log`. Everything in `work/` except `original_labels.json`, `people.json`, `posing.json`, `tests/`, and the design/plan files is gitignored (thumbs, features, stacks, review, picks, output, not-chosen, venv, model).
- Ledger: `.superpowers/sdd/2026-11-26-curation/progress.md` (gitignored) — has the rulings; treat the last entry as current state.
