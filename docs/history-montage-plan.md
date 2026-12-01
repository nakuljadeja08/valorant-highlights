# Montage plan

Goal: turn 100 replay clips (~2.5 h, 100 GB) into a few short, watchable
montages for YouTube, embedded on the portfolio site, made by a reproducible
pipeline rather than by hand-editing.

## Status (2026-11-23)

| Phase | State |
|---|---|
| M0 detect | **done**: 338 kills; the chevron check removes all 8 teammate rows found and costs 1 real kill (see "M0 known issue") |
| M1 plays | **done**: 201 plays / 331 kills in `out/plays.json`, top 20 checked on `out/storyboard.jpg` |
| M2 labels | **done**: badge, weapon, agent, headshot for every kill (`out/labels.json`); 45 rows still without a weapon name |
| M3 select | **done**: 5 montages from `montages.toml` → `out/montages/`, storyboards checked |
| M4 render | **done except music**: all five montages render with slow-mo, title and outro cards; music and beat sync wait for tracks |
| M5 publish | **kits ready**: titles, descriptions with chapters, tags and thumbnails in `out/publish/`; portfolio write-up in `docs/how-it-works.md`; uploading is yours |

## Pipeline

```
clips ─▶ M0 detect ─▶ kills.jsonl + row crops      (done: flashbacks.batch)
           │
           ▼
        M1 plays ─▶ plays.json   (kills grouped into scored "plays")
           │
        M2 labels ─▶ agent / weapon / badge per kill (cluster, name once)  (done)
           │
        M3 select ─▶ one play list per video, from montages.toml   (done)
           │
        M4 render ─▶ normalized segments ─▶ assembled montage .mp4   ◀ next
           │
        M5 publish ─▶ YouTube (+ Shorts) ─▶ embed on portfolio
```

### M0 — detect (done)

```powershell
.venv\Scripts\python -m flashbacks.batch "C:\Users\nakul\Videos\Valorant" --out out --workers 4
```
About 70 s per clip, ~30 min for all 100 with 4 workers. Resumable: clips
already in `out/kills.jsonl` are skipped, so delete that file to force a full
rerun after changing the detector. `out/` is not committed; it can always be
regenerated (the previous, name-based run is kept in `out-v1/` for comparison).

**Outputs** (the inputs to M1/M2):
- `out/kills.jsonl`: one JSON object per clip:
  ```json
  {"clip": "Valorant 2025.05.10 - 03.38.00.03.DVR.mp4", "width": 1920, "height": 1080,
   "duration": 90.0, "hdr": true,
   "kills": [8.25, 75.0, 76.75, 82.25, 84.0, 85.25], "deaths": [], "secs": 71.2}
  ```
  Times are seconds from the clip start (sampled at 4 fps, so 0.25 s steps).
- `out/rows/<clip stem>@<time>.png`: the kill-feed row of each kill
  (800 × 52 px, normalized scale): badge, your agent, weapon, victim.
  343 files for 347 kills: two kills first seen in the same frame share a
  time, so one row overwrites the other (fix in M2 if it matters: add the slot
  to the filename).
- `out/sheets/<clip stem>.jpg`: one tile per counted row (KILL / DEATH),
  for checking by eye.

**How it decides a row is yours** (details in `README.md`): not by name (your
name shows as "Me", "Seji Anson" or "lukan" depending on the clip), but by the
yellow outline along both edges of the row plus its colours: teal then red is
your kill, red then teal your death. Teammates' rows and rows of a teammate you
spectate after dying have no outline and are ignored.

**Things M1 should know about the timestamps:**
- A kill's time is when its row was first seen, typically 0.25–1 s *after* the
  shot. Keep a generous lead-in before the first kill.
- Clips are 90 s (one is 49 s) and are NVIDIA Instant Replays: one clip often
  spans the end of one round and most of the next, so a clip can hold two
  separate plays far apart.
- `deaths` are best-effort (found about 1 time in 3); use them only as a hint,
  e.g. to end a segment early, never to drop a play.
- Possible duplicates: Dec 2024 clips (the "Packet Loss" overlay) can report a
  kill twice within ~2 s. A cheap guard in M1: drop a kill whose row image
  (`out/rows/`) nearly equals the previous kill's within 2 s.

### M1 — plays (done)

