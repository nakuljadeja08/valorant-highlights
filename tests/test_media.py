from pathlib import Path

import pytest

from flashbacks import media


@pytest.mark.parametrize("name, want", [
    ("Valorant 2025.05.10 - 03.38.00.03.DVR.mp4", "2025.05.10 03.38.00"),   # NVIDIA
    ("2025-05-10 03-38-00.mkv", "2025.05.10 03.38.00"),                     # OBS
    ("VALORANT_2025-05-10_03-38-00.mp4", "2025.05.10 03.38.00"),            # Medal
    ("Replay_2025.05.10-03.38.mp4", "2025.05.10 03.38.00"),                 # AMD
    ("VALORANT_20250510_033800.mp4", "2025.05.10 03.38.00"),                # Outplayed-style
    ("Screen Recording 2025-05-10 at 03.38.00.mov", "2025.05.10 03.38.00"),  # Mac
    ("Screen Recording 2025-05-10 033800.mp4", "2025.05.10 03.38.00"),
    ("Valorant 2025.05.10 - 03.38.00.03.Kill.mp4", "2025.05.10 03.38.00"),  # NVIDIA app
    ("clip 2025_05_10.mp4", "2025.05.10 00.00.00"),
])
def test_clip_date_from_name(name, want):
    assert media.clip_date(Path(name)) == want


def test_clip_date_falls_back_to_creation_time(tmp_path):
    p = tmp_path / "my clip.mp4"
    p.write_bytes(b"")
    # converted to local time, so the day may shift by one
    assert media.clip_date(p, "2025-04-29T12:00:00.000000Z")[:10] in ("2025.04.29", "2025.04.30")
    # no date in the name and no creation time: the file's modified time
    assert media.clip_date(p)[:2] == "20"


def test_list_clips(clips):
    names = [c.name for c in media.list_clips(clips)]
    assert names == ["2025-06-01 20-15-00.mkv", "Valorant 2025.05.10 - 03.38.00.03.DVR.mp4"]


def test_probe(clips):
    info = media.probe(clips / "2025-06-01 20-15-00.mkv")
    assert (info["width"], info["height"], info["hdr"]) == (1280, 720, False)
    assert info["fps"] == 30 and 7.5 < info["duration"] < 8.5
    assert info["date"] == "2025.06.01 20.15.00"


def test_capabilities_find_a_working_encoder():
    c = media.capabilities(refresh=True)
    assert "x264" in c["encoders"] and c["encoder"] in c["encoders"]
    assert c["zscale"]


def test_display_name():
    assert media.display_name("Valorant 2025.05.10 - 03.38.00.03.DVR") == "2025.05.10 - 03.38.00.03.DVR"
    assert media.display_name("2025-06-01 20-15-00.mkv") == "2025-06-01 20-15-00"


@pytest.mark.parametrize("size, pad", [("1920x1080", None), ("1920x1200", None), ("1440x1080", None),
                                       ("1920x1080", "2520:1080"), ("2560x1440", "5120:1440")])
def test_kill_feed_crop_finds_the_game_picture(tmp_path, size, pad):
    """The feed crop sits at the right edge of the game's picture: the frame's
    edge for 16:9, 16:10 and 4:3, inside the black bars of an ultrawide one."""
    import subprocess

    from flashbacks import killfeed
    clip = tmp_path / "c.mp4"
    vf = f"pad={pad}:(ow-iw)/2:0:black" if pad else "null"
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    f"color=c=0x2060e0:s={size}:d=1:r=4", "-vf", vf, "-pix_fmt", "yuv420p",
                    str(clip)], check=True)
    _, crop = next(killfeed.frames(str(clip)))
    assert crop.shape == (killfeed.H, killfeed.W, 3)
    assert crop[:, -20:].mean() > 60          # the picture's colour, not a black bar
