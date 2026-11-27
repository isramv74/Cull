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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["thumbnails", "features", "cluster", "rank"])
    args = ap.parse_args()
    {"thumbnails": thumbnails, "features": features_cmd, "cluster": cluster_cmd, "rank": rank_cmd}[args.cmd]()


if __name__ == "__main__":
    main()
