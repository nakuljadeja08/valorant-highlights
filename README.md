# Flashbacks

Turn a folder of your VALORANT clips into montages, automatically.

Flashbacks reads the in-game kill feed to find **your** kills, with no account,
API key or in-game name needed. It groups the kills into plays, scores them, and cuts
them into videos: a best-of, aces only, one weapon or one agent, a session recap,
or a pack of vertical Shorts. Everything runs on your own computer, and the
videos use the game's own audio.

> Flashbacks is a free fan project. It isn't endorsed by Riot Games and doesn't
> reflect the views or opinions of Riot Games or anyone officially involved in
> producing or managing Riot Games properties. Riot Games, VALORANT, and all
> associated properties are trademarks or registered trademarks of Riot Games, Inc.

## Status

Works end to end, in the browser or on the command line. The plan for what
comes next is in [docs/OPEN_SOURCE_PLAN.md](docs/OPEN_SOURCE_PLAN.md).

## Install

You need **Python 3.11+** and **ffmpeg**.

| OS | ffmpeg |
|---|---|
| Windows | `winget install Gyan.FFmpeg` |
| macOS | `brew install ffmpeg` |
| Linux | `sudo apt install ffmpeg` (or your distro's package) |

```powershell
git clone https://github.com/nakuljadeja08/valorant-highlights flashbacks
cd flashbacks
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt     # macOS/Linux: .venv/bin/python
```

Check what your machine can do (encoder, HDR tone-mapping, font):

```powershell
.venv\Scripts\python -m flashbacks.media
```

Flashbacks encodes on your GPU when it can (NVIDIA NVENC, Intel Quick Sync,
AMD AMF, Apple VideoToolbox) and falls back to libx264 on the CPU.

## Make a montage in the browser

```powershell
.venv\Scripts\python -m flashbacks.app
```

This opens Flashbacks at `http://127.0.0.1:8765` (it only listens on your own
computer). Then:

1. **New project**: name it and choose the folder your recorder saves clips to
   (NVIDIA Instant Replay, AMD ReLive, OBS, Medal, Outplayed and others: `.mp4`,
   `.mkv` or `.mov`). Clips are read where they are, never copied.
2. **Clips**: untick any clips to leave out.
3. **Analyze**: run the quick check on your first 3 clips and look at the rows
   counted as yours, then analyze everything. You can stop and carry on later.
4. **Plays**: watch any play, and leave out the ones you don't want.
5. **Create**: pick a style (Highlights, Slow-mo finisher, Aces & 4Ks,
   Headshots only, One weapon, One agent, Session recap, Shorts pack), adjust
   it, check which plays it picks, and render.
6. **Videos**: watch the result, or open its folder.

Projects and settings are kept in `~/.flashbacks/` (set `FLASHBACKS_HOME` to
move them).

## Make a montage on the command line

Point every step at your clip folder.

```powershell
# 1. find your kills in every clip (resumable; about a minute per clip on 4 workers)
.venv\Scripts\python -m flashbacks.batch "C:\path\to\clips" --workers 4

# 2. name each kill's weapon, agent and multi-kill badge
.venv\Scripts\python -m flashbacks.labels

# 3. group kills into scored plays
.venv\Scripts\python -m flashbacks.plays --clips "C:\path\to\clips"

# 4. pick the plays for each video (copy montages.example.toml to montages.toml to make your own)
.venv\Scripts\python -m flashbacks.select --clips "C:\path\to\clips"

# 5. render
.venv\Scripts\python -m flashbacks.render --clips "C:\path\to\clips"
```

Videos land in `out/renders/`. Try `--first 3` on step 1 first and look at
`out/sheets/`: each sheet shows the kill-feed rows counted as yours, so you can
check that detection works with your settings before you analyze a whole folder.

### Montage styles

Each `[[montage]]` in `montages.toml` is one video. See
[montages.example.toml](montages.example.toml) for every option:

- **Highlights**: your best plays up to a length, crossfaded.
- **Slow-mo finishers**: each play's last kill at half speed (on by default; `slowmo = false` turns it off).
- **Aces & 4Ks**: `pick = { min_badge = 4 }`.
- **One weapon / one agent**: `pick = { weapon = "Sheriff" }`, `pick = { agent = "Jett" }`.
- **Session recap**: `order = "date"`, optionally `from` / `to` a date.
- **Shorts**: `aspect = "9:16"` gives one vertical video per play, with the kill feed enlarged.

Leave a play out by putting its id in `vetoes.txt`.

### Upload kits

```powershell
.venv\Scripts\python -m flashbacks.publish
```

This writes a title, a description with one chapter per play, tags, and a
thumbnail for each video to `out/publish/`. Nothing is uploaded.

### Use it from Python

```python
from flashbacks import api
clips = api.find_clips("C:/path/to/clips")
api.analyze(clips, "out")
doc = api.montage("out", {"name": "best", "pick": {"length": "2m"}, "title": "Best Of"})
api.render(doc, "C:/path/to/clips", "out")
```

## How it works

1. ffmpeg samples the top-right kill-feed corner at 4 fps. The crop is sized
   from the screen height (the HUD scales with height), so 16:9 and 16:10
   clips come out at the same scale. HDR10 clips are tone-mapped to SDR first.
2. At that scale the feed is a fixed grid of row slots. A slot holds one of
   *your* rows when it has the yellow-green outline: a line along both the
   top and bottom edge, lined up, bright and clearly yellower than the row's
   inside. That rules out yellow portraits (Killjoy) and foliage behind the
   see-through feed. A kill row must also show the outline's chevron, the
   point left of your portrait.
3. Your name doesn't matter: the row's colours do. Teal (your team) left of
   red, outlined at the left, is a kill; red left of teal, outlined at the
   right, is your death.
4. Each row is fingerprinted by the white text and icons of its weapon and
   victim. A row counts once it shows in two consecutive frames; rows only
   scroll up, so an identical row in a lower slot is a new kill.
5. Weapons and agents are named by matching against example crops in
   `labels/<kind>/<Name>__<n>.png`. Every agent (30) and weapon (21) has an
   example made from the game's own kill-feed art (`<Name>__art.png`, made by
   `tools/make_label_examples.py`), next to crops from real footage. Anything unmatched is grouped into
   clusters in `out/labels/new/<kind>/`. Name one by copying it to
   `~/.flashbacks/labels/<kind>/<Name>__1.png`, then run step 2 again.

A longer write-up is in [docs/how-it-works.md](docs/how-it-works.md).

### Tested with

16:9 and 16:10, SDR and HDR, NVIDIA Instant Replay clips: 26/26 kills found on
7 clips checked by hand, and 0 false kills. Not tested yet: stretched 4:3 / 5:4
resolutions, 21:9, colorblind modes, and other recorders. If detection misses
kills on your setup, please open an issue (see [CONTRIBUTING.md](CONTRIBUTING.md)).

## License

[MIT](LICENSE)
