"""Render the montages picked by flashbacks.select (M4).

For each play in OUT/montages/<name>.json:
  1. cut its segment once into a cached SDR intermediate (1080p60 by default)
     (OUT/segments/): HDR10 tone-mapped to BT.709, 16:10 pillarboxed to 16:9,
     ~120 fps variable-rate source resampled to a constant 60;
  2. join the segments with the montage's transition (a crossfade by default;
     see TRANSITIONS) for video and game audio, fade in
     from and out to black, and mix in the montage's music if the file exists
     (game audio ducked under it) -> OUT/renders/<name>.mp4.
A montage with aspect = "9:16" renders one Short per play instead:
OUT/renders/<name>/<nn>.mp4, 1080x1920, the kill feed enlarged on top and
the centre of the screen below.

The encoder (NVIDIA, Intel, AMD, Apple or libx264 on the CPU) and the HDR
tone-mapping (libplacebo on the GPU, else zscale) are picked from what works
on this machine; see `flashbacks check`.

usage: flashbacks render [NAME ...] --clips FOLDER [--out out]
                                   [--encoder auto|nvenc|qsv|amf|videotoolbox|x264]
                                   [--tonemap auto|placebo|zscale] [--height 1080]
                                   [--workers 2]
"""
import argparse
import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .jobs import Event, Progress, check, report
from .media import GAME_AREA, TONEMAP, capabilities, ffmpeg_font, ffmpeg_path, tool

FPS = 60
HEIGHTS = (720, 1080, 1440, 2160)
H = 1080                   # output height; the width follows at 16:9
W = H * 16 // 9
FADE_S = 0.4          # crossfade between plays
# transition = "..." in a montage: (ffmpeg xfade name, seconds). "cut" is a
# hard cut (no overlap); the others overlap the two plays for their seconds.
TRANSITIONS = {
    "fade": ("fade", FADE_S),          # crossfade
    "black": ("fadeblack", 0.6),       # dip to black
    "flash": ("fadewhite", 0.3),       # quick white flash
    "slide": ("slideleft", 0.35),      # the next play pushes in from the right
    "zoom": ("zoomin", 0.4),           # zoom into the next play
    "cut": (None, 0.0),                # hard cut
}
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
    "qsv": {"mid": ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "16"],
            "final": ["-c:v", "h264_qsv", "-preset", "slower", "-global_quality", "20",
                      "-profile:v", "high"]},
    "amf": {"mid": ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp",
                    "-qp_i", "16", "-qp_p", "16", "-qp_b", "16"],
            "final": ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                      "-qp_i", "19", "-qp_p", "21", "-qp_b", "23", "-profile:v", "high"]},
    "videotoolbox": {"mid": ["-c:v", "h264_videotoolbox", "-b:v", "80M"],
                     "final": ["-c:v", "h264_videotoolbox", "-b:v", "40M", "-profile:v", "high"]},
    "x264": {"mid": ["-c:v", "libx264", "-preset", "fast", "-crf", "14"],
             "final": ["-c:v", "libx264", "-preset", "slow", "-crf", "18"]},
}
encoder = "x264"
COLOR = ["-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
         "-color_trc", "bt709", "-color_range", "tv"]
AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def run(cmd: list[str], on_seconds=None):
    """Run ffmpeg. With on_seconds, call it with the seconds of output written
    so far, as ffmpeg reports them (-progress), about twice a second."""
    if on_seconds is None:
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(f"ffmpeg failed ({p.returncode}):\n{p.stderr[-2000:]}")
        return
    cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err: list[str] = []
    # drain stderr alongside, so a chatty ffmpeg can't block on a full pipe
    drain = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
    drain.start()
    for line in p.stdout:
        key, _, val = line.strip().partition("=")
        if key == "out_time_us" and val.isdigit():
            on_seconds(int(val) / 1e6)
    p.wait()
    drain.join()
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed ({p.returncode}):\n{''.join(err)[-2000:]}")


class Meter:
    """Render progress in whole percent of the video seconds to encode, summed
    over the parts encoding at once; reports only when the percent moves."""

    def __init__(self, progress: Progress | None, parts: dict, label: str = ""):
        self.progress, self.parts = progress, dict(parts)     # key -> seconds that part encodes
        self.total = max(sum(self.parts.values()), 1e-6)
        self.done = dict.fromkeys(self.parts, 0.0)
        self.label, self.pct = label, -1
        self.lock = threading.Lock()

    def at(self, key, seconds: float, label: str | None = None):
        with self.lock:
            self.done[key] = min(max(seconds, self.done[key]), self.parts[key])
            if label:
                self.label = label
            pct = min(99, int(100 * sum(self.done.values()) / self.total))
            if pct != self.pct:
                self.pct = pct
                report(self.progress, pct, 100, self.label)

    def finished(self, key, label: str | None = None):
        self.at(key, self.parts[key], label)

    def feed(self, key):
        """An on_seconds callback for run(), for this part."""
        return lambda s: self.at(key, s)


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
tonemap = "zscale"


