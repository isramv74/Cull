# Cull

Cull a folder of trip photos on your Mac: it stacks similar shots, suggests the best ones,
lets you pick in a browser page, and exports your picks as JPGs.

- Stacks by capture time and GPS, splits out bursts, names places offline.
- Ratings for sharpness, exposure/colour and smiles (the smile rating is weak).
- Scene labels from contact sheets (for an AI model or you to fill in), and renaming on the page.
- Review page with stack navigation; selections survive a reload.
- Runs locally. The source folder is never written to.

## Requirements

macOS (uses `sips`), Python 3.15 (`brew install python@3.15`; the version it was run with). Photos: ARW, HEIC, JPG.

## Use

Run from the repo root.

```sh
python3 -m venv work/.venv && work/.venv/bin/pip install -r work/requirements.txt
work/.venv/bin/python work/curate.py run --src <photo folder> --out <dir>
work/.venv/bin/python work/curate.py serve --out <dir>    # open http://127.0.0.1:8765/review.html (--port N if busy)
# optional labels: fill <dir>/sheets/words.json, then: work/.venv/bin/python work/curate.py label --out <dir>
# click "Copy picks JSON", save it as <dir>/picks.json
work/.venv/bin/python work/curate.py export --out <dir>   # <dir>/output and <dir>/not-chosen
```

Details are in [work/README.md](work/README.md). Using an AI agent: see [skills/photo-cull/SKILL.md](skills/photo-cull/SKILL.md).

## License

[MIT](LICENSE). Provided as is, with no warranty and no liability.
The Haar cascade files in `work/models/` come from OpenCV and keep their own licenses,
stated at the top of each file.
