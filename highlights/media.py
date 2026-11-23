"""ffmpeg/ffprobe lookup and clip metadata."""
import glob
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

# HDR10 / HLG -> SDR BT.709. Without this, HDR clips look washed out and their
# colours don't match thresholds tuned on SDR footage.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


@lru_cache(maxsize=None)
def tool(name: str) -> str:
    """Path to ffmpeg/ffprobe: $FFMPEG_DIR, then PATH, then a winget install."""
    exe = name + (".exe" if os.name == "nt" else "")
    if d := os.environ.get("FFMPEG_DIR"):
        p = Path(d) / exe
        if p.exists():
            return str(p)
    if p := shutil.which(name):
        return p
    local = os.environ.get("LOCALAPPDATA")
    if local:
        hits = glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages",
                                      "Gyan.FFmpeg*", "*", "bin", exe))
        if hits:
            return sorted(hits)[-1]
    raise FileNotFoundError(f"{name} not found: install ffmpeg or set FFMPEG_DIR")


def color_transfer(clip: str) -> str:
    return subprocess.run(
        [tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=color_transfer", "-of", "csv=p=0", clip],
        capture_output=True, text=True, check=True).stdout.strip()


def is_hdr(clip: str) -> bool:
    return color_transfer(clip) in ("smpte2084", "arib-std-b67")
