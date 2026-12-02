"""Find your own kills in a VALORANT replay by reading the kill feed.

Your kill-feed rows carry a yellow-green outline. For each sampled frame we mask
that colour in the top-right corner, split the mask into horizontal bands (one
per row), and fingerprint each row by the white text and icons of its weapon +
victim end. A row counts once it is seen in two consecutive frames and matches
no row seen in the last moment.

The outline is on your end of the row whether you killed or died, and your name
varies ("Me", or your account name), so rows are told apart by layout instead:
a kill is teal (your team) then red, outlined at the left; a death is red then
teal, outlined at the right. Anything else (a bush, a yellow portrait) is ignored.
A kill row must also show the outline's chevron at its left end, which a
teammate's see-through row over an orange wall can't fake.

usage: python -m flashbacks.killfeed CLIP [CLIP ...] [--out DIR] [--debug]
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .media import GAME_AREA, TONEMAP, is_hdr, tool

FPS = 4
W, H = 800, 510          # crop is rescaled to this so thresholds are resolution-free
CROP_W, CROP_H = 0.5333, 0.34   # of the screen height: the HUD scales with height
# The feed is a column of rows on a fixed grid (in crop pixels, any resolution):
# row i spans y = ROW_Y0 + i*ROW_PITCH .. +ROW_H. New rows join at the bottom.
ROW_Y0, ROW_PITCH, ROW_H = 132, 54.5, 48
N_SLOTS = 6
SHIFTS = range(-5, 6)    # rows slide/scroll between slots: compare across small offsets
MATCH = 0.75             # normalized correlation needed to call two rows the same
                         # (a 720p or low-bitrate row varies more frame to frame)
REFRESH = 0.90           # a match this close also updates the row's fingerprint:
                         # a read mid-scroll scores ~0.78 and, kept, lets the
                         # fingerprint drift until the same row looks new
MEMORY_S = 4.0           # a row is on screen ~5 s and detection can drop out for a
                         # second or two; a revived victim's second death is told
                         # apart by slot (see detect), not by forgetting
EDGE_ALIGN_PX = 20       # top and bottom outline lines start (or end) together
MERGE_S = 0.0            # distinct rows can land together (a wallbang double):
                         # duplicates are left to the fingerprint match
# Row colours along its centre line: teal = your team, red = the enemy's.
TEAL_LO, TEAL_HI = np.array([75, 60, 60], np.uint8), np.array([100, 255, 255], np.uint8)
RED_SAT, RED_HUE = 90, 12
MIN_SIDE_PX = 40         # columns of a colour before a row "has" that side
# Your own rows (kill or death) are outlined in yellow-green: a thin line along the
# row's top and bottom edge. Loose enough to survive HDR tone-mapping; a line must
# be >= EDGE_MIN_PX long (a yellow portrait like Killjoy's is a ~30 px blob; a
# 720p line has only ~30 of its ~120 px yellow on any one row, see lines_of) and
# clearly yellower than the row's inside (not a yellow wall behind).
# Measured: real lines H 20-33, V 146-226; foliage V 121-136, a hillside H 37-42.
EDGE_LO = np.array([18, 60, 145], np.uint8)
EDGE_HI = np.array([40, 255, 255], np.uint8)
EDGE_TOP, EDGE_BOT = (-1, 4), (-3, 2)   # where the lines sit vs. the slot's top/bottom y
EDGE_MIN_PX = 60
EDGE_CONTRAST = 1.8
LINE_SPAN = 3            # rows an edge line is counted over (see lines_of)
# Your kill rows end in a chevron at the left ("<" before your portrait): at the
# row's middle the outline reaches further left than along its edges. A
# teammate's see-through row over an orange wall blends to the same yellow-green
# and can fake both edge lines, but not the point. Measured from the later of
# the two lines' starts (the other can pick up icons left of the row): on all
# 343 saved rows, 332/334 real rows have the tip >= 8 px out, 7/8 fakes <= 0.
CHEVRON_PX = 6
WHITE_LO = np.array([0, 0, 200], np.uint8)
WHITE_HI = np.array([179, 70, 255], np.uint8)


def frames(clip: str, start: float = 0.0, duration: float | None = None):
    """Yield (t, bgr) for the kill-feed crop, top-right corner of the frame.

    The HUD scales with screen height and the feed is anchored to the right
    edge, so the crop is sized from the height alone (W:H aspect). That keeps
    text the same size in the crop on 16:9, 16:10 and 4:3 clips alike. Black
    bars beside a 16:9 picture (an ultrawide recording) are cut off first.
    """
    tm = TONEMAP + "," if is_hdr(clip) else ""
    cw = f"ih*{CROP_W}"
    vf = f"fps={FPS},{GAME_AREA},crop={cw}:ih*{CROP_H}:iw-{cw}:0,{tm}scale={W}:{H}"
    seek = ["-ss", str(start)] if start else []
    dur = ["-t", str(duration)] if duration else []
    p = subprocess.Popen([tool("ffmpeg"), "-v", "error", *seek, "-i", clip, *dur,
                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         stdout=subprocess.PIPE)
    n, size = 0, W * H * 3
    try:
        while len(buf := p.stdout.read(size)) == size:
            yield start + n / FPS, np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            n += 1
    finally:
        p.stdout.close()
        p.wait()


def slots():
    """Top y of each kill-feed row position that fits in the crop."""
    return [round(ROW_Y0 + i * ROW_PITCH) for i in range(N_SLOTS)
            if ROW_Y0 + i * ROW_PITCH + ROW_H + 6 <= H]


def _edge(yellow, y, inward):
    """x extent of an outline line near scanline y, or None if there isn't one.

    The line must be clearly yellower than the row's inside (inward = +1 below
    a top edge, -1 above a bottom edge); outside it may sit the next row's line.
    """
    counts = yellow.sum(axis=1)
    d0, d1 = EDGE_TOP if inward > 0 else EDGE_BOT
    lo, hi = max(0, y + d0), min(H, y + d1 + 1)
    best = lo + int(counts[lo:hi].argmax())
    inside = counts[min(H - 1, max(0, best + 9 * inward))]
    if counts[best] < EDGE_MIN_PX or counts[best] < EDGE_CONTRAST * inside:
        return None
    xs = np.nonzero(yellow[best])[0]
    return xs.min(), xs.max()


def lines_of(yellow, span: int | None = None):
    """yellow, each pixel also counting for the rows just above and below it
    (span rows in all). The outline is 1-2 px thick at 1440p; a small (720p)
    or blocky (low bitrate) clip smears it over 4-5 rows with only part of
    it yellow on each, so a row-by-row count falls short of EDGE_MIN_PX."""
    span = LINE_SPAN if span is None else span
    out = yellow.copy()
    for d in range(1, span // 2 + 1):
        out[d:] |= yellow[:-d]
        out[:-d] |= yellow[d:]
    return out


def kind(hsv, yellow, y0, lines=None) -> str | None:
    """"kill" / "death" if the row in slot y0 is yours, else None.

    Kill: outlined, teal (you) left of red (victim), outline at the left end.
    Death: outlined, red (killer) left of teal (you), outline at the right end.
    lines: yellow as lines_of() gives it, tried for the edge lines when yellow
    itself finds no row. Only as a fallback: spreading also pulls in the yellow
    of the portrait and of rows stacked just above or below, which moves where
    a line starts and so hides the chevron of a kill in a quick multi-kill.
    """
    k = _kind(hsv, yellow, y0, yellow)
    return k if k or lines is None else _kind(hsv, yellow, y0, lines)


def _kind(hsv, yellow, y0, lines) -> str | None:
    top, bot = _edge(lines, y0, +1), _edge(lines, y0 + ROW_H, -1)
    # a real outline is a box: lines along both edges that start or end together
    # (yellow foliage or a lamp behind the feed rarely lines up like that)
    if not (top and bot) or min(abs(top[0] - bot[0]), abs(top[1] - bot[1])) > EDGE_ALIGN_PX:
        return None
    c = y0 + ROW_H // 2
    line = hsv[c - 6:c + 6]
    teal = cv2.inRange(line, TEAL_LO, TEAL_HI).mean(axis=0) > 127
    h, s = line[..., 0].astype(int), line[..., 1].astype(int)
    red = (((h <= RED_HUE) | (h >= 180 - RED_HUE)) & (s >= RED_SAT)).mean(axis=0) > 0.5
    x0, x1 = min(top[0], bot[0]), max(top[1], bot[1])
    # judge colour order only over the row's own span: the background beside a
    # see-through row can be any colour (a red wall left of the row, say)
    if _before(teal, red, x0, W):        # you (outlined, left) killed red
        tip = np.nonzero(yellow[c - 4:c + 5].any(axis=0))[0]
        start = max(top[0], bot[0])
        return "kill" if len(tip) and tip.min() <= start - CHEVRON_PX else None
    if _before(red, teal, 0, x1 + 1):    # red killed you (outlined, right)
        return "death"
    return None


def _before(a, b, lo, hi) -> bool:
    """True if colour a sits left of colour b within columns lo..hi."""
    xa, xb = np.nonzero(a[lo:hi])[0], np.nonzero(b[lo:hi])[0]
    return len(xa) >= MIN_SIDE_PX and len(xb) >= MIN_SIDE_PX and np.median(xa) < np.median(xb)


def own_rows(img):
    """Return (outline mask, [((y0, y1), kind, slot), ...]) for your rows on screen."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, EDGE_LO, EDGE_HI) > 0
    lines = lines_of(yellow)
    rows = [((y0, y0 + ROW_H), k, i) for i, y0 in enumerate(slots())
            if (k := kind(hsv, yellow, y0, lines))]
    return yellow.astype(np.uint8) * 255, rows


