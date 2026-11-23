# valorant-highlights

Turns a folder of VALORANT replay clips into kill timestamps, and (next) into a
montage, by reading the in-game kill feed with OpenCV.

## Setup

Needs Python 3.11+ and ffmpeg (`winget install Gyan.FFmpeg`). ffmpeg is found on
`PATH`, in a winget install, or in `FFMPEG_DIR`.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Find kills

```powershell
.venv\Scripts\python -m highlights.killfeed "C:\path\to\clip.mp4" --debug
```

Prints one JSON line per clip, e.g. `{"clip": "...", "kills": [12.5, 15.5, 19.0, 24.0, 58.75]}`.
With `--debug`, writes `out/<clip>-kills.jpg`: one tile per detected kill
(kill-feed crop over its colour mask) so you can check each hit by eye.

## How it works

1. ffmpeg samples the top-right kill-feed corner at 4 fps, rescaled to a fixed
   size so thresholds don't depend on resolution. HDR10 clips are tone-mapped
   to SDR first.
2. Your own kill rows have a yellow-green outline; an HSV mask splits into one
   horizontal band per row.
3. Each row is fingerprinted by its victim end (portrait + name). A row is a new
   kill when it shows in two consecutive frames and matches nothing seen in the
   last 6 s, so scrolling and fading rows aren't double-counted.

## Status

Checked by hand on 3 clips: 8/8 real kills found (including a 5-kill ace),
1 false positive.

Known gaps / next:
- [ ] Spectating after death: the spectated player's rows share the outline and
      are reported as yours. Fix: also require the "Me" label in the row.
- [ ] Read the multi-kill badge (II–V) to rank highlights.
- [ ] Batch a whole folder to `kills.json`.
- [ ] Cut 1080p60 SDR segments around kill clusters (letterbox 16:10 clips).
- [ ] Assemble the montage with music.