```powershell
.venv\Scripts\python -m flashbacks.plays --out out --clips "C:\Users\nakul\Videos\Valorant" --top 20
```
Takes seconds (thumbnails are cached in `out/thumbs/`). Writes `out/plays.json`
(best first) and `out/storyboard.jpg` (top N: frame after the last kill, plus
the play's kill-feed rows, so each kill can be checked by eye).

As built:
- Plays: kills ≤ 6 s apart; segment = first kill − 3 s → last kill + 1.5 s,
  clamped to the clip, cut short at a detected death. Lead-in still to tune by eye in M4.
- Score = kills^1.5 + speed bonus (kills/s, capped, worth ≤ 1). So a 4K (8.0)
  beats two 2Ks (5.7), and speed only breaks ties within a kill count. The
  `parts` dict is where M2's badge/weapon bonuses go.
- Duplicate guard: a kill is dropped when its saved row repeats the previous
  row within 2 s: victim-name similarity ≥ 0.90, or name + whole-row mean
  ≥ 0.80 (white text only, so the see-through background doesn't count). Measured
  on all 54 close pairs: the 3 confirmed duplicates score ≥ 0.81, real kills
  ≤ 0.74. Drops 3 kills: the Packet Loss clip (one of its two extras),
  `2025.07.20 23.20.28` @58.25 and `2025.11.15 00.19.53` @48.25 (two new finds:
  "→ Jett" / "→ JoeMonster" repeated, same badge).
- Result on the pre-chevron run: 209 plays / 344 kills. On the current run
  (with M2 labels, which also drop repeated badges): **204 plays / 334 kills**:
  124×1K, 44×2K, 24×3K, 10×4K, 2×5K.

First storyboard check (pre-chevron run, top 20), now resolved: the ranking, segment times and row strips all looked right, except:
- **#1 `2025.04.29 - 17.09.44` @80.00 is a false 5K (really 2K).** Three of its
  rows are teammates' kills ("Clove → Omen", "<player> → Sova", "Clove → Jett")
  counted because an orange wall behind the see-through feed passed the
  outline test. The outline hue in the saved rows doesn't separate them (20–22,
  same as many real rows), so this needed a detector fix (below), not an M1 filter. Fixed.
- #4 (Packet Loss clip) still held one duplicate (23.0 / 24.25 "IV → <player>":
  the overlay covers the name). Now dropped by M2's repeated-badge rule.
- #6 shows the same row twice: two kills first seen at 26.0 s share one saved
  row image (the known `out/rows/` filename clash). Both kills are real.

**M0 known issue: fixed.** A kill row must show the outline's chevron (the
point left of your portrait). The first version (80bdb8a) measured the tip
against the *earlier* of the two outline lines' starts. That line often picks up
the assist portraits or badge left of the row, so many real rows failed (21
kills lost; that run is kept in `out-chevron1/`). Measuring against the *later*
start, with the tip ≥ 6 px out, separates them on all 343 saved rows of the
pre-chevron run (332/334 real rows ≥ 8 px out, 7/8 fakes ≤ 0). Full rerun against `out-v2/`
(pre-chevron, 347 kills) → **338 kills**:
- removed all **8 teammate rows** seen: 3 in the false 5K (`2025.04.29 17.09.44`),
  Raze (`2025.04.14` @68), Jett (`2025.06.07` @0.25), 3 × D34D (`2025.06.09 03.28.55`);
- lost **1 real kill**: "Me → <player>" (`2025.04.14 02.02.12` @71.25), on a
  background that is yellow over the whole crop, so no outline can be seen;
- one kill found 1.25 s later ("IV → Sova", `2025.04.14` 85.5 → 86.75).
The new storyboard's top 20 hold only your own rows. `out-v2/` keeps the
pre-chevron run.

Original spec:
Input: `out/kills.jsonl` (+ `out/rows/` later for M2 scores). Output: `plays.json`.
- Group a clip's kills into a **play** when consecutive kills are ≤ 6 s apart
  (gives 209 plays today; see the breakdown below).
- Segment = 3 s before the first kill → 1.5 s after the last, clamped to
  `[0, duration]`. (Lead-in may need ~4 s since rows appear late; tune by eye.)
