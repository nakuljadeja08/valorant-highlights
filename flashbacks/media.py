"""ffmpeg lookup, clip metadata, and what this machine's ffmpeg can do."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from functools import cache
from pathlib import Path

# Video files a recorder might produce. NVIDIA, AMD and Outplayed write .mp4;
# OBS defaults to .mkv; macOS tools write .mov.
VIDEO_EXTS = (".mp4", ".mkv", ".mov")

# VALORANT draws at most 16:9: on an ultrawide screen it adds black bars at the
# sides, and a recording of the whole screen keeps them. This ffmpeg filter cuts
# out the game's picture (the middle 16:9, kept even for yuv420p), so the kill
# feed is at the right edge again. Narrower clips (16:10, 4:3) pass unchanged.
GAME_AREA = ("crop='min(iw,trunc(ih*16/9/2)*2)':ih:'(iw-min(iw,trunc(ih*16/9/2)*2))/2':0")

# HDR10 / HLG -> SDR BT.709. Without this, HDR clips look washed out and their
# colours don't match thresholds tuned on SDR footage.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def home() -> Path:
    """Flashbacks' per-user folder: $FLASHBACKS_HOME, else ~/.flashbacks."""
    return Path(os.environ.get("FLASHBACKS_HOME") or Path.home() / ".flashbacks")


def _ffmpeg_dirs() -> list[str]:
    """Places ffmpeg is commonly installed but not always on PATH."""
    dirs = []
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:   # winget install Gyan.FFmpeg
            dirs += sorted(glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages",
                                                  "Gyan.FFmpeg*", "*", "bin")), reverse=True)
        dirs += [r"C:\ffmpeg\bin", os.path.expandvars(r"%ProgramData%\chocolatey\bin"),
                 os.path.expanduser(r"~\scoop\shims")]
    else:           # Homebrew (Apple Silicon, Intel), distro packages, snaps
        dirs += ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/snap/bin"]
    return dirs


@cache
def tool(name: str) -> str:
    """Path to ffmpeg/ffprobe: $FFMPEG_DIR, then PATH, then common install folders."""
    exe = name + (".exe" if os.name == "nt" else "")
    if d := os.environ.get("FFMPEG_DIR"):
        p = Path(d) / exe
        if p.exists():
            return str(p)
    if p := shutil.which(name):
        return p
    for d in _ffmpeg_dirs():
        p = Path(d) / exe
        if p.exists():
            return str(p)
    raise FileNotFoundError(f"{name} not found. {install_hint()}")


def install_hint() -> str:
    """How to install ffmpeg on this OS, in one line."""
    if os.name == "nt":
        how = "run  winget install Gyan.FFmpeg  in a terminal"
    elif sys.platform == "darwin":
        how = "run  brew install ffmpeg"
    else:
        how = "install it with your package manager, e.g.  sudo apt install ffmpeg"
    return (f"Flashbacks needs ffmpeg: {how}, then start Flashbacks again "
            "(or set FFMPEG_DIR to the folder that holds ffmpeg).")


