# Open-source plan: a local montage app anyone can use

Goal: anyone can download this repo, open a local homepage, import a folder of
their own VALORANT clips, pick a kind of montage, and get a finished video,
with game audio only and no music.

## Status (updated 2026-11-30)

Each item was checked against the code on `main`, not just ticked off from
the plan. The rest of this document is the original analysis and plan,
with notes where things changed.

**Phase 0: publishing** (done, PR #7)
- [x] MIT `LICENSE`, the name Flashbacks, and the Riot fan-content disclaimer
- [x] `montages.example.toml` with no music or personal paths; `montages.toml`
      and `vetoes.txt` are gitignored
- [x] `MONTAGE_PLAN.md` moved to `docs/history-montage-plan.md`
- [x] README rewritten for newcomers, `CONTRIBUTING.md`, and issue templates
      (detection problem, label)
- [x] Music kept in the code and the CLI, left out of the app and the example
- [x] A screenshot in the README, from a made-up demo project
      (`tools/demo_home.py`), so no real clips or names show

**Phase 1: portable engine** (done, PR #7; labels in PRs #9 and #10)
- [x] Library API (`flashbacks/api.py`) with progress callbacks and cancel
- [x] Montage specs checked by `select.validate()`. This uses a dict, not
      the planned `MontageSpec` dataclass, and does the same job.
- [x] Clip import: `.mp4 .mkv .mov`, probed once, read in place, and dates
      from recorder filenames, then `creation_time`, then the file's modified
      time
- [x] Encoder and tone-mapping detection (`media.capabilities()`); 1080p by
      default
- [x] ffmpeg found on Windows, macOS and Linux, with an install hint when
      it's missing
- [x] Every agent (30) and weapon (21) has a label example, made from the
      game's kill-feed art
- [x] Weapon crops fixed when bright scenery is behind the feed (unnamed
      weapons went from 25 to 12)
- [x] Quick check of the first 3 clips before the full run, and clips with
      no kill-feed rows are flagged
- [x] Render progress from ffmpeg's `-progress`: whole percent of the video
      seconds to encode, across the plays encoding at once and the final join
- [x] `docs/compatibility.md`: resolutions, shapes, frame rate, compression,
      HDR, encoders, clip names, from real clips and copies of them in other
      shapes. Ultrawide (21:9, 32:9) now works: the black bars are cut off
- [ ] Colorblind modes and 5:4: no footage yet to measure them
- [x] Low-bitrate clips: 6/11 → 10/11 kills on a 3 Mbit/s copy (outline lines
      that fade get a second look; a fingerprint no longer drifts while rows
      scroll, which also removes some double-counted kills)
- [ ] 720p still misses about half the kills (6/11)
- [ ] A public validation set

**Phase 2: local homepage** (done, PRs #8 and #12)
- [x] FastAPI app on 127.0.0.1, guarded by Host and JSON checks, with
      projects in `~/.flashbacks`
- [x] Home page with a system check, projects and settings
- [x] Clips, Analyze, Plays, Names, Create and Videos tabs
- [x] All 10 presets: Highlights, Slow-mo finisher, Hard cuts, Aces & 4Ks, Headshots
      only, One weapon, Kills on one agent, One agent, Session recap, Shorts pack
- [x] A play opens in the browser (range requests), and plays can be left out
- [x] Names tab: name what Flashbacks couldn't, with a click (PR #12)
- [x] Drag and drop clips: into a project's folder (it asks first), or into
      a new project with a folder of its own
- [x] Flag "not my kill" on any kill of a play (`out/not_mine.txt`), and put
      it back
- [x] An estimated time left on running jobs, from the current step's pace
- [x] More options: transition (crossfade, hard cut, dip to black, white flash,
      slide, zoom), slow-mo on every kill, at ½, ⅓ or ¼ speed

**Phase 3: packaging** (done, PR #11)
- [x] `pyproject.toml` and the `flashbacks` command
- [x] Install with `uv tool` or `pipx`, plus a one-line Windows installer
      (`install.ps1`)
- [x] Run `install.ps1` end to end on a clean Windows setup (only Windows'
      own folders on PATH: no uv, Python or git); re-run and a failed install
      checked too. It installs from a .zip, so git isn't needed
- [ ] Make the repository public: the one-line install (and its .zip) only
      works for others once it is
  - [x] Checked all 52 commits on every branch (2026-12-01): no footage, music,
        secrets, keys or large files were ever committed; every image is
        official art or a kill-feed glyph. Other players' in-game names quoted
        in `docs/history-montage-plan.md` are replaced with `<player>`, and
        `.claude/` is ignored
  - [x] Decided (2026-12-01): history is kept as it is. Older commits still
        show the author email, a `C:\Users\<you>` path in old command
        examples, those player names and a song's file name in an old
        `montages.toml`; removing them would mean rewriting history into a new
        repository and breaking the links to every pull request
  - [ ] Delete the merged feature branches (all 25 are merged; kept for now)
  - [x] Commit with GitHub's no-reply address from now on: set in this
        repository's git config (2026-12-01). Merges made on github.com use
        the account's own setting: tick "Keep my email addresses private"
        under Settings → Emails so those use it too
- [ ] A PyInstaller bundle (left out for now: size and ffmpeg licensing)
- [ ] Publish to PyPI (the name needs checking first)

**Phase 4: quality** (mostly done)
- [x] 56 tests: unit tests, the pipeline on synthetic clips, a libx264
      render smoke test, the app's API, and the CLI
- [x] CI on Windows and Linux
- [x] A lint step in CI (ruff, rules in `pyproject.toml`)

**Next, not started**
- [x] Ability kills named from the ability icons. On your rows: Hunter's Fury
      ×3 and Shock Bolt ×1, unnamed weapons 12 → 8, nothing else changed
- [x] The victim's agent: 332 of 334 kills on your rows, a "Kills on one
      agent" style, and victims on play cards
- [x] Your agent's portrait crop landed on the "Me" tag or your name on rows
      whose chevron was faded. Now the window that looks more like an agent
      wins: unnamed agents 7 → 1 (Reyna ×5, Cypher ×1), nothing else changed
- [ ] New effects: freeze-frame, kill-feed zoom, kill counter, speed ramps
- [ ] A website (a static page, e.g. on Vercel): what it does, the install
      command, a click-through demo on made-up data. The app itself stays
      local: it reads clips from your folders and renders on your GPU
- [ ] Try it on macOS, and with AMD and Apple encoders

## 1. Where the project stands (analysis)

### What already works for anyone

| Area | State | Why it matters |
|---|---|---|
| **Finding "your" kills** | Done, and **it doesn't depend on who you are**. `killfeed.py` finds the recording player's rows by the yellow-green outline, the chevron, and the teal→red layout. It never reads your name. | The "identify the user" step needs no account, name, or Riot API. It follows whoever's point of view was recorded. |
| Grouping and scoring (`plays.py`) | Done. Uses no personal data. | |
| Labels (`labels.py`) | Done: the badge from templates; the weapon and agent matched to example crops in `flashbacks/assets/labels/`. | ~~Only 14 agents and 9 weapons have examples.~~ Now every agent and weapon has one (§9), and anything still unnamed can be named on the Names tab. |
| Selecting plays (`select.py`) | Done. Uses a `[[montage]]` spec in TOML. | This spec is already the right shape for a UI to fill in. |
| Rendering (`render.py`) | Done: crossfades, 2× slow-mo on the last kill, title and outro cards, loudness normalization, 9:16 Shorts. | The montage types you described are mostly settings that already exist. |
| Music | Optional per montage, and skipped if no file is given. | "No songs" is already supported; the app just doesn't offer music. |

### API keys: none needed

The whole pipeline runs locally (Python, OpenCV, NumPy, and ffmpeg). Nothing
calls a web service (the code was searched for `http`, `requests`, `getenv`, and keys).
**So there are no API keys to ask users for.** I recommend not building a key form
until a feature needs one (see §6). The Riot API was considered and rejected:
it needs an approved production key, and it gives match stats, not clip timestamps.

### What stops other people from using it today

| # | Blocker | Where | Fix | Status |
|---|---|---|---|---|
| B1 | **ffmpeg must be NVENC by default.** Users without an NVIDIA GPU see the render fail. | `render.py` `--encoder` default `nvenc` | Pick the encoder automatically (§3.3) | Done |
| B2 | HDR tone-mapping defaults to libplacebo on **Vulkan**. | `render.py` `hw()` | Check whether it's available and fall back to zscale (§3.3) | Done |
| B3 | ffmpeg is looked up on PATH or **winget only** (Windows). | `media.py` `tool()` | Add macOS (Homebrew) and Linux, and check at startup | Done |
| B4 | Only `*.mp4` is read. | `batch.py:59` | Also accept `.mkv`, `.mov` | Done |
| B5 | Dates are parsed from **NVIDIA ShadowPlay filenames** only. | `select.py` `date()` | Add patterns for Medal, Outplayed, OBS, and AMD; fall back to ffprobe `creation_time`, then the file's modified time | Done |
| B6 | The label examples cover only the agents and weapons *you* used. | `labels/` | Ship a full set (§3.4) | Done |
| B7 | Every stage is a CLI with `main()` + argparse. There's no function a UI can call, and no progress callbacks. | all modules | Add a library API (§3.1) | Done |
| B8 | Detection was **checked on one player's footage** (7 clips by hand, 100 in a batch): 16:9/16:10, SDR/HDR. | `killfeed.py` thresholds | Validation and a confirmation step at import (§3.5) | Partly: quick check done; other setups untested |
| B9 | Personal files are in the repo: your paths in `montages.toml` / `MONTAGE_PLAN.md`, your `vetoes.txt`, and music entries. There's no LICENSE. | repo root | Clean up for publishing (§2) | Done |
| B10 | There are no tests or CI. | none | §5 | Done |

### Detection risks to check before calling it "works for anyone"

These are untested, not known failures:
- **Stretched 4:3 / 5:4 resolutions** (common in competitive play): the HUD is stretched sideways, so the crop width and the row x-positions may be off.
- **21:9 ultrawide**: the kill feed may sit at a different x-position.
- **Colorblind modes** (Deuteranopia, Protanopia, Tritanopia): these may change the red/teal row colors that tell a kill from a death.
- Other in-game languages: rows are fingerprinted by white text, so this is probably fine, but it needs checking.
- 30 fps recordings, and very low bitrates (Medal free tier): sampling runs at 4 fps, so this is probably fine.

## 2. Phase 0: prepare the repo for publishing (≈ half a day)

- Add `LICENSE` (MIT recommended: simple, and it allows reuse).
- Rename `montages.toml` → `montages.example.toml`, with no music and no personal paths. Have `.gitignore` ignore the real `montages.toml` and `vetoes.txt`.
- Move `MONTAGE_PLAN.md` to `docs/history/`, or remove your paths from it.
- Rewrite the README for a newcomer: what the project is, a GIF, install steps, and "open the app".
- Add a Riot fan-content disclaimer ("not endorsed by Riot Games…"), and don't name the project in a way that implies an official tool (for example, *Flashbacks*, not "VALORANT Montage Maker").
- Decide whether to remove the music feature completely or keep it CLI-only. **Recommendation: keep the code, keep it out of the UI and the example config.** It costs nothing, and the app stays "no songs".
- `CONTRIBUTING.md` and issue templates, including a "missed / wrong kill" template that asks for the contact-sheet tile. Warn reporters that tiles show other players' names.

## 3. Phase 1: make the engine portable (≈ 3–5 days, **do this before the UI**)

### 3.1 Library API
Split each stage into a pure function plus a thin CLI:

```python
# highlights/api.py
detect(clips: list[Path], out: Path, workers=4, progress=cb, cancel=evt) -> None
build_plays(out: Path) -> list[Play]
label(out: Path) -> dict
select(plays, spec: MontageSpec, vetoed: set[str]) -> list[Play]
render(spec: MontageSpec, plays, clips: Path, out: Path, progress=cb, cancel=evt) -> Path
```
- `progress(stage, done, total, msg)` callbacks, and a cancel `threading.Event` checked between clips and segments.
- `MontageSpec`: a dataclass for one `[[montage]]` entry, with validation. TOML, the UI, and the API all use it.
- Use ffmpeg's `-progress pipe:1` in render to report real percentages.

### 3.2 Clip import
- Extensions: `.mp4 .mkv .mov`. Probe each file once: resolution, fps, HDR, duration, creation time.
- Dates: a list of filename patterns for recorders (ShadowPlay, Medal, Outplayed, OBS, AMD), then ffprobe `creation_time`, then the file's modified time.
- Work **in place**: never copy a user's 100 GB folder.

### 3.3 Encoder and tone-mapping detection (`media.capabilities()`)
On first run, try a 1-frame encode with each encoder and cache the results:
`h264_nvenc → hevc/h264_qsv → h264_amf → h264_videotoolbox → libx264`.
For tone-mapping, check for the `libplacebo` filter and Vulkan device, then `zscale`; if neither exists, warn that HDR clips will look washed out.
Make **1080p60 the default output**: 1440p with libx264 on a CPU is very slow. 1440p stays an option.

### 3.4 Full label set
- Collect one example row per agent (~28) and per weapon (~19, plus abilities that kill, such as Showstopper or Blade Storm, as "Ability"). The best source is crops from your own and contributors' footage, in the same 800×52 normalized format that `batch` already saves.
- An unknown label must never block a montage: it becomes `"?"`, and agent/weapon filters skip it.
- In the app, a "Name these" screen shows `out/labels/new/<kind>/` clusters, and naming one writes the example into the user's **local** `labels/` folder, not the repo's.

### 3.5 Make "who is the player" trustworthy for strangers
- **Calibration at import:** detect kills in the first 3 clips, then show the contact sheet ("we found these as *your* kills: right?"). The user can mark false positives or report misses before the long batch runs.
- If a clip yields 0 kills and 0 deaths, flag it ("check your resolution / colorblind setting").
- Make the thresholds settings-aware: read the clip's aspect ratio and, for 4:3/5:4, scale the crop width by the stretch factor. Add colorblind presets for the row colors once there is footage to measure them.
- Build a small public **validation set** of row crops and a few short clips from volunteers. Record the score per setting in `docs/compatibility.md`.

## 4. Phase 2: the local homepage (≈ 5–8 days)

### 4.1 Stack (recommended)
- **FastAPI + uvicorn** backend, bound to `127.0.0.1` only.
- **Plain HTML/JS front end** (or HTMX), served as static files. There's no Node build step, so installing stays at `pip install`.
- Launch: `python -m flashbacks.app` starts the server and opens `http://127.0.0.1:8765`.
- Jobs run in a background worker (a process pool for detection, a thread for ffmpeg), and progress streams to the page over Server-Sent Events. Job state is written to disk so a page reload or app restart picks it back up. Detection is already resumable through `kills.jsonl`.
- Alternatives considered: Gradio is faster to build but hard to shape into a polished multi-step flow. Tauri or Electron gives a real desktop app with native file dialogs, but adds a JS toolchain and per-OS builds. Wrapping the web app later remains an option (Phase 3).

### 4.2 Projects and storage
`~/Flashbacks/projects/<name>/` holds `project.json` (the clip folder, settings, montage specs, vetoes), the `out/` stage outputs, and `renders/`. The source clips stay where they are.

### 4.3 Pages

1. **Home**: new project, recent projects, and a system check (ffmpeg found? which encoder? HDR tone-mapping available?) with install steps for each OS if something's missing.
2. **Import**
   - "Choose folder": the server opens the OS folder picker (`tkinter.filedialog.askdirectory`, which works because the app runs locally), or you paste a path. The clips are read in place.
   - Drag and drop for a handful of files: these are copied into the project.
   - A table of clips with duration, resolution, HDR, and date, and checkboxes to exclude some.
3. **Analyze**: calibration (§3.5), then the batch with a progress bar per clip, an ETA (~70 s per clip on 4 workers today), and cancel/resume.
4. **Review plays**: a storyboard grid of plays with a thumbnail, kills, badge, weapon, agent, and score. Clicking a play previews its footage in the browser: the server serves the source file with HTTP range requests and the player seeks to the play's start. Toggle **exclude** (replaces `vetoes.txt`), and flag "not my kill" (feeds the validation set if the user chooses to share it).
5. **Create montage**: preset cards (§4.4), then an options panel, then a live preview of which plays are picked, and the total length.
6. **Renders**: a queue with progress, an inline player for the result, "Open folder", and "Render again" with changes. Segments are already cached, so re-renders are fast.
7. **Settings**: encoder, quality, output resolution, workers, and the output folder. **No API key fields** (see §6).

### 4.4 Montage types (presets → `MontageSpec`)

| Preset | What it does | Spec | Engine work |
|---|---|---|---|
| **Highlights** (plain) | Your best plays, crossfaded, real speed | `pick.length`, `order="build"`, `slowmo=false` | none |
| **Slow-mo finisher** | As above, with the last kill of each play at ½ speed | `slowmo=true` | none (exists) |
| **Multi-kills / Aces** | Only rounds with 4K or 5K | `min_badge=4, min_kills=2` | none |
| **Headshots only** | Plays where every kill is a headshot | new `headshot=true` filter | small (labels have it) |
| **Weapon focus** | Sheriff-only, Operator-only… (dropdown filled from your labels) | `weapon=` | none |
| **Agent focus** | One agent | `agent=` | none |
| **Session recap** | Everything in the order it was played, for a date range | `order="date", from/to` | none |
| **Shorts pack** | One 9:16 vertical per play, with the kill feed enlarged | `aspect="9:16"` | none |

Options on every preset: target length or number of plays, order (build / score / date), transition (crossfade / hard cut), slow-mo (off / last kill / every kill, ½ or ¼ speed), title / subtitle / outro text, and resolution.

New effects for later (render work, each about 0.5–1 day): slow-mo on every kill, freeze-frame and zoom on the final kill, a kill-feed zoom overlay on the landscape cut, a kill counter overlay, hard cuts, and speed ramps instead of a step to ½ speed.

## 5. Phase 3–4: packaging and quality (≈ 4–5 days)

> **Phase 3 done, 2026-11-30.**
> - **Package:** `pyproject.toml` (setuptools, version from
>   `flashbacks.__version__`) installs the `flashbacks` command. With no
>   arguments it opens the app; `check`, `analyze`, `label`, `plays`, `select`,
>   `render` and `publish` run the stages.
> - **Data inside the package:** the label examples and the example montage
>   list moved into `flashbacks/assets/`, so a wheel carries them.
>   `flashbacks select --init` writes your own `montages.toml`.
> - **Install:** `uv tool install git+…` or `pipx install git+…`. On Windows,
>   `install.ps1` installs uv and ffmpeg (winget) when they're missing, then
>   Flashbacks, so no Python setup is needed.
> - **Checked:** a built wheel was installed into a clean venv. From outside
>   the repo, all tests passed against the installed copy, the app served its
>   pages, and `uv tool install` gave a working command. With ffmpeg hidden,
>   `flashbacks check` prints the OS's install command instead of a traceback.
> - **Not done:** a PyInstaller bundle. OpenCV makes it large, and bundling
>   ffmpeg brings licensing questions. Not publishing to PyPI yet: the name
>   `flashbacks` would need checking first.

- `pyproject.toml` with an entry point (`flashbacks` → opens the app), installable with `pipx install` or `uv tool install`.
- Optional Windows one-click: a PyInstaller bundle. If it bundles ffmpeg, use an **LGPL** build, or ask users to install ffmpeg themselves. Bundling a GPL build brings GPL obligations.
- Tests: unit tests on saved row PNGs (kill / death / teammate / foliage cases for `kind()`, fingerprint matching, and label matching); `plays`/`select` tests on JSON fixtures; a render smoke test on a 5-second synthetic clip with libx264.
- GitHub Actions on Windows and Linux: lint, tests, and the smoke render.

## 6. API keys, if a feature ever needs one

Nothing in this plan needs a key. If you add a feature that does (for example, an AI-written title and description, or uploading straight to YouTube):
- YouTube upload uses OAuth (the user signs in), not a pasted key.
- For a pasted key: a Settings field, stored with the OS keyring (the `keyring` package), never in the project folder or the repo, sent only to that provider, and the feature hides itself when no key is set.

## 7. Order of work and estimates

| Phase | Work | Estimate | Status |
|---|---|---|---|
| 0 | Repo clean-up, license, README, disclaimer | 0.5 day | Done (PR #7) |
| 1 | Library API, import, encoder detection, full labels, calibration | 3–5 days | Done (PRs #7, #9, #10) |
| 2 | Local web app: import → analyze → review → create → render | 5–8 days | Done (PRs #8, #12) |
| 3 | Packaging (pipx; optional Windows bundle) | 2–3 days | Done (PR #11); no Windows bundle |
| 4 | Tests, CI, compatibility docs | 2 days | Done |
| later | New effects, colorblind / stretched-resolution support | as footage arrives | Not started |

Ship an early **v0.1** after Phases 0–1 plus the Import → Analyze → Create → Render pages, using only the presets that need no engine work. Add Review, Settings, and new effects in v0.2.

## 8. Main risks

1. **Detection on other people's settings** (§1): the biggest risk. Calibration at import and the validation set reduce it, but there's no proof until volunteers send footage.
2. **Render speed without a GPU**: the 1080p default and segment caching help, and the UI should show an ETA.
3. **Riot IP**: the label crops are game icons. Keep the project free and non-commercial, add the disclaimer, and don't use Riot logos.
4. **Privacy**: clips and contact sheets show other players' names. Everything stays local, and anything shared through issues is opt-in, with a warning.

## 9. Labelling every agent (and weapon)

> **Done (option A), 2026-11-30.** `tools/make_label_examples.py` downloads the
> kill-feed art and writes `labels/<kind>/<Name>__art.png` for all 30 agents and
> 21 weapons. Results:
> - **Fit:** agents use the portrait scaled to 47 px at (1, 2) in the crop
>   window; weapon icons are mirrored and scaled by 0.44.
> - **Agents:** on 334 real rows, the art alone names 325/325 the same as real
>   examples.
> - **Weapons:** the art names 279/286 the same and none differently; the other
>   7 score just under the threshold, and real examples still cover them. It
>   also names 23 kills that had no label (Guardian ×14, Stinger, Operator,
>   Shorty, Ares, Spectre).
> - **Corrections:** the art exposed three hand-named examples that were wrong.
>   Brimstone__1 was Breach, and Marshal__1-3 were the Outlaw.
> - **Crops fixed:** 25 weapon crops used to land on name text, the "Me" tag or
>   a headshot icon. Three causes:
>   - bright scenery seen through the row passed as white and merged the gun
>     with your name, so white now has to stand out from what's around it;
>   - the chevron was found in yellow scenery at the feed's right edge;
>   - a long victim name, or a red portrait background, moved the victim's
>     part.
>
>   Now 12 are unnamed, and nothing that was named changed name:
>   - 5 ability kills;
>   - 2 rows covered by an on-screen overlay;
>   - 2 wallbang icon variants;
>   - 4 guns with scenery touching the icon.
> - **Abilities (done later):** 120 ability icons, matched only against your
>   own agent's abilities; an ability kill is stored as its "weapon".
> - **Victims (done later):** the same portraits mirrored over the row's red
>   (`labels/victim/`); 332 of 334 named, the 2 left were too close to call.

### What "agent" means today
`labels.py` reads two things from each of your kill-feed rows: the **portrait of
the agent you played** (just right of the chevron) and the **weapon icon**.
It names them by matching against example crops in `labels/<kind>/`. The repo
ships examples for the 14 agents and 9 weapons you played. Anyone else gets
`None` for the rest, plus clusters in `out/labels/new/` to name by hand.
Unknown labels never block a montage (tested): they only fail a
weapon filter, on purpose.

### Options

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Generate examples from the game's own kill-feed art** (recommended) | valorant-api.com (unofficial, community-run, no key) lists a `killfeedPortrait` for every playable agent (~30) and a `killStreamIcon` for every weapon. A maintainer script `tools/make_label_examples.py` downloads them once, composites each portrait onto the row's teal background, scales it to kill-feed size (48 px tall, as in the 800×52 row crops), and writes `labels/agent/<Name>__art.png` / `labels/weapon/<Name>__art.png`. | Covers every agent and weapon at once; a new agent is one rerun of the script | Art isn't a screen capture: the in-game portrait is compressed, blended and sometimes HDR tone-mapped. **It must be validated first** (below). |
| B. Community crops | Contributors PR the crops from `out/labels/new/` (no names in them). | Exact match to real footage | Slow; coverage depends on who plays what |
| C. A trained classifier | A small CNN on crops | Robust | Needs a labelled dataset (which A and B produce), adds a heavy dependency; overkill for ~50 classes |

### Recommended path
1. **Validate A on data we already have.** Generate art examples for the 14
   agents and 9 weapons you've labelled. Hide the real examples, and label your
   334 rows with art examples only. If the art examples name ≥ 95% the same as
   today, ship them for all agents. If not, tune `agent_vec` (compare only
   the face area, blur both sides) or fall back to B.
2. **Keep both kinds of example.** Real crops and art examples sit side by side
   (`Jett__1.png` real, `Jett__art.png` generated). The nearest one wins, so
   real crops still win where art is imperfect.
3. **Abilities as weapons.** Ability kills (Showstopper, Blade Storm, Hunter's
   Fury…) show the ability icon in the weapon slot. The same API lists each
   ability's `displayIcon`, so the same script can emit
   `labels/weapon/Ability-<Agent>-<Name>__art.png`. That also enables an
   "ability kills" montage.
4. **Victim agent (new).** The right end of each row shows the victim's
   portrait. Reading it with the same examples allows "kills on Jett" and
   "Operator kills on Chamber" filters.
5. **New agents.** Rerun the script each patch, or have CI open a PR when the
   API lists an agent `labels/` doesn't have.

### Legal note
The art is Riot's. Riot's fan-content policy allows free, non-commercial fan
projects to use game assets, which is the same footing as the screen crops
already in `labels/`. Keep the disclaimer, keep Flashbacks free, and generate
small kill-feed-sized crops only.
