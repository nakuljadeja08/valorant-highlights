"""Group detected kills into scored plays (M1), and draw a storyboard to check them.

Reads OUT/kills.jsonl (from flashbacks.batch) and the saved kill-feed rows in
OUT/rows/, writes OUT/plays.json (best first) and, with --clips, a storyboard
of the top plays to OUT/storyboard.jpg. Kills listed in OUT/not_mine.txt (one
row key, "<clip stem>@<seconds>", per line) are left out: rows wrongly counted
as yours. Each one's row is OUT/rows/<key>.png, if you want to report it.

usage: flashbacks plays [--out out] [--clips FOLDER] [--top 20]
"""
import argparse
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .killfeed import WHITE_HI, WHITE_LO
from .media import TONEMAP, clip_date, display_name, tool

GAP_S = 6.0        # kills at most this far apart belong to one play
LEAD_S = 3.0       # segment starts this long before the first kill's row appears
                   # (rows show 0.25-1 s after the shot)
TAIL_S = 1.5       # ...and ends this long after the last
DUP_S = 2.0        # a repeat row this soon after the previous one is a duplicate
FIRST_KILL_S = 1.0  # a row seen this early was on screen when the clip began:
                    # its shot happened before the recording, so there's nothing to show
# Duplicate rows (seen on "Packet Loss" clips and a few others) repeat the whole
# row: same victim, same multi-kill badge. A real next kill in the same round
# has at least a new badge, and killing the same enemy twice within 2 s would
# need a revive. Victim-name similarity alone separates long names; short names
# ("Jett") need the whole row too. Measured on all 54 close pairs: the 3
# confirmed duplicates score name >= 0.94 or mean >= 0.81; real kills <= 0.74.
DUP_NAME, DUP_MEAN = 0.90, 0.80
NAME_X = (470, 712)   # victim name in a row crop, right-aligned to the portrait


