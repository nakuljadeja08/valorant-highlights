"""Write a ready-to-paste YouTube upload kit for each rendered montage (M5).

For OUT/renders/<name>.mp4 (from flashbacks.render) writes OUT/publish/<name>/:
  title.txt, description.txt (with one chapter per play, timed from the
  render's real timeline), tags.txt and thumbnail.jpg (1280x720, the best
  play's slow-mo moment with its label on top).
For a Shorts montage, one title + description per Short in
OUT/publish/<name>/NN.txt.

Nothing is uploaded: upload the .mp4 and paste these by hand (YouTube Studio).

usage: python -m flashbacks.publish [NAME ...] [--out out] [--config montages.toml]
"""
import argparse
import json
import re
import subprocess
import tomllib
from collections import Counter
from datetime import datetime
from pathlib import Path

from .media import ffmpeg_path, tool
from .render import CARD_S, FADE_S, SLOW, font, slow_window

CHAPTER_MIN_S = 10       # YouTube ignores chapters shorter than this...
CHAPTERS_MIN = 3         # ...and chapter lists with fewer than this
THUMB_W, THUMB_H = 1280, 720


def labels(play: dict) -> list[dict]:
    return [l for l in play.get("labels", []) if l]


def most(values) -> str | None:
    c = Counter(v for v in values if v)
    return c.most_common(1)[0][0] if c else None


def headline(play: dict) -> str:
    """'Ace' / '4K' / '3K' / 'Sheriff one-tap' ..."""
    k = len(play["kills"])
    badge = max((l["badge"] for l in labels(play)), default=0)
    if badge == 5:
        return "Ace"
    weapon = most(l["weapon"] for l in labels(play))
    if k == 1:
        return f"{weapon} one-tap" if weapon in ("Sheriff", "Marshal") and all(
            l["headshot"] for l in labels(play)) else f"{weapon or 'Single'} kill"
    return f"{k}K"


def describe(play: dict) -> str:
    """'Ace · Vandal · Jett' for a chapter or a Short's title."""
    parts = [headline(play)]
    weapon, agent = most(l["weapon"] for l in labels(play)), most(l["agent"] for l in labels(play))
    if weapon and weapon not in parts[0]:
        parts.append(weapon)
    if agent:
        parts.append(agent)
    return " · ".join(parts)


def play_length(play: dict, slowmo: bool) -> float:
    """The play's length in the render (render.footage adds the slowed part)."""
    win = slow_window(play) if slowmo else None
    return play["end"] - play["start"] + ((SLOW - 1) * (win[1] - win[0]) if win else 0.0)


def timeline(doc: dict) -> list[tuple[float, dict | None]]:
    """(start time in the render, play or None for a card) for each item."""
    slowmo = doc.get("slowmo", True)
    items = ([None] if doc.get("title") else []) + doc["plays"] + ([None] if doc.get("outro") else [])
    out, t = [], 0.0
    for i, it in enumerate(items):
        out.append((t, it))
        t += (CARD_S if it is None else play_length(it, slowmo)) - FADE_S
    return out


