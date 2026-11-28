import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

from curate import dhash, hash_distance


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


def test_episodes_splits_on_time_gap():
    from curate import episode_stacks
    t0 = datetime(2026, 10, 19, 10, 0)
    items = [
        ("a", t0, 38.0, 34.0),
        ("b", t0 + timedelta(minutes=5), 38.0, 34.0),
        ("c", t0 + timedelta(hours=2), 38.0, 34.0),
    ]
    stacks = episode_stacks(items, gap_minutes=15, radius_m=100)
    assert len(stacks) == 2


def test_episodes_splits_on_distance():
    from curate import episode_stacks
    t0 = datetime(2026, 10, 19, 10, 0)
    items = [
        ("a", t0, 38.0, 34.0),
        ("b", t0 + timedelta(minutes=5), 41.0, 28.0),
    ]
    stacks = episode_stacks(items, gap_minutes=15, radius_m=100)
    assert len(stacks) == 2


def test_episodes_time_only_when_no_gps():
    from curate import episode_stacks
    t0 = datetime(2026, 10, 19, 10, 0)
    items = [
        ("a", t0, None, None),
        ("b", t0 + timedelta(minutes=5), None, None),
    ]
    stacks = episode_stacks(items, gap_minutes=15, radius_m=100)
    assert len(stacks) == 1


def test_score_prefers_sharper_well_exposed():
    from curate import score_stack
    feats = [
        {"name": "sharp", "laplacian": 100.0, "brightness": 0.5, "saturation": 0.5},
        {"name": "soft", "laplacian": 1.0, "brightness": 0.1, "saturation": 0.1},
    ]
    scores = dict(score_stack(feats))
    assert scores["sharp"] > scores["soft"]