def color_transfer(clip: str) -> str:
    return subprocess.run(
        [tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=color_transfer", "-of", "csv=p=0", clip],
        capture_output=True, text=True, check=True).stdout.strip()


def is_hdr(clip: str) -> bool:
    return color_transfer(clip) in ("smpte2084", "arib-std-b67")


# --- clips -------------------------------------------------------------------

def list_clips(folder: Path) -> list[Path]:
    """The video files directly in folder, sorted by name."""
    return sorted(p for p in Path(folder).iterdir()
                  if p.is_file() and p.suffix.lower() in VIDEO_EXTS and ".part." not in p.name)


def probe(clip: Path) -> dict:
    """Size, duration, frame rate, HDR and recording date of a clip."""
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,avg_frame_rate,color_transfer"
                          ":format=duration:format_tags=creation_time",
         "-of", "json", str(clip)],
        capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    s, f = j["streams"][0], j.get("format", {})
    num, _, den = s.get("avg_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den) if float(den or 0) else 0.0
    return {"width": s["width"], "height": s["height"],
            "duration": round(float(f["duration"]), 2), "fps": round(fps, 2),
            "hdr": s.get("color_transfer") in ("smpte2084", "arib-std-b67"),
            "date": clip_date(Path(clip), f.get("tags", {}).get("creation_time"))}


# Recorders put the date in the filename in different ways. Each pattern has
# groups y, mo, d and optionally h, mi, s.
DATE_PATTERNS = [
    # NVIDIA ShadowPlay / Instant Replay: "Valorant 2025.05.10 - 03.38.00.03.DVR.mp4"
    r"(?P<y>\d{4})\.(?P<mo>\d\d)\.(?P<d>\d\d) - (?P<h>\d\d)\.(?P<mi>\d\d)\.(?P<s>\d\d)",
    # OBS default: "2025-05-10 03-38-00.mkv"; Medal: "VALORANT_2025-05-10_03-38-00";
    # a Mac screen recording: "Screen Recording 2025-05-10 at 03.38.00.mov"
    r"(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d)(?:[ _T]| at )(?P<h>\d\d)[-.:](?P<mi>\d\d)[-.:](?P<s>\d\d)",
    # the time without separators: "Screen Recording 2025-05-10 033800.mp4"
    r"(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d)[ _](?P<h>[0-2]\d)(?P<mi>[0-5]\d)(?P<s>[0-5]\d)(?!\d)",
    # AMD ReLive / Adrenalin: "Replay_2025.05.10-03.38.mp4"
    r"(?P<y>\d{4})\.(?P<mo>\d\d)\.(?P<d>\d\d)-(?P<h>\d\d)\.(?P<mi>\d\d)",
    # Outplayed and others: "20250510_033800" or "20250510033800"
    r"(?<!\d)(?P<y>20\d\d)(?P<mo>[01]\d)(?P<d>[0-3]\d)[_-]?(?P<h>[0-2]\d)(?P<mi>[0-5]\d)(?P<s>[0-5]\d)(?!\d)",
    # a date alone: "2025-05-10", "2025.05.10", "2025_05_10"
    r"(?P<y>20\d\d)[-._](?P<mo>[01]\d)[-._](?P<d>[0-3]\d)",
]


def clip_date(clip: Path, creation_time: str | None = None) -> str:
    """'YYYY.MM.DD HH.MM.SS' for a clip: from its filename, else the container's
    creation_time, else the file's modified time. The format sorts as text."""
    for pat in DATE_PATTERNS:
        if m := re.search(pat, clip.name):
            g = m.groupdict()
            try:
                dt = datetime(int(g["y"]), int(g["mo"]), int(g["d"]), int(g.get("h") or 0),
                              int(g.get("mi") or 0), int(g.get("s") or 0))
            except ValueError:
                continue
            return dt.strftime("%Y.%m.%d %H.%M.%S")
    if creation_time:
        try:
            dt = datetime.fromisoformat(creation_time.replace("Z", "+00:00"))
            if dt.year > 2000:       # some recorders write 1970/1904 for "unknown"
                return dt.astimezone().strftime("%Y.%m.%d %H.%M.%S")
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(clip.stat().st_mtime).strftime("%Y.%m.%d %H.%M.%S")
    except OSError:
        return ""


def display_name(name: str) -> str:
    """A clip name or row key for labels on sheets, without a leading game name
    or a video extension: 'Valorant 2025.05.10 - 03.38.00.03.DVR@075.00' ->
    '2025.05.10 - 03.38.00.03.DVR@075.00'."""
    name = re.sub(r"(?i)\.(mp4|mkv|mov)$", "", name)
    return re.sub(r"(?i)^valorant[ _-]*", "", name)


def ffmpeg_path(path) -> str:
    """A file path for an ffmpeg filter option, to be put in single quotes:
    forward slashes, and the drive's ':' escaped ('C\\:/...')."""
    return Path(path).as_posix().replace(":", "\\:")


# --- what this ffmpeg can do -------------------------------------------------

# Encoders, best first. Each is tried with a tiny real encode, using the same
# options the renderer uses, so one that is compiled in but has no GPU behind
# it (or rejects an option) is skipped.
ENCODER_ORDER = ("nvenc", "qsv", "amf", "videotoolbox", "x264")


def _try(cmd: list[str], timeout: int = 30) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _filters() -> str:
    return subprocess.run([tool("ffmpeg"), "-hide_banner", "-filters"],
                          capture_output=True, text=True).stdout


def _encoder_works(opts: list[str]) -> bool:
    return _try([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                 "testsrc2=s=640x360:r=30:d=0.2", "-pix_fmt", "yuv420p", *opts,
                 "-f", "null", "-"])


def _placebo_works() -> bool:
    return _try([tool("ffmpeg"), "-v", "error", "-init_hw_device", "vulkan", "-f", "lavfi",
                 "-i", "testsrc2=s=320x180:r=30:d=0.1",
                 "-vf", "libplacebo=colorspace=bt709:format=yuv420p", "-f", "null", "-"])


def font() -> str | None:
    """A bold-ish sans font file for title cards and thumbnails."""
    if f := os.environ.get("FLASHBACKS_FONT"):
        return f
    if os.name == "nt":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        cands = [rf"{windir}\Fonts\{n}" for n in ("bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf")]
    elif sys.platform == "darwin":
        cands = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                 "/System/Library/Fonts/Helvetica.ttc", "/Library/Fonts/Arial.ttf"]
    else:
        cands = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"]
        if fc := shutil.which("fc-match"):
            p = subprocess.run([fc, "-f", "%{file}", "sans:bold"], capture_output=True, text=True)
            if p.returncode == 0 and p.stdout:
                cands.append(p.stdout.strip())
    return next((c for c in cands if Path(c).exists()), None)


