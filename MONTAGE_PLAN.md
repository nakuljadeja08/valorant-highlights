# Montage plan

Goal: turn 100 replay clips (~2.5 h, 100 GB) into a few short, watchable
montages for YouTube, embedded on the portfolio site, made by a reproducible
pipeline rather than by hand-editing.

## Status (2026-11-23)

| Phase | State |
|---|---|
| M0 detect | **done**: 347 kills in 100 clips, checked by hand on 7 clips (26/26); one false-positive case found in M1 (see "M0 known issue") |
| M1 plays | **done**: 209 plays in `out/plays.json`, top 20 checked on `out/storyboard.jpg` |
| M2 labels | **next** |
| M3–M5 | not started |

## Pipeline

```
clips ─▶ M0 detect ─▶ kills.jsonl + row crops      (done: highlights.batch)
           │
           ▼
        M1 plays ─▶ plays.json   (kills grouped into scored "plays")   ◀ next
           │
        M2 labels ─▶ agent / weapon / badge per kill (cluster, name once)
           │
        M3 select ─▶ one play list per video, from montages.toml
           │
        M4 render ─▶ normalized segments ─▶ assembled montage .mp4
           │
        M5 publish ─▶ YouTube (+ Shorts) ─▶ embed on portfolio
```

### M0 — detect (done)

```powershell
.venv\Scripts\python -m highlights.batch "C:\Users\nakul\Videos\Valorant" --out out --workers 4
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
.venv\Scripts\python -m highlights.plays --out out --clips "C:\Users\nakul\Videos\Valorant" --top 20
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
- Result: **209 plays / 344 kills**: 128×1K, 44×2K, 24×3K, 9×4K, 4×5K.

Storyboard check (top 20): ranking, segment times and row strips all look right, except:
- **#1 `2025.04.29 - 17.09.44` @80.00 is a false 5K (really 2K).** Three of its
  rows are teammates' kills ("Clove → Omen", "KAALU → Sova", "Clove → Jett")
  counted because an orange wall behind the see-through feed passed the
  outline test. The outline hue in the saved rows doesn't separate them (20–22,
  same as many real rows), so this needs a detector fix (below), not an M1 filter.
- #4 (Packet Loss clip) still holds one duplicate (23.0 / 24.25 "IV → Ankan":
  the overlay covers the name). Veto it in M3.
- #6 shows the same row twice: two kills first seen at 26.0 s share one saved
  row image (the known `out/rows/` filename clash). Both kills are real.

**M0 known issue (to fix before final renders):** teammate rows on an orange or
yellow background can pass as yours. Fix in `killfeed.kind`: require the
outline's chevron at the row's left end, or check that the outline's colour
differs from the background just outside the row. Then re-run `highlights.batch`
(delete `out/kills.jsonl`) and `highlights.plays`.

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

### M2 — labels from the saved kill-feed rows
Every kill already has its row saved (`out/rows/*.png`): your agent portrait,
the weapon icon, and the II–V badge.
- **Badge:** template-match the roman numerals (5 tiny templates cut from real
  rows; the badge sits just left of your agent portrait).
- **Agent / weapon:** cluster the portrait and weapon crops by image similarity,
  write one contact sheet per cluster, and name each cluster once
  (`labels/agents.json`, `labels/weapons.json`). A few minutes of labelling
  instead of a classifier.

### M3 — selection (what goes in which video)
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

### M4 — render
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

### M5 — publish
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
