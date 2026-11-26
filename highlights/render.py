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


def hw(play: dict) -> list[str]:
    """ffmpeg options the play's filters need (a Vulkan device for libplacebo)."""
    return ["-init_hw_device", "vulkan"] if play["hdr"] and tonemap == "placebo" else []


# Slow-mo: the moment of a play's last kill plays at half speed. The source runs
# at ~120 fps, so half speed still shows ~60 real frames a second. The kill-feed
# row shows 0.25-1 s after the shot, so the window starts SLOW_BEFORE_S before it.
SLOW_BEFORE_S, SLOW_AFTER_S, SLOW = 1.25, 0.25, 2


def slow_window(play: dict) -> tuple[float, float] | None:
    """(from, to) in seconds from the segment start, or None if it doesn't fit."""
    k = play["kills"][-1] - play["start"]
    s0, s1 = max(0.1, k - SLOW_BEFORE_S), min(play["end"] - play["start"] - 0.1, k + SLOW_AFTER_S)
    return (round(s0, 3), round(s1, 3)) if s1 - s0 >= 0.5 else None


def footage(play: dict, slowmo: bool) -> tuple[str, float]:
    """filter_complex text from [0:v][0:a] to [vs][as]: SDR BT.709 at a constant
    60 fps, 48 kHz audio, with the last kill slowed. Returns (graph, duration)."""
    dur = play["end"] - play["start"]
    tm = TONEMAPS[tonemap] + "," if play["hdr"] else ""
    win = slow_window(play) if slowmo else None
    if not win:
        return f"[0:v]{tm}fps={FPS}[vs];[0:a]aresample=48000:async=1[as]", dur
    s0, s1 = win
    # pitch drops with the speed (asetrate), the usual slow-mo sound
    g = [f"[0:v]{tm}split=3[v1][v2][v3]",
         f"[v1]trim=0:{s0},setpts=PTS-STARTPTS[w1]",
         f"[v2]trim={s0}:{s1},setpts={SLOW}*(PTS-STARTPTS)[w2]",
         f"[v3]trim={s1},setpts=PTS-STARTPTS[w3]",
         f"[w1][w2][w3]concat=n=3:v=1:a=0,fps={FPS}[vs]",
         "[0:a]aresample=48000:async=1,asplit=3[b1][b2][b3]",
         f"[b1]atrim=0:{s0},asetpts=PTS-STARTPTS[c1]",
         f"[b2]atrim={s0}:{s1},asetpts=PTS-STARTPTS,asetrate={48000 // SLOW},"
         f"aresample=48000[c2]",
         f"[b3]atrim={s1},asetpts=PTS-STARTPTS[c3]",
         "[c1][c2][c3]concat=n=3:v=0:a=1[as]"]
    return ";".join(g), dur + (SLOW - 1) * (s1 - s0)


def segment(play: dict, clips: Path, cache: Path, enc: str, slowmo: bool = True) -> Path:
    """The play's footage as a 1440p60 SDR intermediate (cached by clip, times,
    slow-mo and, for HDR, the tone-mapping)."""
    stem = Path(play["clip"]).stem
    tm = f"-{tonemap}" if play["hdr"] else ""
    win = slow_window(play) if slowmo else None
    sm = f"-slow{win[0]:.2f}-{win[1]:.2f}" if win else ""
    path = cache / f"{stem}@{play['start']:.2f}-{play['end']:.2f}{tm}{sm}.mp4"
    if path.exists():
        return path
    graph, _ = footage(play, slowmo)
    fc = (f"{graph};[vs]scale={W}:{H}:force_original_aspect_ratio=decrease"
          f":out_color_matrix=bt709:out_range=tv,pad={W}:{H}:-1:-1:black,setsar=1[v]")
    tmp = path.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-t", f"{play['end'] - play['start']:.3f}",   # an input limit: slow-mo makes the output longer
         "-i", str(clips / play["clip"]),
         "-filter_complex", fc, "-map", "[v]", "-map", "[as]",
         *ENCODERS[enc]["mid"], *COLOR, *AUDIO, "-movflags", "+faststart", str(tmp)])
    tmp.replace(path)
    return path


# Title / outro cards: plain text on a dark background, silent.
CARD_S = 2.5
CARD_BG = "0x111418"
FONT = "C\\:/Windows/Fonts/bahnschrift.ttf"   # ffmpeg filter syntax: ':' escaped


