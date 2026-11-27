#!/usr/bin/env python3
"""Turkey photobook curation pipeline."""
import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SRC = Path("/Users/israel/Downloads/ToDevelop-master")
WORK = Path(__file__).parent
THUMBS = WORK / "thumbs"
PHOTO_EXTS = {".ARW", ".HEIC", ".JPG"}


def find_photos():
    return sorted(p for p in SRC.iterdir() if p.suffix.upper() in PHOTO_EXTS)


def thumbnails():
    photos = find_photos()
    THUMBS.mkdir(exist_ok=True)
    todo = [p for p in photos if not (THUMBS / (p.stem + ".jpg")).exists()]

    def one(src):
        out = THUMBS / (src.stem + ".jpg")
        subprocess.run(
            ["sips", "-s", "format", "jpeg", "-z", "160", "160",
             str(src), "--out", str(out)],
            check=True, capture_output=True,
        )

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(one, todo))
    print(f"thumbnails: {len(todo)} created, {len(photos) - len(todo)} already present, {len(photos)} total")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["thumbnails"])
    args = ap.parse_args()
    {"thumbnails": thumbnails}[args.cmd]()


if __name__ == "__main__":
    main()
