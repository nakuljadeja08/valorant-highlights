"""Find your own kills in a VALORANT replay by reading the kill feed.

Your kill-feed rows carry a yellow-green outline. For each sampled frame we mask
that colour in the top-right corner, split the mask into horizontal bands (one
per row), and fingerprint each row by its victim end (portrait + name). A row
counts as a new kill once it is seen in two consecutive frames and matches no
row seen in the last few seconds.

While you are dead and spectating, the spectated player's rows carry the same
outline. A row only counts as yours if its killer name matches the "Me" label;
the others are reported separately as "spectated".

usage: python -m highlights.killfeed CLIP [CLIP ...] [--out DIR] [--debug]
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .media import TONEMAP, is_hdr, tool

FPS = 4
W, H = 800, 300          # crop is rescaled to this so thresholds are resolution-free
# OpenCV HSV: H 0-179. The outline is yellow-green (~hue 60-75 deg -> 30-38).
LO = np.array([24, 110, 170], np.uint8)
HI = np.array([40, 255, 255], np.uint8)
TOP_SKIP = 0.30          # top of the crop holds the scoreboard bar, not the feed
MIN_ROW_PIXELS = 120     # masked pixels in a band before it counts as a row
MIN_BAND_H = 4
SHIFTS = range(-5, 6)    # rows scroll/slide: compare across small vertical offsets
MATCH = 0.80             # normalized correlation needed to call two rows the same
MEMORY_S = 1.5           # bridges flicker only: rows don't vanish and come back, and a
                         # longer memory merges a revived victim's second death
MERGE_S = 1.0            # events closer than this are one row seen twice
# "Me" label: white text, matched against a template cut from a real row.
# On 3 clips own rows scored 0.74-1.00, a spectated teammate's row 0.47.
ME_TEMPLATE = cv2.imread(str(Path(__file__).parent / "assets" / "me.png"), cv2.IMREAD_GRAYSCALE)
ME_MIN = 0.62
WHITE_LO = np.array([0, 0, 200], np.uint8)
WHITE_HI = np.array([179, 70, 255], np.uint8)


def frames(clip: str, start: float = 0.0, duration: float | None = None):
    """Yield (t, bgr) for the kill-feed crop, top-right corner of the frame.

    The HUD scales with screen height and the feed is anchored to the right
    edge, so the crop is sized from the height alone (W:H aspect). That keeps
    text the same size in the crop on 16:9 and 16:10 clips alike.
    """
    tm = TONEMAP + "," if is_hdr(clip) else ""
    cw = f"ih*{0.20 * W / H:.4f}"
    vf = f"fps={FPS},crop={cw}:ih*0.20:iw-{cw}:0,{tm}scale={W}:{H}"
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


def own_rows(img):
    """Return (mask, [(y0, y1), ...]) for bands that look like your kill rows."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, LO, HI)
    mask[: int(H * TOP_SKIP)] = 0
    prof = mask.sum(axis=1) / 255
    bands, start = [], None
    for y, on in enumerate(prof > 6):
        if on and start is None:
            start = y
        elif not on and start is not None:
            bands.append((start, y))
            start = None
    if start is not None:
        bands.append((start, H))
    merged = []          # join bands a few px apart (top + bottom outline of one row)
    for b in bands:
        if merged and b[0] - merged[-1][1] < 12:
            merged[-1] = (merged[-1][0], b[1])
        else:
            merged.append(b)
    rows = [(a, b) for a, b in merged
            if b - a >= MIN_BAND_H and prof[a:b].sum() >= MIN_ROW_PIXELS
            and b < H - 2]           # a row cut off by the crop's bottom edge
    return mask, rows


FP_X0 = 0.50             # weapon icon + victim: a revived victim killed again with
                         # a different gun must not match the earlier row


def _fp_at(img, c):
    strip = img[max(0, c - 9):min(H, c + 9), int(W * FP_X0):]
    g = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    v = cv2.resize(g, (200, 16), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    v -= v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


def fingerprint(img, band):
    """Weapon + victim thumbnails at a few vertical offsets around the row centre."""
    c = (band[0] + band[1]) // 2     # rows are ~27 px apart: keep the strip tight
    return np.stack([_fp_at(img, c + d) for d in SHIFTS])


def says_me(img, band) -> bool:
    """True if the row's killer name is "Me" (you), not a spectated teammate."""
    c = (band[0] + band[1]) // 2
    hsv = cv2.cvtColor(img[max(0, c - 26):min(H, c + 26), : int(W * 0.75)], cv2.COLOR_BGR2HSV)
    text = cv2.inRange(hsv, WHITE_LO, WHITE_HI)
    if text.shape[0] < ME_TEMPLATE.shape[0]:
        return False
    score = cv2.matchTemplate(text, ME_TEMPLATE, cv2.TM_CCOEFF_NORMED).max()
    return float(score) >= ME_MIN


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
    """Return (your kill times, spectated-teammate kill times, debug shots).

    Debug shots are (t, img, mask, is_me) for every confirmed outlined row.
    """
    events = []          # {"t", "me", "img", "mask"} per confirmed outlined row
    seen = []            # confirmed rows: [last_seen_t, fp, event]
    pending = []         # first sightings: [first_t, last_t, fp, img, mask, me]
    step = 1.0 / FPS
    for t, img in frames(clip):
        mask, rows = own_rows(img)
        seen = [s for s in seen if t - s[0] <= MEMORY_S]
        pending = [p for p in pending if t - p[1] <= step * 1.5]
        for band in rows:
            fp = fingerprint(img, band)
            score, s = _best(fp, seen, 1)
            if score >= MATCH:
                s[0], s[1] = t, fp
                # rows sliding in show no name yet: any later "Me" sighting counts
                if not s[2]["me"] and says_me(img, band):
                    s[2]["me"] = True
                    s[2]["row"] = row_crop(img, band)
                continue
            me = says_me(img, band)
            score, p = _best(fp, pending, 2)
            if score >= MATCH:
                pending.remove(p)
                ev = {"t": round(p[0], 2), "me": me or p[5], "img": p[3], "mask": p[4],
                      "row": row_crop(img, band)}
                events.append(ev)
                seen.append([t, fp, ev])
            else:
                pending.append([t, t, fp, img, mask, me])
    kills = _merge([e["t"] for e in events if e["me"]])
    spectated = _merge([e["t"] for e in events if not e["me"]])
    shots = [(e["t"], e["img"], e["mask"], e["me"]) for e in events]
    rows = {e["t"]: e["row"] for e in events if e["me"] and e["t"] in kills}
    return kills, spectated, shots, rows


def row_crop(img, band):
    """The whole kill-feed row (badge, agent, weapon, victim), for later sorting."""
    c = (band[0] + band[1]) // 2
    return img[max(0, c - 26):min(H, c + 26)].copy()


def debug_sheet(shots, path: Path):
    """Grid of (crop over mask) tiles, one per outlined row, labelled ME or SPEC."""
    tiles = []
    for t, img, mask, me in shots[:12]:
        tile = np.vstack([img, cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)])
        label, colour = (f"{t:.2f}s ME", (0, 200, 0)) if me else (f"{t:.2f}s SPEC", (0, 0, 255))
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
        kills, spectated, shots, _ = detect(clip)
        if a.debug:
            debug_sheet(shots, out / f"{Path(clip).stem}-kills.jpg")
        print(json.dumps({"clip": Path(clip).name, "kills": kills,
                          "spectated": spectated}), flush=True)


if __name__ == "__main__":
    main()
