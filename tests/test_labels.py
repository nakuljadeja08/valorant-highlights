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


def test_examples_of_different_names_dont_collide():
    """No example of one name is as close as the match threshold to an example
    of another: otherwise the shipped set would mislabel."""
    by_kind = defaultdict(list)
    for kind, name, vec in examples():
        by_kind[kind].append((name, vec))
    for kind, items in by_kind.items():
        for i, (a, va) in enumerate(items):
            for b, vb in items[i + 1:]:
                if a != b:
                    assert float(va @ vb) < labels.MATCH[kind], f"{kind}: {a} looks like {b}"


def test_user_label_dir_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path))
    src = next((labels.LABELS / "agent").glob("Jett__*.png"))
    (tmp_path / "labels" / "agent").mkdir(parents=True)
    (tmp_path / "labels" / "agent" / "Newagent__1.png").write_bytes(src.read_bytes())
    assert "Newagent" in {n for n, _ in labels.load_examples()["agent"]}