- Score each play: kills (a 4K beats two 2Ks), speed (kills per second),
  multi-kill badge from M2 (IV/V = 4K/ace in the round), weapon bonus
  (Sheriff/Operator/Marshal one-taps). Until M2 exists, score on kills + speed.
- Give every play a stable id (`<clip stem>#<first kill time>`) so vetoes and
  montage picks survive reruns.
- Suggested `plays.json` entry:
  ```json
  {"id": "Valorant 2025.05.10 - 03.38.00.03.DVR#75.00", "clip": "...mp4",
   "start": 72.0, "end": 86.75, "kills": [75.0, 76.75, 82.25, 84.0, 85.25],
   "hdr": true, "width": 1920, "height": 1080, "score": 0.0}
  ```
- Check: write a storyboard image (one thumbnail per play, best first) and
  eyeball the top 20 before moving on.

### M2 — labels (done)

```powershell
.venv\Scripts\python -m flashbacks.labels --out out --sheets
.venv\Scripts\python -m flashbacks.plays --out out --clips "C:\Users\nakul\Videos\Valorant" --top 20
```
Takes ~10 s. Writes `out/labels.json` (`{"<stem>@<time>": {"badge", "weapon", "agent",
"headshot", "wallbang"}}`); `flashbacks.plays` then adds each kill's labels to its
play and to the score.

As built:
- **Layout:** each saved row is located by matching the outline's chevron "<"
  (a vertical yellow edge with an 8 px point); the victim's red part closes it.
  Badge, portrait, weapon and icons are found relative to those two points.
- **Badge:** the round's III / IV / V counter, read by template match against
  `highlights/assets/badges/` (built once from rows read by stroke counting).
  The first two kills of a round show **no** badge, so `badge` is 0, 3, 4 or 5
  (there is no II in this footage). A IV also contains a V, so V only wins when
  the IV template scores < 0.60 (real Vs ≤ 0.57, IVs ≥ 0.65). Checked by eye on
  every row: 78 III, 52 IV, 14 V, 181 none, no misreads.
- **Weapon / agent / headshot / wallbang:** nearest named example in
  `labels/<kind>/<Name>__n.png` (white-mask shape for weapons and icons, colour
  for portraits). Unmatched crops are clustered into `out/labels/new/<kind>/`;
  naming a cluster = copying its `.png` into `labels/`. Knife and ability kills
  put their own small icon where the gun goes, so only icons that match a named
  headshot / wallbang are set aside before taking the weapon.
- **Score bonuses** (in `plays.py`, at most 3.4 per play): +1 if the play reaches
  a IV, +2 for a V (round ace); +0.5 × share of headshots; +0.3 per
  Sheriff/Marshal/Operator/Outlaw kill (max 0.9). Enough for a 3-kill burst that
  finishes an ace to beat a plain 4K, never enough to beat two more kills.