def _white(img, x0, x1, width):
    """Unit vectors of the white text in a row strip, at a few vertical offsets."""
    out = []
    for dy in range(-3, 4):
        strip = img[10 + dy:42 + dy, x0:x1]
        g = cv2.inRange(cv2.cvtColor(strip, cv2.COLOR_BGR2HSV), WHITE_LO, WHITE_HI)
        v = cv2.resize(g, (width, 16), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
        v -= v.mean()
        n = np.linalg.norm(v)
        out.append(v / n if n else v)
    return np.stack(out)


def row_similarity(a, b) -> tuple[float, float]:
    """(victim-name, whole-row) similarity of two saved kill-feed rows."""
    sims = []
    for x0, x1, w in ((*NAME_X, 121), (0, a.shape[1], 400)):
        sims.append(float((_white(a, x0, x1, w) @ _white(b, x0, x1, w).T).max()))
    return sims[0], sims[1]


def is_duplicate(a, b) -> bool:
    name, whole = row_similarity(a, b)
    return name >= DUP_NAME or (name + whole) / 2 >= DUP_MEAN


BADGE_DUP_S = 10.0   # one round can't show the same III/IV/V badge twice


def dedupe(stem: str, kills: list[float], rows: Path,
           labels: dict | None = None) -> tuple[list[float], list[float]]:
    """Drop kills whose row repeats the previous kill's row within DUP_S, or
    (with M2 labels) repeats its III/IV/V badge within BADGE_DUP_S."""
    labels = labels or {}
    kept, dropped, prev, prev_badge = [], [], None, None
    for t in kills:
        badge = (labels.get(f"{stem}@{t:06.2f}") or {}).get("badge", 0)
        if badge and prev_badge and prev_badge[1] == badge and 0 < t - prev_badge[0] <= BADGE_DUP_S:
            dropped.append(t)
            continue
        if badge:
            prev_badge = (t, badge)
        img = cv2.imread(str(rows / f"{stem}@{t:06.2f}.png"))
        # two rows first seen in the same frame share one saved image: both real
        if (prev is not None and img is not None and 0 < t - prev[0] <= DUP_S
                and is_duplicate(prev[1], img)):
            dropped.append(t)
            continue
        kept.append(t)
        if img is not None:
            prev = (t, img)
    return kept, dropped


def group(kills: list[float]) -> list[list[float]]:
    plays = []
    for t in kills:
        if plays and t - plays[-1][-1] <= GAP_S:
            plays[-1].append(t)
        else:
            plays.append([t])
    return plays


# M2 bonuses (from flashbacks.labels), at most 3.4 per play. Deliberately
# enough for a 3-kill burst that finishes an ace (V badge) to outrank a plain
# 4K burst, but never enough to lift a play past one with two more kills.
BADGE_BONUS = {4: 1.0, 5: 2.0}        # play reaches the round's 4th kill / an ace
HEADSHOT_BONUS = 0.5                  # x share of the play's kills that were headshots
ONE_TAP = {"Sheriff", "Marshal", "Operator", "Outlaw"}
ONE_TAP_BONUS, ONE_TAP_MAX = 0.3, 0.9


def score(kills: list[float], labels: list[dict] | None = None) -> dict:
    """Kill count dominates (a 4K beats two 2Ks); speed and labels break ties.

    k**1.5 makes a 4K (8.0) worth more than two 2Ks (2 x 2.83), and the speed
    bonus (at most 1.0) can't lift a play past one with an extra kill.
    """
    k = len(kills)
    span = kills[-1] - kills[0]
    speed = (k - 1) / max(span, 0.5) if k > 1 else 0.0   # kills per second
    parts = {"kills": round(k ** 1.5, 3), "speed": round(min(speed, 2.0) / 2, 3)}
    labels = [l for l in (labels or []) if l]
    if labels:
        parts["badge"] = BADGE_BONUS.get(max(l["badge"] for l in labels), 0.0)
        parts["headshots"] = round(HEADSHOT_BONUS * sum(l["headshot"] for l in labels) / k, 3)
        parts["one_tap"] = round(min(ONE_TAP_BONUS * sum(l["weapon"] in ONE_TAP for l in labels),
                                     ONE_TAP_MAX), 3)
    return {"score": round(sum(parts.values()), 3), "parts": parts}


NOT_MINE = "not_mine.txt"


def kill_key(stem: str, t: float) -> str:
    """A kill's id: its saved row's name, as labels.json uses it."""
    return f"{stem}@{t:06.2f}"


def read_not_mine(out: Path) -> set[str]:
    f = Path(out) / NOT_MINE
    if not f.exists():
        return set()
    return {l.strip() for l in f.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}


def write_not_mine(out: Path, keys: set[str]):
    (Path(out) / NOT_MINE).write_text(
        "# kills marked \"not my kill\": left out of plays. Their rows are rows/<key>.png\n"
        + "".join(f"{k}\n" for k in sorted(keys)), encoding="utf-8")


def plays_for(clip: dict, rows: Path, labels: dict | None = None,
              not_mine: set[str] = frozenset()) -> tuple[list[dict], list[float]]:
    stem = Path(clip["clip"]).stem
    labels = labels or {}
    kills, dropped = dedupe(stem, [t for t in clip["kills"] if kill_key(stem, t) not in not_mine],
                            rows, labels)
    dropped += [t for t in kills if t < FIRST_KILL_S]
    kills = [t for t in kills if t >= FIRST_KILL_S]
    out = []
    for ks in group(kills):
        start = max(0.0, ks[0] - LEAD_S)
        end = min(clip["duration"], ks[-1] + TAIL_S)
        # deaths are found ~1 time in 3: only ever used to cut a play short
        end = min([end] + [d for d in clip["deaths"] if ks[-1] < d < end])
        lab = [labels.get(kill_key(stem, t)) for t in ks]
        out.append({
            "id": f"{stem}#{ks[0]:.2f}", "clip": clip["clip"],
            "start": round(start, 2), "end": round(end, 2), "kills": ks,
            "hdr": clip["hdr"], "width": clip["width"], "height": clip["height"],
            # recorded before dates were probed: read it from the file name
            "date": clip.get("date") or clip_date(Path(clip["clip"])),
            **score(ks, lab),
            **({"labels": lab} if any(lab) else {})})
    return out, dropped


def build(out: Path) -> tuple[list[dict], dict]:
    clips = [json.loads(l) for l in (out / "kills.jsonl").read_text(encoding="utf-8").splitlines()
             if l.strip()]
    lp = out / "labels.json"     # from flashbacks.labels (M2), optional
    labels = json.loads(lp.read_text(encoding="utf-8")) if lp.exists() else {}
    plays, dropped, not_mine = [], {}, read_not_mine(out)
    for c in clips:
        p, d = plays_for(c, out / "rows", labels, not_mine)
        plays += p
        if d:
            dropped[c["clip"]] = d
    plays.sort(key=lambda p: (-p["score"], p["id"]))
    return plays, dropped


# --- storyboard -------------------------------------------------------------

THUMB_W, THUMB_H = 480, 270
ROW_H = round(52 * THUMB_W / 800)


def thumbnail(clip: Path, t: float, hdr: bool, cache: Path) -> np.ndarray:
    """One 16:9 frame at t (16:10 pillarboxed, HDR tone-mapped), cached as JPEG."""
    path = cache / f"{clip.stem}@{t:06.2f}.jpg"
    if not path.exists():
        vf = (TONEMAP + "," if hdr else "") + (
            f"scale={THUMB_W}:{THUMB_H}:force_original_aspect_ratio=decrease,"
            f"pad={THUMB_W}:{THUMB_H}:-1:-1")
        subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip),
                        "-frames:v", "1", "-vf", vf, "-q:v", "3", str(path)], check=True)
    img = cv2.imread(str(path))
    return img if img is not None else np.zeros((THUMB_H, THUMB_W, 3), np.uint8)


