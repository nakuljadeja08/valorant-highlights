# Flashbacks

Turn a folder of your VALORANT clips into montages, automatically.

Flashbacks reads the in-game kill feed to find **your** kills, with no account,
API key or in-game name needed. It groups the kills into plays, scores them, and cuts
them into videos: a best-of, aces only, one weapon or one agent, a session recap,
or a pack of vertical Shorts. Everything runs on your own computer, and the
videos use the game's own audio.

**No AI and no API keys.** Making a montage needs no AI service, no API key, no
account and no sign-up with Riot or anyone else. Flashbacks finds kills by
matching the kill feed's shapes and icons with OpenCV, and cuts the videos with
ffmpeg. After installing it works offline: your clips never leave your
computer.

![The Create page: pick a style, adjust it, and see which plays it takes](docs/images/create.png)

<sub>The Create page, on a made-up demo project (`tools/demo_home.py`).</sub>

> Flashbacks is a free fan project. It isn't endorsed by Riot Games and doesn't
> reflect the views or opinions of Riot Games or anyone officially involved in
> producing or managing Riot Games properties. Riot Games, VALORANT, and all
> associated properties are trademarks or registered trademarks of Riot Games, Inc.

## Status

Works end to end, in the browser or on the command line. The plan for what
comes next is in [docs/OPEN_SOURCE_PLAN.md](docs/OPEN_SOURCE_PLAN.md).

### Upcoming features

Planned, in no particular order and with no dates yet:

- **Fewer false kills:** a teammate's kill over a light background is still
  sometimes counted as yours, and 720p recordings miss about half the kills.
- **More setups:** colorblind modes, and 4:3 or 5:4 stretched to fill a 16:9
  recording.
- **Montage effects:** freeze-frames, a zoom on the kill feed, a kill counter
  and speed ramps.
- **A public test set:** clips with known kills that anyone can use to check
  that a change to detection finds more kills, not fewer.
- **Easier installs:** a single Windows app to download, and a package on PyPI.
- **A website:** what Flashbacks does, how to install it, and a click-through
  demo.
- **Wider testing:** macOS, and AMD and Apple video encoders.

Want one of these sooner, or something else? Open an issue (see
[CONTRIBUTING.md](CONTRIBUTING.md)).

## Install

### Windows: one command

Paste this into PowerShell. You don't need Python or git installed:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/nakuljadeja08/valorant-highlights/main/install.ps1 | iex"
```

It installs three things, each only if it's missing, then opens Flashbacks:

- [uv](https://docs.astral.sh/uv/), which installs Flashbacks and the Python it runs on;
- ffmpeg, through winget;
- Flashbacks itself.

Read [install.ps1](install.ps1) first if you like. Run the command again to update.
If something fails it stops and says what; nothing is left half-set in your terminal.

### macOS, Linux, or if you already use Python

You need **ffmpeg**:

| OS | ffmpeg |
|---|---|
| Windows | `winget install Gyan.FFmpeg` |
| macOS | `brew install ffmpeg` |
| Linux | `sudo apt install ffmpeg` (or your distro's package) |

Then install Flashbacks with [uv](https://docs.astral.sh/uv/getting-started/installation/)
(uv brings its own Python) or with pipx (needs Python 3.11+):

```powershell
uv tool install "flashbacks @ https://github.com/nakuljadeja08/valorant-highlights/archive/refs/heads/main.zip"
```

```powershell
pipx install "flashbacks @ https://github.com/nakuljadeja08/valorant-highlights/archive/refs/heads/main.zip"
```

(With git installed, `git+https://github.com/nakuljadeja08/valorant-highlights` works too.)

To update, run the same command with `--force` (uv) or use `pipx upgrade flashbacks`.
To remove it: `uv tool uninstall flashbacks` or `pipx uninstall flashbacks`.

Check what your machine can do (encoder, HDR tone-mapping, font):

```powershell
flashbacks check
```

Flashbacks encodes on your GPU when it can (NVIDIA NVENC, Intel Quick Sync,
AMD AMF, Apple VideoToolbox) and falls back to libx264 on the CPU.

## Make a montage in the browser

```powershell
flashbacks
```

This opens Flashbacks at `http://127.0.0.1:8765` (it only listens on your own
computer). Then:

1. **New project**: name it and choose the folder your recorder saves clips to
   (NVIDIA Instant Replay, AMD ReLive, OBS, Medal, Outplayed and others: `.mp4`,
   `.mkv` or `.mov`). Clips are read where they are, never copied. Or drop a
   few clips on the page: they're copied into a new project of their own.
2. **Clips**: untick any clips to leave out.
3. **Analyze**: run the quick check on your first 3 clips and look at the rows
   counted as yours, then analyze everything. You can stop and carry on later,
   and the bar shows about how long is left.
