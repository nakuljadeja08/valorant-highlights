"""Run the kill detector over a folder of clips, resumably and in parallel.

Appends one JSON line per clip to OUT/kills.jsonl (clips already there are
skipped, so it can be stopped and restarted), saves each kill's kill-feed row
to OUT/rows/, and a debug sheet per clip to OUT/sheets/. Reads .mp4, .mkv and
.mov files.

usage: python -m flashbacks.batch FOLDER [--out out] [--workers 4] [--first N]
"""
import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import cv2

from .jobs import Event, Progress, check, printer, report
from .killfeed import debug_sheet, detect
from .media import list_clips, probe


def run_one(clip: str, out: str) -> dict:
    clip, out = Path(clip), Path(out)
    t0 = time.time()
    info = probe(clip)
    kills, deaths, shots, rows = detect(str(clip))
    debug_sheet(shots, out / "sheets" / f"{clip.stem}.jpg")
    for t, img in rows.items():
        cv2.imwrite(str(out / "rows" / f"{clip.stem}@{t:06.2f}.png"), img)
    r = {"clip": clip.name, **info, "kills": kills, "deaths": deaths,
         "secs": round(time.time() - t0, 1)}
    if not kills and not deaths:
        # Nothing at all in a whole clip usually means a setting the detector
        # doesn't know (a stretched resolution, a colorblind mode) or a clip
        # without a kill feed. Flag it so the user can check the debug sheet.
        r["note"] = "no kill-feed rows found"
    return r


def done_clips(out: Path) -> dict[str, dict]:
    """Clips already in OUT/kills.jsonl, by file name."""
    log = out / "kills.jsonl"
    if not log.exists():
        return {}
    recs = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {r["clip"]: r for r in recs}


def detect_clips(clips: list[Path], out: Path, workers: int = 4,
                 progress: Progress | None = None, cancel: Event | None = None) -> list[dict]:
    """Analyze the clips not yet in OUT/kills.jsonl and append them to it.
    Returns the new records. A clip that fails is reported and skipped (it is
    retried on the next run); cancelling keeps every clip already finished."""
    out = Path(out)
    for sub in ("sheets", "rows"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    done = done_clips(out)
    todo = [c for c in clips if c.name not in done]
    names = [c.name for c in clips]
    if len(set(names)) != len(names):
        raise ValueError("two clips share a file name: results are keyed by name")
    report(progress, 0, len(todo), f"{len(done)} clips already analyzed, {len(todo)} to go")
    new = []
    if not todo:
        return new
    with ProcessPoolExecutor(min(workers, len(todo))) as ex, \
            (out / "kills.jsonl").open("a", encoding="utf-8") as f:
        futs = {ex.submit(run_one, str(c), str(out)): c for c in todo}
        try:
            for i, fut in enumerate(as_completed(futs), 1):
                clip = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:  # keep going; the clip is retried on the next run
                    report(progress, i, len(todo), f"FAILED {clip.name}: {e}")
                    continue
                f.write(json.dumps(r) + "\n")
                f.flush()
                new.append(r)
                note = f" ({r['note']})" if "note" in r else ""
                report(progress, i, len(todo),
                       f"{r['clip']}: {len(r['kills'])} kills in {r['secs']}s{note}")
                check(cancel)
        except BaseException:
            ex.shutdown(wait=True, cancel_futures=True)
            raise
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--out", default="out")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--first", type=int, help="only the first N clips (a quick check)")
    a = ap.parse_args()
    clips = list_clips(Path(a.folder))
    if a.first:
        clips = clips[:a.first]
    if not clips:
        raise SystemExit(f"no .mp4/.mkv/.mov clips in {a.folder}")
    print(f"{len(clips)} clips, {a.workers} workers", flush=True)
    detect_clips(clips, Path(a.out), a.workers, printer())


if __name__ == "__main__":
    main()
