"""Run the kill detector over a folder of clips, resumably and in parallel.

Appends one JSON line per clip to OUT/kills.jsonl (clips already there are
skipped, so it can be stopped and restarted), saves each kill's kill-feed row
to OUT/rows/, and a debug sheet per clip to OUT/sheets/.

usage: python -m highlights.batch FOLDER [--out out] [--workers 4]
"""
import argparse
import json
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import cv2

from .killfeed import debug_sheet, detect
from .media import color_transfer, tool


def probe(clip: Path) -> dict:
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:format=duration", "-of", "json", str(clip)],
        capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    s = j["streams"][0]
    return {"width": s["width"], "height": s["height"],
            "duration": round(float(j["format"]["duration"]), 2)}


def run_one(clip: str, out: str) -> dict:
    clip, out = Path(clip), Path(out)
    t0 = time.time()
    kills, spectated, shots, rows = detect(str(clip))
    debug_sheet(shots, out / "sheets" / f"{clip.stem}.jpg")
    for t, img in rows.items():
        cv2.imwrite(str(out / "rows" / f"{clip.stem}@{t:06.2f}.png"), img)
    return {"clip": clip.name, **probe(clip),
            "hdr": color_transfer(str(clip)) in ("smpte2084", "arib-std-b67"),
            "kills": kills, "spectated": spectated,
            "secs": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--out", default="out")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    out = Path(a.out)
    for sub in ("sheets", "rows"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    log = out / "kills.jsonl"
    done = set()
    if log.exists():
        done = {json.loads(l)["clip"] for l in log.read_text(encoding="utf-8").splitlines() if l.strip()}
    clips = [c for c in sorted(Path(a.folder).glob("*.mp4")) if c.name not in done]
    print(f"{len(done)} done, {len(clips)} to go, {a.workers} workers", flush=True)
    with ProcessPoolExecutor(a.workers) as ex, log.open("a", encoding="utf-8") as f:
        futs = {ex.submit(run_one, str(c), str(out)): c for c in clips}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                r = fut.result()
            except Exception as e:  # keep going; the clip is retried on the next run
                print(f"[{i}/{len(clips)}] FAILED {futs[fut].name}: {e}", flush=True)
                continue
            f.write(json.dumps(r) + "\n")
            f.flush()
            print(f"[{i}/{len(clips)}] {r['clip']}: {len(r['kills'])} kills "
                  f"({r['secs']}s)", flush=True)


if __name__ == "__main__":
    main()
