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
`{"clip": "...", "kills": [12.5, 15.5, 20.5, 24.0, 58.75], "deaths": [63.5]}`.
With `--debug`, writes `out/<clip>-kills.jpg`: one tile per row it counted,
labelled KILL or DEATH, so you can check each hit by eye.

Whole folder (parallel, resumable; one JSON line per clip in `out/kills.jsonl`,
plus each kill's feed row in `out/rows/` and a sheet per clip in `out/sheets/`):

```powershell
.venv\Scripts\python -m highlights.batch "C:\path\to\clips" --out out --workers 4
```

## Group kills into plays

```powershell
.venv\Scripts\python -m highlights.plays --out out --clips "C:\path\to\clips" --top 20
```

Groups each clip's kills (≤ 6 s apart) into scored plays with stable ids
(`<clip stem>#<first kill time>`), drops repeated kill-feed rows, and writes
`out/plays.json` (best first) plus `out/storyboard.jpg` for the top plays.
See `MONTAGE_PLAN.md` (M1) for the scoring and the duplicate rule.

## Label each kill

```powershell
.venv\Scripts\python -m highlights.labels --out out --sheets
```

Reads every saved kill-feed row and writes `out/labels.json`:
`{"<clip stem>@<time>": {"badge": 4, "weapon": "Vandal", "agent": "Jett", "headshot": true, "wallbang": false}}`.
`badge` is the round's multi-kill counter (3/4/5 for III/IV/V; 0 for a round's
first two kills, which show none). Weapons, agents and the headshot / wallbang
icons are named by example: each is matched to the nearest image in
`labels/<kind>/<Name>__*.png`. Anything that matches nothing is grouped into
clusters in `out/labels/new/<kind>/`; name a cluster by copying its `.png`
into `labels/<kind>/<Name>__<n>.png` and rerun. `--sheets` writes a contact
sheet per label to `out/labels/` for checking by eye. Run it before
`highlights.plays`, which adds the labels to each play and its score.

## Pick the plays for each video

```powershell
.venv\Scripts\python -m highlights.select --clips "C:\path\to\clips"
```

Each `[[montage]]` in `montages.toml` picks plays by score, kills, multi-kill
badge, weapon, agent or date, up to a count or a length, and orders them.
Writes `out/montages/<name>.json` plus a storyboard per montage. Leave a play
out by adding its id to `vetoes.txt`. The keys are listed at the top of `montages.toml`.

## Render the videos

```powershell
.venv\Scripts\python -m highlights.render --clips "C:\path\to\clips"
```

Renders every montage from `out/montages/` to `out/renders/<name>.mp4`
(1440p60 SDR, crossfades, 2× slow-mo on each play's last kill, title and
outro cards from `montages.toml`, loudness-normalized), or one 1080×1920 Short per
play for a montage with `aspect = "9:16"`. HDR clips are tone-mapped on the GPU
(Vulkan; `--tonemap zscale` for the CPU). Each play's footage is cached in
`out/segments/`, so re-rendering after a change is fast.

## Prepare the uploads

```powershell
.venv\Scripts\python -m highlights.publish
```

Writes `out/publish/<name>/`: a title, a description with one chapter per
play, tags, and a thumbnail for each video, plus a title and description per
Short. Nothing is uploaded; paste them into YouTube Studio. A longer write-up
of the pipeline is in `docs/how-it-works.md`.

## How it works

1. ffmpeg samples the top-right kill-feed corner at 4 fps. The crop is sized
   from the screen height (the HUD scales with height), so 16:9 and 16:10
   clips come out at the same scale. HDR10 clips are tone-mapped to SDR first.
2. At that scale the feed is a fixed grid of row slots. A slot holds one of
   *your* rows when it has the yellow-green outline: a line along both the
   top and bottom edge, lined up, bright and clearly yellower than the row's
   inside. That rules out yellow portraits (Killjoy) and foliage behind the
   see-through feed. A kill row must also show the outline's chevron, the
   point left of your portrait: a teammate's row over an orange wall blends
   to the same yellow-green along its edges, but has no point.
3. Your name doesn't matter ("Me", or your account name): the row's colours
   do. Teal (your team) left of red, outlined at the left, is a kill; red left
   of teal, outlined at the right, is your death. A teal-on-teal row (an
   ability killing a teammate) is neither.
4. Each row is fingerprinted by the white text and icons of its weapon and
   victim, which don't change with the background. A row counts once it shows
   in two consecutive frames. Rows only scroll up, so a match in the same or a
   higher slot is the same row seen again; an identical row in a lower slot is
   a new kill (a revived enemy killed again with the same gun).

## Status

Checked by hand on 7 clips (SDR and HDR, 16:9 and 16:10, three different
in-game names): 26/26 kills at the right times, 0 false kills, including an
ace, a Clove revived and killed twice, and two rows that land in the same
frame. Deaths are best-effort (1 of 3 visible deaths found): the outline on
a death row is short and often below the line-length threshold.

Known gaps / next:
- [x] Rows count as yours by layout and outline, under any in-game name.
- [x] Batch a whole folder (`highlights.batch`).
- [x] Read the multi-kill badge (III–V), weapon, agent and headshots (`highlights.labels`).
- [x] Pick plays per video from `montages.toml` (`highlights.select`).
- [x] Cut 1440p60 SDR segments around each play (pillarbox 16:10 clips) and
      assemble them with crossfades; Shorts in 9:16 (`highlights.render`).
- [x] 2× slow-mo on each play's last kill; title and outro cards.
- [x] Upload kits: titles, chaptered descriptions, tags, thumbnails (`highlights.publish`).
- [ ] Music and beat-synced cuts.