ffmpeg_font = ffmpeg_path


def capabilities(refresh: bool = False) -> dict:
    """What the renderer can use here, probed once and cached in home():
    {"ffmpeg": path, "encoders": [...working, best first], "encoder": best,
     "placebo": bool, "zscale": bool, "tonemap": "placebo"|"zscale"|None, "font": path}"""
    from .render import ENCODERS  # the options to test with live with the renderer
    cache = home() / "capabilities.json"
    ff = tool("ffmpeg")
    key = f"{ff}|{os.path.getmtime(ff):.0f}"
    if not refresh and cache.exists():
        try:
            c = json.loads(cache.read_text(encoding="utf-8"))
            if c.get("key") == key:
                return c
        except (ValueError, OSError):
            pass
    filters = _filters()
    working = [e for e in ENCODER_ORDER if e in ENCODERS and _encoder_works(ENCODERS[e]["final"])]
    placebo = " libplacebo " in filters and _placebo_works()
    zscale = " zscale " in filters
    c = {"key": key, "ffmpeg": ff, "encoders": working,
         "encoder": working[0] if working else None,
         "placebo": placebo, "zscale": zscale,
         "tonemap": "placebo" if placebo else "zscale" if zscale else None,
         "font": font()}
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(c, indent=1), encoding="utf-8")
    except OSError:
        pass
    return c


def check() -> list[str]:
    """Problems that stop or degrade a run, in plain words (empty: all good)."""
    try:
        c = capabilities()
    except FileNotFoundError as e:
        return [str(e)]
    out = []
    if not c["encoders"]:
        out.append("ffmpeg can't encode H.264 here (no libx264 and no GPU encoder)")
    if not c["zscale"]:
        out.append("ffmpeg has no zscale filter: HDR clips can't be analyzed "
                   "(use a full build, e.g. gyan.dev 'full' or Homebrew ffmpeg)")
    if not c["font"]:
        out.append("no font found for title cards: set FLASHBACKS_FONT to a .ttf file")
    return out


def main():
    """flashbacks check: print what this machine's ffmpeg can do."""
    try:
        c = capabilities(refresh=True)
    except FileNotFoundError as e:
        print(f"problem:  {e}")
        return 1
    print(f"ffmpeg:   {c['ffmpeg']}")
    print(f"encoders: {', '.join(c['encoders']) or 'none'} (using {c['encoder']})")
    print(f"HDR tone-mapping: {c['tonemap'] or 'none'}")
    print(f"font:     {c['font']}")
    problems = check()
    for p in problems:
        print(f"problem:  {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
