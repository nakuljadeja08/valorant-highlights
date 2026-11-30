from collections import defaultdict

import cv2
import numpy as np

from flashbacks import labels


def examples():
    out = []
    for kind in labels.KINDS:
        for p in sorted((labels.LABELS / kind).glob("*.png")):
            out.append((kind, p.stem.split("__")[0], labels.VEC[kind](cv2.imread(str(p)))))
    return out


def test_every_shipped_example_loads():
    ex = labels.load_examples()
    assert ex["agent"] and ex["weapon"] and ex["icon"]


# Examples of two different names must stay clearly apart. The nearest example
# wins, and a real crop scores ~0.96 (median) against its own name's example, so
# a pair can sit above MATCH (the "is it anything at all" bar) without
# mislabelling: Astra / Veto art (0.84) and Classic / Sheriff (0.81) are the
# closest pairs, and on 334 real rows neither pair was ever confused.
COLLIDE = 0.90


def test_examples_of_different_names_dont_collide():
    """No example of one name is nearly the same as an example of another:
    otherwise the shipped set would mislabel."""
    by_kind = defaultdict(list)
    for kind, name, vec in examples():
        by_kind[kind].append((name, vec))
    for kind, items in by_kind.items():
        for i, (a, va) in enumerate(items):
            for b, vb in items[i + 1:]:
                if a != b:
                    assert float(va @ vb) < COLLIDE, f"{kind}: {a} looks like {b}"


def test_every_agent_and_weapon_has_an_example():
    names = {k: {p.stem.split("__")[0] for p in (labels.LABELS / k).glob("*.png")}
             for k in ("agent", "weapon")}
    assert len(names["agent"]) >= 30 and {"Jett", "Neon", "Waylay", "KAYO"} <= names["agent"]
    assert len(names["weapon"]) >= 21 and {"Operator", "Outlaw", "Odin", "Melee"} <= names["weapon"]


TEAL, RED, SCENERY, WHITE = (150, 170, 90), (60, 60, 230), (225, 228, 230), (255, 255, 255)


def _row():
    return np.full((52, 800, 3), TEAL, np.uint8)


def test_weapon_is_cut_from_bright_scenery_behind_the_feed():
    """Over a bright sky the see-through row is nearly white; the weapon must
    still come out as its own shape, not merged with the scenery."""
    row = _row()
    row[4:48, 300:420] = SCENERY                     # bright wall, the row's full height
    row[20:34, 420:520] = WHITE                      # the gun, touching it
    row[16:40, 440:452] = WHITE                      # ...and its grip
    boxes = labels.white_blobs(row, 260, 700)
    assert len(boxes) == 1
    x, y, w, h = boxes[0]
    assert 410 <= x <= 422 and x + w <= 530
    crop = labels._weapon_crop(row, boxes[0])
    assert crop.shape[1] <= 110                      # trimmed to the gun


def test_rightmost_shape_is_the_one_ending_last():
    """A shape whose box starts left of a word but ends right of it (scenery
    joined to the gun) is the rightmost one, not the word inside its box."""
    row = _row()
    row[10:44, 300:310] = WHITE                      # a U: starts first...
    row[40:44, 300:500] = WHITE
    row[10:44, 490:500] = WHITE                      # ...ends last
    row[14:32, 350:380] = WHITE                      # a word inside its box
    boxes = labels.white_blobs(row, 260, 700)
    assert len(boxes) == 2 and boxes[-1][0] < 310


def test_victim_part_skips_red_scenery_and_a_red_portrait():
    row = _row()
    row[:, 0:276] = RED                              # red scenery at the left
    row[:, 621:703] = RED                            # the victim's part
    row[:, 734:800] = RED                            # a red-backed victim portrait
    assert abs(labels.layout(row).xr - 621) <= 2


def test_user_label_dir_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path))
    src = next((labels.LABELS / "agent").glob("Jett__*.png"))
    (tmp_path / "labels" / "agent").mkdir(parents=True)
    (tmp_path / "labels" / "agent" / "Newagent__1.png").write_bytes(src.read_bytes())
    assert "Newagent" in {n for n, _ in labels.load_examples()["agent"]}