4. **Plays**: watch any play, and leave out the ones you don't want. A play
   lists its kills: if one isn't yours (another player's row counted as
   yours), press **Not my kill**. It's left out of every play, and listed in
   `out/not_mine.txt` with its row in `out/rows/`, if you'd like to report it.
5. **Names**: if Flashbacks couldn't name a weapon, agent or icon, it shows
   them in groups, each with the kill-feed rows it came from. Type a name once
   for each group, then press Apply. The names are saved on your computer and
   used for every project.
6. **Create**: pick a style (Highlights, Slow-mo finisher, Hard cuts, Aces & 4Ks,
   Headshots only, One weapon, Kills on one agent, One agent, Session recap,
   Shorts pack), adjust it (slow-mo, its speed, the transition between plays),
   check which plays it picks, and render.
7. **Videos**: watch the result, or open its folder.

Projects and settings are kept in `~/.flashbacks/` (set `FLASHBACKS_HOME` to
move them).

## Make a montage on the command line

Point every step at your clip folder.

```powershell
# 1. find your kills in every clip (resumable; about a minute per clip on 4 workers)
flashbacks analyze "C:\path\to\clips" --workers 4

# 2. name each kill's weapon, agent and multi-kill badge
flashbacks label

# 3. group kills into scored plays
flashbacks plays --clips "C:\path\to\clips"

# 4. pick the plays for each video (`flashbacks select --init` writes a montages.toml to edit)
flashbacks select --clips "C:\path\to\clips"

# 5. render
flashbacks render --clips "C:\path\to\clips"
```

Run them from the folder you want the results in. Videos land in `out/renders/`. Try `--first 3` on step 1 first and look at
`out/sheets/`: each sheet shows the kill-feed rows counted as yours, so you can
check that detection works with your settings before you analyze a whole folder.

### Montage styles

Each `[[montage]]` in `montages.toml` is one video. `flashbacks select --init`
writes one to start from, a copy of
[montages.example.toml](flashbacks/assets/montages.example.toml), which explains
every option:

- **Highlights**: your best plays up to a length, crossfaded.
- **Slow-mo finishers**: each play's last kill at half speed (on by default; `slowmo = false` turns it off).
  `slowmo = "every"` slows every kill, and `slowmo_speed = 3` or `4` slows to a third or a quarter.
- **Transitions**: `transition = "fade"` (crossfade, the default), `"cut"`, `"black"`,
  `"flash"`, `"slide"` or `"zoom"` between plays and cards.
- **Aces & 4Ks**: `pick = { min_badge = 4 }`.
- **One weapon / one agent**: `pick = { weapon = "Sheriff" }`, `pick = { agent = "Jett" }`.
  An ability works as a weapon: `pick = { weapon = "Hunter's Fury" }`.
- **Kills on one agent**: `pick = { victim = "Jett" }` keeps plays where at least one kill was on Jett.
- **Session recap**: `order = "date"`, optionally `from` / `to` a date.
- **Shorts**: `aspect = "9:16"` gives one vertical video per play, with the kill feed enlarged.

Leave a play out by putting its id in `vetoes.txt`.

### Upload kits

```powershell
flashbacks publish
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
   `flashbacks/assets/labels/<kind>/<Name>__<n>.png`. Every agent (30) and
   weapon (21) has an example made from the game's own kill-feed art
   (`<Name>__art.png`, made by `tools/make_label_examples.py`), next to crops
   from real footage. Ability kills show the ability's icon where the gun would
   be. When no weapon matches, it's compared with your agent's abilities (120
   shipped, e.g. Hunter's Fury, Showstopper), and an ability kill counts as
   that "weapon" in filters and titles. The victim's agent is read from the
   portrait at the row's right end, which faces the other way. Anything unmatched is grouped into clusters in
   `out/labels/new/<kind>/`. Name them on the app's **Names** tab, or by
   copying one to `~/.flashbacks/labels/<kind>/<Name>__1.png` and running step 2
   again.

A longer write-up is in [docs/how-it-works.md](docs/how-it-works.md).

### Tested with

16:9 and 16:10 at 1080p and up, 4K, ultrawide (VALORANT's black bars are cut
off), native 4:3, SDR and HDR: 26/26 kills found on 7 clips checked by hand, and
0 false kills. 720p clips miss about half the kills; colorblind modes
are untested. The details, and how they were checked, are in
[docs/compatibility.md](docs/compatibility.md). If detection misses kills on
your setup, please open an issue (see [CONTRIBUTING.md](CONTRIBUTING.md)).

## License

[MIT](LICENSE). The homepage's headings use the Rajdhani font by the Indian
Type Foundry, bundled under the SIL Open Font License
([flashbacks/app/static/fonts/OFL.txt](flashbacks/app/static/fonts/OFL.txt)).
