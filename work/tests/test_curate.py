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


def test_posing_split_removes_posing_photos(tmp_path, monkeypatch):
    import json
    from datetime import datetime
    import curate

    monkeypatch.setattr(curate, "WORK", tmp_path)
    monkeypatch.setattr(curate, "find_photos", lambda: [tmp_path / "a", tmp_path / "b", tmp_path / "c"])
    monkeypatch.setattr(curate, "_creation", lambda p: datetime(2026, 10, 19, 10, 0))
    monkeypatch.setattr(curate, "_gps", lambda p: (38.0, 34.0))

    (tmp_path / "posing.json").write_text(json.dumps(["a", "b"]))
    (tmp_path / "stacks.json").write_text(json.dumps([
        {"id": 0, "label": "x", "photos": ["a", "c"], "suggestion": None},
        {"id": 1, "label": "y", "photos": ["b"], "suggestion": None},
    ]))
    curate.posing_cmd()
    stacks = json.loads((tmp_path / "stacks.json").read_text())
    labels = {s["label"] for s in stacks}
    pos = next(s for s in stacks if s["label"].endswith("-posing"))
    assert sorted(pos["photos"]) == ["a", "b"]
    assert "y" not in labels  # emptied stack dropped
    assert stacks[0]["photos"] == ["c"]


def test_bursts_groups_close_similar_shots_only():
    from curate import find_bursts
    t0 = datetime(2026, 10, 19, 10, 0, 0)
    items = [
        ("a", t0, 0b1010),
        ("b", t0 + timedelta(seconds=1), 0b1010),                        # burst with a
        ("c", t0 + timedelta(seconds=2), (1 << 40) - 1),                 # same time, different scene: breaks run
        ("d", t0 + timedelta(seconds=20), 0b1010),                       # too far in time
        ("e", t0 + timedelta(seconds=21), 0b1010),
        ("f", t0 + timedelta(seconds=22), 0b1010),
    ]
    assert find_bursts(items) == [["a", "b"], ["d", "e", "f"]]


def test_main_subject_rules():
    from curate import main_subject
    w = h = 1000
    big_centre = (450, 400, 200, 200)     # 20% wide, centred
    assert main_subject([big_centre], w, h)[0] == big_centre
    assert main_subject([(450, 400, 50, 50)], w, h)[0] is None           # 5% wide: background person
    assert main_subject([(50, 400, 200, 200)], w, h)[0] is None          # big but at the edge
    assert main_subject([big_centre, (100, 100, 200, 200), (700, 700, 200, 200)], w, h)[0] is None  # crowd
    assert main_subject([(450, 400, 200, 200), (100, 100, 180, 180)], w, h)[0] is None  # 1.1x: similar people, no main
    big_two = (450, 400, 240, 240)
    assert main_subject([big_two, (100, 100, 120, 120)], w, h)[0] == big_two  # 2x: clear main


def test_quality_levels_ascend_with_sharpness_and_saturation():
    from curate import quality_levels
    names = list("abcde")
    feats = {n: {"laplacian": i, "saturation": i / 4, "brightness": 0.5} for i, n in enumerate(names)}
    assert [quality_levels(names, feats)[n] for n in names] == [1, 2, 3, 4, 5]


def test_fill_places_inherits_from_neighbours_in_time():
    from curate import fill_places
    assert fill_places([None, "A", None, "B", None]) == ["A", "A", "A", "B", "B"]
    assert fill_places([None, None]) == [None, None]


def test_slug_is_ascii_and_dashed():
    from curate import slug
    assert slug("Göreme") == "goreme"
    assert slug("Eminoenue") == "eminoenue"
    assert slug("Sao Paulo") == "sao-paulo"


def test_smile_level_no_smile_is_zero():
    from curate import smile_level
    import numpy as np

    class NoSmile:
        def detectMultiScale(self, *a, **k):
            return []

    class Smile:
        def detectMultiScale(self, roi, scale, min_neighbors, **k):
            return [] if min_neighbors > 10 else [(0, 0, 1, 1)]  # matches only at loose thresholds

    roi = np.zeros((10, 40), dtype=np.uint8)
    assert smile_level(roi, 40, NoSmile()) == 0
    assert smile_level(roi, 40, Smile()) == 3


def test_export_rejects_unknown_stack_id():
    from curate import validate_picks
    with pytest.raises(ValueError, match="unknown stack"):
        validate_picks({"999": ["a"]}, [{"id": 1, "photos": ["a"]}])


def test_export_rejects_photo_not_in_stack():
    from curate import validate_picks
    with pytest.raises(ValueError, match="unknown photo"):
        validate_picks({"1": ["z"]}, [{"id": 1, "photos": ["a"]}])