- **Duplicate guard, improved:** a III/IV/V badge repeated by the next kill
  within 10 s is a duplicate (one round can't show it twice). This drops the
  last Packet Loss duplicate (`2024.12.21 02.08.38` @24.25).

Results (all 100 clips, 325 saved rows):
- Agents: Cypher 69, Sova 47, Clove 40, Jett 38, Brimstone 31, Reyna 26,
  Astra 18, Killjoy 18, Vyse 10, Viper 6, Sage 5, Raze 5, Tejo 4, Omen 4
  (4 rows: the crop missed the portrait).
- Weapons: Vandal 124, Phantom 89, Sheriff 26, Ghost 17, Classic 16, Marshal 6,
  Melee 2, **unnamed 45** (rarer guns: a Guardian-like rifle ×14, an SMG ×3, a
  shotgun; ability kills; and bright HDR rows where your name merges into the
  weapon icon). Name the clusters in `out/labels/new/weapon/` to finish.
- Headshots 226 of 325 kills, wallbangs 11.
- Top of the new ranking: two 5K aces, a 4K ace (`2025.03.22` @78) and seven
  4Ks; #11 is a 3-kill Sheriff burst that finishes an ace.

Badge order as a cross-check (each IV/V should follow the previous badge):
66 IV/V kills, 14 breaks. 5 are the Packet Loss duplicates (now dropped); 2 are
the same-frame filename clash (the III's row was overwritten); 3 are an older
row the detector missed at first (orange wall behind it) and counted ~0.5 s
late, after a newer one, which is harmless for plays. The other 4
(`2025.01.11 01.16.54` @66, `2025.05.09 02.18.52` @75.75, `2025.06.15 22.22.06`
@88.25, `2025.07.17 00.43.00` @76) have a IV with no III before it in the clip:
probably one missed kill each, so M0 recall is ~99%, not 100%.

Still open (small):
- `out/rows/` filename clash for two kills first seen in one frame (4 rows).
  Fix in `batch.py` (add the slot to the name) at the next full rerun.
- Name the remaining weapon clusters.

### M3 — selection (done)

```powershell
.venv\Scripts\python -m flashbacks.select --clips "C:\Users\nakul\Videos\Valorant"
```
Takes seconds. Reads `out/plays.json`, `montages.toml` and `vetoes.txt` (both
committed, at the repo root) and writes `out/montages/<name>.json` (the play
list M4 renders, in order, with `aspect` / `music` passed through) plus
`out/montages/<name>.jpg` (storyboard, numbered in play order).

As built:
- **Pick keys** (all AND, then best by score): `top`, `length` (best plays in
  score order until the next one doesn't fit; skipping ahead only added
  1-second filler), `min_kills` / `max_kills`, `min_badge` (4 = round 4K,
  5 = ace), `min_score`, `weapon`, `agent`, `from` / `to` (date prefix). The
  key reference is at the top of `montages.toml`.
- `weapon` is strict: every kill must have that weapon *named*. An unnamed
  weapon was often another gun (a Sheriff burst opened with an Outlaw-like rifle).
  `agent` ignores kills whose portrait wasn't read (one agent per clip).
- **Order:** `build` (default: open with the 2nd best, rise, end on the best),
  `score`, or `date`.
- **Vetoes:** `vetoes.txt`, one play id per line; `<montage>: <id>` vetoes in
  one video only. Ids contain `#`, so comments are whole lines or after ` # `.
  Unknown montages or ids are warned about (a play id changes if its first
  kill does, e.g. after a detector rerun).
- **M1 change found here:** kills first seen in the clip's first second are
  dropped (3 plays at 0.0 s): the row was already on screen, so the shot
  happened before the recording.

The five montages in `montages.toml`, all checked on their storyboards:

| Montage | Pick | Plays | Kills | Footage |
|---|---|---|---|---|
| `best-of` | `length = "3m30s"` | 17 | 65 | 3m28s |
| `aces-and-4ks` | `min_badge = 4, min_kills = 2` | 30 | 94 | 5m05s |
| `sheriff` | `weapon = "Sheriff"` | 16 | 24 | 1m33s |
| `cypher` | `agent = "Cypher", min_kills = 2` | 18 | 48 | 2m44s |
| `shorts` | `top = 10, min_kills = 3`, 9:16 | 10 | 42 | 2m06s |

Footage is the sum of segments, before M4's crossfades. Naming the 45 unnamed
weapons (M2) could add Sheriff/Marshal plays. `best-of` and `aces-and-4ks` share
most of their plays; tighten one of them (e.g. `best-of` `max_kills = 3`) if
the videos feel repetitive.

Original spec:
Montages are declared in `montages.toml`, so a new video is a few lines, not code:

```toml
[[montage]]
name   = "best-of"
pick   = { top = 20 }                  # best 20 plays by score
length = "3m30s"
music  = "music/track1.mp3"

[[montage]]
name   = "aces-and-4ks"
pick   = { min_kills = 4 }

[[montage]]
name   = "sheriff"
pick   = { weapon = "Sheriff" }

[[montage]]
name   = "shorts"
pick   = { top = 10 }
aspect = "9:16"                        # one Short per play
```

Before rendering, write a **storyboard** (one thumbnail + time + score per
play, in order) so plays can be vetoed in `vetoes.txt` without re-running.

### M4 — render (first pass done)

```powershell
.venv\Scripts\python -m flashbacks.render --clips "C:\Users\nakul\Videos\Valorant"            # all montages
.venv\Scripts\python -m flashbacks.render best-of --clips "C:\Users\nakul\Videos\Valorant"    # one
```
Renders each `out/montages/<name>.json` (from M3) to `out/renders/<name>.mp4`,
or, for `aspect = "9:16"`, one Short per play to `out/renders/<name>/NN.mp4`
(with `plays.json` mapping each Short to its play id).

As built:
- **Segments** (cached in `out/segments/`, shared between montages, keyed by
  clip + times + tone-map): 2560×1440, constant 60 fps (the source is
  ~120 fps variable), SDR BT.709, near-lossless NVENC H.264. 16:10 clips are
  pillarboxed. About 1× real time for HDR and 2× for SDR on the RTX 4070.
- **HDR → SDR:** libplacebo's BT.2390 tone curve on the GPU (Vulkan). The
  detector's zscale/hable chain looks dim and grey next to it (compared on the
  same frame). It stays as `--tonemap zscale` and as the detector's own
  tone-map, since the detector's thresholds were tuned on it.
- **Assemble:** 0.4 s crossfades (`xfade` + `acrossfade`), 0.6 s fade from and
  to black, loudness normalized to −14 LUFS with a −1.5 dB peak ceiling (game
  audio peaked at 0 dB before; one-pass `loudnorm` still overshot to +0.3 dB,
  so a limiter follows it). Music is mixed in when the montage's `music`
  file exists (game audio at 35% under it). Without it, a warning, and game audio only.
- **Slow-mo** (`slowmo = false` turns it off): each play's last kill plays
  at half speed, from 1.25 s before its kill-feed row appears to 0.25 s after
  (the row shows 0.25–1 s after the shot). This adds 1.5 s per play. The ~120 fps
  source gives real frames: 6% of frames repeat in the slowed part, against 1%
  at normal speed. The audio drops an octave with it (`asetrate`), the usual slow-mo sound.
- **Cards** (`title`, `subtitle`, `outro` in `montages.toml`): 2.5 s, white
  text (Bahnschrift) on a dark background, silent, crossfaded like a play. The
  subtitle defaults to "N plays · K kills". Shorts have none: they start on the action.
- **Shorts:** 1080×1920. The kill feed's rows (cropped from the source's
  top-right, sized from the screen height like the detector) are enlarged
  across the top 456 px, with the centre of the screen below.
