# Cull

Cull a folder of trip photos on your Mac: it stacks similar shots, suggests the best ones,
lets you pick in a browser page, and copies your picked originals into one folder.

- Stacks by capture time and GPS; a solo photo joins a nearby group at the same place.
- Place names from `locations.json` in the photo folder, or looked up offline from GPS.
- Ratings for sharpness and exposure/colour, and 🥹 when everyone found in a photo is smiling with eyes open (Apple Core Image).
- Suggestions: the best 🥹 shot of each different look, plus one more per 8 photos; near-identical shots are skipped (Apple Vision).
- Scene labels from contact sheets (for an AI model or you to fill in), and renaming on the page.
- Review page with stack navigation; selections survive a reload, and you can export from the page.
- Videos and PNGs are listed at the end; videos show their length, place and time.
- Export copies the original files, unconverted: picks in `output/`, the rest in `not-chosen/`.
- Can fix the dates of a camera with a wrong clock (`fixdates`, only when you ask for it).
- Runs locally. The source folder is never written to, except by `fixdates --apply`.

## Requirements

macOS (uses `sips`), Python 3.15 (`brew install python@3.15`; the version it was run with). Photos: ARW, HEIC, JPG. Videos (MOV, MP4) and PNGs are optional extras.

## Use

Run from the repo root.

```sh
python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt
work/.venv/bin/python work/curate.py run --src <photo folder> --out <dir>
work/.venv/bin/python work/curate.py serve --out <dir>    # open http://127.0.0.1:8765/review.html (--port N if busy)
# optional labels: fill <dir>/sheets/words.json, then: work/.venv/bin/python work/curate.py label --out <dir>
# click "Copy picks JSON" and confirm to export, or save it as <dir>/picks.json and run:
work/.venv/bin/python work/curate.py export --out <dir>   # <dir>/output and <dir>/not-chosen
```

Details are in [work/README.md](work/README.md). Using an AI agent: see [skills/photo-cull/SKILL.md](skills/photo-cull/SKILL.md).

## License

[MIT](LICENSE). Provided as is, with no warranty and no liability.