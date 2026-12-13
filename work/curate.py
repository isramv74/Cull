#!/usr/bin/env python3
"""Photo culling pipeline: stack a folder of trip photos, review picks in the browser, export JPGs.

    curate.py run --src <photo folder> [--out <dir>]    build everything, then
    curate.py serve [--out <dir>]                       pick in the browser, then
    curate.py export [--out <dir>]                      (reads <out>/picks.json)
    curate.py fixdates [--out <dir>] [--apply|--undo]   correct a camera clock inside the originals
"""
import argparse
import bisect
import json
import os
import re
import subprocess
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

import pillow_heif
pillow_heif.register_heif_opener()

ANALYSIS_PX = 1600  # longest edge of the face-detection copies (thumbnails are too small)
MODELS = Path(__file__).parent / "models"  # OpenCV Haar cascades (BSD licence); ships with the script
PHOTO_EXTS = {".ARW", ".HEIC", ".JPG", ".JPEG"}


def configure(src, out):
    """Set the source folder (read-only) and the output folder every command writes to."""
    global SRC, WORK, THUMBS, ANALYSIS
    SRC, WORK = src, out
    THUMBS = out / "thumbs"
    ANALYSIS = out / "analysis" / str(ANALYSIS_PX)  # size in the path: changing it never reuses old copies


configure(None, Path(__file__).parent)


def resolve_source(src, out):
    """--src is given once and remembered in <out>/source.txt. One output folder belongs to one source."""
    saved = out / "source.txt"
    old = Path(saved.read_text().strip()) if saved.exists() else None
    src = Path(src).expanduser().resolve() if src else old
    if src is None:
        raise SystemExit("no source folder: pass --src <photo folder> once")
    if old and src != old:
        raise SystemExit(f"{out} already belongs to {old}: use another --out for {src}")
    if not src.is_dir():
        raise SystemExit(f"source folder not found: {src}")
    out = out.resolve()
    if out.is_relative_to(src) or src.is_relative_to(out):
        raise SystemExit("--src and --out must not contain each other: the source folder is only written by fixdates --apply")
    out.mkdir(parents=True, exist_ok=True)
    saved.write_text(str(src))
    return src


def find_photos():
    photos = sorted(p for p in SRC.iterdir() if p.suffix.upper() in PHOTO_EXTS and not p.name.startswith("."))
    raw = {p.stem for p in photos if p.suffix.upper() == ".ARW"}  # RAW+JPG/HEIC pair: the RAW wins
    photos = [p for p in photos if p.suffix.upper() == ".ARW" or p.stem not in raw]
    # shortcut: photos are keyed by file name without extension; add CR2/NEF/DNG when a camera needs them
    dupes = sorted(s for s, n in Counter(p.stem for p in photos).items() if n > 1)
    if dupes:
        raise SystemExit(f"{len(dupes)} names occur with two extensions (e.g. {dupes[0]}): keep one of each in the source")
    return photos


EXTRA_KINDS = {"videos": {".MOV", ".MP4"}, "png": {".PNG"}}  # listed at the end: not stacked, not ranked


def find_extras():
    """{kind: [paths]}. A video named like a photo is that photo's Live Photo clip and is left out."""
    taken = {p.stem for p in find_photos()}
    files = sorted(p for p in SRC.iterdir() if not p.name.startswith(".") and p.stem not in taken) if SRC else []
    out = {kind: [p for p in files if p.suffix.upper() in exts] for kind, exts in EXTRA_KINDS.items()}
    dupes = [s for s, n in Counter(p.stem for ps in out.values() for p in ps).items() if n > 1]
    if dupes:
        raise SystemExit(f"{len(dupes)} video/PNG names occur twice (e.g. {dupes[0]}): keep one of each in the source")
    return out


def extra_thumbnails():
    import cv2
    extras = find_extras()
    THUMBS.mkdir(exist_ok=True)
    for p in extras["png"]:
        if not (THUMBS / (p.stem + ".jpg")).exists():
            sips_jpeg(p, THUMBS / (p.stem + ".jpg"), "-Z", "160")
    todo = [p for p in extras["videos"] if not (THUMBS / (p.stem + ".jpg")).exists()]
    for p in progress(todo, len(todo), "video thumbnails"):
        ok, frame = cv2.VideoCapture(str(p)).read()  # first frame, already rotated
        if not ok:
            print(f"video thumbnails: cannot read {p.name}, shown blank")
            continue
        scale = 160 / max(frame.shape[:2])
        cv2.imwrite(str(THUMBS / (p.stem + ".jpg")), cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))
    print(f"extras: {len(extras['videos'])} videos, {len(extras['png'])} png")


def skipped_files():
    """{suffix: count} of files in the source that will not be used (other types, JPG/HEIC beside a RAW)."""
    used = set(find_photos()).union(*find_extras().values())
    return Counter(p.suffix.lower() for p in SRC.iterdir()
                   if p.is_file() and not p.name.startswith(".") and p not in used)


def progress(items, total, label):
    """Pass items through, printing a count every 100 and at the end so a long stage never looks stuck."""
    for i, item in enumerate(items, 1):
        yield item
        if i % 100 == 0 or i == total:
            print(f"{label} {i}/{total}", flush=True)


def sips_jpeg(src, out, *resize):
    """Convert to a temp name and rename, so a killed run never leaves a half-written image that gets skipped."""
    part = out.with_name(out.name + ".part")
    subprocess.run(["sips", "-s", "format", "jpeg", *resize, str(src), "--out", str(part)],
                   check=True, capture_output=True)
    part.replace(out)


def thumbnails():
    photos = find_photos()
    analysis_images()  # each original is converted once; thumbnails are shrunk from this copy
    THUMBS.mkdir(exist_ok=True)
    todo = [p for p in photos if not (THUMBS / (p.stem + ".jpg")).exists()]

    def one(src):
        sips_jpeg(ANALYSIS / (src.stem + ".jpg"), THUMBS / (src.stem + ".jpg"), "-Z", "160")

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(progress(ex.map(one, todo), len(todo), "thumbnails"))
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


def clock_offsets(items):
    """items: [(suffix, capture time, has GPS)]. A file type that never has GPS (a camera) is compared with
    the GPS photos (a phone). Returns {suffix: hours to add} where the camera clock is clearly off."""
    ref = sorted(t for _, t, gps in items if gps)

    def near(t):
        i = bisect.bisect(ref, t)
        return any(abs(t - r) <= timedelta(minutes=5) for r in ref[max(0, i - 1):i + 1])

    out = {}
    # shortcut: one offset per file type, in whole hours; key by camera model if two cameras ever share a type
    for ext in {e for e, _, _ in items} - {e for e, _, gps in items if gps}:
        shots = [t for e, t, _ in items if e == ext]
        matches = {h: sum(near(t + timedelta(hours=h)) for t in shots) for h in sorted(range(-23, 24), key=abs)}
        best = max(matches, key=matches.get)
        if best and matches[best] >= max(10, len(shots) / 2, 2 * matches[0]):
            out[ext] = best
    return out