def configure(height: int | None = None, enc: str = "auto", tm: str = "auto") -> dict:
    """Set the output height, encoder and tone-mapping for the next renders.
    'auto' picks the best that works on this machine. Returns the settings."""
    global H, W, encoder, tonemap
    if height:
        if height not in HEIGHTS:
            raise ValueError(f"height must be one of {HEIGHTS}")
        H, W = height, height * 16 // 9
    caps = capabilities() if "auto" in (enc, tm) else None
    if enc == "auto":
        if not caps["encoder"]:
            raise RuntimeError("no working H.264 encoder: see flashbacks check")
        enc = caps["encoder"]
    if enc not in ENCODERS:
        raise ValueError(f"encoder must be one of {sorted(ENCODERS)}")
    if tm == "auto":
        tm = caps["tonemap"] or "zscale"
    if tm not in TONEMAPS:
        raise ValueError(f"tonemap must be one of {sorted(TONEMAPS)}")
    encoder, tonemap = enc, tm
    return {"height": H, "encoder": encoder, "tonemap": tonemap}


def hw(play: dict) -> list[str]:
    """ffmpeg options the play's filters need (a Vulkan device for libplacebo)."""
    return ["-init_hw_device", "vulkan"] if play["hdr"] and tonemap == "placebo" else []


# Slow-mo: the moment of a play's last kill (or of every kill) plays at half
# speed, or a third or a quarter. The source runs at ~120 fps, so half speed
# still shows ~60 real frames a second (slower repeats frames). The kill-feed
# row shows 0.25-1 s after the shot, so a window starts SLOW_BEFORE_S before it.
SLOW_BEFORE_S, SLOW_AFTER_S, SLOW = 1.25, 0.25, 2
SLOW_SPEEDS = (2, 3, 4)                  # slowmo_speed: 1/2, 1/3 or 1/4 speed
SLOWMO = (True, False, "last", "every", "off")
Slow = tuple[str, int] | None            # ("last" or "every", speed), or None: real speed


def slow_of(doc: dict) -> Slow:
    """A montage's slow-mo: slowmo = true / "last" (the default), "every" or
    false / "off"; slowmo_speed = 2 (default), 3 or 4."""
    s = doc.get("slowmo", True)
    if s is False or s == "off":
        return None
    return ("last" if s is True else s), int(doc.get("slowmo_speed", SLOW))


def transition_of(doc: dict) -> tuple[str | None, float]:
    """(xfade name or None for a hard cut, overlap seconds) for a montage."""
    return TRANSITIONS[doc.get("transition", "fade")]


def slow_window(play: dict, k: float | None = None) -> tuple[float, float] | None:
    """(from, to) in seconds from the segment start around the kill at k (the
    play's last kill by default), or None if it doesn't fit."""
    k = (play["kills"][-1] if k is None else k) - play["start"]
    s0, s1 = max(0.1, k - SLOW_BEFORE_S), min(play["end"] - play["start"] - 0.1, k + SLOW_AFTER_S)
    return (round(s0, 3), round(s1, 3)) if s1 - s0 >= 0.5 else None


def slow_windows(play: dict, slow: Slow) -> list[tuple[float, float]]:
    """The slowed parts of a play, in order; kills close together share one."""
    if not slow:
        return []
    kills = play["kills"] if slow[0] == "every" else play["kills"][-1:]
    out: list[tuple[float, float]] = []
    for k in kills:
        if not (w := slow_window(play, k)):
            continue
        if out and w[0] <= out[-1][1]:         # overlaps the one before: merge
            out[-1] = (out[-1][0], max(out[-1][1], w[1]))
        else:
            out.append(w)
    return out


def play_length(play: dict, slow: Slow) -> float:
    """The play's length once slowed."""
    extra = sum(b - a for a, b in slow_windows(play, slow)) * ((slow[1] - 1) if slow else 0)
    return play["end"] - play["start"] + extra


