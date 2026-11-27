import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

from curate import dhash, hash_distance, cluster


def test_dhash_identical_images_distance_zero():
    img = Image.new("RGB", (64, 64), (120, 60, 30))
    h = dhash(img)
    assert hash_distance(h, h) == 0


def test_dhash_different_images_distance_positive():
    a = Image.new("RGB", (64, 64), (200, 200, 200))
    for x in range(32):
        for y in range(64):
            a.putpixel((x, y), (10, 10, 10))
    b = Image.new("RGB", (64, 64), (10, 10, 10))
    for x in range(64):
        for y in range(32, 64):
            b.putpixel((x, y), (200, 200, 200))
    assert hash_distance(dhash(a), dhash(b)) > 0


def synthetic_feat(group):
    if group == "a":
        hash_ = 0b1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101
        hist = [0.5, 0.5] + [0.0] * 34
    else:
        hash_ = 0b0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010_0101_1010
        hist = [0.0] * 34 + [0.5, 0.5]
    hist = np.array(hist, dtype=float)
    hist = hist / hist.sum()
    return {"hash": hash_, "hist": hist}


def test_cluster_recovers_two_synthetic_groups():
    feats = [synthetic_feat("a") for _ in range(10)] + [synthetic_feat("b") for _ in range(10)]
    stacks = cluster(feats, threshold=0.3)
    assert len(stacks) == 2


def test_score_prefers_sharper_well_exposed():
    from curate import score_stack
    feats = [
        {"name": "sharp", "laplacian": 100.0, "brightness": 0.5, "saturation": 0.5},
        {"name": "soft", "laplacian": 1.0, "brightness": 0.1, "saturation": 0.1},
    ]
    scores = dict(score_stack(feats))
    assert scores["sharp"] > scores["soft"]
