import subprocess
from pathlib import Path

import pytest

from flashbacks.media import tool


@pytest.fixture(scope="session")
def clips(tmp_path_factory) -> Path:
    """A folder with two short synthetic clips (a test pattern and a tone):
    no kill feed, so no kills, but real video for probing and rendering."""
    d = tmp_path_factory.mktemp("clips")
    for name, src in [("Valorant 2025.05.10 - 03.38.00.03.DVR.mp4", "testsrc2"),
                      ("2025-06-01 20-15-00.mkv", "smptebars")]:
        subprocess.run([tool("ffmpeg"), "-v", "error", "-y",
                        "-f", "lavfi", "-i", f"{src}=s=1280x720:r=30:d=8",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:d=8",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-shortest", str(d / name)], check=True)
    (d / "notes.txt").write_text("not a clip")
    return d