def footage(play: dict, slow: Slow) -> tuple[str, float]:
    """filter_complex text from [0:v][0:a] to [vs][as]: SDR BT.709 at a constant
    60 fps, 48 kHz audio, with the kills slowed. Returns (graph, duration)."""
    tm = TONEMAPS[tonemap] + "," if play["hdr"] else ""
    wins = slow_windows(play, slow)
    if not wins:
        return f"[0:v]{GAME_AREA},{tm}fps={FPS}[vs];[0:a]aresample=48000:async=1[as]", play["end"] - play["start"]
    speed = slow[1]
    # pieces at real speed and slowed, in turn: (from, to or None for the end, slowed)
    pieces, t = [], 0.0
    for a, b in wins:
        if a > t:
            pieces.append((t, a, False))
        pieces.append((a, b, True))
        t = b
    pieces.append((t, None, False))
    n = len(pieces)
    g = [f"[0:v]{GAME_AREA},{tm}split={n}" + "".join(f"[v{i}]" for i in range(n)),
         "[0:a]aresample=48000:async=1,asplit=" + f"{n}" + "".join(f"[b{i}]" for i in range(n))]
    for i, (a, b, slowed) in enumerate(pieces):
        rng = f"{a}:{b}" if b is not None else f"{a}"
        g.append(f"[v{i}]trim={rng},setpts={speed if slowed else 1}*(PTS-STARTPTS)[w{i}]")
        # pitch drops with the speed (asetrate), the usual slow-mo sound
        pitch = f",asetrate={48000 // speed},aresample=48000" if slowed else ""
        g.append(f"[b{i}]atrim={rng},asetpts=PTS-STARTPTS{pitch}[c{i}]")
    g.append("".join(f"[w{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,fps={FPS}[vs]")
    g.append("".join(f"[c{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[as]")
    return ";".join(g), play_length(play, slow)


def segment(play: dict, clips: Path, cache: Path, slow: Slow = ("last", SLOW),
            on_seconds=None) -> Path:
    """The play's footage as an SDR intermediate at 60 fps (cached by clip,
    times, height, slow-mo and, for HDR, the tone-mapping)."""
    stem = Path(play["clip"]).stem
    tm = f"-{tonemap}" if play["hdr"] else ""
    sm = "".join(f"-slow{a:.2f}-{b:.2f}" for a, b in slow_windows(play, slow))
    if sm and slow[1] != SLOW:
        sm += f"x{slow[1]}"
    path = cache / f"{stem}@{play['start']:.2f}-{play['end']:.2f}-{H}p{tm}{sm}.mp4"
    if path.exists():
        return path
    graph, _ = footage(play, slow)
    fc = (f"{graph};[vs]scale={W}:{H}:force_original_aspect_ratio=decrease"
          f":out_color_matrix=bt709:out_range=tv,pad={W}:{H}:-1:-1:black,setsar=1[v]")
    tmp = path.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-t", f"{play['end'] - play['start']:.3f}",   # an input limit: slow-mo makes the output longer
         "-i", str(clips / play["clip"]),
         "-filter_complex", fc, "-map", "[v]", "-map", "[as]",
         *ENCODERS[encoder]["mid"], *COLOR, *AUDIO, "-movflags", "+faststart", str(tmp)], on_seconds)
    tmp.replace(path)
    return path


# Title / outro cards: plain text on a dark background, silent.
CARD_S = 2.5
CARD_BG = "0x111418"


def font() -> str:
    """The title font in ffmpeg filter syntax."""
    f = capabilities()["font"]
    if not f:
        raise RuntimeError("no font for title cards: set FLASHBACKS_FONT to a .ttf file")
    return ffmpeg_font(f)


def card(lines: list[str], cache: Path) -> Path:
    """A CARD_S-second card at the output size: a big first line, smaller lines below."""
    import hashlib
    key = hashlib.sha1("\n".join(lines + [str(H)]).encode()).hexdigest()[:10]
    path = cache / f"card-{key}.mp4"
    if path.exists():
        return path
    draws = []
    for i, text in enumerate(lines):
        tf = cache / f"card-{key}-{i}.txt"     # text from a file: no escaping trouble
        tf.write_text(text, encoding="utf-8")
        k = H / 1440                           # sizes were set at 1440p
        size, y = ((round(120 * k), f"(h/2)-{round(150 * k)}") if i == 0 else
                   (round(54 * k), f"(h/2)+{round((10 + 80 * (i - 1)) * k)}"))
        draws.append(f"drawtext=fontfile='{font()}':textfile='{ffmpeg_path(tf)}':fontsize={size}"
                     f":fontcolor=white:x=(w-text_w)/2:y={y}")
    bw, bh = round(360 * H / 1440), max(2, round(6 * H / 1440))
    vf = ",".join(draws + [f"drawbox=x=(iw-{bw})/2:y=ih/2-{round(12 * H / 1440)}:w={bw}:h={bh}"
                           ":color=white@0.8:t=fill",
                           "format=yuv420p"])
    tmp = path.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y",
         "-f", "lavfi", "-i", f"color=c={CARD_BG}:s={W}x{H}:r={FPS}:d={CARD_S}",
         "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={CARD_S}",
         "-vf", vf, "-shortest", *ENCODERS[encoder]["mid"], *COLOR, *AUDIO, str(tmp)])
    tmp.replace(path)
    return path


