"""Flashbacks as a library: one function per step, for the app (and scripts).

    from flashbacks import api
    problems = api.check()                         # ffmpeg, encoder, font
    clips = api.find_clips("C:/Videos/Valorant")
    api.calibrate(clips, out)                      # first 3 clips: are these your kills?
    api.analyze(clips, out, progress=print_it)     # detect -> labels -> plays
    doc = api.montage(out, {"name": "best", "pick": {"length": "2m"}})
    api.render(doc, clips_folder, out)             # -> out/renders/best.mp4

Each long step takes progress(done, total, message) and a cancel event (see
flashbacks.jobs); a cancelled step raises jobs.Cancelled and keeps its
finished work, so calling it again resumes. Steps write the same files the
command-line tools do, so the two can be mixed.
"""
import json
from pathlib import Path

from . import batch, media
from . import labels as _labels
from . import plays as _plays
from . import render as _render
from . import select as _select
from .jobs import Cancelled, Event, Progress, report  # noqa: F401 (re-exported)
from .jobs import check as _check_cancel


def check() -> list[str]:
    """What stops or degrades a run on this machine, in plain words (empty: ready)."""
    return media.check()


def capabilities(refresh: bool = False) -> dict:
    return media.capabilities(refresh)


def find_clips(folder: str | Path) -> list[Path]:
    """The .mp4/.mkv/.mov clips directly in folder."""
    return media.list_clips(Path(folder))


def clip_info(clip: str | Path) -> dict:
    """Size, duration, fps, HDR and recording date of one clip."""
    return media.probe(Path(clip))


def detect(clips: list[Path], out: Path, workers: int = 4,
           progress: Progress | None = None, cancel: Event | None = None) -> list[dict]:
    """Find your kills in the clips not analyzed yet (resumable)."""
    return batch.detect_clips([Path(c) for c in clips], Path(out), workers, progress, cancel)


def calibrate(clips: list[Path], out: Path, n: int = 3, workers: int = 3,
              progress: Progress | None = None, cancel: Event | None = None) -> list[dict]:
    """Analyze the first n clips and return their records, each with the path
    of its debug sheet (one tile per row counted as yours) to show the user
    before the long run. The clips count as analyzed: analyze() skips them."""
    out = Path(out)
    first = [Path(c) for c in clips[:n]]
    detect(first, out, workers, progress, cancel)
    recs = batch.done_clips(out)
    return [{**recs[c.name], "sheet": str(out / "sheets" / f"{c.stem}.jpg")}
            for c in first if c.name in recs]


def label(out: Path, sheets: bool = False) -> dict:
    """Name the badge, weapon, agent and headshot of every kill; writes
    OUT/labels.json. Returns {"rows": n, "unknown": {kind: n}} (unknown
    elements are clustered in OUT/labels/new/<kind>/ to be named)."""
    out = Path(out)
    labels, unknown = _labels.label_all(out, sheets)
    (out / "labels.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
    return {"rows": len(labels), "unknown": unknown}


def plays(out: Path) -> list[dict]:
    """Group kills into scored plays; writes OUT/plays.json (best first)."""
    out = Path(out)
    ps, _ = _plays.build(out)
    (out / "plays.json").write_text(json.dumps(ps, indent=1), encoding="utf-8")
    return ps


def analyze(clips: list[Path], out: Path, workers: int = 4,
            progress: Progress | None = None, cancel: Event | None = None) -> list[dict]:
    """detect -> label -> plays. Returns the plays, best first."""
    detect(clips, out, workers, progress, cancel)
    _check_cancel(cancel)
    report(progress, 0, 0, "reading weapons, agents and badges")
    label(out)
    report(progress, 0, 0, "grouping kills into plays")
    return plays(out)


def montage(out: Path, spec: dict, vetoes: dict[str, set[str]] | None = None) -> dict:
    """Pick and order the plays for one montage spec (the keys of a
    [[montage]] in montages.example.toml); writes OUT/montages/<name>.json.
    Returns the document render() takes."""
    out = Path(out)
    _select.validate(spec)
    ps = json.loads((out / "plays.json").read_text(encoding="utf-8"))
    doc, st = _select.montage_doc(ps, spec, vetoes or {})
    (out / "montages").mkdir(exist_ok=True)
    (out / "montages" / f"{spec['name']}.json").write_text(json.dumps(doc, indent=1),
                                                          encoding="utf-8")
    return {**doc, "stats": st}


def render(doc: dict, clips: Path, out: Path, height: int = 1080, encoder: str = "auto",
           tonemap: str = "auto", workers: int = 2,
           progress: Progress | None = None, cancel: Event | None = None) -> dict:
    """Render a montage document (from montage()). Returns {"path", "plays", "seconds"}."""
    if not doc.get("plays"):
        raise ValueError(f"montage {doc.get('name')!r} has no plays to render")
    _render.configure(doc.get("height") or height, encoder, tonemap)
    return _render.render(doc, Path(clips), Path(out), workers, progress, cancel)