def card(lines: list[str], cache: Path, enc: str) -> Path:
    """A CARD_S-second 1440p60 card: a big first line, smaller lines below."""
    import hashlib
    key = hashlib.sha1("\n".join(lines).encode()).hexdigest()[:10]
    path = cache / f"card-{key}.mp4"
    if path.exists():
        return path
    draws = []
    for i, text in enumerate(lines):
        tf = cache / f"card-{key}-{i}.txt"     # text from a file: no escaping trouble
        tf.write_text(text, encoding="utf-8")
        size, y = (120, "(h/2)-150") if i == 0 else (54, f"(h/2)+{10 + 80 * (i - 1)}")
        draws.append(f"drawtext=fontfile='{FONT}':textfile='{tf.as_posix()}':fontsize={size}"
                     f":fontcolor=white:x=(w-text_w)/2:y={y}")
    vf = ",".join(draws + [f"drawbox=x=(iw-360)/2:y=ih/2-12:w=360:h=6:color=white@0.8:t=fill",
                           "format=yuv420p"])
    tmp = path.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y",
         "-f", "lavfi", "-i", f"color=c={CARD_BG}:s={W}x{H}:r={FPS}:d={CARD_S}",
         "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={CARD_S}",
         "-vf", vf, "-shortest", *ENCODERS[enc]["mid"], *COLOR, *AUDIO, str(tmp)])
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


def short(play: dict, clips: Path, dest: Path, enc: str, slowmo: bool = True):
    """One 9:16 Short: the kill feed enlarged on top, the screen's centre below."""
    feed = (f"crop=ih*{FEED_X_W}:ih*{FEED_Y1 - FEED_Y0}:iw-ih*{FEED_X_W}:ih*{FEED_Y0},"
            f"scale={SHORT_W}:{FEED_H}")
    game = (f"crop=ih*{SHORT_W / GAME_H:.5f}:ih,scale={SHORT_W}:{GAME_H}")
    graph, dur = footage(play, slowmo)
    fc = (f"{graph};[vs]scale=out_color_matrix=bt709:out_range=tv,split[a][b];"
          f"[a]{feed}[feed];[b]{game}[game];[feed][game]vstack,setsar=1,"
          f"fade=t=in:d=0.3,fade=t=out:st={dur - 0.4:.3f}:d=0.4[v];[as]{LOUDNESS}[ao]")
    tmp = dest.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-t", f"{play['end'] - play['start']:.3f}",   # an input limit: slow-mo makes the output longer
         "-i", str(clips / play["clip"]),
         "-filter_complex", fc, "-map", "[v]", "-map", "[ao]",
         *ENCODERS[enc]["final"], *COLOR, *AUDIO, "-movflags", "+faststart", str(tmp)])
    tmp.replace(dest)


def render(doc: dict, clips: Path, out: Path, enc: str, workers: int) -> str:
    renders = out / "renders"
    renders.mkdir(exist_ok=True)
    plays = doc["plays"]
    slowmo = doc.get("slowmo", True)
    if doc.get("aspect") == "9:16":
        folder = renders / doc["name"]
        folder.mkdir(exist_ok=True)
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(lambda ip: short(ip[1], clips, folder / f"{ip[0]:02d}.mp4", enc, slowmo),
                        enumerate(plays, 1)))
        (folder / "plays.json").write_text(json.dumps(
            [{"short": f"{i:02d}.mp4", "id": p["id"]} for i, p in enumerate(plays, 1)],
            indent=1), encoding="utf-8")
        return f"{len(plays)} Shorts -> {folder}"
    cache = out / "segments"
    cache.mkdir(exist_ok=True)
    with ThreadPoolExecutor(workers) as ex:
        segs = list(ex.map(lambda p: segment(p, clips, cache, enc, slowmo), plays))
    kills = sum(len(p["kills"]) for p in plays)
    if doc.get("title"):
        sub = doc.get("subtitle", f"{len(plays)} plays · {kills} kills")
        segs.insert(0, card([doc["title"]] + ([sub] if sub else []), cache, enc))
    if doc.get("outro"):
        segs.append(card([doc["outro"]], cache, enc))
    music = Path(doc["music"]) if doc.get("music") else None
    if music and not music.exists():
        print(f"  warning: music {music} not found: rendering with game audio only")
        music = None
    dest = renders / f"{doc['name']}.mp4"
    total = assemble(segs, music, dest, enc)
    if music and (song := duration(music)) < total:
        print(f"  note: {music.name} is {song:.0f}s, the video {total:.0f}s: the song restarts at "
              f"{song:.0f}s (a shorter pick length would end the video with the song)")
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
