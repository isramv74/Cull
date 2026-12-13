# Handoff — Photo Cull

**Updated:** 2026-12-13 · **Branch:** `master` · **Remote:** https://github.com/isramv74/Cull (public) · **Tests:** 37 passing

## State

The pipeline works end to end: `run` → label → `serve` → pick → `export`, plus `fixdates` for a camera with a wrong clock. Decisions, all built in:

- Place names come from `locations.json` in the photo folder when it is there.
- Solo photos join a group at the same place within 15 minutes.
- Videos and PNGs are listed at the end of the review page; videos show length, place and time.
- Thumbnails keep their shape. No burst grouping or posing step.
- 🥹 marks photos where every face found is smiling with eyes open (Apple Core Image). Mark only; suggestions ignore faces. Chosen over MediaPipe by the user's own check.
- `export` copies original files, never converts; the copy button can run it. Page messages stay until dismissed.
- The undo log of an applied date fix can live in `.metadata/` inside the photo folder; copy it into an output folder to use `--undo`.

## Start a new batch

```
work/.venv/bin/python work/curate.py run --src <photo folder> --out <new folder outside the repo>
```

Then follow `skills/photo-cull/SKILL.md` (clock check, labels, review, export) or `work/README.md`.

## Rules from the user

- Anything about one photo project (notes, picks, undo log) goes in `.metadata/` inside its photo folder, not in this repo.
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
