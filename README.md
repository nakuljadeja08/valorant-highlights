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

Prints one JSON line per clip, e.g.
`{"clip": "...", "kills": [12.5, 15.5, 20.5, 24.0, 58.75], "spectated": []}`.
`spectated` lists outlined rows that weren't yours (a teammate you were
watching after you died). With `--debug`, writes `out/<clip>-kills.jpg`: one
tile per outlined row, labelled ME or SPEC, so you can check each hit by eye.

## How it works

1. ffmpeg samples the top-right kill-feed corner at 4 fps. The crop is sized
   from the screen height (the HUD scales with height), so 16:9 and 16:10
   clips come out at the same scale. HDR10 clips are tone-mapped to SDR first.
2. Your own kill rows have a yellow-green outline; an HSV mask splits into one
   horizontal band per row.
3. Each row is fingerprinted by its weapon icon and victim. A row is a new kill
   when it shows in two consecutive frames and matches nothing seen in the
   last 1.5 s, so scrolling and flickering rows aren't double-counted, but a
   revived enemy killed again still counts twice.
4. The killer name is template-matched against `highlights/assets/me.png`.
   Rows that never read "Me" are a spectated teammate's and go to `spectated`.

## Status

Checked by hand on 3 clips (SDR 16:10, HDR 16:9, SDR 16:9): 8/8 real kills
at the right times, including a 5-kill ace with a revived enemy killed twice;
0 false positives; the spectated teammate's kill is reported separately.

Known gaps / next:
- [x] Spectating after death no longer counts as your kill.
- [ ] Read the multi-kill badge (II–V) to rank highlights.
- [ ] Batch a whole folder to `kills.json`.
- [ ] Cut 1080p60 SDR segments around kill clusters (letterbox 16:10 clips).
- [ ] Assemble the montage with music.
