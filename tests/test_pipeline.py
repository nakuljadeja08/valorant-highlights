"""End to end on synthetic clips: detection finds nothing (and says so), and a
montage of made-up plays renders with libx264 at 720p, with title and outro."""
import json
import threading

import pytest

from flashbacks import api, media
from flashbacks.jobs import Cancelled


def test_detection_on_a_clip_without_a_kill_feed(clips, tmp_path):
    seen = []
    recs = api.detect(api.find_clips(clips), tmp_path, workers=2,
                      progress=lambda d, t, m: seen.append((d, t, m)))
    assert len(recs) == 2
    for r in recs:
        assert r["kills"] == [] and r["note"] == "no kill-feed rows found"
        assert r["date"].startswith("2025.")
    assert seen[-1][0] == seen[-1][1] == 2
    # resumable: a second run has nothing to do
    assert api.detect(api.find_clips(clips), tmp_path) == []


def fake_plays(clips):
    return [{"id": f"{c.stem}#2.00", "clip": c.name, "start": 1.0, "end": 5.0,
             "kills": [2.0, 3.5], "hdr": False, "width": 1280, "height": 720,
             "date": media.clip_date(c), "score": 3.0 - i}
            for i, c in enumerate(api.find_clips(clips))]


def test_montage_and_render(clips, tmp_path):
    (tmp_path / "plays.json").write_text(json.dumps(fake_plays(clips)), encoding="utf-8")
    doc = api.montage(tmp_path, {"name": "test", "pick": {"top": 2}, "title": "Test",
                                 "outro": "Bye", "height": 720})
    assert len(doc["plays"]) == 2 and doc["height"] == 720
    steps = []
    r = api.render(doc, clips, tmp_path, encoder="x264",
                   progress=lambda d, t, m: steps.append((d, t, m)))
    assert r["path"].exists() and steps[-1][:2] == (100, 100)
    # real percentages from ffmpeg: in whole percent, only ever going up, with
    # steps in between (not just one report per play), and the join reported
    pcts = [d for d, t, _ in steps]
    assert all(t == 100 for _, t, _ in steps) and pcts == sorted(pcts)
    assert len([p for p in pcts if 0 < p < 100]) >= 3
    assert any("joining" in m for _, _, m in steps)
    info = media.probe(r["path"])
    assert (info["width"], info["height"]) == (1280, 720)
    # 2 cards of 2.5 s + 2 plays of 4 s (slow-mo adds 1.5 s each), 3 crossfades of 0.4 s
    assert abs(info["duration"] - (5 + 2 * 5.5 - 3 * 0.4)) < 0.3


def test_render_can_be_cancelled(clips, tmp_path):
    (tmp_path / "plays.json").write_text(json.dumps(fake_plays(clips)), encoding="utf-8")
    doc = api.montage(tmp_path, {"name": "c", "pick": {}, "height": 720})
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        api.render(doc, clips, tmp_path, encoder="x264", workers=1, cancel=stop)
    assert not (tmp_path / "renders" / "c.mp4").exists()


def test_slow_windows_every_kill_and_speed():
    from flashbacks import render
    p = {"start": 10.0, "end": 20.0, "kills": [12.0, 12.8, 17.0]}
    assert render.slow_windows(p, None) == []
    assert render.slow_windows(p, ("last", 2)) == [(5.75, 7.25)]
    # the first two kills are close: one window; the third gets its own
    assert render.slow_windows(p, ("every", 2)) == [(0.75, 3.05), (5.75, 7.25)]
    assert render.play_length(p, ("every", 3)) == pytest.approx(10 + 2 * (2.3 + 1.5))
    assert render.slow_of({}) == ("last", 2) and render.slow_of({"slowmo": False}) is None
    assert render.slow_of({"slowmo": "every", "slowmo_speed": 4}) == ("every", 4)


@pytest.mark.parametrize("bad", [{"slowmo": "sometimes"}, {"slowmo_speed": 5}, {"transition": "spin"}])
def test_bad_montage_options_are_refused(bad):
    from flashbacks import select
    with pytest.raises(ValueError):
        select.validate({"name": "x", **bad})


def test_transitions_and_every_kill_slowmo(clips, tmp_path):
    (tmp_path / "plays.json").write_text(json.dumps(fake_plays(clips)), encoding="utf-8")
    # kills at 2.0 and 3.5 in a 1-5 s play share one window, 0.1-2.75 s: at a third
    # speed it plays 2.65 s * 3, so each play is 4 + 2 * 2.65 = 9.3 s
    for transition, overlap in (("cut", 0.0), ("flash", 0.3)):
        doc = api.montage(tmp_path, {"name": transition, "pick": {"top": 2}, "height": 720,
                                     "slowmo": "every", "slowmo_speed": 3, "transition": transition})
        r = api.render(doc, clips, tmp_path, encoder="x264")
        assert abs(media.probe(r["path"])["duration"] - (2 * 9.3 - overlap)) < 0.3, transition
    # the second render reused the slowed segments
    assert len(list((tmp_path / "segments").glob("*x3.mp4"))) == 2
