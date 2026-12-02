# Compatibility

What Flashbacks has been checked on, how, and what is still unknown. If your
setup isn't here, or detection misses kills on it, please open an issue (see
[CONTRIBUTING.md](../CONTRIBUTING.md)): a few clips' worth of results is enough
to add a row.

## In short

- **Works:** 16:9 and 16:10 at 1080p and up, 4K, ultrawide screens (VALORANT's
  black bars are cut off), native 4:3, 30 to ~120 fps, SDR and HDR, any
  in-game name.
- **Works less well:** 720p misses about half the kills and adds a few false
  ones; heavily compressed recordings and 4:3 stretched to fill a 16:9
  recording miss some.
- **Untested:** colorblind modes, other game languages, AMD and Apple
  encoders, macOS.

Record at 1080p or more with your recorder's normal (high-quality) settings.

## How it was checked

1. **Real clips.** One player's library of NVIDIA Instant Replay clips:
   1920×1080, 2560×1440, 1920×1200 and 2560×1600, SDR and HDR10, recorded at
   about 120 fps. 26/26 kills found on 7 clips checked by hand, 0 false kills;
   the labels (weapon, agent, victim) on 334 kill-feed rows are checked against
   named examples. A spread of 40 clips from the same library is run before
   and after each change to detection, and every kill that differs is looked
   at.
2. **Copies of real clips in other shapes** (2026-12-01). Two plays with 11
   known kills (from the full original recordings) were cut out and re-made the
   way other setups would record them, then detected again. A kill counts as
   found within 1 s of the known time; "extra" is a kill that isn't there (a
   duplicate or a late, second read).

The copies are re-encoded once more than a real recording would be, so they
are a little harsher than real recordings.

| Setup | Size | Found | Extra | Before the small-clip fix |
|---|---|---|---|---|
| Original size, re-encoded | 2560×1440 | 11/11 | 0 | 10/11, 2 extra |
| 4K | 3840×2160 | 10/11 | 0 | 10/11, 1 extra |
| 30 fps | 2560×1440 | 10/11 | 1 | 11/11, 1 extra |
| Native 4:3 | 1920×1440 | 10/11 | 0 | 9/11, 4 extra |
| 4:3 stretched to 16:9 (display capture) | 2560×1440 | 9/11 | 0 | 9/11, 0 extra |
| Shrunk to 1080p | 1920×1080 | 10/11 | 1 | 8/11, 2 extra |
| Shrunk to 720p | 1280×720 | 6/11 | 3 | 5/11, 1 extra |
| 3 Mbit/s | 2560×1440 | 10/11 | 3 | 6/11, 2 extra |

Ultrawide copies (a 16:9 picture between black bars, as VALORANT draws on an
ultrawide screen), on the 16:9 play's 5 kills:

| Setup | Size | Found |
|---|---|---|
| 21:9 | 3440×1440 | 5/5 |
| 32:9 | 5120×1440 | 5/5 |
| 21:9 | 2520×1080 | 5/5 |

Before this check, ultrawide recordings found nothing: the kill feed was looked
for at the frame's right edge, inside the black bar. Detection and rendering
now cut out the game's picture first (`media.GAME_AREA`).

## Details

### Screen shape and resolution

The HUD scales with the screen's height and the kill feed sits at the right
edge, so the crop is sized from the height. 16:9, 16:10 and native 4:3 (the
game drawn at 4:3, recorded at 4:3) all line up.

- **Ultrawide:** works, see above. Rendered montages show the 16:9 picture
  without the bars.
- **4:3 stretched** to fill a 16:9 recording (what a display capture of a
  stretched game shows): the feed is drawn wider than the crop expects. It
  found 9/11 here; recording the game itself at 4:3 (game capture) is safer.
- **5:4** and other shapes: untested.
- **720p:** the outline that marks your rows is a pixel or two thick. Shrunk,
  it smears over several pixel rows with only part of it yellow on each, so a
  row that isn't found as it is gets a second look with each line counted over
  3 rows (`killfeed.lines_of`). That helps compression a lot more than 720p,
  which still misses about half the kills: record at 1080p or more.

### Frame rate and quality

Detection samples 4 frames a second, so 30, 60, 120 or variable frame rate
all work. Compression matters more: at 3 Mbit/s (1440p) blocky artefacts
break the outline up. With the second look described above, 10 of 11 kills
are found, with a few false ones. Recorders' default high-quality settings are
far above that.

### HDR

HDR10 and HLG clips are tone-mapped to SDR before detection and in the
renders: with libplacebo on the GPU when Vulkan works, else with zscale on the
CPU. Both were checked on an HDR10 play and give the same picture.

### Video encoders

`flashbacks check` lists what works on your computer and picks the fastest.

| Encoder | Status |
|---|---|
| NVIDIA NVENC | Used for real renders |
| libx264 (CPU) | Used by the tests on Windows and in CI on Linux |
| Intel Quick Sync | Detected by the system check; no full montage rendered yet |
| AMD AMF | In the code, untested |
| Apple VideoToolbox | In the code, untested |

### Operating systems

Windows 11 is used every day. The tests (detection, labels, a real render)
run on Linux in CI. macOS should work with ffmpeg from Homebrew but hasn't been
tried.

### Clip names and dates

The date in a clip's name orders plays and fills the "From / To" range. These
shapes are read:

| Example | From |
|---|---|
| `Valorant 2025.05.10 - 03.38.00.03.DVR.mp4` | NVIDIA Instant Replay / NVIDIA app |
| `2025-05-10 03-38-00.mkv`, `Replay 2025-05-10 03-38-00.mkv` | OBS |
| `VALORANT_2025-05-10_03-38-00.mp4` | Medal and similar |
| `Replay_2025.05.10-03.38.mp4` | AMD ReLive / Adrenalin |
| `VALORANT_20250510_033800.mp4` | numbers run together |
| `Screen Recording 2025-05-10 at 03.38.00.mov` | macOS |
| `clip 2025_05_10.mp4` | a date alone (midnight) |

Anything else (a renamed clip, a month-first date) uses the recording time
stored in the video, then the file's modified time.

### Game settings

- **In-game name / streamer mode:** your rows are found by their layout and
  outline, not by name, so any name works.
- **Colorblind modes** (Deuteranopia, Protanopia, Tritanopia): untested. They
  may change the red / teal row colors that tell a kill from a death.
- **Other game languages:** untested. Weapon and agent names come from icons,
  not text, so they should work.
