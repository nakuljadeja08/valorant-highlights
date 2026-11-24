# How it works: a montage pipeline that watches the kill feed

Hand-editing 2.5 hours of VALORANT replays into a montage means scrubbing
through every clip to find the kills. This pipeline does it instead: it
**reads the in-game kill feed** to find my kills in 100 NVIDIA Instant Replay
clips (~100 GB), groups them into plays, scores them, picks the best for each
video, and renders the montages and Shorts with ffmpeg. Change one line of
config and a new video comes out.

```
100 clips ─▶ detect ─▶ plays ─▶ labels ─▶ select ─▶ render ─▶ publish
            338 kills  201 plays  badge,     5 videos  1440p60   titles, chapters,
                                  weapon,              + Shorts  thumbnails
                                  agent
```

Python, OpenCV and NumPy for the vision; ffmpeg for decoding, tone-mapping
and encoding (on the GPU). No machine-learning model: every decision is a
small, measured rule, checked by eye on contact sheets.

## 1. Finding my kills in the kill feed

ffmpeg samples the top-right corner of each clip at 4 fps. The crop is sized
from the screen height, because the HUD scales with height. That way 16:9 and
16:10 clips come out the same, and HDR clips are tone-mapped first.

The obvious approach, matching my name, fails: the feed says "Me" in some
clips and my account name in others. So rows are told apart by **layout**:

- **My rows have a yellow-green outline.** A slot counts only if bright lines
  run along both its top and bottom edge, lined up and clearly yellower than
  the row's inside. That rules out yellow agent portraits and foliage seen
  through the see-through feed.
- **Colour order gives the event:** teal (my team) left of red is my kill;
  red left of teal is my death.
- **The chevron.** A teammate's see-through row over an orange wall blends to
  the same yellow-green and faked both lines: a false 5K. My rows also have a
  "<" point left of my portrait, which a blend can't fake. Measured on all 343
  saved rows, the rule removed every teammate row found and lost 1 real kill
  (on a background that was yellow everywhere).
- **Counting each row once.** Rows are fingerprinted by their white text and
  icons, which don't change with the background. Rows only ever scroll up, so
  a matching row in a lower slot is a *new* kill: a revived enemy killed again
  with the same gun.

Checked by hand on 7 clips: 26/26 kills at the right time, no false kills.

## 2. From kills to plays

Kills at most 6 s apart form a **play**. Its segment runs from 3 s before the
first kill to 1.5 s after the last, since the feed row shows up 0.25–1 s after the shot.

- **Duplicates:** a lagging feed can show the same row twice. A row is
  dropped when its victim's name (or the whole row's text) matches the
  previous row within 2 s, or when it repeats a III–V badge. The thresholds
  sit between the confirmed duplicates (≥ 0.81) and the real kills (≤ 0.74).
- **Score:** kills^1.5 (a 4K beats two 2Ks), plus small bonuses for speed,
  reaching a 4K or ace in the round, headshots and one-taps.

## 3. Labels: badge, weapon, agent

Each kill's saved feed row is located by its chevron. Then:

- the **III / IV / V** multi-kill badge is read by template matching;
- the **weapon, agent and headshot icon** are matched to the nearest of a few
  named examples.

Anything that matches nothing is clustered, so each new weapon or agent only
has to be named once. That's a few minutes of labelling instead of training a
classifier. Badge reads were checked by eye on every row: no misreads.

## 4. Picking plays for each video

Each video is a few lines of TOML:

```toml
[[montage]]
name  = "sheriff"
pick  = { weapon = "Sheriff" }
title = "Sheriff Only"
```

Picks filter by kills, badge, weapon, agent, score or date, then keep the best
plays up to a count or a running time. Videos open with the second-best play
and build to the best. Plays can be vetoed in a text file without re-running anything.

## 5. Rendering

- **Segments:** each play is cut once into a cached 1440p60 SDR segment.
  - The HDR10 source is tone-mapped on the GPU (libplacebo, BT.2390). The
    simpler curve looked grey next to it.
  - 16:10 clips are pillarboxed, so the kill feed isn't cropped.
  - The ~120 fps source is resampled to 60.
- **Slow-mo:** each play's last kill plays at half speed, using the real
  120 fps frames.
- **Assembly:** 0.4 s crossfades, title and outro cards, audio normalised to
  YouTube's −14 LUFS with a peak limiter.
- **Shorts:** 1080×1920, with the kill feed enlarged above the centre of the screen.
- **Upload kit:** chapters timed from each render's real timeline, and a thumbnail per video.

## What came out of it

| | |
|---|---|
| Footage in | 100 clips, ~2.5 h, ~100 GB |
| Kills found | 338 (331 after removing duplicates and kills from before a clip starts) |
| Plays | 201 |
| Videos | best-of (3m52s), aces & 4Ks (5m42s), Cypher (3m08s), Sheriff (1m55s), 10 Shorts |
| Re-render after a config change | 1–2 min (segments cached) |

## Lessons

- **Check by eye, at every stage.** Each step writes a contact sheet or
  storyboard. Most of the bugs above (a false 5K, a 1-second filler play, a
  slow-mo cut short) were spotted there, not by a count.
- **Measure a rule on all the data before trusting it.** My first chevron
  check removed 6 fake kills but also 12 real ones. A full before/after diff
  showed it; measuring on every saved row fixed it.
- **Prefer cheap, explainable rules to models** when the data is this
  regular: a game HUD is drawn the same way every time.
