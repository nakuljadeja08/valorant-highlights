import json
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
    owner = labels.ability_owners()
    for kind, items in by_kind.items():
        for i, (a, va) in enumerate(items):
            for b, vb in items[i + 1:]:
                # an ability kill is only matched against your own agent's
                # abilities, so two agents' look-alike icons (Jett's Cloudburst,
                # Omen's Dark Cover: 0.93) can't be confused. Within one agent
                # the closest pair is 0.59.
                if kind == "ability" and owner.get(a) != owner.get(b):
                    continue
                if a != b:
                    assert float(va @ vb) < COLLIDE, f"{kind}: {a} looks like {b}"


def test_every_agent_and_weapon_has_an_example():
    names = {k: {p.stem.split("__")[0] for p in (labels.LABELS / k).glob("*.png")}
             for k in ("agent", "weapon")}
    assert len(names["agent"]) >= 30 and {"Jett", "Neon", "Waylay", "KAYO"} <= names["agent"]
    assert len(names["weapon"]) >= 21 and {"Operator", "Outlaw", "Odin", "Melee"} <= names["weapon"]


def test_every_ability_has_an_example_and_an_agent():
    owner = labels.ability_owners()
    names = {p.stem.split("__")[0] for p in (labels.LABELS / "ability").glob("*.png")}
    assert len(names) >= 100 and names == set(owner)
    assert owner["Hunter's Fury"] == "Sova" and owner["Showstopper"] == "Raze"
    agents = {p.stem.split("__")[0] for p in (labels.LABELS / "agent").glob("*.png")}
    assert set(owner.values()) <= agents


def test_an_ability_is_only_named_from_your_own_agent():
    """A crop that is Sova's ultimate is named for a Sova, and for nobody else
    (nor when your agent is unknown)."""
    p = next((labels.LABELS / "ability").glob("Hunter's Fury__*.png"))
    crop = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    ex, owner = labels.load_examples()["ability"], labels.ability_owners()
    assert labels.ability(crop, "Sova", ex, owner) == "Hunter's Fury"
    assert labels.ability(crop, "Jett", ex, owner) != "Hunter's Fury"
    assert labels.ability(crop, None, ex, owner) is None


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


def test_label_all_indexes_what_it_couldnt_name(tmp_path, monkeypatch):
    """Unnamed crops are grouped, and each group is listed in
    labels/new/index.json for the app's Names tab."""
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path / "home"))
    row = _row()
    row[:, 620:700] = RED
    row[14:30, 450:470] = WHITE                    # a squat shape like no weapon
    row[14:44, 470:476] = WHITE
    (tmp_path / "out" / "rows").mkdir(parents=True)
    for k in ("clip@1.00", "clip@9.00"):
        cv2.imwrite(str(tmp_path / "out" / "rows" / f"{k}.png"), row)
    labels.label_all(tmp_path / "out", sheets=False)
    index = json.loads((tmp_path / "out" / "labels" / "new" / "index.json").read_text())
    weapons = [c for c in index if c["kind"] == "weapon"]
    assert weapons and weapons[0]["count"] == 2 and weapons[0]["rows"] == ["clip@1.00", "clip@9.00"]
    assert (tmp_path / "out" / weapons[0]["file"]).exists()
    assert index == sorted(index, key=lambda c: (-c["count"], c["id"]))


def test_check_name():
    assert labels.check_name("weapon", "  Hunter's  Fury ") == "Hunter's Fury"
    assert labels.check_name("icon", "headshot") == "headshot"
    for kind, bad in (("weapon", "a__b"), ("weapon", "a/b"), ("icon", "Vandal"), ("ammo", "x")):
        try:
            labels.check_name(kind, bad)
        except ValueError:
            continue
        raise AssertionError((kind, bad))


def test_a_faded_chevron_still_finds_your_portrait():
    """When the outline's far side (right of your portrait) matches the
    chevron better than the faded chevron itself, the window must still land
    on the portrait, not one portrait to the right on your name."""
    yellow = (60, 220, 200)
    row = _row()
    row[:, 620:700] = RED
    ys, xs = np.nonzero(labels.CHEVRON > 0)
    def chevron(x0, every=1):
        for y, x in zip(ys, xs, strict=True):
            if y % every == 0:
                row[2 + y, x0 - labels.CHEVRON_X + x] = yellow
    chevron(200, every=2)                          # the real one, faded
    chevron(282)                                   # the portrait's far edge, crisp
    p = next((labels.LABELS / "agent").glob("Jett__*.png"))
    row[2:50, 200:260] = cv2.imread(str(p))
    agents = labels.load_examples()["agent"]
    assert labels.layout(row).x0 == 282            # by the chevron alone: wrong
    lay = labels.layout(row, agents)
    assert abs(lay.x0 - 200) <= 2
    assert labels.nearest(labels.agent_vec(labels._portrait(row, lay.x0)), agents)[0] == "Jett"


def test_the_victims_agent_is_read_at_the_rows_right_end():
    """The victim's portrait sits flush right, facing left; a near-tie between
    two agents names nobody."""
    ex = labels.load_examples()["victim"]
    p = next((labels.LABELS / "victim").glob("Jett__*.png"))
    row = _row()
    row[:, 620:] = RED
    row[2:50, 800 - 88:800 - 88 + 60] = cv2.imread(str(p))
    name, window, _ = labels.victim(row, ex)
    assert name == "Jett" and window.shape[:2] == (48, 60)
    twins = [("Jett", labels.agent_vec(window)), ("Not Jett", labels.agent_vec(window))]
    assert labels.victim(row, twins)[0] is None        # 0.00 apart: too close to call
