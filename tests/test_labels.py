from collections import defaultdict

import cv2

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


def test_user_label_dir_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path))
    src = next((labels.LABELS / "agent").glob("Jett__*.png"))
    (tmp_path / "labels" / "agent").mkdir(parents=True)
    (tmp_path / "labels" / "agent" / "Newagent__1.png").write_bytes(src.read_bytes())
    assert "Newagent" in {n for n, _ in labels.load_examples()["agent"]}