- **Output:** H.264 High, NVENC CQ 19 (about 49 Mb/s at 1440p60), AAC 192k.
  `--encoder x264` for a CPU encode.

First renders, all five montages: every file is 1440p60 (or 1080×1920) with
audio and video lengths equal, and −13.7 to −14.8 LUFS with peaks ≤ −1.1 dB.
`best-of` and the Shorts were also checked frame by frame at the fades and crossfades.

| Render | Plays | Length | Size | Time (segments cached) |
|---|---|---|---|---|
| `best-of.mp4` | 17 | 3m52s | 1.3 GB | 186 s (86 s) |
| `aces-and-4ks.mp4` | 30 | 5m42s | 2.0 GB | 569 s (126 s) |
| `cypher.mp4` | 18 | 3m08s | 1.1 GB | 259 s |
| `sheriff.mp4` | 16 | 1m55s | 0.60 GB | 170 s |
| `shorts/01–10.mp4` | 10 | 11–22 s each | 45–50 MB each | 153 s |

With slow-mo and cards, renders take ~2.5× as long when segments aren't cached
(the slow-mo split costs more than tone-mapping). All renders: −13.9 to
−15.0 LUFS, peaks ≤ −0.7 dB, audio and video lengths equal. Frames checked on
`best-of`: the title card, the cut into play 1, mid slow-mo (the shot's tracer
visible), and the outro crossfade. `out/segments/` holds 4.3 GB and
`out/renders/` 5.3 GB; C: had 30 GB free after the render.

Not done yet (waits for music):
- **Music:** no track is in `music/` yet. Pick royalty-free tracks (see M5) and
  set `music = ...` per montage. Then: beat-synced cuts, and ducking the music under kills.
- **Disk:** C: had 24 GB free before rendering. The segment cache (~8 MB/s
  of footage) can be deleted at any time; renders rebuild it.

Original spec:
1. **Normalize each segment** to 1440p60 H.264 (high bitrate, intermediate):
   - HDR10 clips (80 of 100) → tone-map to SDR BT.709, or they look grey.
   - 16:10 clips (2560×1600, 1920×1200) → pillarbox to 16:9 (cropping would
     cut off the kill feed).
   - 120 fps source → 60 fps; the 120 fps also allows **clean 2× slow-mo**
     on the final kill of a play.
   - Uploading at 1440p makes YouTube use its better codec, even for 1080p footage.
