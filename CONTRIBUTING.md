# Contributing to Flashbacks

Thanks for helping. The most useful contributions right now:

1. **Detection reports from other setups.** These include stretched 4:3 / 5:4, 21:9,
   colorblind modes, other recorders, and other in-game languages. Run
   `python -m flashbacks.batch <folder> --first 3` and look at
   `out/sheets/`. If a kill is missing or a row that isn't yours was counted,
   open a "Detection problem" issue.
2. **Label examples for agents and weapons Flashbacks can't name yet.** After
   `python -m flashbacks.labels`, unnamed elements are grouped in
   `out/labels/new/<kind>/`. Each `.png` there is a small crop of one agent
   portrait, weapon icon or headshot/wallbang icon. Rename it to
   `<Name>__<n>.png` (for example `Neon__1.png`, `Outlaw__1.png`), put it in
   `labels/<kind>/`, and open a pull request.

## Privacy

Clips, debug sheets and kill-feed rows show **other players' names**. Before
attaching one to an issue, crop or blur the names, or share only the crops
from `out/labels/new/` (portraits and icons, no names). Never attach full
clips of other people's matches without their consent.

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

The tests need ffmpeg. They use only synthetic video and the repo's own label
examples, never real match footage.

Keep changes small and measured. Each threshold in `killfeed.py` and
`labels.py` has a comment saying what it was measured on. If you change a
threshold, update the comment and say in the pull request how many rows or
clips you checked.

## When a new agent or weapon comes out

```powershell
.venv\Scripts\python tools/make_label_examples.py --refresh --check out
```

This downloads the kill-feed art from valorant-api.com (an unofficial community
API, no key needed) and writes `labels/<kind>/<Name>__art.png` for every agent and
weapon. With `--check out`, it also compares them with the real examples on your
own `out/rows`. Commit the new `__art.png` files.
