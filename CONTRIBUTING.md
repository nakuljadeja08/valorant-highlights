# Contributing to Flashbacks

Thanks for helping. The most useful contributions right now:

1. **Detection reports from other setups.** These include stretched 4:3 / 5:4, 21:9,
   colorblind modes, other recorders, and other in-game languages. Run
   `flashbacks analyze <folder> --first 3` and look at
   `out/sheets/`. If a kill is missing or a row that isn't yours was counted,
   open a "Detection problem" issue.
2. **Label examples for things Flashbacks can't name yet** (ability kills,
   say). Name them on the app's Names tab. Each name is saved as a small crop,
   such as `~/.flashbacks/labels/weapon/Showstopper__u1.png`. To share one,
   copy it into `flashbacks/assets/labels/<kind>/` and open a pull request.
   Check first that the crop shows no player's name.

## Privacy

Clips, debug sheets and kill-feed rows show **other players' names**. Before
attaching one to an issue, crop or blur the names, or share only the crops
from `out/labels/new/` (portraits and icons, no names). Never attach full
clips of other people's matches without their consent.

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"     # macOS/Linux: .venv/bin/python
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check flashbacks tests tools     # CI runs this too
```

`pip install -e` also puts the `flashbacks` command in the venv, running your
checkout. Dependencies live in `pyproject.toml`. Everything the package loads
at runtime (label examples, badge templates, the example montage list, the
homepage) must sit inside `flashbacks/`, or a normal install won't include it.
`tests/test_cli.py` checks this.

To try the Windows installer's final step on your own changes:
`uv tool install --force .` from the repo folder.

To run all of `install.ps1` without touching your own setup, point uv's folders
somewhere disposable and tell the script not to change PATH or start the app:

```powershell
$t = "$env:TEMP\fb-install"
$env:UV_INSTALL_DIR = "$t\uvbin"; $env:UV_TOOL_DIR = "$t\tools"; $env:UV_TOOL_BIN_DIR = "$t\toolbin"
$env:UV_PYTHON_INSTALL_DIR = "$t\python"; $env:UV_CACHE_DIR = "$t\cache"; $env:UV_NO_MODIFY_PATH = "1"
$env:FLASHBACKS_HOME = "$t\home"; $env:FLASHBACKS_NO_START = "1"
$env:FLASHBACKS_SOURCE = "$PWD"          # or a .zip / git+ URL
Get-Content .\install.ps1 -Raw | Invoke-Expression
```

Run it in a new PowerShell window and close that window afterwards: the settings
above stay set in it. Starting from a PATH of only Windows' own folders
(`$env:Path = "C:\Windows\system32;C:\Windows;C:\Windows\System32\WindowsPowerShell\v1.0"`)
also hides your own uv, Python and git, like a new PC.

The tests need ffmpeg. They use only synthetic video and the repo's own label
examples, never real match footage.

Keep changes small and measured. Each threshold in `killfeed.py` and
`labels.py` has a comment saying what it was measured on. If you change a
threshold, update the comment and say in the pull request how many rows or
clips you checked.

## Screenshots

Take them from the made-up demo project, never from your own clips (they show
your name, teammates and match history):

```powershell
.venv\Scripts\python tools/demo_home.py $env:TEMP\fb-demo
$env:FLASHBACKS_HOME = "$env:TEMP\fb-demo"; .venv\Scripts\flashbacks --no-browser --port 8767
```

The README's `docs/images/create.png` is http://localhost:8767/#/p/ranked-season/create
at 1280 px wide, cut off above the play thumbnails (the demo has no clips, so
they are empty). Retake it whenever the homepage's look changes. Headless Edge
(or Chrome) takes it at that width, with the fonts loaded:

```powershell
& "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe" --headless=new --hide-scrollbars --window-size=1280,1000 --virtual-time-budget=5000 --screenshot="$env:TEMP\create.png" "http://localhost:8767/#/p/ranked-season/create"
```

then crop it to the top 842 px, above the thumbnails.

The home page shows your ffmpeg path, which can include your user name.

## When a new agent or weapon comes out

```powershell
.venv\Scripts\python tools/make_label_examples.py --refresh --check out
```

This downloads the kill-feed art from valorant-api.com (an unofficial community
API, no key needed) and writes `flashbacks/assets/labels/<kind>/<Name>__art.png`
for every agent (your side and the victim's), weapon and ability, plus `ability/agents.json` (which agent
each ability belongs to). With `--check out`, it also compares them with the
real examples on your own `out/rows`. Commit the new `__art.png` files.
