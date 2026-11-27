#!/usr/bin/env python3
"""Turkey photobook curation pipeline."""
import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from sklearn.cluster import AgglomerativeClustering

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


def _cosine(a, b):
    den = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / den) if den else 0.0


def cluster(features, threshold=0.35):
    n = len(features)
    hists = np.array([f["hist"] for f in features], dtype=float)
    norms = np.linalg.norm(hists, axis=1)
    sim = (hists @ hists.T) / np.outer(norms, norms)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            d = 0.6 * hash_distance(features[i]["hash"], features[j]["hash"]) \
                + 0.4 * (1.0 - sim[i, j])
            dist[i, j] = dist[j, i] = d
    labels = AgglomerativeClustering(
        n_clusters=None, distance_threshold=threshold,
        linkage="average", metric="precomputed",
    ).fit_predict(dist)
    stacks = {}
    for i, lab in enumerate(labels):
        stacks.setdefault(int(lab), []).append(features[i])
    return [{"id": int(k), "photos": v} for k, v in stacks.items()]


def features_cmd():
    import json
    out = {}
    for thumb in sorted(THUMBS.glob("*.jpg")):
        img = Image.open(thumb)
        out[thumb.stem] = features_for(img)
    (WORK / "features.json").write_text(json.dumps(out))
    print(f"features: {len(out)}")


def cluster_cmd():
    import json
    features = json.loads((WORK / "features.json").read_text())
    names = list(features)
    feats = []
    for name in names:
        f = dict(features[name])
        f["hist"] = np.array(f["hist"])
        f["name"] = name
        feats.append(f)
    stacks = cluster(feats, threshold=0.35)
    out = []
    for i, stack in enumerate(stacks):
        out.append({"id": i, "label": "", "photos": [f["name"] for f in stack["photos"]], "suggestion": None})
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["thumbnails", "features", "cluster", "rank", "review"])
    args = ap.parse_args()
    {"thumbnails": thumbnails, "features": features_cmd, "cluster": cluster_cmd, "rank": rank_cmd, "review": review_cmd}[args.cmd]()


if __name__ == "__main__":
    main()
