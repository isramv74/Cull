#!/usr/bin/env python3
"""Turkey photobook curation pipeline."""
import argparse
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

import pillow_heif
pillow_heif.register_heif_opener()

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


def dhash(img):
    g = img.convert("L").resize((9, 8))
    arr = np.array(g, dtype=float)
    bits = 0
    for y in range(8):
        for x in range(8):
            if arr[y, x + 1] > arr[y, x]:
                bits |= 1 << (y * 8 + x)
    return bits


def hash_distance(a, b):
    return bin(a ^ b).count("1") / 64


def features_for(img):
    rgb = np.array(img.convert("RGB"), dtype=float)
    gray = np.array(img.convert("L"), dtype=float)
    hsv = np.array(img.convert("HSV"), dtype=float)
    p = np.pad(gray, 1, mode="edge")
    lap = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * p[1:-1, 1:-1]
    h = hsv[..., 0] / 255
    s_ = hsv[..., 1] / 255
    v = hsv[..., 2] / 255
    hi = np.minimum((h * 6).astype(int), 5)
    si = np.minimum((s_ * 3).astype(int), 2)
    vi = np.minimum((v * 2).astype(int), 1)
    hist = np.bincount((hi * 6 + si * 2 + vi).ravel(), minlength=36).astype(float)
    hist /= hist.sum()
    return {
        "hash": dhash(img),
        "hist": hist.tolist(),
        "rgb": (rgb.reshape(-1, 3).mean(axis=0) / 255).tolist(),
        "laplacian": float(lap.var()),
        "brightness": float(gray.mean() / 255),
        "saturation": float(s_.mean()),
    }


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    dphi = np.radians(lat2 - lat1)
    dl = np.radians(lon2 - lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dl / 2) ** 2
    return float(2 * r * np.arcsin(np.sqrt(a)))


def episode_stacks(items, gap_minutes=15, radius_m=100):
    """items: [(name, dt, lat, lon)] sorted by time."""
    stacks = []
    current = []
    for name, dt, lat, lon in items:
        if current:
            start_name, start_dt, start_lat, start_lon = current[0]
            gap_ok = (dt - current[-1][1]).total_seconds() <= gap_minutes * 60
            if lat is not None and start_lat is not None:
                dist_ok = haversine_m(start_lat, start_lon, lat, lon) <= radius_m
            else:
                dist_ok = True
            if gap_ok and dist_ok:
                current.append((name, dt, lat, lon))
                continue
        if current:
            stacks.append(current)
        current = [(name, dt, lat, lon)]
    if current:
        stacks.append(current)
    return stacks


def features_cmd():
    import json
    out = {}
    for thumb in sorted(THUMBS.glob("*.jpg")):
        img = Image.open(thumb)
        out[thumb.stem] = features_for(img)
    (WORK / "features.json").write_text(json.dumps(out))
    print(f"features: {len(out)}")


def _gps(p):
    try:
        img = Image.open(p)
        exif = img.getexif()
        ifd = exif.get_ifd(0x8825)
        if not ifd:
            return None, None
        lat_d, lat_m, lat_s = ifd[2]
        lon_d, lon_m, lon_s = ifd[4]
        lat = float(lat_d) + float(lat_m) / 60 + float(lat_s) / 3600
        lon = float(lon_d) + float(lon_m) / 60 + float(lon_s) / 3600
        if ifd.get(1) == "S":
            lat = -lat
        if ifd.get(3) == "W":
            lon = -lon
        return lat, lon
    except Exception:
        return None, None


def _creation(p):
    out = subprocess.run(["sips", "-g", "creation", str(p)], capture_output=True, text=True).stdout
    m = re.search(r"creation:\s*(\d{4}:\d{2}:\d{2}) (\d{2}:\d{2}:\d{2})", out)
    return datetime.strptime(m.group(1) + " " + m.group(2), "%Y:%m:%d %H:%M:%S") if m else None


def episodes_cmd():
    import json
    photos = find_photos()
    items = []
    for p in photos:
        dt = _creation(p)
        if dt is None:
            print(f"skip (no creation): {p.name}")
            continue
        lat, lon = _gps(p)
        items.append((p.stem, dt, lat, lon))
    items.sort(key=lambda x: x[1])
    stacks = episode_stacks(items, gap_minutes=15, radius_m=100)
    out = []
    for i, stack in enumerate(stacks):
        out.append({"id": i, "label": "", "photos": [n for n, _, _, _ in stack], "suggestion": None})
    (WORK / "stacks.json").write_text(json.dumps(out, indent=2))
    solo = sum(1 for s in out if len(s["photos"]) == 1)
    print(f"stacks: {len(out)} ({solo} solo)")


def score_stack(feats):
    sharp = [f["laplacian"] for f in feats]
    sat = [f["saturation"] for f in feats]
    smin, smax = min(sharp), max(sharp)
    satmin, satmax = min(sat), max(sat)
    out = []
    for f in feats:
        sh = (f["laplacian"] - smin) / (smax - smin) if smax > smin else 1.0
        exposure = 1 - min(1, abs(f["brightness"] - 0.5) * 2)
        st = (f["saturation"] - satmin) / (satmax - satmin) if satmax > satmin else 1.0
        out.append((f["name"], 0.5 * sh + 0.3 * exposure + 0.2 * st))
    return out


