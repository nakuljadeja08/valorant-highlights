"""Render the montages picked by highlights.select (M4).

For each play in OUT/montages/<name>.json:
  1. cut its segment once into a cached 1440p60 SDR intermediate
     (OUT/segments/): HDR10 tone-mapped to BT.709, 16:10 pillarboxed to 16:9,
     ~120 fps variable-rate source resampled to a constant 60;
  2. join the segments with short crossfades (video and game audio), fade in
     from and out to black, and mix in the montage's music if the file exists
     (game audio ducked under it) -> OUT/renders/<name>.mp4.
A montage with aspect = "9:16" renders one Short per play instead:
OUT/renders/<name>/<nn>.mp4, 1080x1920, the kill feed enlarged on top and
the centre of the screen below.

usage: python -m highlights.render [NAME ...] --clips FOLDER [--out out]
                                   [--encoder nvenc|x264] [--tonemap placebo|zscale]
                                   [--workers 2]
"""
import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .media import TONEMAP, tool

W, H, FPS = 2560, 1440, 60
FADE_S = 0.4          # crossfade between plays
EDGE_FADE_S = 0.6     # fade in from / out to black at the ends
GAME_UNDER_MUSIC = 0.35   # game audio level while music plays
# YouTube plays everything at about -14 LUFS; gunshots peaked at 0 dB (clipping)
# before this. loudnorm works at 192 kHz, so resample back after it; its
# one-pass peak target isn't strict (+0.3 dB on aces-and-4ks), so a limiter
# holds -1.5 dB (0.84).
LOUDNESS = ("loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
            "alimiter=limit=0.84:level=disabled")
# Shorts: the kill feed (top-right of the source, sized from the screen height,
# as in killfeed.py) on top, the centre of the screen below.
SHORT_W, SHORT_H = 1080, 1920
FEED_X_W = 0.5333                # feed width, as a fraction of screen height
FEED_Y0, FEED_Y1 = 0.085, 0.31   # rows 1-6 of the feed, as fractions of height
FEED_H = round(SHORT_W * (FEED_Y1 - FEED_Y0) / FEED_X_W / 2) * 2
GAME_H = SHORT_H - FEED_H

ENCODERS = {
    # intermediates: near-lossless; finals: high quality for upload
    "nvenc": {"mid": ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr",
                      "-cq", "16", "-b:v", "0", "-profile:v", "high"],
              "final": ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr",
                        "-cq", "19", "-b:v", "0", "-maxrate", "80M", "-bufsize", "160M",
                        "-profile:v", "high", "-bf", "3"]},
    "x264": {"mid": ["-c:v", "libx264", "-preset", "fast", "-crf", "14"],
             "final": ["-c:v", "libx264", "-preset", "slow", "-crf", "18"]},
}
COLOR = ["-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
         "-color_trc", "bt709", "-color_range", "tv"]
AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def run(cmd: list[str]):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed ({p.returncode}):\n{p.stderr[-2000:]}")


def duration(path: Path) -> float:
    return float(subprocess.run(
        [tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout)


# HDR10 -> SDR for the video. libplacebo's BT.2390 curve (on the GPU, via
# Vulkan) keeps the game's brightness and colour; the detector's zscale/hable
# chain (media.TONEMAP) looks dim and grey on screen, but stays the fallback
# (--tonemap zscale) and stays what the detector uses: its thresholds were
# tuned on it.
PLACEBO = ("libplacebo=tonemapping=bt.2390:colorspace=bt709:color_primaries=bt709"
           ":color_trc=bt709:range=tv:format=yuv420p")
TONEMAPS = {"placebo": PLACEBO, "zscale": TONEMAP}
tonemap = "placebo"


def sdr(play: dict) -> str:
    """Filter prefix that gives SDR BT.709 frames at a constant 60 fps."""
    tm = TONEMAPS[tonemap] + "," if play["hdr"] else ""
    return f"{tm}fps={FPS}"


def hw(play: dict) -> list[str]:
    """ffmpeg options the play's filters need (a Vulkan device for libplacebo)."""
    return ["-init_hw_device", "vulkan"] if play["hdr"] and tonemap == "placebo" else []


def segment(play: dict, clips: Path, cache: Path, enc: str) -> Path:
    """The play's footage as a 1440p60 SDR intermediate (cached by clip, times
    and, for HDR, the tone-mapping)."""
    stem = Path(play["clip"]).stem
    tm = f"-{tonemap}" if play["hdr"] else ""
    path = cache / f"{stem}@{play['start']:.2f}-{play['end']:.2f}{tm}.mp4"
    if path.exists():
        return path
    vf = (f"{sdr(play)},scale={W}:{H}:force_original_aspect_ratio=decrease"
          f":out_color_matrix=bt709:out_range=tv,pad={W}:{H}:-1:-1:black,setsar=1")
    tmp = path.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-i", str(clips / play["clip"]), "-t", f"{play['end'] - play['start']:.3f}",
         "-vf", vf, "-af", "aresample=48000:async=1", *ENCODERS[enc]["mid"], *COLOR, *AUDIO,
         "-movflags", "+faststart", str(tmp)])
    tmp.replace(path)
    return path


