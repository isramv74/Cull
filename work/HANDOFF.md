# Handoff — Photo Cull

**Updated:** 2026-12-13 · **Branch:** `master` · **Remote:** https://github.com/isramv74/Cull (public) · **Tests:** 34 passing

## State

The pipeline works end to end: `run` → label → `serve` → pick → `export`, plus `fixdates` for a camera with a wrong clock. It was run from scratch on a second batch of about 2,000 photos (roughly 10 minutes, excluding labelling), picks were exported, and the camera originals were corrected. Nothing is half-finished and no server is running.

Batch details (paths, counts, undo log) are in `NOTES.md` inside that batch's output folder, outside the repo.

## Start a new batch

```
work/.venv/bin/python work/curate.py run --src <photo folder> --out <new folder outside the repo>
```

Then follow `skills/photo-cull/SKILL.md` (clock check, labels, review, export) or `work/README.md`.

## Rules from the user

- Every batch starts from scratch: its own output folder, fresh labels, no comparing with earlier sets.
- Long commands get a 30-minute cap and visible progress; fix a failing command before rerunning it.
- The photo folder is read-only, except `fixdates --apply` after a yes for that folder.
- No per-project data on GitHub: no photo names, places, paths or picks in committed files.
- Push only after the user says so. Talk first when the user says "let's talk".

## Open

- **Thumbnails are stretched** to 160×160.
- **Each photo is converted twice** (thumbnail, then 1600px face copy). Making thumbnails from the copy would save time.
- **Videos and PNGs** are ignored: decide whether to show, export or keep skipping them.
- **Faces** are found in few photos (Haar cascades), so most have no expression rating.
- **Solo photos** are a separate section after the groups on the review page; offered to mix them into the timeline, no answer yet.
- **Skill** is written but not installed or tried with an agent: `ln -s <repo>/skills/photo-cull ~/.claude/skills/photo-cull`.
- **`posing`** is not part of `run` and does not renumber stacks by date.
- **Clock correction** handles whole hours and one offset per file type. Sony private data fields were not checked.
- **Not clicked in a real browser:** copy selected, double-click to open, clear all, select suggested.

## Watch out

- `<out>/datefix.jsonl` is the only record for `fixdates --undo`. Do not delete it in a cleanup.
- `export` copies every unpicked original to `<out>/not-chosen/`, which can be many GB.
- The review page saves selections in the browser per output folder; it does not read `picks.json`.
- `work/` itself still holds the first trip's data (gitignored), including hand-made labels; `work/tmp/before-rewrite.bundle` is the backup of the old git history, whose per-project commits are still reachable by ID on GitHub.
