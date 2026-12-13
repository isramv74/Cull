# Handoff — Photo Cull

**Updated:** 2026-12-13 · **Branch:** `places-and-thumbnails` (pushed, not merged into `master`) · **Remote:** https://github.com/isramv74/Cull (public) · **Tests:** 36 passing

## State

The pipeline works end to end: `run` → label → `serve` → pick → `export`, plus `fixdates` for a camera with a wrong clock. Decisions, all built in:

- Place names come from `locations.json` in the photo folder when it is there.
- Solo photos join a group at the same place within 15 minutes.
- Videos and PNGs are listed at the end of the review page; videos show length, place and time.
- Thumbnails keep their shape. No face detection, burst grouping or posing step.
- `export` copies original files, never converts; the copy button can run it. Page messages stay until dismissed.
- The undo log of an applied date fix can live in `.metadata/` inside the photo folder; copy it into an output folder to use `--undo`.

The latest batch was run with all of this, picked and exported. A review server may still be running on port 8765.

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

- **Hover previews** for photos and videos were suggested, not built.
- **Skill** is written but not installed or tried with an agent: `ln -s <repo>/skills/photo-cull ~/.claude/skills/photo-cull`.
- **Clock correction** handles whole hours and one offset per file type. Sony private data fields were not checked.
- **Not clicked in a real browser:** copy selected, double-click to open, clear all, select suggested.

## Watch out

- `<out>/datefix.jsonl` is the only record for `fixdates --undo`. Do not delete it in a cleanup.
- `export` copies every unpicked original to `<out>/not-chosen/`, which can be many GB.
- The review page saves selections in the browser per output folder; it does not read `picks.json`.
- `work/` itself still holds the first trip's data (gitignored), including hand-made labels; `work/tmp/before-rewrite.bundle` is the backup of the old git history, whose per-project commits are still reachable by ID on GitHub.