FP_X0 = 0.50             # weapon icon + victim: a revived victim killed again with
                         # a different gun must not match the earlier row


def _fp_at(img, c):
    # white text/icons only: the rows are see-through, so grey levels change
    # with whatever the camera passes behind them, and the same row stops matching
    strip = img[max(0, c - 9):min(H, c + 9), int(W * FP_X0):]
    g = cv2.inRange(cv2.cvtColor(strip, cv2.COLOR_BGR2HSV), WHITE_LO, WHITE_HI)
    v = cv2.resize(g, (200, 16), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    v -= v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


def fingerprint(img, band):
    """Weapon + victim thumbnails at a few vertical offsets around the row centre."""
    c = (band[0] + band[1]) // 2     # rows are 54 px apart: keep the strip tight
    return np.stack([_fp_at(img, c + d) for d in SHIFTS])


def _best(fp, pool, idx):
    return max(((float((fp @ p[idx].T).max()), p) for p in pool),
               default=(-1.0, None), key=lambda x: x[0])


def _merge(times):
    out = []
    for k in times:
        if not out or k - out[-1] >= MERGE_S:
            out.append(k)
    return out


def detect(clip: str):
    """Return (kill times, death times, debug shots, {kill time: row crop}).

    Debug shots are (t, img, mask, kind) for every confirmed outlined row.
    """
    events = []          # {"t", "kind", "img", "mask", "row"} per confirmed outlined row
    seen = []            # confirmed rows: [last_seen_t, fp, event, slot]
    pending = []         # first sightings: [first_t, last_t, fp, img, mask, kind]
    step = 1.0 / FPS
    for t, img in frames(clip):
        mask, rows = own_rows(img)
        seen = [s for s in seen if t - s[0] <= MEMORY_S]
        pending = [p for p in pending if t - p[1] <= step * 1.5]
        claimed = []     # seen rows already matched in this frame
        for band, k, slot in rows:
            fp = fingerprint(img, band)
            # rows only ever scroll up: an identical row in a lower slot than
            # where we last saw it (or alongside it) is a new kill, e.g. a
            # revived enemy killed again with the same gun
            same = [s for s in seen if s[3] >= slot and not any(s is c for c in claimed)]
            score, s = _best(fp, same, 1)
            if score >= MATCH:
                s[0], s[3] = t, slot
                if score >= REFRESH:     # keep a clean read, not a half-scrolled one
                    s[1] = fp
                claimed.append(s)
                continue
            score, p = _best(fp, pending, 2)
            if score >= MATCH and p[5] == k:
                pending = [q for q in pending if q is not p]   # lists of arrays: no ==
                ev = {"t": round(p[0], 2), "kind": k, "img": p[3], "mask": p[4],
                      "row": row_crop(img, band)}
                events.append(ev)
                seen.append([t, fp, ev, slot])
                claimed.append(seen[-1])
            else:
                pending.append([t, t, fp, img, mask, k])
    kills = _merge([e["t"] for e in events if e["kind"] == "kill"])
    deaths = _merge([e["t"] for e in events if e["kind"] == "death"])
    shots = [(e["t"], e["img"], e["mask"], e["kind"]) for e in events]
    rows = {e["t"]: e["row"] for e in events if e["kind"] == "kill" and e["t"] in kills}
    return kills, deaths, shots, rows


def row_crop(img, band):
    """The whole kill-feed row (badge, agent, weapon, victim), for later sorting."""
    c = (band[0] + band[1]) // 2
    return img[max(0, c - 26):min(H, c + 26)].copy()


def debug_sheet(shots, path: Path):
    """Grid of (crop over mask) tiles, one per outlined row: KILL, DEATH or other."""
    colours = {"kill": (0, 200, 0), "death": (0, 0, 255), None: (160, 160, 160)}
    tiles = []
    for t, img, mask, k in shots[:16]:
        tile = np.vstack([img, cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)])
        label, colour = f"{t:.2f}s {(k or 'other').upper()}", colours[k]
        cv2.putText(tile, label, (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, colour, 2)
        tiles.append(cv2.resize(tile, (400, 300)))
    if not tiles:
        return
    while len(tiles) % 4:
        tiles.append(np.zeros_like(tiles[0]))
    grid = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)])
    cv2.imwrite(str(path), grid)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--out", default="out", help="folder for debug sheets")
    ap.add_argument("--debug", action="store_true", help="write a sheet per clip")
    a = ap.parse_args()
    out = Path(a.out)
    if a.debug:
        out.mkdir(parents=True, exist_ok=True)
    for clip in a.clips:
        kills, deaths, shots, _ = detect(clip)
        if a.debug:
            debug_sheet(shots, out / f"{Path(clip).stem}-kills.jpg")
        print(json.dumps({"clip": Path(clip).name, "kills": kills,
                          "deaths": deaths}), flush=True)


if __name__ == "__main__":
    main()
