# Montage plan

Goal: turn 100 replay clips (~2.5 h, 100 GB) into a few short, watchable
montages for YouTube, embedded on the portfolio site, made by a reproducible
pipeline rather than by hand-editing.

## Pipeline

```
clips ─▶ M0 detect ─▶ kills.jsonl + row crops      (done: highlights.batch)
           │
           ▼
        M1 plays ─▶ plays.json   (kills grouped into scored "plays")
           │
        M2 labels ─▶ agent / weapon / badge per kill (cluster, name once)
           │
        M3 select ─▶ one play list per video, from montages.toml
           │
        M4 render ─▶ normalized segments ─▶ assembled montage .mp4
           │
        M5 publish ─▶ YouTube (+ Shorts) ─▶ embed on portfolio
```

### M1 — plays (kills → scored segments)
- Group a clip's kills into a **play** when consecutive kills are ≤ 6 s apart.
- Segment = 3 s before the first kill → 1.5 s after the last, clamped to the clip.
- Score each play: kills (a 4K beats two 2Ks), speed (kills per second),
  multi-kill badge from M2 (IV/V = 4K/ace in the round), weapon bonus
  (Sheriff/Operator/Marshal one-taps). Store as `plays.json`.

### M2 — labels from the saved kill-feed rows
Every kill already has its row saved (`out/rows/*.png`): your agent portrait,
the weapon icon, and the II–V badge.
- **Badge:** template-match the roman numerals (5 tiny templates, same trick as "Me").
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

## Splitting into several videos

Candidate split, to be confirmed with the M1/M2 numbers:

| Video | Picks | Why |
|---|---|---|
| **Best of** (3–4 min) | top ~20 plays by score | the one to embed on the portfolio |
| **Aces & 4Ks** | plays with ≥ 4 kills | short, highest-impact |
| **One per main agent** | by agent label | only for agents with enough plays |
| **One per weapon** (Sheriff / Operator…) | by weapon label | fun angle, if there's enough footage |
| **Shorts** | best single plays, 9:16 | reach; each is 10–20 s |
| **By era** | Dec 2024–Apr 2025 / Apr–Jul 2025 / Nov 2025 | "progress" video, optional |

A play may appear in several videos (e.g. the best-of and the agent video),
but never twice in one.
