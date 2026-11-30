from flashbacks import plays


def test_group_splits_on_gaps():
    assert plays.group([1.0, 3.0, 20.0, 22.0, 40.0]) == [[1.0, 3.0], [20.0, 22.0], [40.0]]


def test_score_more_kills_always_wins():
    four = plays.score([0, 10, 20, 30])["score"]
    fast_three = plays.score([0, 0.5, 1.0])["score"]
    assert four > fast_three > plays.score([0, 5])["score"]


def test_plays_carry_the_clip_date(tmp_path):
    clip = {"clip": "Valorant 2025.05.10 - 03.38.00.03.DVR.mp4", "width": 1920, "height": 1080,
            "duration": 60.0, "hdr": False, "kills": [10.0, 12.0], "deaths": []}
    ps, _ = plays.plays_for(clip, tmp_path)
    assert ps[0]["date"] == "2025.05.10 03.38.00"
    assert ps[0]["start"] == 7.0 and ps[0]["end"] == 13.5