def episodes_cmd():
    photos = find_photos()
    paths = {p.stem: p for p in photos}
    clock_file = WORK / "clock.json"
    clock_file.unlink(missing_ok=True)  # so the first read is as the cameras recorded it
    times = capture_times(list(paths), paths)
    gps = {p.stem: _gps(p) for p in photos}
    offsets = clock_offsets([(p.suffix.lower(), times[p.stem], gps[p.stem][0] is not None)
                             for p in photos if times[p.stem]])
    if offsets:
        clock_file.write_text(json.dumps(offsets))
        times = capture_times(list(paths), paths)
        for ext, hours in offsets.items():
            print(f"clock: {ext} times differ from the GPS photos, adding {hours:+d} h")
    items = []
    for p in photos:
        if times[p.stem] is None:
            print(f"skip (no creation): {p.name}")
            continue
        items.append((p.stem, times[p.stem], *gps[p.stem]))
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


SIMILAR = 0.4    # dHash distance: photos linked at or below this look alike (single linkage)
PER_GROUP = 10   # one suggestion per look-alike group, plus one more per 10 photos in it


def suggest_many(scores, hashes):
    """scores {name: score}, hashes {name: dHash}. Groups look-alike photos, takes the top
    ceil(size/PER_GROUP) of each group. Returns names, best first."""
    groups = []
    for n in scores:
        linked = [g for g in groups if any(hash_distance(hashes[n], hashes[m]) <= SIMILAR for m in g)]
        for g in linked:
            groups.remove(g)
        groups.append([n] + [m for g in linked for m in g])
    picks = [m for g in groups for m in sorted(g, key=scores.get, reverse=True)[:-(-len(g) // PER_GROUP)]]
    return sorted(picks, key=scores.get, reverse=True)


def rank_cmd():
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
        stack["suggestions"] = suggest_many(scores, {n: features[n]["hash"] for n in stack["photos"]})
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    for stack in stacks:
        print(f"stack {stack['id']}: {len(stack['suggestions'])} suggested of {len(stack['photos'])} photos")


def rank_levels(ordered):
    """0-5 from names sorted worst to best: the worst 10% get 0 (no emoji), the rest are quintiles 1-5."""
    cut = len(ordered) // 10
    return {n: 0 if i < cut else 1 + min(4, (i - cut) * 5 // (len(ordered) - cut)) for i, n in enumerate(ordered)}


def quality_levels(names, features):
    """Overall technical rating 0-5 per photo: the rank weights (sharpness, exposure, saturation)
    applied across the whole library, then quintiles. Technical only: it can't judge content or composition."""
    scores = dict(score_stack([{**features[n], "name": n} for n in names]))  # same formula as the suggestions
    by_score = sorted(names, key=lambda n: scores[n])
    return rank_levels(by_score)


HTML_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__ — photo review</title>
<style>
  body { background: #141414; color: #eee; font-family: -apple-system, sans-serif; margin: 0; padding: 76px 260px 20px 20px; }
  h1 { font-size: 1.4em; }
  .bar { position: fixed; top: 0; left: 0; right: 0; padding: 12px; text-align: right; background: #141414; z-index: 10; }
  button { background: #2d6a4f; color: #fff; border: 0; border-radius: 6px; padding: 10px 16px; font-size: 1em; cursor: pointer; }
  button:hover { background: #40916c; }
  section { scroll-margin-top: 70px; margin: 28px 0; padding: 16px; background: #1e1e1e; border-radius: 10px; }
  h2 { font-size: 1.05em; margin: 0 0 12px; color: #ffd166; }
  #nav { position: fixed; top: 70px; right: 0; bottom: 0; width: 236px; overflow-y: auto; padding: 4px 8px; background: #1a1a1a; }
  #nav .place { color: #ffd166; font-size: 0.75em; font-weight: bold; text-transform: uppercase; margin: 12px 6px 4px; }
  #nav img { width: 44px; height: 44px; object-fit: cover; border-radius: 4px; flex: none; }
  #nav span { flex: 1; overflow-wrap: anywhere; }
  #nav small { display: block; color: #aaa; }
  #nav button.current { background: #2d6a4f; }
  #nav button.current small { color: #fff; }
  #nav button { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; background: none; padding: 5px 6px; font-size: 0.8em; }
  #nav button:hover { background: #2d6a4f; }
  .grid { display: flex; flex-wrap: wrap; gap: 10px; }
  .cell { position: relative; cursor: pointer; border-radius: 6px; overflow: hidden; border: 2px solid transparent; }
  .cell img { width: 160px; height: 160px; object-fit: contain; display: block; }
  .cell.suggest { border-color: #457b9d; }
  .cell.picked { border-color: #ffd166; box-shadow: 0 0 0 3px #ffd166; }
  .badge { position: absolute; top: 4px; left: 4px; background: #457b9d; color: #fff; font-size: 0.65em; padding: 2px 6px; border-radius: 4px; }
  .sel-all, .sel-sug, .clr, .ren { font-size: 0.6em; padding: 4px 10px; margin-left: 6px; vertical-align: middle; }
  .cell .ren { display: block; width: 156px; margin: 2px; font-size: 0.65em; background: #333; }
  .clr { background: #6c757d; }
  .clr:hover { background: #868e96; }
  .stars { position: absolute; top: 4px; right: 4px; background: rgba(0,0,0,0.6); font-size: 0.7em; padding: 1px 4px; border-radius: 4px; letter-spacing: -2px; }
  .face { position: absolute; top: 28px; right: 4px; background: rgba(0,0,0,0.6); font-size: 0.7em; padding: 1px 4px; border-radius: 4px; }
  .rate { position: absolute; top: 52px; right: 4px; background: rgba(0,0,0,0.6); font-size: 0.7em; padding: 1px 4px; border-radius: 4px; letter-spacing: -2px; }
  .name { font-size: 0.7em; color: #aaa; margin-top: 4px; word-break: break-all; width: 160px; }
  #toast { position: fixed; top: 70px; left: 50%; transform: translateX(-50%); background: #2d6a4f; color: #fff; font-size: 1.2em; font-weight: bold; padding: 16px 28px; border-radius: 10px; box-shadow: 0 4px 20px #000a; opacity: 0; transition: opacity .3s; z-index: 20; pointer-events: none; }
  #toast.err { background: #c1121f; }
</style>
</head>
<body>
<h1>__TITLE__ — pick from each stack</h1>
<p>Click thumbnails to pick them (multi-select per stack — pick more than one if a stack is off). Suggested photos (the best of each look-alike group, a few more in big groups) are marked <b>suggested</b> and start selected; click to deselect. Then click "Copy picks JSON" and paste it into <code>__PICKS__</code>.</p>
<div class="bar"><select id="sort" style="margin-right:8px;padding:9px;font-size:1em">
  <option value="time:asc">Chronological (first photo)</option>
  <option value="count:desc">Most photos first</option>
  <option value="label:asc">Label A–Z</option>
  <option value="sharp:desc">Sharpest suggestion first</option>
  <option value="sharp:asc">Softest suggestion first</option>
</select><b id="total" style="margin-right:12px"></b><button id="selsug">Select suggested</button> <button id="clearall" style="background:#9d4edd">Clear all</button> <button id="copysel">Copy selected thumbnails (0)</button> <button id="copy">Copy picks JSON</button></div>
<div id="toast">Copied!</div>
<nav id="nav" aria-label="Stacks"></nav>
"""

HTML_FOOT = """<script>
document.querySelectorAll('.cell').forEach(cell => {
  cell.addEventListener('click', e => {
    if (e.detail === 2) {  // second click of a double-click: open original, don't toggle
      fetch('/open?stem=' + encodeURIComponent(cell.querySelector('img').dataset.name), {mode: 'no-cors'});
      return;
    }
    cell.classList.toggle('picked');
  });
});
document.getElementById('sort').addEventListener('change', e => {
  const [key, dir] = e.target.value.split(':');
  ['normal', 'solo'].forEach(id => {
    const box = document.getElementById(id);
    const secs = [...box.children];
    secs.sort((a, b) => {
      const x = a.dataset[key], y = b.dataset[key];
      const c = key === 'count' || key === 'sharp' ? Number(x) - Number(y) : String(x).localeCompare(String(y));
      return dir === 'desc' ? -c : c;
    });
    secs.forEach(s => box.appendChild(s));
  });
  renderNav();
});
function toast(msg, isErr) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.toggle('err', !!isErr);
  t.style.opacity = 1;
  clearTimeout(t.timer);
  t.timer = setTimeout(() => t.style.opacity = 0, 3500);
}
const KEY = 'cull-picks:__KEY__';  // selections survive reloads: saved by stem, so they also survive regenerating the page
function updateSelCount() {
  localStorage.setItem(KEY, JSON.stringify([...document.querySelectorAll('.cell.picked img')].map(i => i.dataset.name)));
  let total = 0;
  document.querySelectorAll('section').forEach(sec => {
    const n = sec.querySelectorAll('.cell.picked').length;
    total += n;
    sec.querySelector('.cnt').textContent = `· ${n} selected`;
    sec.navBtn.querySelector('small').textContent = `${n}/${sec.querySelectorAll('.cell').length}`;
  });
  document.getElementById('total').textContent = `Selected: ${total} of ${document.querySelectorAll('.cell').length}`;
  document.getElementById('copysel').textContent = `Copy selected thumbnails (${document.querySelectorAll('.cell.picked').length})`;
}
document.querySelectorAll('.cell').forEach(c => c.addEventListener('click', updateSelCount));
history.scrollRestoration = 'manual';  // a refresh starts at the top of the page
scrollTo(0, 0);
document.querySelectorAll('section').forEach(sec => {
  const btn = sec.navBtn = document.createElement('button');
  const img = document.createElement('img');
  img.src = `thumbs/${encodeURIComponent(sec.dataset.thumb)}.jpg`;
  img.alt = '';
  img.loading = 'lazy';
  const text = document.createElement('span');
  text.append(sec.dataset.stack ? `${sec.dataset.stack} - ${sec.dataset.label}` : sec.dataset.label || 'Solo photos', document.createElement('small'));
  btn.append(img, text);
  btn.addEventListener('click', () => sec.scrollIntoView());
});
let current;
function markCurrent() {  // the last section whose top has passed under the top bar
  const secs = [...document.querySelectorAll('section')];
  const sec = secs.filter(s => s.getBoundingClientRect().top <= 90).pop() || secs[0];
  if (!sec || sec.navBtn === current) return;
  current?.classList.remove('current');
  current?.removeAttribute('aria-current');
  current = sec.navBtn;
  current.classList.add('current');
  current.setAttribute('aria-current', 'true');
  current.scrollIntoView({block: 'nearest'});
}
function renderNav() {
  const chronological = document.getElementById('sort').value === 'time:asc';  // place headers only make sense in time order
  let place;
  const items = [];
  document.querySelectorAll('section').forEach(sec => {
    if (chronological && sec.dataset.place && sec.dataset.place !== place) {
      place = sec.dataset.place;
      const head = document.createElement('div');
      head.className = 'place';
      head.textContent = place;
      items.push(head);
    }
    items.push(sec.navBtn);
  });
  document.getElementById('nav').replaceChildren(...items);
  markCurrent();
}
document.getElementById('sort').value = 'time:asc';  // the page is generated in this order
addEventListener('scroll', () => requestAnimationFrame(markCurrent), {passive: true});
renderNav();
const saved = JSON.parse(localStorage.getItem(KEY) || 'null');  // null = first visit: keep the suggested defaults
if (saved) {
  const keep = new Set(saved);
  document.querySelectorAll('.cell').forEach(c => c.classList.toggle('picked', keep.has(c.querySelector('img').dataset.name)));
}
updateSelCount();
document.querySelectorAll('.sel-all').forEach(btn => btn.addEventListener('click', () => {
  btn.closest('section').querySelectorAll('.cell').forEach(c => c.classList.add('picked'));
  updateSelCount();
}));
document.querySelectorAll('.sel-sug').forEach(btn => btn.addEventListener('click', () => {
  btn.closest('section').querySelectorAll('.cell.suggest').forEach(c => c.classList.add('picked'));
  updateSelCount();
}));
document.getElementById('selsug').addEventListener('click', () => {
  document.querySelectorAll('.cell.suggest').forEach(c => c.classList.add('picked'));
  updateSelCount();
});
document.querySelectorAll('.clr').forEach(btn => btn.addEventListener('click', () => {
  btn.closest('section').querySelectorAll('.cell').forEach(c => c.classList.remove('picked'));
  updateSelCount();
}));
document.querySelectorAll('.ren').forEach(btn => btn.addEventListener('click', e => {
  e.stopPropagation();  // inside a solo cell: do not toggle the photo
  const word = prompt('Scene word for this stack (used in export file names):', btn.dataset.word);
  if (!word) return;
  const cell = btn.closest('.cell'), sec = btn.closest('section');
  const stack = (cell || sec).dataset.stack;
  fetch('/rename', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({stack, stem: btn.dataset.stem, word})})
    .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(j => {
      btn.dataset.word = word;
      if (cell) btn.textContent = j.label;
      else {
        sec.querySelector('.lbl').textContent = j.label;
        sec.dataset.label = j.label;
        sec.navBtn.querySelector('span').firstChild.textContent = `${stack} - ${j.label}`;
      }
      toast(`Renamed to ${j.label}`);
    })
    .catch(() => toast('Rename failed: reload the page, served by curate.py serve', true));
}));
document.getElementById('clearall').addEventListener('click', () => {
  if (!confirm('Clear all selections?')) return;
  document.querySelectorAll('.cell.picked').forEach(c => c.classList.remove('picked'));
  updateSelCount();
});
document.getElementById('copysel').addEventListener('click', () => {
  const stems = [...document.querySelectorAll('.cell.picked img')].map(img => img.dataset.name);
  if (!stems.length) return toast('Nothing selected');
  fetch('/copy-selected', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({stems})})
    .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(j => toast(`Copied ${j.copied} thumbnails to ${j.dir}`))
    .catch(() => toast('Open the page via curate.py serve (http://127.0.0.1:8765/review.html)'));
});
document.getElementById('copy').addEventListener('click', () => {
  const picks = {};
  document.querySelectorAll('.cell.picked').forEach(c => {  // cells carry their stack id (solo photos share one section)
    (picks[c.dataset.stack] = picks[c.dataset.stack] || []).push(c.querySelector('img').dataset.name);
  });
  const n = Object.values(picks).reduce((a, v) => a + v.length, 0);
  const btn = document.getElementById('copy');
  navigator.clipboard.writeText(JSON.stringify(picks, null, 2)).then(() => {
    toast(`✓ Copied ${n} picks from ${Object.keys(picks).length} stacks`);
    btn.textContent = '✓ Copied!';
    setTimeout(() => btn.textContent = 'Copy picks JSON', 2000);
  }).catch(() => toast('Copy failed: clipboard blocked', true));
});
</script>
</body>
</html>
"""


def review_cmd():
    from html import escape
    from concurrent.futures import ThreadPoolExecutor
    stacks = json.loads((WORK / "stacks.json").read_text())
    features = json.loads((WORK / "features.json").read_text())
    faces = json.loads((WORK / "faces.json").read_text()) if (WORK / "faces.json").exists() else {}
    paths = {p.stem: p for p in find_photos()}
    names = sorted({n for s in stacks for n in s["photos"]})
    times = capture_times(names, paths)

    def stack_time(stack):
        ts = [times[n] for n in stack["photos"] if times[n]]
        return min(ts).isoformat() if ts else "9999"

    solo = [s for s in stacks if len(s["photos"]) == 1]
    normal = [s for s in stacks if len(s["photos"]) > 1]
    for group in (normal, solo):
        group.sort(key=stack_time)  # initial order matches the page's default sort

    # sharpness 0-5 ✨: worst 10% of Laplacian variance = 0 (too blurry), then quintiles
    by_sharp = sorted(names, key=lambda n: features[n]["laplacian"])
    sharp_level = rank_levels(by_sharp)
    quality = quality_levels(names, features)  # 📸 1-5 overall technical rating, every photo

    def cell(name, sug, stack_id, extra=""):
        suggest = " suggest picked" if sug else ""  # suggested photos start selected
        badge = '<span class="badge">suggested</span>' if sug else ""
        lvl = sharp_level[name]
        stars = f'<span class="stars" title="sharpness {lvl}/5">{"✨" * lvl}</span>'
        face = faces.get(name, {})
        if face.get("central"):  # 🥹 only for photos with a central subject
            ex = face["expr"]
            stars += f'<span class="face" title="expression {ex}/5 ({face["faces"]} central face)">{"🥹" * ex}</span>'
        q = quality[name]
        stars += f'<span class="rate" title="technical rating {q}/5">{"📸" * q}</span>'
        return (f'<div class="cell{suggest}" data-stack="{stack_id}"><img src="thumbs/{escape(name)}.jpg" data-name="{escape(name)}">'
                f'{badge}{stars}<div class="name">{escape(name)}</div>{extra}</div>')

    def section(stack):
        suggested = stack.get("suggestions", [stack["suggestion"]])
        cells = [cell(n, n in suggested, stack["id"]) for n in stack["photos"]]
        sharp = features[stack["suggestion"]]["laplacian"] if stack["suggestion"] else 0
        data = (f'data-stack="{stack["id"]}" data-time="{stack_time(stack)}" '
                f'data-count="{len(stack["photos"])}" data-label="{escape(stack["label"])}" data-sharp="{sharp}" '
                f'data-place="{escape(stack.get("place") or "")}" data-thumb="{escape(stack["suggestion"] or stack["photos"][0])}"')
        return (f'<section {data}><h2>{stack["id"]} - <span class="lbl">{escape(stack["label"])}</span> ({len(stack["photos"])}) <span class="cnt"></span>'
                f' <button class="ren" data-stem="{escape(stack["photos"][0])}" data-word="{escape(stack.get("scene") or stack["label"])}">Rename</button>'
                f' <button class="sel-all">Select all</button> <button class="sel-sug">Select suggested</button> <button class="clr">Clear</button></h2><div class="grid">{"".join(cells)}</div></section>')

    def solo_section(solos):
        """All one-photo stacks in one grid (chronological); suggestions come from suggest_many across them."""
        feats = [{**features[st["photos"][0]], "name": st["photos"][0]} for st in solos]
        scores = dict(score_stack(feats))
        suggested = set(suggest_many(scores, {n: features[n]["hash"] for n in scores}))
        def rename(st):
            word = escape(st.get("scene") or st["label"])
            return (f'<button class="ren lbl" data-stem="{escape(st["photos"][0])}" data-word="{word}" '
                    f'title="Rename">{escape(st["label"]) or "name it"}</button>')
        cells = [cell(st["photos"][0], st["photos"][0] in suggested, st["id"], rename(st)) for st in solos]
        thumb = next((n for n in scores if n in suggested), next(iter(scores)))
        return (f'<section class="solo-group" data-thumb="{escape(thumb)}"><h2 style="color:#aaa">Solo photos ({len(solos)}) — no similar photos, grouped together <span class="cnt"></span>'
                f' <button class="sel-all">Select all</button> <button class="sel-sug">Select suggested</button> <button class="clr">Clear</button></h2>'
                f'<div class="grid">{"".join(cells)}</div></section>')

    def extra_section(kind, files):
        title = {"videos": "Videos", "png": "PNG images"}[kind]
        mark = '<span class="badge">video</span>' if kind == "videos" else ""
        cells = [f'<div class="cell" data-stack="{kind}"><img src="thumbs/{escape(p.stem)}.jpg" data-name="{escape(p.stem)}">'
                 f'{mark}<div class="name">{escape(p.name)}</div></div>' for p in files]
        return (f'<section data-label="{title}" data-thumb="{escape(files[0].stem)}"><h2 style="color:#aaa">{title} ({len(files)}) <span class="cnt"></span>'
                f' <button class="sel-all">Select all</button> <button class="clr">Clear</button></h2><div class="grid">{"".join(cells)}</div></section>')

    body = ['<div id="normal">', *(section(s) for s in normal), '</div>']
    if solo:
        body.append(f'<div id="solo">{solo_section(solo)}</div>')
    body += [extra_section(kind, files) for kind, files in find_extras().items() if files]
    title = escape(SRC.name if SRC else "Photos")
    head = HTML_HEAD.replace("__TITLE__", title).replace("__PICKS__", escape(str(WORK / "picks.json")))
    key = json.dumps(str(WORK.resolve()))[1:-1].replace("'", "\\'").replace("<", "\\u003c")
    (WORK / "review.html").write_text(head + "\n".join(body) + HTML_FOOT.replace("__KEY__", key))
    print(f"review: {len(stacks)} stacks ({len(normal)} normal, {len(solo)} solo), sorted chronologically")


def posing_cmd():
    posing = set(json.loads((WORK / "posing.json").read_text()))
    stacks = json.loads((WORK / "stacks.json").read_text())
    paths = {p.stem: p for p in find_photos()}

    new_stacks = []
    posing_items = []  # (name, dt, lat, lon, original_label)
    for stack in stacks:
        kept = []
        for name in stack["photos"]:
            if name in posing:
                p = paths[name]
                dt = capture_times([name], paths)[name]
                lat, lon = _gps(p)
                posing_items.append((name, dt, lat, lon, stack["label"]))
            else:
                kept.append(name)
        if kept:
            new_stacks.append({"id": 0, "label": stack["label"], "photos": kept, "suggestion": None})

    posing_items.sort(key=lambda x: x[1])
    eps = episode_stacks([(n, dt, lat, lon) for n, dt, lat, lon, _ in posing_items],
                        gap_minutes=15, radius_m=100)
    for eps_photos in eps:
        names = [n for n, _, _, _ in eps_photos]
        orig = [next(o for n, _, _, _, o in posing_items if n == name) for name in names]
        label = Counter(orig).most_common(1)[0][0] + "-posing"
        new_stacks.append({"id": 0, "label": label, "photos": names, "suggestion": None})

    for i, st in enumerate(new_stacks):
        st["id"] = i
    (WORK / "stacks.json").write_text(json.dumps(new_stacks, indent=2))
    posing_n = sum(len(s["photos"]) for s in new_stacks if s["label"].endswith("-posing"))
    print(f"stacks: {len(new_stacks)} ({posing_n} posing photos in {sum(1 for s in new_stacks if s['label'].endswith('-posing'))} posing stacks)")


def validate_picks(picks, stacks):
    """picks: {"<stack id>": ["<photo stem>", ...]}; stacks: stacks.json list. Raises ValueError on any mismatch."""
    by_id = {str(s["id"]): set(s["photos"]) for s in stacks}
    seen = set()
    for sid, names in picks.items():
        if sid not in by_id:
            raise ValueError(f"unknown stack id {sid}")
        if not isinstance(names, list):
            raise ValueError(f"picks for stack {sid} must be a list")
        for name in names:
            if name not in by_id[sid]:
                raise ValueError(f"unknown photo {name} in stack {sid}")
            if name in seen:
                raise ValueError(f"duplicate pick {name}")
            seen.add(name)


def export_cmd():
    import shutil
    picks = json.loads((WORK / "picks.json").read_text())
    stacks = json.loads((WORK / "stacks.json").read_text())
    extras = find_extras()
    stacks = stacks + [{"id": kind, "label": kind, "photos": [p.stem for p in files]} for kind, files in extras.items()]
    validate_picks(picks, stacks)
    paths = {p.stem: p for p in find_photos() + [p for files in extras.values() for p in files]}
    by_id = {str(s["id"]): s for s in stacks}

    out_dir, not_dir = WORK / "output", WORK / "not-chosen"
    marker = ".cull-generated"
    for d in (out_dir, not_dir):  # check both before deleting either
        if d.exists() and any(d.iterdir()) and not (d / marker).exists():
            raise SystemExit(f"{d} was not created by export: move it away, it would be deleted")
    for d in (out_dir, not_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        (d / marker).touch()

    num = 1000
    picked = set()
    for sid in sorted(picks, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s)):  # extras last
        label = (by_id[sid]["label"] or f"stack{sid}").replace(" ", "-")
        for name in picks[sid]:
            src = paths[name]
            copy = sid in extras  # videos and PNGs keep their format
            dst = out_dir / f"{num}-{label}{src.suffix.lower() if copy else '.jpg'}"
            if copy or src.suffix.upper() in (".JPG", ".JPEG"):
                shutil.copyfile(src, dst)
            else:
                subprocess.run(["sips", "-s", "format", "jpeg", str(src), "--out", str(dst)],
                               check=True, capture_output=True)
            picked.add(name)
            num += 1

    for stem, src in paths.items():
        if stem not in picked:
            shutil.copy2(src, not_dir / src.name)
    not_chosen = len(paths) - len(picked)
    print(f"export: {len(picked)} exported to {out_dir}, {not_chosen} copied to {not_dir}, {len(paths)} total")


SMILE_LEVELS = ((5, 22), (4, 15), (3, 10), (2, 5), (1, 3))  # (level, Haar minNeighbors): stricter match = bigger smile


def smile_level(mouth_roi, fw, smile):
    """0 = no smile found (no emoji); 1-5 = faint to strong smile. Haar smile is weak: this grades detector confidence, not emotion."""
    for level, min_neighbors in SMILE_LEVELS:
        if len(smile.detectMultiScale(mouth_roi, 1.7, min_neighbors, minSize=(max(12, fw // 4),) * 2)):
            return level
    return 0


def analysis_images():
    ANALYSIS.mkdir(parents=True, exist_ok=True)
    todo = [p for p in find_photos() if not (ANALYSIS / (p.stem + ".jpg")).exists()]

    def one(src):  # sips -Z: longest edge, aspect kept
        sips_jpeg(src, ANALYSIS / (src.stem + ".jpg"), "-Z", str(ANALYSIS_PX))

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(progress(ex.map(one, todo), len(todo), "face images"))


MIN_FACE_WIDTH = 0.12  # a face must be >= 12% of image width to count (background people are smaller)
MAX_FACES = 2          # more qualifying faces than this is a crowd, not a clear subject
MAIN_RATIO = 1.5       # with two faces, the main one must be 1.5x the width of the other


def main_subject(boxes, w, h):
    """boxes: detector output [(x, y, fw, fh)]. Returns (main face box or None, qualifying face count).
    A main subject is one face, centred, and clearly bigger than anyone else in the frame."""
    big = sorted((b for b in boxes if b[2] / w >= MIN_FACE_WIDTH), key=lambda b: b[2], reverse=True)
    if not big or len(big) > MAX_FACES:
        return None, len(big)
    if len(big) == 2 and big[0][2] < MAIN_RATIO * big[1][2]:
        return None, len(big)  # two similar people: no single main subject
    x, y, fw, fh = big[0]
    cx, cy = (x + fw / 2) / w, (y + fh / 2) / h
    if 0.2 <= cx <= 0.8 and 0.15 <= cy <= 0.85:
        return big[0], len(big)
    return None, len(big)


def faces_cmd():
    import cv2
    analysis_images()
    load = lambda f: cv2.CascadeClassifier(str(MODELS / f))
    face, smile = load("haarcascade_frontalface_default.xml"), load("haarcascade_smile.xml")
    out = {}
    images = sorted(ANALYSIS.glob("*.jpg"))
    for img in progress(images, len(images), "faces"):
        gray = cv2.equalizeHist(cv2.imread(str(img), cv2.IMREAD_GRAYSCALE))
        h, w = gray.shape
        boxes = face.detectMultiScale(gray, 1.1, 5, minSize=(int(w * 0.04),) * 2)
        main, n_big = main_subject([tuple(map(int, b)) for b in boxes], w, h)
        expr = 0
        if main:
            x, y, fw, fh = main
            expr = smile_level(gray[y + fh // 2:y + fh, x:x + fw], fw, smile)
        out[img.stem] = {"central": main is not None, "faces": n_big, "expr": expr}
    (WORK / "faces.json").write_text(json.dumps(out))
    n = sum(1 for v in out.values() if v["central"])
    print(f"faces: {n} photos with a central subject of {len(out)}")


def capture_times(names, paths):
    """Capture time per photo (datetime or None), cached in work/times.json: sips is slow."""
    cache_file = WORK / "times.json"
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    missing = [n for n in names if n not in cache]
    if missing:
        with ThreadPoolExecutor(max_workers=8) as ex:
            found = ex.map(lambda n: _creation(paths[n]), missing)
            for n, dt in zip(missing, progress(found, len(missing), "capture times")):
                cache[n] = dt.isoformat() if dt else None
        cache_file.write_text(json.dumps(cache))
    clock = read_json(WORK / "clock.json", {})  # hours a camera clock is off, found when stacking
    return {n: datetime.fromisoformat(cache[n]) + timedelta(hours=clock.get(paths[n].suffix.lower(), 0))
            if cache[n] else None for n in names}


def find_bursts(items, gap_s=3, max_dist=0.25):
    """items: [(name, datetime, dhash)] sorted by time. Runs of >=2 shots taken within gap_s
    of each other that look alike (dHash distance <= max_dist). Returns lists of names."""
    runs, cur = [], []
    for item in items:
        if cur and (item[1] - cur[-1][1]).total_seconds() <= gap_s and hash_distance(item[2], cur[-1][2]) <= max_dist:
            cur.append(item)
            continue
        if len(cur) >= 2:
            runs.append([n for n, _, _ in cur])
        cur = [item]
    if len(cur) >= 2:
        runs.append([n for n, _, _ in cur])
    return runs


def bursts_cmd():
    """Moves bursts of central-subject photos (not posing) into their own stacks, flagged "burst" (not in the name)."""
    stacks = json.loads((WORK / "stacks.json").read_text())
    features = json.loads((WORK / "features.json").read_text())
    faces = json.loads((WORK / "faces.json").read_text())
    paths = {p.stem: p for p in find_photos()}
    names = sorted({n for s in stacks for n in s["photos"]})
    times = capture_times(names, paths)

    out, bursts = [], []
    for s in stacks:
        if s.get("burst") or s["label"].endswith("-posing") or len(s["photos"]) < 2:  # re-runs leave these alone
            out.append(s)
            continue
        items = sorted(((n, times[n], features[n]["hash"]) for n in s["photos"]
                        if faces.get(n, {}).get("central") and times[n]), key=lambda x: x[1])
        runs = find_bursts(items)
        in_run = {n for r in runs for n in r}
        rest = [n for n in s["photos"] if n not in in_run]
        if rest:
            out.append({**s, "photos": rest, "suggestion": None})
        for r in runs:
            scene = s.get("scene", s["label"])
            bursts.append({"label": s["label"], "scene": scene, "place": s.get("place"), "burst": True,
                           "photos": r, "suggestion": None})
    # number by date taken, so bursts sit in place on the page, the sheets and in export names
    ordered = sorted(out + bursts, key=lambda s: min((times[n] for n in s["photos"] if times[n]), default=datetime.max))
    for i, st in enumerate(ordered):
        st["id"] = i
    (WORK / "stacks.json").write_text(json.dumps(ordered, indent=2))
    print(f"bursts: {len(bursts)} burst stacks ({sum(len(b['photos']) for b in bursts)} photos) from {len(stacks)} stacks")
    rank_cmd()  # suggestions for changed stacks


def fill_places(places):
    """Stacks with no GPS inherit the nearest place in time: forward fill, then backward for leading gaps."""
    out = list(places)
    last = None
    for i, p in enumerate(out):
        if p: last = p
        elif last: out[i] = last
    nxt = None
    for i in range(len(out) - 1, -1, -1):
        if out[i]: nxt = out[i]
        elif nxt: out[i] = nxt
    return out


def slug(text):
    import unicodedata
    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")


def listed_places(photos, listed):
    """Most common name among a stack's photos, or None. listed: {file name: place}."""
    hits = Counter(listed[f] for f in photos if f in listed)
    return hits.most_common(1)[0][0] if hits else None


def name_cmd():
    """Labels stacks '<place>-<scene>'. Place = <source>/locations.json ([{"file", "location"}]) if present,
    else the nearest populated place (offline GeoNames data, nothing sent anywhere)."""
    import reverse_geocoder as rg
    stacks = json.loads((WORK / "stacks.json").read_text())
    paths = {p.stem: p for p in find_photos()}
    names = sorted({n for s in stacks for n in s["photos"]})
    times = capture_times(names, paths)
    gps_file = WORK / "gps.json"
    gps = json.loads(gps_file.read_text()) if gps_file.exists() else {}
    missing = [n for n in names if n not in gps]
    with ThreadPoolExecutor(max_workers=8) as ex:
        for n, (lat, lon) in zip(missing, ex.map(lambda n: _gps(paths[n]), missing)):
            gps[n] = [lat, lon] if lat is not None else None
    gps_file.write_text(json.dumps(gps))

    def stack_time(s):
        ts = [times[n] for n in s["photos"] if times[n]]
        return min(ts) if ts else datetime.max
    order = sorted(stacks, key=stack_time)
    coords = [next((gps[n] for n in s["photos"] if gps.get(n)), None) for s in order]
    found = [tuple(c) for c in coords if c]
    hits = iter(rg.search(found, mode=1) if found else [])
    raw = [next(hits)["name"] if c else None for c in coords]
    listed = {e["file"]: e["location"] for e in read_json(SRC / "locations.json", []) if e.get("location")}
    if listed:  # its names replace the town names altogether; unlisted stacks take the neighbour's
        raw = [listed_places([paths[n].name for n in s["photos"]], listed) for s in order]
    for s, place in zip(order, fill_places(raw)):
        s["scene"] = s.get("scene", s["label"])
        s["place"] = place
        s["label"] = "-".join(x for x in (slug(place or ""), s["scene"]) if x)
    apply_labels(stacks, read_json(WORK / "labels.json", {}))
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    print(f"name: {sum(1 for p in raw if p)} of {len(stacks)} stacks have {'a listed location' if listed else 'GPS'}; "
          f"{len({s['place'] for s in stacks if s['place']})} places")


def merge_solos(stacks, times, max_gap=timedelta(minutes=15)):
    """Move each one-photo stack into the group at the same place that is nearest in time, if within max_gap.
    Bursts and posing stacks take none. Targets are chosen among the original groups, so merges never chain.
    Returns (stacks numbered by date, moved photo stems)."""
    groups = [(s, [times[n] for n in s["photos"] if times[n]]) for s in stacks
              if len(s["photos"]) > 1 and not s.get("burst") and not s["label"].endswith("posing")]
    moved, out = [], []
    for s in stacks:
        t = times[s["photos"][0]] if len(s["photos"]) == 1 else None
        near = [(min(abs(t - x) for x in ts), i) for i, (g, ts) in enumerate(groups)
                if t and ts and g.get("place") == s.get("place")]
        if near and min(near)[0] <= max_gap:
            target = groups[min(near)[1]][0]
            target["photos"] = sorted(target["photos"] + s["photos"], key=lambda n: times[n] or datetime.max)
            moved += s["photos"]
        else:
            out.append(s)
    out.sort(key=lambda s: min((times[n] for n in s["photos"] if times[n]), default=datetime.max))
    for i, s in enumerate(out):
        s["id"] = i
    return out, moved


def merge_cmd():
    stacks = read_json(WORK / "stacks.json", [])
    paths = {p.stem: p for p in find_photos()}
    times = capture_times(sorted({n for s in stacks for n in s["photos"]}), paths)
    stacks, moved = merge_solos(stacks, times)
    labels = read_json(WORK / "labels.json", {})
    for n in moved:  # else a moved photo's scene word would rename its new group
        labels.pop(n, None)
    if labels:
        (WORK / "labels.json").write_text(json.dumps(labels, indent=2))
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    print(f"merge: {len(moved)} solo photos moved into groups, {len(stacks)} stacks")
    rank_cmd()  # suggestions for changed stacks


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def apply_labels(stacks, labels):
    """labels {photo stem: scene word}. A label follows its photo, so renumbering stacks does not move it.
    Updates scene and label of every stack holding a labelled photo; the -posing marker is kept."""
    for st in stacks:
        word = next((labels[n] for n in st["photos"] if n in labels), None)
        if not word:
            continue
        old = st.get("scene") or st["label"]
        if old.endswith("posing") and not word.endswith("posing"):
            word = f"{word}-posing"
        st["scene"] = word
        st["label"] = "-".join(x for x in (slug(st.get("place") or ""), word) if x)


def set_label(stack_id, stem, word):
    """Rename one stack. stem must be in it (a stale page must not rename the wrong stack). Returns the new label."""
    stacks = read_json(WORK / "stacks.json", [])
    st = next((x for x in stacks if str(x["id"]) == str(stack_id) and stem in x["photos"]), None)
    word = slug(str(word))[:40].strip("-")  # it ends up in file names
    if st is None or not word:
        raise ValueError("unknown stack or empty label")
    labels = read_json(WORK / "labels.json", {})
    for n in st["photos"]:
        labels.pop(n, None)
    labels[st["photos"][0]] = word
    apply_labels(stacks, labels)
    (WORK / "labels.json").write_text(json.dumps(labels, indent=2))
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    return st["label"]


SHEET_COLS, SHEET_ROWS, SHEET_CELL = 6, 6, 200


def sheets_cmd():
    """Contact sheets for labelling: one numbered thumbnail (the suggestion) per stack, in <out>/sheets/."""
    stacks = read_json(WORK / "stacks.json", [])
    out = WORK / "sheets"
    out.mkdir(exist_ok=True)
    for old in out.glob("sheet-*.jpg"):
        old.unlink()
    (out / "words.json").unlink(missing_ok=True)  # words belong to the previous numbering
    per = SHEET_COLS * SHEET_ROWS
    index, font = {}, ImageFont.load_default(size=22)
    for page, start in enumerate(range(0, len(stacks), per), 1):
        sheet = Image.new("RGB", (SHEET_COLS * SHEET_CELL, SHEET_ROWS * SHEET_CELL), "black")
        draw = ImageDraw.Draw(sheet)
        for i, st in enumerate(stacks[start:start + per]):
            stem = st.get("suggestion") or st["photos"][0]
            x, y = i % SHEET_COLS * SHEET_CELL, i // SHEET_COLS * SHEET_CELL
            thumb = ImageOps.exif_transpose(Image.open(THUMBS / f"{stem}.jpg"))  # sips keeps the rotation as a tag
            sheet.paste(ImageOps.pad(thumb.convert("RGB"), (SHEET_CELL - 4,) * 2), (x + 2, y + 2))
            draw.rectangle((x + 2, y + 2, x + 66, y + 30), fill="black")
            draw.text((x + 6, y + 4), str(st["id"]), fill="yellow", font=font)
            index[str(st["id"])] = stem
        sheet.save(out / f"sheet-{page}.jpg", quality=85)
    (out / "index.json").write_text(json.dumps(index))
    print(f"sheets: {len(index)} stacks in {out}. Write {out / 'words.json'} as "
          '{"<number>": "<scene word>"}, then run: curate.py label')


def label_cmd():
    """Applies <out>/sheets/words.json (numbers from the contact sheets) to the stacks."""
    words = read_json(WORK / "sheets" / "words.json", None)
    if words is None:
        raise SystemExit(f"no {WORK / 'sheets' / 'words.json'}: run sheets first and write the words")
    index = read_json(WORK / "sheets" / "index.json", {})
    unknown = sorted(set(words) - set(index))
    if unknown:
        raise SystemExit(f"words.json has numbers that are on no sheet: {', '.join(unknown[:10])}")
    labels = read_json(WORK / "labels.json", {})
    labels.update({index[k]: slug(str(v)) for k, v in words.items() if slug(str(v))})
    stacks = read_json(WORK / "stacks.json", [])
    apply_labels(stacks, labels)
    (WORK / "labels.json").write_text(json.dumps(labels, indent=2))
    (WORK / "stacks.json").write_text(json.dumps(stacks, indent=2))
    print(f"label: {len(words)} words applied, {len(index) - len(words)} stacks without a new word")
    review_cmd()


def serve_cmd(port=8765):
    """Localhost only: serves work/, opens an original in the default app (GET /open?stem=...),
    and copies selected thumbnails into work/selected/ (POST /copy-selected)."""
    import shutil
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    photos = {p.stem: p for p in find_photos() + [p for files in find_extras().values() for p in files]}
    rename_lock = threading.Lock()
    origin = f"http://127.0.0.1:{port}"  # only our own page may POST (other sites' pages can't write files)

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            if url.path != "/open":
                return super().do_GET()
            if self.headers.get("Sec-Fetch-Site") != "same-origin":  # else any website could pop photos open
                return self.send_error(403)
            stem = parse_qs(url.query).get("stem", [""])[0]
            if stem not in photos:
                return self.send_error(404)
            subprocess.run(["open", str(photos[stem])], check=False)  # read-only: never writes to the source
            self.send_response(204)
            self.end_headers()

        def do_POST(self):
            path = urlparse(self.path).path
            if path not in ("/copy-selected", "/rename"):
                return self.send_error(404)
            if self.headers.get("Origin") != origin:
                return self.send_error(403)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                return self.send_error(400)
            if path == "/rename":
                try:
                    with rename_lock:
                        label = set_label(body.get("stack"), body.get("stem"), body.get("word", ""))
                        review_cmd()  # so a reload shows the new name
                except ValueError:
                    return self.send_error(409)
                return self.reply({"label": label})
            stems = [s for s in body.get("stems", []) if s in photos]  # fixed destination, validated names only
            dst = WORK / "selected"
            dst.mkdir(exist_ok=True)
            for s in stems:
                shutil.copy2(WORK / "thumbs" / f"{s}.jpg", dst / f"{s}.jpg")
            self.reply({"copied": len(stems), "dir": str(dst)})

        def reply(self, obj):
            data = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(WORK)))
    except OSError as e:
        raise SystemExit(f"cannot serve on port {port} ({e.strerror}): pick another with --port; "
                         "a page already there may belong to another run")
    print(f"serving {origin}/review.html (ctrl-c to stop)", flush=True)
    server.serve_forever()


DATE_FMT = "%Y:%m:%d %H:%M:%S"


def phone_zones(photos):
    """[(capture time, UTC offset such as '+03:00')] from the GPS photos, to correct a camera's zone tag too."""
    out = []
    for p in photos:
        try:
            exif = Image.open(p).getexif()
            tags = exif.get_ifd(0x8769)
            if exif.get_ifd(0x8825) and tags.get(36881):
                out.append((datetime.strptime(tags[36867], DATE_FMT), tags[36881]))
        except Exception:
            continue  # unreadable by Pillow (RAW): not a phone photo
    return out


def patch_file(path, edits):
    """edits: [(position, old, new)] of equal length. All old values are checked before anything is written."""
    st = path.stat()
    with path.open("r+b") as f:
        for pos, old, new in edits:
            f.seek(pos)
            if f.read(len(old)) != old.encode() or len(new) != len(old):
                raise SystemExit(f"{path.name} does not hold the expected value at byte {pos}: nothing changed in it")
        for pos, old, new in edits:
            f.seek(pos)
            f.write(new.encode())
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def set_created(path, epoch):
    """Set the file's Created date (what Finder sorts by). Python has no call for it; SetFile ships with Xcode tools."""
    subprocess.run(["SetFile", "-d", datetime.fromtimestamp(epoch).strftime("%m/%d/%Y %H:%M:%S"), str(path)],
                   check=True, capture_output=True)


def taken_epoch(taken, zones):
    """(epoch, UTC offset or None) for a local capture time, using the zone of the nearest phone photo."""
    if not zones:
        return taken.timestamp(), None
    zone = min(zones, key=lambda z: abs(z[0] - taken))[1]
    return datetime.strptime(taken.strftime(DATE_FMT) + zone, DATE_FMT + "%z").timestamp(), zone


def fixdates_cmd(apply=False, undo=False):
    """The one command that writes into the source folder: corrects the dates inside camera originals by the
    offset `run` found. Without --apply it only shows the plan. Every change is logged in <out>/datefix.jsonl."""
    log = WORK / "datefix.jsonl"
    logged = {}
    for line in log.read_text().splitlines() if log.exists() else []:
        entry = json.loads(line)
        logged.setdefault(entry["file"], {}).update(entry)
    if undo:
        for name, entry in logged.items():
            path = SRC / name
            data = path.read_bytes()
            done = [(pos, new, old) for pos, old, new in entry.get("edits", []) if data[pos:pos + len(new)] == new.encode()]
            patch_file(path, done)  # only what was really written (a stopped run may have logged more)
            if "created" in entry:
                set_created(path, entry["created"][0])
        log.unlink(missing_ok=True)
        (WORK / "times.json").unlink(missing_ok=True)
        print(f"fixdates: restored {len(logged)} files")
        return
    offsets = read_json(WORK / "clock.json", {})
    photos = find_photos()
    todo = [p for p in photos if p.suffix.lower() in offsets and p.name not in logged]
    dates_only = [p for p in photos if p.name in logged and "created" not in logged[p.name]]
    if not todo and not dates_only:
        print("fixdates: nothing to fix (no clock offset found by run, or already fixed)")
        return
    zones = sorted(phone_zones(photos))

    def record(entry):  # written before the file is touched, so it can always be undone
        with log.open("a") as f:
            f.write(json.dumps(entry) + "\n")

    changed = 0
    for p in progress(todo, len(todo), "fixdates"):
        taken = _creation(p)
        if taken is None:
            continue
        right = taken + timedelta(hours=offsets[p.suffix.lower()])
        old, new = taken.strftime(DATE_FMT), right.strftime(DATE_FMT)
        data = p.read_bytes()
        edits = [(m.start(), old, new) for m in re.finditer(re.escape(old.encode()), data)]
        if not edits:
            print(f"fixdates: date not found inside {p.name}, left alone")
            continue
        epoch, zone = taken_epoch(right, zones)
        if zone:
            edits += [(m.start(), m[1].decode(), zone) for m in re.finditer(rb"([+-][01]\d:[0-5]\d)\x00", data[:65536])
                      if m[1].decode() != zone]
        if not changed:
            print(f"example: {p.name} {old} -> {new}" + (f", zone {zone}" if zone else ""))
        changed += 1
        if apply:
            record({"file": p.name, "edits": edits, "created": [p.stat().st_birthtime, epoch]})
            patch_file(p, edits)
            set_created(p, epoch)  # after patch_file: restoring an older modified time would pull Created back
    dated = 0
    for p in progress(dates_only, len(dates_only), "created dates"):
        taken = _creation(p)
        if taken is None:
            continue
        epoch = taken_epoch(taken, zones)[0]
        dated += 1
        if apply:
            record({"file": p.name, "created": [p.stat().st_birthtime, epoch]})
            set_created(p, epoch)
    if apply:
        if changed:  # cached times and the offset describe the old files; keeping them would shift the dates twice
            for name in ("clock.json", "times.json"):
                (WORK / name).unlink(missing_ok=True)
        print(f"fixdates: {changed} files changed, {dated} more Created dates set, log in {log}")
    else:
        print(f"fixdates: {changed} files would change and {dated} more would get a new Created date in {SRC}. "
              "Run again with --apply to do it.")


def run_cmd():
    """Everything up to the review page. Stacks are built only once: later runs keep labels and manual edits."""
    skipped = ", ".join(f"{n} {ext or 'no extension'}" for ext, n in skipped_files().most_common())
    print(f"source: {len(find_photos())} photos to use; skipped: {skipped or 'nothing'}", flush=True)
    thumbnails()
    extra_thumbnails()
    features_cmd()
    stacks_file = WORK / "stacks.json"
    if stacks_file.exists():
        print("run: keeping the existing stacks (delete stacks.json to rebuild them)")
        faces_cmd()
    else:
        try:
            episodes_cmd()
            faces_cmd()
            bursts_cmd()  # also ranks
            name_cmd()
            merge_cmd()  # needs the place names
        except BaseException:
            stacks_file.unlink(missing_ok=True)  # half-built stacks would be kept by the next run
            raise
    stacked = {n for st in json.loads(stacks_file.read_text()) for n in st["photos"]}
    left_out = sum(p.stem not in stacked for p in find_photos())
    if left_out:
        print(f"warning: {left_out} photos are in no stack (no capture time, or added since the stacks were built)")
    review_cmd()
    sheets_cmd()
    print(f"next: label the sheets (optional), then curate.py serve --out {WORK}")


COMMANDS = {"run": run_cmd, "thumbnails": thumbnails, "extras": extra_thumbnails, "features": features_cmd, "episodes": episodes_cmd,
            "rank": rank_cmd, "review": review_cmd, "posing": posing_cmd, "faces": faces_cmd,
            "bursts": bursts_cmd, "fixdates": fixdates_cmd, "name": name_cmd, "merge": merge_cmd, "sheets": sheets_cmd, "label": label_cmd, "export": export_cmd, "serve": serve_cmd}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=list(COMMANDS))
    ap.add_argument("--src", help="photo folder (remembered in <out>/source.txt)")
    ap.add_argument("--out", type=Path, default=Path(__file__).parent, help="where everything is written (default: next to the script)")
    ap.add_argument("--port", type=int, default=8765, help="port for serve (default: 8765)")
    ap.add_argument("--apply", action="store_true", help="fixdates: change the original files")
    ap.add_argument("--undo", action="store_true", help="fixdates: put the original dates back")
    args = ap.parse_args()
    out = args.out.expanduser().resolve()
    configure(resolve_source(args.src, out), out)
    if args.cmd == "serve":
        serve_cmd(args.port)
    elif args.cmd == "fixdates":
        fixdates_cmd(args.apply, args.undo)
    else:
        COMMANDS[args.cmd]()


if __name__ == "__main__":
    main()