2. **Assemble**: short crossfades (`xfade`) between plays, music bed with the
   game audio ducked under it (sidechain), cuts nudged to the music's beats
   (beat times from the track), title card + outro.
3. **Shorts**: 9:16 centre crop with the kill feed overlaid at the top, one play per Short.

### M5 — publish (kits ready; uploading is yours)

```powershell
.venv\Scripts\python -m flashbacks.publish
```
Writes an upload kit per video to `out/publish/<name>/`, all to paste by hand into YouTube Studio:
- `title.txt` and `description.txt`. The description has one **chapter** per
  play, timed from the render's real timeline (matches the file to 0.1 s) and
  labelled from M2, e.g. "Ace · Vandal · Jett".
  - YouTube ignores chapters under 10 s, so a short play joins the chapter
    before it ("(+1 more)").
  - Every video gets 9–21 chapters, starting at 0:00.
- `tags.txt`: from the plays' agents and weapons.
- `thumbnail.jpg`, 1280×720: the best play's shot (a quarter into its slow-mo),
  with its headline ("ACE", "4K") big and the video's title small.
  - Each video gets a different play, picked in `montages.toml` order.
  - The middle of the slow-mo was too late: a "LOST" round banner, or the
    grey death screen.
- `shorts/NN.txt`: title (`Ace · Vandal · Jett | VALORANT #Shorts`) and description per Short.

The portfolio's "how it works" section is in `docs/how-it-works.md`: the
pipeline, the rules that matter (outline, chevron, fingerprints, duplicates),
the numbers, and the lessons. The portfolio site itself isn't in this repo.

To do (by you):
- Upload each `out/renders/*.mp4` (and the Shorts) with its kit, and pick the visibility.
- Embed the best-of on the portfolio, with `docs/how-it-works.md` as its
  write-up. On the copilot site it ships from `release` only, previewed first.
- Music (M4) if you want it before uploading: YouTube Audio Library / royalty-free only.

Original spec:
- Upload by hand at first (or a YouTube Data API script later; you sign in via OAuth).
- Music: YouTube Audio Library / royalty-free only, or Content ID will claim it.
- Portfolio: embed the best-of video, plus a short "how it works" section on the
  detector (this pipeline is the portfolio piece, not just the video).
- On the copilot site it ships from `release` only, previewed first.

## What the footage holds (M0 run, all 100 clips)

- **347 kills** in 100 clips; 97 clips have at least one. The 3 without: a clip
  where you die early and spectate, one with only your death, one menu screen.
- Kills per clip: 0×3, 1×3, 2×17, 3×26, 4×31, 5×14, 6×4, 7×2.
- Grouped into plays (kills ≤ 6 s apart): **209 plays**: 126 singles, 46 doubles,
  24 triples, 9 quads, 3 five-kill plays, 1 six-kill play. (A play is a burst of
  kills, not a round: the II–V badge from M2 gives the round count.)
- By era: Dec 2024–Mar 2025: 9 clips / 40 kills; Apr–Jul 2025 (HDR): 86 clips /
  292 kills; Aug–Nov 2025: 5 clips / 15 kills.
- Known overcount: the Dec 2024 clips show a "Packet Loss" overlay over the lower
  feed rows, which caused 2 duplicate kills in one clip (7 reported, 5 real).
  The storyboard veto step (M3) catches these.

## Splitting into several videos

Candidate split (numbers above; agent/weapon splits wait on M2 labels):

| Video | Picks | Why |
|---|---|---|
| **Best of** (3–4 min) | top ~20 plays by score | the one to embed on the portfolio |
| **Aces & 4Ks** | plays with ≥ 4 kills (13 today) | short, highest-impact (~3 min) |
| **One per main agent** | by agent label | only for agents with enough plays |
| **One per weapon** (Sheriff / Operator…) | by weapon label | fun angle, if there's enough footage |
| **Shorts** | best single plays, 9:16 | reach; each is 10–20 s |
| **By era** | Dec 2024–Mar 2025 / Apr–Jul 2025 / Aug–Nov 2025 | "progress" video, optional; Apr–Jul has 86 of 100 clips |

A play may appear in several videos (e.g. the best-of and the agent video),
but never twice in one.