def assemble(segs: list[Path], music: Path | None, dest: Path, enc: str):
    """Crossfade the segments into one video; mix in music if given."""
    durs = [duration(s) for s in segs]
    n = len(segs)
    inputs = [a for s in segs for a in ("-i", str(s))]
    parts, v, a = [], "[0:v]", "[0:a]"
    t = durs[0]
    for i in range(1, n):
        off = t - FADE_S
        parts.append(f"{v}[{i}:v]xfade=transition=fade:duration={FADE_S}:offset={off:.3f}[v{i}]")
        parts.append(f"{a}[{i}:a]acrossfade=d={FADE_S}:c1=tri:c2=tri[a{i}]")
        v, a = f"[v{i}]", f"[a{i}]"
        t = off + durs[i]
    total = t
    parts.append(f"{v}fade=t=in:d={EDGE_FADE_S},fade=t=out:st={total - EDGE_FADE_S:.3f}"
                 f":d={EDGE_FADE_S},format=yuv420p[vout]")
    game = f"{a}afade=t=in:d={EDGE_FADE_S},afade=t=out:st={total - EDGE_FADE_S:.3f}:d={EDGE_FADE_S}"
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        parts.append(f"{game},volume={GAME_UNDER_MUSIC}[game]")
        parts.append(f"[{n}:a]atrim=0:{total:.3f},afade=t=in:d=1,"
                     f"afade=t=out:st={max(0.0, total - 2.5):.3f}:d=2.5[mus]")
        parts.append("[mus][game]amix=inputs=2:duration=first:normalize=0[mix]")
    else:
        parts.append(f"{game}[mix]")
    parts.append(f"[mix]{LOUDNESS}[aout]")
    tmp = dest.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *inputs, "-filter_complex", ";".join(parts),
         "-map", "[vout]", "-map", "[aout]", "-r", str(FPS), *ENCODERS[enc]["final"], *COLOR,
         *AUDIO, "-movflags", "+faststart", str(tmp)])
    tmp.replace(dest)
    return total


def short(play: dict, clips: Path, dest: Path, enc: str):
    """One 9:16 Short: the kill feed enlarged on top, the screen's centre below."""
    feed = (f"crop=ih*{FEED_X_W}:ih*{FEED_Y1 - FEED_Y0}:iw-ih*{FEED_X_W}:ih*{FEED_Y0},"
            f"scale={SHORT_W}:{FEED_H}")
    game = (f"crop=ih*{SHORT_W / GAME_H:.5f}:ih,scale={SHORT_W}:{GAME_H}")
    fc = (f"[0:v]{sdr(play)},scale=out_color_matrix=bt709:out_range=tv,split[a][b];"
          f"[a]{feed}[feed];[b]{game}[game];[feed][game]vstack,setsar=1,"
          f"fade=t=in:d=0.3,fade=t=out:st={play['end'] - play['start'] - 0.4:.3f}:d=0.4[v]")
    tmp = dest.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-i", str(clips / play["clip"]), "-t", f"{play['end'] - play['start']:.3f}",
         "-filter_complex", fc, "-map", "[v]", "-map", "0:a",
         "-af", f"aresample=48000:async=1,{LOUDNESS}", *ENCODERS[enc]["final"], *COLOR, *AUDIO,
         "-movflags", "+faststart", str(tmp)])
    tmp.replace(dest)


def render(doc: dict, clips: Path, out: Path, enc: str, workers: int) -> str:
    renders = out / "renders"
    renders.mkdir(exist_ok=True)
    plays = doc["plays"]
    if doc.get("aspect") == "9:16":
        folder = renders / doc["name"]
        folder.mkdir(exist_ok=True)
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(lambda ip: short(ip[1], clips, folder / f"{ip[0]:02d}.mp4", enc),
                        enumerate(plays, 1)))
        (folder / "plays.json").write_text(json.dumps(
            [{"short": f"{i:02d}.mp4", "id": p["id"]} for i, p in enumerate(plays, 1)],
            indent=1), encoding="utf-8")
        return f"{len(plays)} Shorts -> {folder}"
    cache = out / "segments"
    cache.mkdir(exist_ok=True)
    with ThreadPoolExecutor(workers) as ex:
        segs = list(ex.map(lambda p: segment(p, clips, cache, enc), plays))
    music = Path(doc["music"]) if doc.get("music") else None
    if music and not music.exists():
        print(f"  warning: music {music} not found: rendering with game audio only")
        music = None
    dest = renders / f"{doc['name']}.mp4"
    total = assemble(segs, music, dest, enc)
    return f"{len(plays)} plays, {total:.1f}s -> {dest}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", help="montages to render (default: all)")
    ap.add_argument("--clips", required=True, help="folder of the source clips")
    ap.add_argument("--out", default="out", help="folder holding montages/ (from highlights.select)")
    ap.add_argument("--encoder", choices=ENCODERS, default="nvenc")
    ap.add_argument("--tonemap", choices=TONEMAPS, default="placebo",
                    help="HDR->SDR: placebo (GPU, Vulkan; default) or zscale (CPU)")
    ap.add_argument("--workers", type=int, default=2, help="segments encoded at once")
    a = ap.parse_args()
    global tonemap
    tonemap = a.tonemap
    out = Path(a.out)
    docs = sorted((out / "montages").glob("*.json"))
    if a.names:
        docs = [d for d in docs if d.stem in a.names]
        missing = set(a.names) - {d.stem for d in docs}
        if missing:
            raise SystemExit(f"no such montage(s): {sorted(missing)}; run highlights.select first")
    for d in docs:
        doc = json.loads(d.read_text(encoding="utf-8"))
        if not doc["plays"]:
            print(f"{doc['name']}: no plays, skipped")
            continue
        t0 = time.time()
        msg = render(doc, Path(a.clips), out, a.encoder, a.workers)
        print(f"{doc['name']}: {msg} ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
