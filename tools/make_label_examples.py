"""Make label examples for every agent and weapon from the game's kill-feed art.

For maintainers: run this when a new agent or weapon comes out, check the
result, and commit the new flashbacks/assets/labels/<kind>/<Name>__art.png files.

    python tools/make_label_examples.py                 # download, then write examples
    python tools/make_label_examples.py --check out     # also: how well they name out/rows

Art comes from valorant-api.com, an unofficial community API (no key):
each agent's `killfeedPortrait` and abilities' `displayIcon`, and each weapon's
`killStreamIcon`. It is
downloaded once into --cache (default ~/.flashbacks/art). The art is Riot's;
Flashbacks ships only these small kill-feed-sized crops, as a free fan project.

How the art maps onto a real kill-feed row was measured on 334 real rows:
- agent: the portrait is scaled to 47 px tall and its top-left placed at
  (1, 2) in the 48 x 60 window labels.elements() cuts, over the yellow-green
  outline colour. Art examples named every one of those rows' agents the same as
  real examples (once two real examples misnamed Breach as Brimstone were fixed).
- weapon: the icon is mirrored (the art faces left, the feed right), trimmed
  and scaled by 0.44, white over the row's colour.
- victim: the same portrait mirrored (the victim faces left), flush right in
  the 48 x 60 window at the row's right end, over the victim part's red. On
  the 334 rows, mirrored art named victims at a median 0.93 (not mirrored:
  0.55), the window landing at x 712-714 of 800 on every row.
- ability: each agent's ability `displayIcon`, as drawn, 24 px tall over the
  row's colour, plus ability/agents.json (which agent each ability is). On the
  4 ability kills among those rows, it scored 0.67-0.89 against the right
  ability; gun crops scored at most 0.43 against their own agent's abilities.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flashbacks import labels as L          # noqa: E402
from flashbacks.media import home            # noqa: E402

API = "https://valorant-api.com/v1"
UA = {"User-Agent": "flashbacks-label-maker"}

AGENT_H, AGENT_X, AGENT_Y = 47, 1, 2         # placement in the 48 x 60 portrait window
AGENT_BG = (60, 220, 200)                    # BGR: the outline's yellow-green
WEAPON_SCALE = 0.44
WEAPON_BG = (150, 170, 90)                   # BGR: the row's teal-green behind the icon
ABILITY_H = 24                               # an ability icon's height in the feed
VICTIM_BG = (82, 85, 188)                    # BGR: the victim part's red behind the portrait


# --- download ------------------------------------------------------------------

def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def safe(name: str) -> str:
    """A display name as a label file name: 'KAY/O' -> 'KAYO'."""
    return "".join(c for c in name if c.isalnum() or c in "-_ ").strip()


def ability_name(name: str) -> str:
    """An ability's display name as a label name: 'FLASH/drive' -> 'FLASH-drive'
    (apostrophes stay: "Hunter's Fury")."""
    return name.replace("/", "-").strip()


def fetch(cache: Path, refresh: bool = False) -> tuple[dict[str, dict[str, Path]], dict[str, str]]:
    """Download the art (once) -> ({"agent"|"weapon"|"ability": {Name: png}},
    {ability: agent})."""
    out, owner = {"agent": {}, "weapon": {}, "ability": {}}, {}

    def png(path: Path, url: str) -> Path:
        if refresh or not path.exists():
            path.write_bytes(_get(url))
        return path

    for kind, url, field in (("agent", f"{API}/agents?isPlayableCharacter=true", "killfeedPortrait"),
                             ("weapon", f"{API}/weapons", "killStreamIcon")):
        (cache / kind).mkdir(parents=True, exist_ok=True)
        index = cache / f"{kind}s.json"
        if refresh or not index.exists():
            index.write_bytes(_get(url))
        for item in json.loads(index.read_text(encoding="utf-8"))["data"]:
            name = safe(item["displayName"])
            if item.get(field):
                out[kind][name] = png(cache / kind / f"{name}.png", item[field])
            # an agent's abilities: the icon the kill feed shows for an ability kill
            for ab in item.get("abilities", []) if kind == "agent" else []:
                if ab.get("displayIcon") and ab.get("slot") != "Passive":
                    (cache / "ability").mkdir(exist_ok=True)
                    a = ability_name(ab["displayName"])
                    out["ability"][a] = png(cache / "ability" / f"{name}__{ab['slot']}__{a}.png",
                                            ab["displayIcon"])
                    owner[a] = name
    return out, owner


# --- art -> example crops ------------------------------------------------------------

def _over(art: np.ndarray, bg) -> np.ndarray:
    """The art's colour over bg, by its alpha (float32 BGR)."""
    if art.shape[2] == 3:
        return art.astype(np.float32)
    a = art[:, :, 3:4].astype(np.float32) / 255
    return art[:, :, :3].astype(np.float32) * a + np.array(bg, np.float32) * (1 - a)


