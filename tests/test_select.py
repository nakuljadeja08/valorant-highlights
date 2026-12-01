import pytest

from flashbacks import select


def play(pid, score, kills=(10.0, 11.0), date="2025.05.10 03.38.00", labels=None, length=6.0):
    return {"id": pid, "clip": f"{pid}.mp4", "start": 0.0, "end": length, "kills": list(kills),
            "score": score, "date": date, **({"labels": labels} if labels else {})}


def lab(weapon=None, agent=None, badge=0, headshot=False):
    return {"weapon": weapon, "agent": agent, "badge": badge, "headshot": headshot,
            "wallbang": False}


def test_seconds():
    assert select.seconds("3m30s") == 210 and select.seconds("90s") == 90
    assert select.seconds("2m") == 120 and select.seconds(45) == 45
    with pytest.raises(ValueError):
        select.seconds("three minutes")


@pytest.mark.parametrize("bad", [
    {"name": "x", "pick": {"bogus": 1}},
    {"name": "x", "order": "random"},
    {"name": "x", "aspect": "4:3"},
    {"name": "x", "height": 999},
    {"name": "x", "pick": {"top": -1}},
    {"name": "a/b"},
    {"name": "x", "colour": "red"},
])
def test_validate_rejects(bad):
    with pytest.raises(ValueError):
        select.validate(bad)


def test_example_config_is_valid():
    ms = select.load_config(select.EXAMPLE_CONFIG)
    assert len(ms) >= 5
    assert not any("music" in m for m in ms), "the example ships without music"


def test_order_build_ends_on_the_best():
    ps = [play(f"p{i}", s) for i, s in enumerate([5, 9, 7, 3])]
    ids = [p["id"] for p in select.order(ps, "build")]
    assert ids[0] == "p2" and ids[-1] == "p1"      # 2nd best opens, best closes


def test_length_budget_and_vetoes():
    ps = [play(f"p{i}", 10 - i) for i in range(10)]
    chosen, st = select.select(ps, {"name": "m", "pick": {"length": "20s"}, "order": "score"},
                               vetoed={"p0"})
    assert [p["id"] for p in chosen] == ["p1", "p2", "p3"] and st["vetoed"] == 1


def test_unknown_labels_never_block():
    """A kill whose weapon or agent couldn't be named still makes plain
    montages, fails a weapon filter (it may be another gun), and passes an
    agent filter when the play's other kills name the agent."""
    p = play("p", 5, labels=[lab("Sheriff", "Jett"), lab(None, None)])
    assert select.matches(p, {})
    assert not select.matches(p, {"weapon": "Sheriff"})
    assert select.matches(p, {"agent": "Jett"})
    assert select.matches(play("q", 5), {"min_kills": 2})      # no labels at all


def test_date_filters_use_the_play_date():
    p = play("p", 5, date="2025.04.29 18.00.00")
    assert select.matches(p, {"from": "2025.04", "to": "2025.04"})
    assert not select.matches(p, {"from": "2025.05"})


def test_read_vetoes(tmp_path):
    f = tmp_path / "vetoes.txt"
    f.write_text("# comment\nclip#10.00\nbest: clip#20.00 # too short\n", encoding="utf-8")
    assert select.read_vetoes(f) == {"*": {"clip#10.00"}, "best": {"clip#20.00"}}


def test_headshots_filter():
    hs = play("h", 5, labels=[lab("Vandal", headshot=True), lab("Vandal", headshot=True)])
    mixed = play("m", 5, labels=[lab("Vandal", headshot=True), lab("Vandal")])
    unread = play("u", 5, labels=[lab("Vandal", headshot=True)])        # 2 kills, 1 label
    assert select.matches(hs, {"headshots": True})
    assert not select.matches(mixed, {"headshots": True})
    assert not select.matches(unread, {"headshots": True})
    assert select.matches(mixed, {"headshots": False})


def test_victim_filter_counts_any_kill_on_that_agent():
    play = {"kills": [1.0, 2.0, 3.0], "score": 3.0,
            "labels": [{"badge": 0, "victim": "Sova"}, {"badge": 0, "victim": "Jett"}, None]}
    assert select.matches(play, {"victim": "Jett"})
    assert select.matches(play, {"victim": ["Omen", "Sova"]})
    assert not select.matches(play, {"victim": "Omen"})
    assert not select.matches({"kills": [1.0], "score": 1.0}, {"victim": "Jett"})   # unlabelled
    select.validate({"name": "on-jett", "pick": {"victim": "Jett"}})