def test_export_rejects_duplicate_pick():
    from curate import validate_picks
    with pytest.raises(ValueError, match="duplicate"):
        validate_picks({"1": ["a"], "2": ["a"]}, [{"id": 1, "photos": ["a"]}, {"id": 2, "photos": ["a"]}])


def test_export_numbers_picks_and_copies_rest(tmp_path, monkeypatch):
    import json
    import curate

    src = tmp_path / "src"
    src.mkdir()
    for name in ["a", "b", "c"]:
        (src / f"{name}.JPG").write_bytes(name.encode())  # JPG path: plain copy, no sips
    monkeypatch.setattr(curate, "WORK", tmp_path / "work")
    (tmp_path / "work").mkdir()
    monkeypatch.setattr(curate, "find_photos", lambda: sorted(src.iterdir()))
    (tmp_path / "work" / "stacks.json").write_text(json.dumps([
        {"id": 0, "label": "mosque", "photos": ["a", "b"], "suggestion": None},
        {"id": 1, "label": "", "photos": ["c"], "suggestion": None},
    ]))
    (tmp_path / "work" / "picks.json").write_text(json.dumps({"0": ["a", "b"]}))

    curate.export_cmd()

    out = sorted(p.name for p in (tmp_path / "work" / "output").glob("*.jpg"))
    assert out == ["1000-mosque.jpg", "1001-mosque.jpg"]
    assert sorted(p.name for p in (tmp_path / "work" / "not-chosen").glob("*.JPG")) == ["c.JPG"]


def test_rank_levels_worst_tenth_is_zero():
    from curate import rank_levels
    lv = rank_levels(list(range(100)))
    assert [lv[i] for i in (0, 9, 10, 99)] == [0, 0, 1, 5]
    assert sorted(set(lv.values())) == [0, 1, 2, 3, 4, 5]


def test_suggest_many_one_per_group_extra_for_big_group():
    from curate import suggest_many
    # a0..a11 look alike (hash 0), b0 is different (all bits set)
    scores = {f"a{i}": i for i in range(12)} | {"b0": 0.1}
    hashes = {f"a{i}": 0 for i in range(12)} | {"b0": (1 << 64) - 1}
    assert suggest_many(scores, hashes) == ["a11", "a10", "b0"]  # ceil(12/10)=2 from the big group, 1 from b0


def test_review_page_cells_carry_stack_ids_and_suggested_start_picked(tmp_path, monkeypatch):
    import json
    import re
    import curate

    feat = {"laplacian": 1.0, "brightness": 0.5, "saturation": 0.5, "hash": 0}
    monkeypatch.setattr(curate, "WORK", tmp_path)
    monkeypatch.setattr(curate, "find_photos", lambda: [])
    (tmp_path / "features.json").write_text(json.dumps({n: feat for n in "abcd"}))
    (tmp_path / "times.json").write_text(json.dumps({n: None for n in "abcd"}))
    (tmp_path / "stacks.json").write_text(json.dumps([
        {"id": 0, "label": "x", "photos": ["a", "b"], "suggestion": "a", "suggestions": ["a"]},
        {"id": 1, "label": "y", "photos": ["c"], "suggestion": "c"},
        {"id": 2, "label": "z", "photos": ["d"], "suggestion": "d"},
    ]))
    curate.review_cmd()

    html = (tmp_path / "review.html").read_text()
    cells = re.findall(r'class="cell([^"]*)" data-stack="(\d+)"><img src="thumbs/(\w)\.jpg"', html)
    assert {(sid, name) for _, sid, name in cells} == {("0", "a"), ("0", "b"), ("1", "c"), ("2", "d")}
    picked = {name for cls, _, name in cells if "picked" in cls}
    assert "a" in picked and "b" not in picked
    assert picked & {"c", "d"}  # the solo section suggests at least one of the look-alike solos
    assert html.count('class="solo-group"') == 1