def agent_example(art: np.ndarray) -> np.ndarray:
    """The 48 x 60 crop labels.elements() would cut from a kill-feed row with
    this agent's portrait in it."""
    img = _over(art, AGENT_BG)
    w = round(art.shape[1] * AGENT_H / art.shape[0])
    img = cv2.resize(img, (w, AGENT_H), interpolation=cv2.INTER_AREA)
    canvas = np.full((48, 60, 3), AGENT_BG, np.float32)
    x1, y1 = min(60, AGENT_X + w), min(48, AGENT_Y + AGENT_H)
    canvas[AGENT_Y:y1, AGENT_X:x1] = img[:y1 - AGENT_Y, :x1 - AGENT_X]
    return np.clip(canvas, 0, 255).astype(np.uint8)


def weapon_example(art: np.ndarray) -> np.ndarray:
    """The weapon icon as labels.elements() crops it: white, facing right."""
    art = art[:, ::-1]
    ys, xs = np.nonzero(art[:, :, 3] > 40)
    art = art[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    img = _over(art, WEAPON_BG)
    size = (max(1, round(art.shape[1] * WEAPON_SCALE)), max(1, round(art.shape[0] * WEAPON_SCALE)))
    img = cv2.resize(img, size, interpolation=cv2.INTER_AREA).astype(np.uint8)
    return cv2.copyMakeBorder(img, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=WEAPON_BG)


def ability_example(art: np.ndarray) -> np.ndarray:
    """An ability icon as the kill feed shows it in the weapon's place: white,
    as drawn (not mirrored), ABILITY_H tall, over the row's colour."""
    ys, xs = np.nonzero(art[:, :, 3] > 40)
    art = art[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    img = _over(art, WEAPON_BG)
    w = max(1, round(art.shape[1] * ABILITY_H / art.shape[0]))
    img = cv2.resize(img, (w, ABILITY_H), interpolation=cv2.INTER_AREA).astype(np.uint8)
    return cv2.copyMakeBorder(img, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=WEAPON_BG)


def victim_example(art: np.ndarray) -> np.ndarray:
    """The 48 x 60 window labels.victim() cuts at the right end of a row: the
    victim's portrait faces left (the art mirrored), flush right, over red."""
    art = art[:, ::-1]
    img = _over(art, VICTIM_BG)
    w = round(art.shape[1] * AGENT_H / art.shape[0])
    img = cv2.resize(img, (w, AGENT_H), interpolation=cv2.INTER_AREA)
    canvas = np.full((48, 60, 3), VICTIM_BG, np.float32)
    x1, y1 = 60 - AGENT_X, min(48, AGENT_Y + AGENT_H)
    canvas[AGENT_Y:y1, max(0, x1 - w):x1] = img[:y1 - AGENT_Y, max(0, w - x1):]
    return np.clip(canvas, 0, 255).astype(np.uint8)


MAKE = {"agent": agent_example, "weapon": weapon_example, "ability": ability_example,
        "victim": victim_example}
CHECKED = ("agent", "weapon")    # kinds --check compares with real examples


def make(art: dict[str, dict[str, Path]], dest: Path, owner: dict[str, str] | None = None) -> dict[str, list[str]]:
    written = {}
    for kind, items in art.items():
        (dest / kind).mkdir(parents=True, exist_ok=True)
        for name, png in sorted(items.items()):
            ex = MAKE[kind](cv2.imread(str(png), cv2.IMREAD_UNCHANGED))
            # imwrite can't take non-ASCII paths on Windows; encode, then write
            ok, buf = cv2.imencode(".png", ex)
            (dest / kind / f"{name}__art.png").write_bytes(buf.tobytes())
            written.setdefault(kind, []).append(name)
    if owner:
        # which agent each ability belongs to: an ability kill is only named
        # from your own agent's abilities
        (dest / "ability" / L.ABILITY_OWNERS).write_text(
            json.dumps(dict(sorted(owner.items())), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return written


# --- check against real rows ---------------------------------------------------------

def check(out: Path, dest: Path) -> dict:
    """Name every saved row in OUT/rows twice: with today's examples minus the
    art ones, and with the art examples only. Prints where they differ."""
    icons = L.load_examples()["icon"]
    by_kind = {k: [(p.stem.split("__")[0], L.VEC[k](cv2.imread(str(p))))
                   for p in sorted((dest / k).glob("*__art.png"))] for k in CHECKED}
    real = {k: [(p.stem.split("__")[0], L.VEC[k](cv2.imread(str(p))))
                for p in sorted((L.LABELS / k).glob("*.png")) if not p.stem.endswith("__art")] for k in CHECKED}
    report = {}
    for kind in CHECKED:
        agree, differ, gained, lost, diffs = 0, 0, 0, 0, {}
        for p in sorted((out / "rows").glob("*.png")):
            row = cv2.imread(str(p))
            crop = L.elements(row, L.layout(row), icons)[kind]
            if crop is None:
                continue
            v = L.VEC[kind](crop)
            names = []
            for ex in (real[kind], by_kind[kind]):
                n, s = L.nearest(v, ex)
                names.append(n if s >= L.MATCH[kind] else None)
            a, b = names
            if a == b:
                agree += a is not None
            elif a is None:
                gained += 1
                diffs[f"(none) -> {b}"] = diffs.get(f"(none) -> {b}", 0) + 1
            elif b is None:
                lost += 1
                diffs[f"{a} -> (none)"] = diffs.get(f"{a} -> (none)", 0) + 1
            else:
                differ += 1
                diffs[f"{a} -> {b}"] = diffs.get(f"{a} -> {b}", 0) + 1
        named = agree + differ + lost
        print(f"{kind}: art names {agree}/{named} the same as real examples "
              f"({100 * agree / max(1, named):.1f}%); {differ} differently, {lost} not at all; "
              f"{gained} rows real examples couldn't name now have one")
        for k, n in sorted(diffs.items(), key=lambda kv: -kv[1]):
            print(f"    {k}: {n}")
        report[kind] = {"agree": agree, "named": named, "differ": differ, "lost": lost,
                        "gained": gained, "diffs": diffs}
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cache", type=Path, default=home() / "art", help="where the downloaded art is kept")
    ap.add_argument("--dest", type=Path, default=L.LABELS, help="labels folder to write into")
    ap.add_argument("--refresh", action="store_true", help="download the art again")
    ap.add_argument("--check", type=Path, metavar="OUT", help="compare with real examples on OUT/rows")
    a = ap.parse_args()
    art, owner = fetch(a.cache, a.refresh)
    art["victim"] = art["agent"]         # the same portraits, as the victim side shows them
    written = make(art, a.dest, owner)
    for kind, names in written.items():
        print(f"{len(names)} {kind}s -> {a.dest / kind}: {', '.join(names)}")
    if a.check:
        check(a.check, a.dest)


if __name__ == "__main__":
    main()