def stamp(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def chapters(doc: dict, total: float) -> list[str]:
    """One chapter per play, the title card folded into the first and the outro
    into the last; a play too short for its own chapter joins the one before."""
    marks = [(t, it) for t, it in timeline(doc) if it is not None]
    if not marks:
        return []
    starts = [0.0] + [t + FADE_S / 2 for t, _ in marks[1:]]   # cut at mid-crossfade
    chs: list[list] = []                       # [start, label, plays folded in]
    for s, (_, play) in zip(starts, marks):
        if chs and s - chs[-1][0] < CHAPTER_MIN_S:   # the open chapter is too short yet
            chs[-1][2] += 1
            continue
        chs.append([s, describe(play), 0])
    if len(chs) > 1 and total - chs[-1][0] < CHAPTER_MIN_S:   # a short last chapter
        chs[-2][2] += 1 + chs.pop()[2]
    if len(chs) < CHAPTERS_MIN:
        return []
    return [f"{stamp(s)} {label}" + (f" (+{n} more)" if n else "") for s, label, n in chs]


def date_range(plays: list[dict]) -> str:
    ds = sorted(datetime.strptime(m[1], "%Y.%m.%d") for p in plays
                if (m := re.search(r"(\d{4}\.\d\d\.\d\d)", p["clip"])))
    a, b = ds[0].strftime("%b %Y"), ds[-1].strftime("%b %Y")
    return a if a == b else f"{a} – {b}"


def tags(plays: list[dict]) -> list[str]:
    agents = Counter(l["agent"] for p in plays for l in labels(p) if l["agent"])
    weapons = Counter(l["weapon"] for p in plays for l in labels(p) if l["weapon"])
    base = ["valorant", "valorant montage", "valorant highlights", "valorant clips", "fps"]
    if any(headline(p) == "Ace" for p in plays):
        base.append("valorant ace")
    return base + [a.lower() for a, _ in agents.most_common(3)] + \
        [w.lower() for w, _ in weapons.most_common(2)]


def duration(path: Path) -> float:
    return float(subprocess.run(
        [tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout)


def thumbnail(doc: dict, video: Path, dest: Path, taken: set[str]) -> str:
    """The best play's slow-mo, its headline big and the title small. Skips
    plays another video's thumbnail already shows; returns the play id used.

    The frame is a quarter into the slowed part, around the shot: by its middle
    the round is often over (a "LOST" banner) or you are dead (a grey screen).
    """
    plays = sorted(((t, p) for t, p in timeline(doc) if p is not None),
                   key=lambda tp: -tp[1]["score"])
    best_t, best = next(((t, p) for t, p in plays if p["id"] not in taken), plays[0])
    win = slow_window(best) if doc.get("slowmo", True) else None
    k = best["kills"][-1] - best["start"]
    at = best_t + (win[0] + (win[1] - win[0]) * SLOW / 4 if win else max(0.0, k - 0.6))
    big, small = dest.parent / "thumb-big.txt", dest.parent / "thumb-small.txt"
    big.write_text(headline(best).upper(), encoding="utf-8")
    small.write_text(doc.get("title") or doc["name"], encoding="utf-8")
    vf = (f"scale={THUMB_W}:{THUMB_H},"
          f"drawbox=x=0:y=ih-230:w=iw:h=230:color=black@0.55:t=fill,"
          f"drawtext=fontfile='{font()}':textfile='{ffmpeg_path(big)}':fontsize=150"
          f":fontcolor=white:borderw=4:bordercolor=black@0.6:x=50:y=h-205,"
          f"drawtext=fontfile='{font()}':textfile='{ffmpeg_path(small)}':fontsize=52"
          f":fontcolor=white@0.9:x=56:y=h-58")
    subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(video),
                    "-frames:v", "1", "-vf", vf, "-q:v", "2", str(dest)], check=True)
    big.unlink()
    small.unlink()
    return best["id"]


DESCRIPTION = """\
{title}: {n} plays and {kills} kills from {dates}.

Every play in this video was found and cut automatically: a Python + OpenCV
pipeline reads the in-game kill feed of 100 NVIDIA Instant Replay clips, groups
my kills into plays, scores them, and renders the montage with ffmpeg.
{chapters}
{audio}
"""


def audio(doc: dict) -> str:
    """The description's audio line: the music's credit if it was mixed in."""
    if doc.get("music") and Path(doc["music"]).exists():
        return f"Music: {doc['credit']}" if doc.get("credit") else "Music: (add the track's credit)"
    return "Audio: game audio only."


def kit(doc: dict, out: Path, taken: set[str]) -> str:
    name = doc["name"]
    dest = out / "publish" / name
    dest.mkdir(parents=True, exist_ok=True)
    plays = doc["plays"]
    if doc.get("aspect") == "9:16":
        for i, p in enumerate(plays, 1):
            title = f"{describe(p)} | VALORANT #Shorts"
            body = (f"{describe(p)}, cut automatically from my replay clips by a "
                    f"kill-feed reader I wrote (Python + OpenCV + ffmpeg).\n\n"
                    f"#valorant #shorts #valorantclips\n")
            (dest / f"{i:02d}.txt").write_text(f"{title}\n\n{body}", encoding="utf-8")
        return f"{len(plays)} Short titles/descriptions -> {dest}"
    video = out / "renders" / f"{name}.mp4"
    if not video.exists():
        raise SystemExit(f"{video} not found: run flashbacks.render first")
    total = duration(video)
    chs = chapters(doc, total)
    title = doc.get("title") or name
    (dest / "title.txt").write_text(f"{title} | VALORANT Montage\n", encoding="utf-8")
    (dest / "description.txt").write_text(DESCRIPTION.format(
        title=title, n=len(plays), kills=sum(len(p["kills"]) for p in plays),
        dates=date_range(plays), audio=audio(doc),
        chapters=("\nChapters\n" + "\n".join(chs) + "\n") if chs else ""), encoding="utf-8")
    (dest / "tags.txt").write_text(", ".join(tags(plays)) + "\n", encoding="utf-8")
    taken.add(thumbnail(doc, video, dest / "thumbnail.jpg", taken))
    return f"{len(chs)} chapters, thumbnail -> {dest}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", help="montages (default: all)")
    ap.add_argument("--out", default="out")
    ap.add_argument("--config", default="montages.toml", help="for the order of thumbnail picks")
    a = ap.parse_args()
    out = Path(a.out)
    docs = {d.stem: d for d in (out / "montages").glob("*.json")}
    # montages.toml order, so the first video listed gets first pick of thumbnails
    cfg = Path(a.config)
    order = [m["name"] for m in tomllib.loads(cfg.read_text(encoding="utf-8")).get("montage", [])]         if cfg.exists() else []
    taken: set[str] = set()
    for name in order + sorted(set(docs) - set(order)):
        if name not in docs or (a.names and name not in a.names):
            continue
        doc = json.loads(docs[name].read_text(encoding="utf-8"))
        if doc["plays"]:
            print(f"{doc['name']}: {kit(doc, out, taken)}")


if __name__ == "__main__":
    main()