def rank_cmd():
    import json
    features = json.loads((WORK / "features.json").read_text())
    stacks = json.loads((WORK / "stacks.json").read_text())
    for stack in stacks:
        feats = []
        for name in stack["photos"]:
            f = dict(features[name])
            f["name"] = name
            feats.append(f)
        scores = dict(score_stack(feats))
        best = max(feats, key=lambda f: (scores[f["name"]], f["laplacian"]))
        stack["suggestion"] = best["name"]
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    for stack in stacks:
        print(f"stack {stack['id']}: {stack['suggestion']} ({len(stack['photos'])} photos)")


HTML_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Turkey Photo Review</title>
<style>
  body { background: #141414; color: #eee; font-family: -apple-system, sans-serif; margin: 0; padding: 20px; }
  h1 { font-size: 1.4em; }
  .bar { position: fixed; top: 12px; right: 12px; z-index: 10; }
  button { background: #2d6a4f; color: #fff; border: 0; border-radius: 6px; padding: 10px 16px; font-size: 1em; cursor: pointer; }
  button:hover { background: #40916c; }
  section { margin: 28px 0; padding: 16px; background: #1e1e1e; border-radius: 10px; }
  h2 { font-size: 1.05em; margin: 0 0 12px; color: #ffd166; }
  .grid { display: flex; flex-wrap: wrap; gap: 10px; }
  .cell { position: relative; cursor: pointer; border-radius: 6px; overflow: hidden; border: 2px solid transparent; }
  .cell img { width: 160px; height: 160px; object-fit: cover; display: block; }
  .cell.suggest { border-color: #457b9d; }
  .cell.picked { border-color: #ffd166; box-shadow: 0 0 0 3px #ffd166; }
  .badge { position: absolute; top: 4px; left: 4px; background: #457b9d; color: #fff; font-size: 0.65em; padding: 2px 6px; border-radius: 4px; }
  .name { font-size: 0.7em; color: #aaa; margin-top: 4px; word-break: break-all; width: 160px; }
  #toast { position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%); background: #2d6a4f; padding: 10px 18px; border-radius: 8px; opacity: 0; transition: opacity .3s; }
</style>
</head>
<body>
<h1>Turkey Photobook — pick one per stack</h1>
<p>Click a thumbnail to pick it. The suggested pick is marked <b>suggested</b>. Then click "Copy picks JSON" and paste it into <code>work/picks.json</code>.</p>
<div class="bar"><button id="copy">Copy picks JSON</button></div>
<div id="toast">Copied!</div>
"""

HTML_FOOT = """<script>
document.querySelectorAll('.cell').forEach(cell => {
  cell.addEventListener('click', () => {
    const section = cell.closest('section');
    section.querySelectorAll('.cell').forEach(c => c.classList.remove('picked'));
    cell.classList.add('picked');
  });
});
document.getElementById('copy').addEventListener('click', () => {
  const picks = {};
  document.querySelectorAll('section[data-stack]').forEach(sec => {
    const picked = sec.querySelector('.cell.picked img');
    if (picked) picks[sec.dataset.stack] = picked.dataset.name;
  });
  navigator.clipboard.writeText(JSON.stringify(picks, null, 2)).then(() => {
    const t = document.getElementById('toast');
    t.style.opacity = 1;
    setTimeout(() => t.style.opacity = 0, 1800);
  });
});
</script>
</body>
</html>
"""


def review_cmd():
    import json
    from html import escape
    stacks = json.loads((WORK / "stacks.json").read_text())
    solo = [s for s in stacks if len(s["photos"]) == 1]
    normal = [s for s in stacks if len(s["photos"]) > 1]

    def section(stack):
        cells = []
        for name in stack["photos"]:
            suggest = " suggest" if name == stack["suggestion"] else ""
            badge = '<span class="badge">suggested</span>' if name == stack["suggestion"] else ""
            cells.append(f'<div class="cell{suggest}"><img src="thumbs/{escape(name)}.jpg" data-name="{escape(name)}">{badge}<div class="name">{escape(name)}</div></div>')
        return f'<section data-stack="{stack["id"]}"><h2>#{stack["id"]} — {escape(stack["label"])} ({len(stack["photos"])})</h2><div class="grid">{"".join(cells)}</div></section>'

    body = []
    for stack in normal:
        body.append(section(stack))
    if solo:
        body.append('<h2 style="color:#aaa">Solo (no similar photos)</h2>')
        for stack in solo:
            body.append(section(stack))
    (WORK / "review.html").write_text(HTML_HEAD + "\n".join(body) + HTML_FOOT)
    print(f"review: {len(stacks)} stacks ({len(normal)} normal, {len(solo)} solo)")


def posing_cmd():
    import json
    posing = set(json.loads((WORK / "posing.json").read_text()))
    stacks = json.loads((WORK / "stacks.json").read_text())
    new_stacks = []
    for stack in stacks:
        kept = [n for n in stack["photos"] if n not in posing]
        if kept:
            stack["photos"] = kept
            new_stacks.append(stack)
    new_stacks.sort(key=lambda st: st["id"])
    for i, st in enumerate(new_stacks):
        st["id"] = i
    posing_photos = sorted(posing)
    pos_stack = {"id": len(new_stacks), "label": "posing", "photos": posing_photos, "suggestion": None}
    new_stacks.append(pos_stack)
    (WORK / "stacks.json").write_text(json.dumps(new_stacks, indent=2))
    print(f"stacks: {len(new_stacks)} (posing stack: {len(posing_photos)} photos)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["thumbnails", "features", "episodes", "rank", "review", "posing"])
    args = ap.parse_args()
    {"thumbnails": thumbnails, "features": features_cmd, "episodes": episodes_cmd, "rank": rank_cmd, "review": review_cmd, "posing": posing_cmd}[args.cmd]()


if __name__ == "__main__":
    main()