def tile(rank: int, play: dict, clips: Path, out: Path, n_rows: int) -> np.ndarray:
    # the frame just after the last kill: the feed shows the whole play
    t = min(play["kills"][-1] + 0.5, play["end"])
    img = thumbnail(clips / play["clip"], t, play["hdr"], out / "thumbs")
    stem = Path(play["clip"]).stem
    strip = np.zeros((ROW_H * n_rows, THUMB_W, 3), np.uint8)
    for i, k in enumerate(play["kills"][:n_rows]):
        row = cv2.imread(str(out / "rows" / f"{stem}@{k:06.2f}.png"))
        if row is not None:
            strip[i * ROW_H:(i + 1) * ROW_H] = cv2.resize(row, (THUMB_W, ROW_H))
    head = np.zeros((44, THUMB_W, 3), np.uint8)
    cv2.putText(head, f"#{rank}  {len(play['kills'])}K  score {play['score']:.2f}",
                (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(head, f"{display_name(stem)}  {play['start']:.1f}-{play['end']:.1f}s",
                (6, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1, cv2.LINE_AA)
    return cv2.copyMakeBorder(np.vstack([head, img, strip]), 4, 4, 4, 4,
                              cv2.BORDER_CONSTANT, value=(40, 40, 40))


def storyboard(plays: list[dict], clips: Path, out: Path, path: Path, cols: int = 4):
    (out / "thumbs").mkdir(exist_ok=True)
    n_rows = max(len(p["kills"]) for p in plays)
    with ThreadPoolExecutor(8) as ex:
        tiles = list(ex.map(lambda rp: tile(rp[0], rp[1], clips, out, n_rows),
                            enumerate(plays, 1)))
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    cv2.imwrite(str(path), grid, [cv2.IMWRITE_JPEG_QUALITY, 88])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default="out", help="folder holding kills.jsonl and rows/")
    ap.add_argument("--clips", help="folder of the source clips (needed for the storyboard)")
    ap.add_argument("--top", type=int, default=20, help="plays in the storyboard")
    a = ap.parse_args()
    out = Path(a.out)
    plays, dropped = build(out)
    (out / "plays.json").write_text(json.dumps(plays, indent=1), encoding="utf-8")
    n_kills = sum(len(p["kills"]) for p in plays)
    sizes = Counter(len(p["kills"]) for p in plays)
    print(f"{len(plays)} plays, {n_kills} kills "
          f"({sum(map(len, dropped.values()))} duplicates or pre-clip kills dropped) -> {out / 'plays.json'}")
    print("  by size: " + ", ".join(f"{k}K x{sizes[k]}" for k in sorted(sizes)))
    for clip, ts in dropped.items():
        print(f"  dropped {ts} in {clip}")
    if a.clips:
        path = out / "storyboard.jpg"
        storyboard(plays[:a.top], Path(a.clips), out, path)
        print(f"storyboard of the top {min(a.top, len(plays))} -> {path}")


if __name__ == "__main__":
    main()
