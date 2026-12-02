"""Kill-feed outline lines on small or heavily compressed clips."""
import numpy as np

from flashbacks import killfeed as kf


def smeared_line(y, x0=300, x1=420):
    """A 120 px outline line at row y, smeared over three rows the way a 720p
    or low-bitrate clip leaves it: each pixel is yellow on only one of them."""
    yellow = np.zeros((kf.H, kf.W), bool)
    for x in range(x0, x1):
        yellow[y + x % 3, x] = True
    return yellow


def test_lines_of_counts_each_pixel_for_its_neighbouring_rows():
    yellow = np.zeros((kf.H, kf.W), bool)
    yellow[100, 10:20] = True
    lines = kf.lines_of(yellow, span=3)
    assert lines[99:102, 10:20].all()
    assert not lines[98].any() and not lines[102].any()
    assert (kf.lines_of(yellow, span=1) == yellow).all()


def test_smeared_line_is_found_as_one_line():
    y0 = kf.slots()[0]
    yellow = smeared_line(y0)
    assert yellow.sum(axis=1).max() < kf.EDGE_MIN_PX     # no single row is enough
    assert kf._edge(yellow, y0, +1) is None
    x0, x1 = kf._edge(kf.lines_of(yellow), y0, +1)
    assert (x0, x1) == (300, 419)


def test_small_yellow_blob_is_still_not_a_line():
    """A yellow portrait (Killjoy's) is a ~30 px blob, not an outline."""
    y0 = kf.slots()[0]
    yellow = np.zeros((kf.H, kf.W), bool)
    yellow[y0:y0 + 3, 300:330] = True
    assert kf._edge(kf.lines_of(yellow), y0, +1) is None


def kill_row(y0):
    """hsv and yellow for a kill row in slot y0: teal (you) left of red, outlined
    from x 300 to 700, the outline's chevron reaching out to x 285 at the middle.
    Yellow just inside each line at x 270-300 stands for the portrait's frame and
    a row stacked right next to it, as in a quick multi-kill."""
    hsv = np.zeros((kf.H, kf.W, 3), np.uint8)
    hsv[y0:y0 + kf.ROW_H, 300:500] = (85, 200, 200)
    hsv[y0:y0 + kf.ROW_H, 500:700] = (0, 200, 200)
    yellow = np.zeros((kf.H, kf.W), bool)
    yellow[y0, 300:700] = yellow[y0 + kf.ROW_H, 300:700] = True
    c = y0 + kf.ROW_H // 2
    yellow[c - 4:c + 5, 285:300] = True
    yellow[y0 + 1, 270:300] = yellow[y0 + kf.ROW_H - 1, 270:300] = True
    return hsv, yellow


def test_spread_lines_are_only_a_fallback():
    y0 = kf.slots()[1]
    hsv, yellow = kill_row(y0)
    # spread, the lines would start at x 270, past the chevron's point
    assert kf._kind(hsv, yellow, y0, kf.lines_of(yellow)) is None
    assert kf.kind(hsv, yellow, y0, kf.lines_of(yellow)) == "kill"