def joined_seconds(durs: list[float], overlap: float = FADE_S) -> float:
    """How long the segments are once joined, each transition overlapping two."""
    return sum(durs) - overlap * max(0, len(durs) - 1)


def assemble(segs: list[Path], music: Path | None, dest: Path, on_seconds=None,
             transition: str = "fade"):
    """Join the segments with the transition; mix in music if given."""
    durs = [duration(s) for s in segs]
    n = len(segs)
    inputs = [a for s in segs for a in ("-i", str(s))]
    parts, v, a = [], "[0:v]", "[0:a]"
    xf, overlap = TRANSITIONS[transition]
    if xf is None:                          # hard cuts: one after the other
        if n > 1:
            parts.append("".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
            v, a = "[vc]", "[ac]"
        total = sum(durs)
    else:
        t = durs[0]
        for i in range(1, n):
            off = t - overlap
            parts.append(f"{v}[{i}:v]xfade=transition={xf}:duration={overlap}:offset={off:.3f}[v{i}]")
            parts.append(f"{a}[{i}:a]acrossfade=d={overlap}:c1=tri:c2=tri[a{i}]")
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
         "-map", "[vout]", "-map", "[aout]", "-r", str(FPS), *ENCODERS[encoder]["final"], *COLOR,
         *AUDIO, "-movflags", "+faststart", str(tmp)], on_seconds)
    tmp.replace(dest)
    return total


def short(play: dict, clips: Path, dest: Path, slow: Slow = ("last", SLOW), on_seconds=None):
    """One 9:16 Short: the kill feed enlarged on top, the screen's centre below."""
    feed = (f"crop=ih*{FEED_X_W}:ih*{FEED_Y1 - FEED_Y0}:iw-ih*{FEED_X_W}:ih*{FEED_Y0},"
            f"scale={SHORT_W}:{FEED_H}")
    game = (f"crop=ih*{SHORT_W / GAME_H:.5f}:ih,scale={SHORT_W}:{GAME_H}")
    graph, dur = footage(play, slow)
    fc = (f"{graph};[vs]scale=out_color_matrix=bt709:out_range=tv,split[a][b];"
          f"[a]{feed}[feed];[b]{game}[game];[feed][game]vstack,setsar=1,"
          f"fade=t=in:d=0.3,fade=t=out:st={dur - 0.4:.3f}:d=0.4[v];[as]{LOUDNESS}[ao]")
    tmp = dest.with_suffix(".part.mp4")
    run([tool("ffmpeg"), "-v", "error", "-y", *hw(play), "-ss", f"{play['start']:.3f}",
         "-t", f"{play['end'] - play['start']:.3f}",   # an input limit: slow-mo makes the output longer
         "-i", str(clips / play["clip"]),
         "-filter_complex", fc, "-map", "[v]", "-map", "[ao]",
         *ENCODERS[encoder]["final"], *COLOR, *AUDIO, "-movflags", "+faststart", str(tmp)], on_seconds)
    tmp.replace(dest)


def _run_all(fn, items, workers: int, meter: Meter, cancel, what: str) -> list:
    """fn(i, item) over items on `workers` threads, in order, marking each
    finished one on the meter and stopping (after the ones running) when cancel
    is set."""
    results = [None] * len(items)
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fn, i, it): i for i, it in enumerate(items)}
        try:
            for n, fut in enumerate(as_completed(futs), 1):
                results[futs[fut]] = fut.result()
                meter.finished(futs[fut], f"{what} {n} of {len(items)} done")
                check(cancel)
        except BaseException:
            for f in futs:
                f.cancel()
            raise
    return results