def test_open_only_from_own_page(tmp_path, monkeypatch):
    import socket
    import threading
    import time
    import urllib.error
    import urllib.request
    import curate

    opened = []
    monkeypatch.setattr(curate, "find_photos", lambda: [tmp_path / "a.JPG"])
    monkeypatch.setattr(curate.subprocess, "run", lambda cmd, **k: opened.append(cmd))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    threading.Thread(target=curate.serve_cmd, args=(port,), daemon=True).start()

    def status(headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/open?stem=a", headers=headers)
        for _ in range(50):
            try:
                return urllib.request.urlopen(req).status
            except urllib.error.HTTPError as e:
                return e.code
            except urllib.error.URLError:
                time.sleep(0.1)  # server not listening yet

    assert status({}) == 403
    assert status({"Sec-Fetch-Site": "cross-site"}) == 403
    assert opened == []
    assert status({"Sec-Fetch-Site": "same-origin"}) == 204
    assert len(opened) == 1


def test_source_is_remembered_and_guarded(tmp_path):
    import curate

    src, other, out = tmp_path / "src", tmp_path / "other", tmp_path / "out"
    src.mkdir(), other.mkdir()
    with pytest.raises(SystemExit):
        curate.resolve_source(None, out)
    assert curate.resolve_source(str(src), out) == src.resolve()
    assert curate.resolve_source(None, out) == src.resolve()
    with pytest.raises(SystemExit):
        curate.resolve_source(str(other), out)  # one output folder, one source
    with pytest.raises(SystemExit):
        curate.resolve_source(str(src), src / "out")  # never write into the source


def test_export_refuses_to_delete_a_folder_it_did_not_make(tmp_path, monkeypatch):
    import json
    import curate

    monkeypatch.setattr(curate, "WORK", tmp_path)
    monkeypatch.setattr(curate, "find_photos", lambda: [])
    (tmp_path / "stacks.json").write_text("[]")
    (tmp_path / "picks.json").write_text("{}")
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "holiday.jpg").write_bytes(b"mine")
    with pytest.raises(SystemExit):
        curate.export_cmd()
    assert (tmp_path / "output" / "holiday.jpg").exists()


def test_raw_wins_over_its_pair_and_other_duplicates_are_refused(tmp_path, monkeypatch):
    import curate

    monkeypatch.setattr(curate, "SRC", tmp_path)
    (tmp_path / "a.ARW").touch(), (tmp_path / "a.JPG").touch(), (tmp_path / "b.HEIC").touch()
    assert [p.name for p in curate.find_photos()] == ["a.ARW", "b.HEIC"]
    (tmp_path / "b.JPG").touch()
    with pytest.raises(SystemExit):
        curate.find_photos()


def test_labels_follow_photos_and_are_safe_for_file_names(tmp_path, monkeypatch):
    import json
    import curate

    monkeypatch.setattr(curate, "WORK", tmp_path)
    (tmp_path / "stacks.json").write_text(json.dumps([
        {"id": 0, "label": "goereme", "place": "Goereme", "scene": "", "photos": ["a", "b"]},
        {"id": 1, "label": "goereme", "place": "Goereme", "scene": "", "burst": True, "photos": ["c"]},
    ]))
    assert curate.set_label("0", "b", "../Hot Air/Balloon") == "goereme-hot-air-balloon"
    assert curate.set_label(1, "c", "rocks") == "goereme-rocks"  # burst stacks are named like any other
    for stack, stem, word in (("0", "c", "x"), ("9", "a", "x"), ("0", "a", "///")):
        with pytest.raises(ValueError):
            curate.set_label(stack, stem, word)

    labels = json.loads((tmp_path / "labels.json").read_text())
    renumbered = [{"id": 7, "label": "goereme", "place": "Goereme", "scene": "", "photos": ["b", "a"]}]
    curate.apply_labels(renumbered, labels)
    assert renumbered[0]["label"] == "goereme-hot-air-balloon"


def test_sheets_then_words_label_the_stacks(tmp_path, monkeypatch):
    import json
    import curate

    monkeypatch.setattr(curate, "WORK", tmp_path)
    monkeypatch.setattr(curate, "THUMBS", tmp_path)
    monkeypatch.setattr(curate, "review_cmd", lambda: None)
    for n in ("a", "b"):
        Image.new("RGB", (160, 160), "red").save(tmp_path / f"{n}.jpg")
    (tmp_path / "stacks.json").write_text(json.dumps([
        {"id": 0, "label": "", "photos": ["a"], "suggestion": "a"},
        {"id": 1, "label": "", "photos": ["b"], "suggestion": "b"},
    ]))
    curate.sheets_cmd()
    assert (tmp_path / "sheets" / "sheet-1.jpg").exists()
    (tmp_path / "sheets" / "words.json").write_text(json.dumps({"1": "Food"}))
    curate.label_cmd()
    assert [s["label"] for s in json.loads((tmp_path / "stacks.json").read_text())] == ["", "food"]
    (tmp_path / "sheets" / "words.json").write_text(json.dumps({"5": "x"}))
    with pytest.raises(SystemExit):
        curate.label_cmd()


def test_serve_on_a_busy_port_exits_with_a_message(monkeypatch):
    import socket
    import curate

    monkeypatch.setattr(curate, "find_photos", lambda: [])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        with pytest.raises(SystemExit, match="--port"):
            curate.serve_cmd(sock.getsockname()[1])
