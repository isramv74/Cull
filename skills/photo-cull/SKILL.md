---
name: photo-cull
description: Use when a folder of trip or event photos (ARW, HEIC, JPG, plus videos and PNGs) needs culling, sorting into groups, picking the best shots for a photobook or album, or copying the chosen originals out, on macOS.
---

# Photo Cull

The tool is `work/curate.py` in this repo. The repo root is two folders above this file (resolve symlinks first). Run commands from there. The human picks the photos; you set up, label and export.

## Steps

1. Ask for the photo folder, and an output folder outside it.
2. Set up once: `python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt` (Python 3.15).
3. Build: `work/.venv/bin/python work/curate.py run --src <photos> --out <out>`. Minutes for thousands of photos. It does the following by itself; tell the user what applies:
   - Place names come from `locations.json` in the photo folder if it is there, else from GPS.
   - 🥹 marks photos where every face found smiles with eyes open. Suggestions: the best 🥹 shot of each different look, plus one per 8 photos. Both run on the Mac; no images are sent.
   - A solo photo joins the group at the same place nearest in time, if within 15 minutes.
   - Videos and PNGs are listed at the end of the review page, unselected. Live Photo clips are left out.
4. Camera clock: if `run` printed `clock: ... adding N h`, run `work/.venv/bin/python work/curate.py fixdates --out <out>` (plan only). Tell the user the offset, how many originals would change (dates inside the file and Finder's Created date) and the example, and ask. Only after a yes, run it again with `--apply`. Report the log, `<out>/datefix.jsonl`; `--undo` restores the files. No `clock:` line means nothing to fix.
   - Limits: only a file type with no GPS (a separate camera) is checked against the phone photos; whole hours only, one offset per file type; videos are not corrected.
   - Once applied, do not apply again for that folder, and keep `datefix.jsonl` when cleaning up: it is the only way to undo.
5. Label (optional). Say that the thumbnail sheets will be sent to the model and get a yes. Then view `<out>/sheets/sheet-*.jpg`, write `<out>/sheets/words.json` as `{"<number>": "<one scene word>"}` (check the last numbers match their pictures), and run `work/.venv/bin/python work/curate.py label --out <out>`. If you cannot see images, skip this and say so.
6. Review: start `work/.venv/bin/python work/curate.py serve --out <out> --port <port>` in the background and give the user `http://127.0.0.1:<port>/review.html`.
7. The user picks and clicks **Copy picks JSON**. The page offers to save `<out>/picks.json` and export; if they decline, they paste it to you or save it there. Never invent picks.
8. Export: `work/.venv/bin/python work/curate.py export --out <out>`. It rebuilds `<out>/output` and `<out>/not-chosen`. Both folders hold unchanged copies of the originals; picked files are renamed `<num>-<label>`. Check: output count = picked count.

## Rules

- Each batch starts from scratch: its own output folder, fresh labels, no comparing with earlier sets.
- Give long commands a 30-minute cap and show progress; fix a failing command before rerunning it.
- Never write into, move or rename anything in the photo folder. The one exception is `fixdates --apply`, after the user has said yes for that folder.
- Port busy: it may be another user's review page. Choose another port; never kill a process you did not start. A page answering on the busy port is not yours.
- Do not delete `<out>/stacks.json` or `<out>/labels.json` to "start clean" unless asked: they hold labels and renames.

Details: `work/README.md`.