def render(doc: dict, clips: Path, out: Path, workers: int = 2,
           progress: Progress | None = None, cancel: Event | None = None) -> dict:
    """Render one montage document (from flashbacks.select). Call configure()
    first; the document's own "height" wins over it. Returns
    {"path": file or folder, "plays": n, "seconds": length (None for Shorts)}."""
    if doc.get("height"):
        configure(doc["height"], encoder, tonemap)
    renders = out / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    plays = doc["plays"]
    slow = slow_of(doc)
    lengths = [play_length(p, slow) for p in plays]       # seconds each play encodes to
    if doc.get("aspect") == "9:16":
        folder = renders / doc["name"]
        folder.mkdir(exist_ok=True)
        meter = Meter(progress, dict(enumerate(lengths)), "encoding the Shorts")
        _run_all(lambda i, p: short(p, clips, folder / f"{i + 1:02d}.mp4", slow, meter.feed(i)),
                 plays, workers, meter, cancel, "Short")
        report(progress, 100, 100, "done")
        (folder / "plays.json").write_text(json.dumps(
            [{"short": f"{i:02d}.mp4", "id": p["id"]} for i, p in enumerate(plays, 1)],
            indent=1), encoding="utf-8")
        return {"path": folder, "plays": len(plays), "seconds": None}
    cache = out / "segments"
    cache.mkdir(exist_ok=True)
    # the work: each play's footage, then the whole video again when joining
    transition = doc.get("transition", "fade")
    overlap = TRANSITIONS[transition][1]
    meter = Meter(progress, {**dict(enumerate(lengths)), "join": joined_seconds(lengths, overlap)},
                  "encoding the plays")
    segs = _run_all(lambda i, p: segment(p, clips, cache, slow, meter.feed(i)), plays, workers,
                    meter, cancel, "play")
    kills = sum(len(p["kills"]) for p in plays)
    if doc.get("title"):
        sub = doc.get("subtitle", f"{len(plays)} plays · {kills} kills")
        segs.insert(0, card([doc["title"]] + ([sub] if sub else []), cache))
    if doc.get("outro"):
        segs.append(card([doc["outro"]], cache))
    music = Path(doc["music"]) if doc.get("music") else None
    if music and not music.exists():
        print(f"  warning: music {music} not found: rendering with game audio only")
        music = None
    check(cancel)
    meter.at("join", 0, "joining the plays")
    dest = renders / f"{doc['name']}.mp4"
    # the joined video also has the cards: scale its seconds to the estimate
    join_s = joined_seconds([duration(s) for s in segs], overlap) or 1
    total = assemble(segs, music, dest,
                     lambda s: meter.at("join", s * meter.parts["join"] / join_s), transition)
    report(progress, 100, 100, "done")
    if music and (song := duration(music)) < total:
        print(f"  note: {music.name} is {song:.0f}s, the video {total:.0f}s: the song restarts at "
              f"{song:.0f}s (a shorter pick length would end the video with the song)")
    return {"path": dest, "plays": len(plays), "seconds": round(total, 2)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", help="montages to render (default: all)")
    ap.add_argument("--clips", required=True, help="folder of the source clips")
    ap.add_argument("--out", default="out", help="folder holding montages/ (from flashbacks.select)")
    ap.add_argument("--encoder", choices=["auto", *ENCODERS], default="auto")
    ap.add_argument("--tonemap", choices=["auto", *TONEMAPS], default="auto",
                    help="HDR->SDR: placebo (GPU, Vulkan) or zscale (CPU); auto picks placebo if it works")
    ap.add_argument("--height", type=int, choices=HEIGHTS, default=1080,
                    help="output height (a montage's own height = ... wins)")
    ap.add_argument("--workers", type=int, default=2, help="segments encoded at once")
    a = ap.parse_args()
    out = Path(a.out)
    docs = sorted((out / "montages").glob("*.json"))
    if a.names:
        docs = [d for d in docs if d.stem in a.names]
        missing = set(a.names) - {d.stem for d in docs}
        if missing:
            raise SystemExit(f"no such montage(s): {sorted(missing)}; run flashbacks.select first")
    for d in docs:
        doc = json.loads(d.read_text(encoding="utf-8"))
        if not doc["plays"]:
            print(f"{doc['name']}: no plays, skipped")
            continue
        settings = configure(a.height, a.encoder, a.tonemap)
        t0 = time.time()
        r = render(doc, Path(a.clips), out, a.workers)
        what = (f"{r['plays']} Shorts" if r["seconds"] is None
                else f"{r['plays']} plays, {r['seconds']:.1f}s")
        print(f"{doc['name']}: {what} -> {r['path']} ({H}p, {settings['encoder']}, "
              f"{time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
