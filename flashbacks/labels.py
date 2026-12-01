"""Label each kill from its saved kill-feed row (M2): badge, weapon, agent, headshot.

Every kill's row is saved by flashbacks.batch to OUT/rows/<stem>@<time>.png
(800 x 52, normalized scale). A row reads, left to right:

    [badge] < [your agent] name  [weapon] [wallbang] [headshot] > victim [victim agent]

The yellow outline's chevron "<" marks where your part starts; the red part
(victim) ends it. Everything else is found relative to those two points.

- badge: the III / IV / V multi-kill counter left of the chevron (the 3rd, 4th
  and 5th kill of a round; the first two kills show none). Read by matching the
  numeral against templates in flashbacks/assets/badges/.
- weapon, agent, headshot / wallbang: matched against named examples in
  flashbacks/assets/labels/<kind>/<name>.png and ~/.flashbacks/labels/
  (nearest example wins). Rows that match nothing well are grouped into
  clusters and written to OUT/labels/new/<kind>/ so a cluster can be named once
  by copying one example into ~/.flashbacks/labels/<kind>/.

Writes OUT/labels.json: {"<stem>@<time>": {"badge": 4, "weapon": "Vandal",
"agent": "Reyna", "headshot": true, "wallbang": false}}, and with --sheets a
contact sheet per label to OUT/labels/ for checking by eye.

usage: flashbacks label [--out out] [--sheets]
"""
import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .killfeed import EDGE_HI, EDGE_LO, RED_HUE, RED_SAT, TEAL_HI, TEAL_LO
from .media import display_name, home

ASSETS = Path(__file__).parent / "assets"
LABELS = ASSETS / "labels"                     # the examples shipped with Flashbacks


def label_dirs() -> list[Path]:
    """Where named examples are read from: the shipped set, then your own
    (~/.flashbacks/labels/<kind>/, or $FLASHBACKS_HOME/labels), so examples
    you add for your agents and weapons survive updates."""
    return [LABELS, home() / "labels"]


KINDS = ("weapon", "agent", "icon", "ability", "victim")
ICON_NAMES = ("headshot", "wallbang")   # the only icons elements() sets aside
ABILITY_OWNERS = "agents.json"          # in labels/ability/: {ability: agent}


def ability_owners() -> dict[str, str]:
    """Which agent each shipped ability belongs to."""
    try:
        return json.loads((LABELS / "ability" / ABILITY_OWNERS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -'")


def known_names() -> dict[str, list[str]]:
    """Every name an example exists for, shipped or yours: {kind: [names]}."""
    out = {}
    for kind in KINDS:
        names = {p.stem.split("__")[0] for d in label_dirs() for p in (d / kind).glob("*.png")}
        out[kind] = sorted(names | (set(ICON_NAMES) if kind == "icon" else set()), key=str.lower)
    return out


def check_name(kind: str, name: str) -> str:
    """A name as typed -> the name to save it under, or ValueError saying why not."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    name = " ".join(str(name).split())
    if not name or len(name) > 40:
        raise ValueError("a name needs 1 to 40 characters")
    if set(name) - NAME_CHARS or "__" in name:
        raise ValueError("use letters, numbers, spaces, - and ' only")
    if kind == "icon" and name not in ICON_NAMES:
        raise ValueError(f"an icon is {' or '.join(ICON_NAMES)}")
    return name


def save_user_example(kind: str, name: str, crop_png: Path) -> Path:
    """Copy an unnamed crop into your labels folder as an example of NAME.
    A weapon-slot crop named after an ability is saved as that ability."""
    name = check_name(kind, name)
    if kind == "weapon" and name in ability_owners():
        kind = "ability"
    d = home() / "labels" / kind
    d.mkdir(parents=True, exist_ok=True)
    n = 1
    while (dest := d / f"{name}__u{n}.png").exists():
        n += 1
    dest.write_bytes(Path(crop_png).read_bytes())
    return dest


def user_examples() -> list[dict]:
    """The examples you named: [{"kind", "name", "file"}] (file is relative to
    your labels folder)."""
    base = home() / "labels"
    return [{"kind": kind, "name": p.stem.split("__")[0], "file": p.relative_to(base).as_posix()}
            for kind in KINDS for p in sorted((base / kind).glob("*.png"))]


def delete_user_example(rel: str) -> None:
    """Remove one of your examples (only ever inside your labels folder)."""
    base = (home() / "labels").resolve()
    p = (base / rel).resolve()
    if not p.is_relative_to(base) or p.suffix != ".png" or p.parent.name not in KINDS:
        raise ValueError("not one of your label examples")
    p.unlink(missing_ok=True)

# White text and icons. A bit stricter than the detector's: the badge numerals
# and weapon icons are pure white, the see-through background rarely is.
WHITE_LO, WHITE_HI = np.array([0, 0, 190], np.uint8), np.array([179, 80, 255], np.uint8)


def _runs(mask, gap=0):
    m = mask.astype(np.uint8)
    if gap:
        m = cv2.morphologyEx(m[None], cv2.MORPH_CLOSE, np.ones((1, gap), np.uint8))[0]
    d = np.diff(np.concatenate([[0], m, [0]]).astype(int))
    return list(zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist(), strict=True))


# --- layout -----------------------------------------------------------------

def _chevron():
    """Kernel for the outline's left side: a vertical yellow line with a '<'
    bump at mid-height (measured: 8 px deep, tip at y ~24). +1 on the line,
    -1 just outside it, so a plain yellow wall scores nothing."""
    k = np.zeros((48, 24), np.float32)
    for y in range(48):
        bx = 14 - int(round(8 * max(0.0, 1 - abs(y - 22) / 14)))
        k[y, bx:bx + 4] = 1
        k[y, max(0, bx - 6):bx] = -1
    return k, 14


CHEVRON, CHEVRON_X = _chevron()
PORTRAIT_W = 60       # your agent's portrait, right of the chevron
VICTIM_X = 680        # always inside the victim's red part (rows are right-aligned)


@dataclass
class Layout:
    x0: int           # left end of your outlined part (top of the chevron)
    xr: int           # left end of the victim's red part
    fit: float        # how well the chevron matched (0..1)


VICTIM_MIN_W = 60      # the victim's red part is at least this wide (a short name)
VICTIM_END = 0.75      # ...and reaches the right quarter of the row (rows are right-aligned)


PORTRAIT_EDGE = (55, 100)   # how far right of the chevron the portrait's far edge can peak
EDGE_MIN = 0.15             # a chevron peak worth checking (of the best's scale, 0..1)
NUDGE = range(-12, 13, 2)   # px tried around that peak


def _portrait(row, x0):
    """The window labels.elements() cuts your agent's portrait from."""
    if x0 < 0 or x0 + PORTRAIT_W > row.shape[1]:
        return None
    return row[2:50, x0:x0 + PORTRAIT_W]


def layout(row, agents=None) -> Layout:
    """Where your part of the row starts (x0) and the victim's part starts (xr).

    With agents (named agent examples): the outline's far side, right of your
    portrait, can match the chevron better than the chevron itself, when the
    row's left end is faded over a bright background. Then the window lands
    one portrait to the right, on your name. So a peak 55-100 px left of the
    best one is checked too, and the one whose window looks more like an agent
    wins. On 334 real rows this moved exactly the 6 rows whose window showed
    your name or "Me" (now Reyna x5, Cypher x1 at 0.96-0.99) and no other."""
    hsv = cv2.cvtColor(row, cv2.COLOR_BGR2HSV)
    # The victim's part is the first wide red stretch reaching the right
    # quarter. A long victim name moves its left end past any fixed x; red
    # scenery further left ends too early; a red-backed victim portrait comes
    # after it.
    h, s = hsv[8:44, :, 0].astype(int), hsv[8:44, :, 1].astype(int)
    red = (((h <= RED_HUE) | (h >= 180 - RED_HUE)) & (s >= RED_SAT)).mean(axis=0) > 0.3
    parts = [r for r in _runs(red, gap=30)
             if r[1] - r[0] >= VICTIM_MIN_W and r[1] >= VICTIM_END * row.shape[1]]
    xr = parts[0][0] if parts else VICTIM_X
    # The chevron is left of the victim's part. Searching only there keeps
    # yellow scenery at the right edge of the feed from winning.
    yellow = (cv2.inRange(hsv, EDGE_LO, EDGE_HI) > 0).astype(np.float32)
    score = cv2.matchTemplate(yellow[2:50, :max(xr, CHEVRON.shape[1])], CHEVRON, cv2.TM_CCORR)[0]
    score = score / (CHEVRON > 0).sum()
    best = int(score.argmax())
    x0, fit = best + CHEVRON_X, float(score[best])
    lo, hi = max(0, best - PORTRAIT_EDGE[1]), best - PORTRAIT_EDGE[0]
    if agents and hi > lo and score[lo:hi].max() >= EDGE_MIN:
        left = lo + int(score[lo:hi].argmax())
        def look(x):    # how much the window at x looks like an agent
            w = _portrait(row, x)
            return nearest(agent_vec(w), agents)[1] if w is not None else -1.0
        # that faint peak can be a few px off: nudge it to where the window
        # looks most like an agent (on real rows: +4 and +6 px turned two
        # windows half on the outline from "KAYO" 0.8 into Reyna 0.96-0.99)
        s_left, x_left = max((look(left + CHEVRON_X + d), left + CHEVRON_X + d) for d in NUDGE)
        if s_left > look(x0):
            x0, fit = x_left, float(score[left])
    return Layout(x0, xr, fit)


# --- badge ------------------------------------------------------------------

BADGE_BOX = (26, 48, 44, 4)    # y0, y1, then x from x0-44 to x0-4
BADGES = (3, 4, 5)
BADGE_MIN = 0.55               # template correlation needed to read a numeral
BADGE_TEAL = 0.15              # ...and the badge's teal swoosh behind it
BADGE_IV_OVER_V = 0.60


def _badge_crop(row, x0):
    y0, y1, left, right = BADGE_BOX
    reg = row[y0:y1, max(0, x0 - left):max(0, x0 - right)]
    if reg.shape[1] < left - right:
        reg = cv2.copyMakeBorder(reg, 0, 0, left - right - reg.shape[1], 0, cv2.BORDER_CONSTANT)
    return cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)


def _unit(v):
    v = v.astype(np.float32).ravel()
    v = v - v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


def _badge_templates():
    return {n: cv2.imread(str(ASSETS / "badges" / f"{n}.png"), cv2.IMREAD_GRAYSCALE)
            for n in BADGES if (ASSETS / "badges" / f"{n}.png").exists()}


def badge(row, x0, templates) -> tuple[int, float]:
    """(3/4/5, score) for a III/IV/V badge, or (0, score) when there is none."""
    hsv = _badge_crop(row, x0)
    if (cv2.inRange(hsv, TEAL_LO, TEAL_HI) > 0).mean() < BADGE_TEAL:
        return 0, 0.0
    # the numeral sits a few px left/right/up/down depending on the row
    white = cv2.copyMakeBorder(cv2.inRange(hsv, WHITE_LO, WHITE_HI), 3, 3, 4, 4, cv2.BORDER_CONSTANT)
    s = {n: float(cv2.matchTemplate(white, t, cv2.TM_CCOEFF_NORMED).max())
         for n, t in templates.items()}
    best_n = max(s, key=s.get)
    # IV contains a V, so a IV can score a little higher on the V template.
    # A real V scores <= 0.57 on IV (no bar), a IV >= 0.65 (all 48 checked).
    if best_n == 5 and s.get(4, 0) >= BADGE_IV_OVER_V:
        best_n = 4
    return (best_n if s[best_n] >= BADGE_MIN else 0), s[best_n]


def badge_rule(row, x0) -> int | None:
    """Read a numeral by counting its strokes (III: three bars; IV: a bar and a
    wide V; V: one wide V). Only used to bootstrap the templates: returns None
    unless the read is clean."""
    hsv = _badge_crop(row, x0)
    if (cv2.inRange(hsv, TEAL_LO, TEAL_HI) > 0).mean() < 0.5:
        return None
    white = cv2.inRange(hsv, WHITE_LO, WHITE_HI) > 0
    widths = [b - a for a, b in _runs(white.sum(axis=0) >= 6) if b - a >= 2]
    if len(widths) == 3 and max(widths) <= 5:
        return 3
    if len(widths) == 2 and widths[0] <= 5 and 8 <= widths[1] <= 11:
        return 4
    if len(widths) == 1 and 8 <= widths[0] <= 11:
        return 5
    return None


def make_badge_templates(rows: list[Path], n_min: int = 5):
    """Average the white mask of cleanly read numerals into one template each."""
    acc = defaultdict(list)
    for p in rows:
        row = cv2.imread(str(p))
        x0 = layout(row).x0
        n = badge_rule(row, x0)
        if n:
            acc[n].append(cv2.inRange(_badge_crop(row, x0), WHITE_LO, WHITE_HI).astype(np.float32))
    (ASSETS / "badges").mkdir(parents=True, exist_ok=True)
    for n, masks in acc.items():
        if len(masks) >= n_min:
            # keep only pixels white in most examples: a crisp numeral, no background
            t = (np.mean(masks, axis=0) >= 0.5 * 255).astype(np.uint8) * 255
            ys, xs = np.nonzero(t)
            t = t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            cv2.imwrite(str(ASSETS / "badges" / f"{n}.png"), t)
    return {n: len(m) for n, m in acc.items()}


# --- weapon / icons / agent crops --------------------------------------------

ICON_MAX_W = 44     # headshot / wallbang icons are ~30-36 px squares
ICON_ZONE = 110     # ...sitting just left of the victim's part


LOCAL_K = 25        # wider and taller than any stroke of a weapon icon
LOCAL_MIN = 20      # how much brighter than its surroundings white must be


def white_mask(img):
    """White text and icons, but not bright scenery seen through the feed.

    Your part of the row is see-through at its left end, so over a bright sky
    or wall the background is as white as the weapon, and the two merge into
    one shape. The icon is still brighter than what's around it: keep white
    pixels at least LOCAL_MIN above the image opened by a LOCAL_K square (the
    background with every thinner shape taken out)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    k = min(LOCAL_K, *img.shape[:2])
    local = cv2.subtract(v, cv2.morphologyEx(v, cv2.MORPH_OPEN, np.ones((k, k), np.uint8),
                                             borderType=cv2.BORDER_REPLICATE))
    return cv2.bitwise_and(cv2.inRange(hsv, WHITE_LO, WHITE_HI),
                           (local >= LOCAL_MIN).astype(np.uint8) * 255)


def white_blobs(row, x_from, x_to):
    """Bounding boxes (x, y, w, h) of white shapes between x_from and x_to,
    letters of one word merged."""
    if x_to - x_from < 10:
        return []
    w = cv2.dilate(white_mask(row)[4:48, x_from:x_to], np.ones((5, 7), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(w)
    # weapons and icons are >= 20 px tall; the white tip of the victim's arrow
    # and stray lines aren't
    # in order of their right end: "the rightmost shape" is the one ending last,
    # even when scenery left of it stretches its box past a word's start
    return sorted(((int(x + x_from), int(y + 4), int(bw), int(bh))
                   for x, y, bw, bh, a in st[1:] if a > 60 and bh >= 20 and bw >= 14),
                  key=lambda b: (b[0] + b[2], b[0]))


def _is_icon_box(b, lay: Layout) -> bool:
    return b[2] <= ICON_MAX_W and b[3] >= 22 and b[0] >= lay.xr - ICON_ZONE


def crop(row, box, pad=0):
    x, y, w, h = box
    return row[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]


def _mask(img, size):
    m = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), WHITE_LO, WHITE_HI)
    ys, xs = np.nonzero(m)
    if len(xs):
        m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(m, size, interpolation=cv2.INTER_AREA), (int(np.ptp(xs)) + 1 if len(xs) else 0)


WEAPON_SIZE = (96, 28)
ICON_SIZE = (28, 28)
AGENT_SIZE = (24, 24)


def weapon_vec(img):
    m, w = _mask(img, WEAPON_SIZE)
    # its length tells a Vandal from a Spectre once the icon is resized
    aspect = np.full((4, WEAPON_SIZE[0]), min(w / 160, 1.0) * 255, np.float32)
    return _unit(np.vstack([m.astype(np.float32), aspect]))


def icon_vec(img):
    return _unit(_mask(img, ICON_SIZE)[0])


def agent_vec(img):
    # the portrait is opaque art: compare its colours, edges trimmed
    p = img[6:-6, 6:-4] if img.shape[0] > 20 and img.shape[1] > 20 else img
    return _unit(cv2.cvtColor(cv2.resize(p, AGENT_SIZE, interpolation=cv2.INTER_AREA),
                              cv2.COLOR_BGR2LAB))


ABILITY_SIZE = 32
ABILITY_LIGHT = 140    # brighter than both row colours in every channel


def ability_vec(img):
    """An ability icon by brightness, not a white mask: in the feed it's drawn
    fainter than a gun, and a mask keeps only part of it. The darkest of the
    three channels is high only where the icon is white (teal and red each
    have one dark channel); trimmed to the icon, then resized square. On 334
    real rows: 0.67-0.89 for the 4 ability kills against the right ability, at
    most 0.43 for gun crops against their own agent's abilities."""
    g = img.min(axis=2).astype(np.float32)
    ys, xs = np.nonzero(g >= ABILITY_LIGHT)
    if len(xs):
        g = g[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return _unit(cv2.resize(g, (ABILITY_SIZE, ABILITY_SIZE), interpolation=cv2.INTER_AREA))


VEC = {"weapon": weapon_vec, "icon": icon_vec, "agent": agent_vec, "ability": ability_vec,
       "victim": agent_vec}


ROW_TEAL = (150, 170, 90)      # BGR: the row's colour behind the weapon


FRAGMENT = 0.10     # white pieces under this share of the biggest one are scenery


def _weapon_crop(row, box):
    """The weapon's crop with everything but the icon itself painted the row's
    teal, so bright scenery inside the box doesn't count as part of the icon,
    then trimmed to the icon."""
    x, y, w, h = box
    y0, x0 = max(0, y - 2), max(0, x - 2)
    y1, x1 = y + h + 2, x + w + 2
    out = row[y0:y1, x0:x1].copy()
    # the mask needs room around the box to tell the icon from the background
    sx = max(0, x0 - LOCAL_K)
    m = white_mask(row[:, sx:x1 + LOCAL_K])[y0:y0 + out.shape[0], x0 - sx:x0 - sx + out.shape[1]]
    # drop small pieces of scenery that the box took in along with the icon
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((3, 3), np.uint8)))
    if n > 2:
        big = st[1:, cv2.CC_STAT_AREA].max()
        keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= FRAGMENT * big]
        m = np.where(np.isin(lab, keep), m, 0).astype(np.uint8)
    out[m == 0] = ROW_TEAL
    ys, xs = np.nonzero(m)
    if len(xs):
        out = out[max(0, ys.min() - 2):ys.max() + 3, max(0, xs.min() - 2):xs.max() + 3]
    return out


def elements(row, lay: Layout, icons_ex=None) -> dict:
    """Crops of the agent portrait, the weapon and the headshot / wallbang icons.

    The weapon is the rightmost white shape right of your name once the
    headshot / wallbang icons next to the victim are set aside. Knife and
    ability kills show a small icon of their own in the weapon's place, so with
    named icon examples only icons that look like a headshot or wallbang are set
    aside (without examples yet, any small icon there is)."""
    blobs = white_blobs(row, lay.x0 + PORTRAIT_W, lay.xr)
    mods = []
    while blobs and len(mods) < 2 and _is_icon_box(blobs[-1], lay):
        img = crop(row, blobs[-1], 2)
        name = None
        if icons_ex:
            name, s = nearest(icon_vec(img), icons_ex)
            if s < MATCH["icon"] or name not in ("headshot", "wallbang"):
                break
        mods.insert(0, (name, img))
        blobs.pop()
    out = {"weapon": _weapon_crop(row, blobs[-1]) if blobs else None, "icons": mods, "agent": None,
           # as on screen, for ability icons, which are fainter than a gun
           "weapon_raw": crop(row, blobs[-1], 2) if blobs else None}
    if lay.x0 + PORTRAIT_W <= row.shape[1]:
        out["agent"] = _portrait(row, lay.x0)
    return out


# --- naming by example -------------------------------------------------------

MATCH = {"weapon": 0.80, "icon": 0.80, "agent": 0.75, "ability": 0.60, "victim": 0.75}


def load_examples() -> dict:
    """<label dir>/<kind>/<Name>[__anything].png -> {kind: [(name, vector)]}.
    Each example is the element's crop, as written to OUT/labels/new/."""
    ex = {k: [] for k in KINDS}
    for kind in KINDS:
        for p in sorted(p for d in label_dirs() for p in (d / kind).glob("*.png")):
            ex[kind].append((p.stem.split("__")[0], VEC[kind](cv2.imread(str(p)))))
    return ex


def nearest(vec, examples) -> tuple[str | None, float]:
    best, name = -1.0, None
    for n, v in examples:
        s = float(vec @ v)
        if s > best:
            best, name = s, n
    return name, best


def cluster(vecs: list, thr: float) -> list[int]:
    """Greedy clustering: each item joins the first cluster whose seed it matches."""
    seeds, ids = [], []
    for v in vecs:
        for i, s in enumerate(seeds):
            if float(v @ s) >= thr:
                ids.append(i)
                break
        else:
            seeds.append(v)
            ids.append(len(seeds) - 1)
    return ids


def sheet(crops: list, path: Path, cols: int = 8, title: list | None = None):
    if not crops:
        return
    w = max(c.shape[1] for c in crops)
    h = max(c.shape[0] for c in crops)
    tiles = []
    for i, c in enumerate(crops):
        t = cv2.copyMakeBorder(c, 14, 2 + h - c.shape[0], 0, w - c.shape[1],
                               cv2.BORDER_CONSTANT, value=(30, 30, 30))
        if title:
            cv2.putText(t, title[i][:24], (2, 11), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 255), 1)
        tiles.append(t)
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), grid)


def ability(crop_raw, agent: str | None, examples: list, owners: dict[str, str]) -> str | None:
    """Name the ability in a weapon slot no weapon matched, or None.

    Only your own agent's abilities are tried: against every agent's, gun
    crops scored as high as real ability kills (0.67), against their own
    agent's at most 0.43. So with your agent unknown, nothing is named. Your
    own examples of an ability not in the shipped list are tried for any agent."""
    if crop_raw is None or not agent:
        return None
    mine = [(n, v) for n, v in examples if owners.get(n, agent) == agent]
    name, s = nearest(ability_vec(crop_raw), mine)
    return name if s >= MATCH["ability"] else None


VICTIM_FROM_RIGHT = range(94, 79, -2)   # the window's left edge, in px from the row's right end
VICTIM_MARGIN = 0.05                     # the best agent must beat the next by this much


def victim(row, examples: list) -> tuple[str | None, np.ndarray, np.ndarray]:
    """The victim's agent, from the portrait at the row's right end ->
    (name or None, the window, its vector).

    The portrait faces left, flush right: on 334 real rows its window started
    at x 712-714 of 800 on every row, and matched a mirrored-art example at a
    median 0.93. A name also needs to beat the runner-up by VICTIM_MARGIN: the
    only close calls were two tinted portraits, Astra over Veto by 0.02-0.04."""
    W = row.shape[1]
    best = (-1.0, None, None, None)
    for dx in VICTIM_FROM_RIGHT:
        w = row[2:50, W - dx:W - dx + PORTRAIT_W]
        v = agent_vec(w)
        sc = sorted(((float(v @ e), n) for n, e in examples), reverse=True)
        if sc and sc[0][0] > best[0]:
            second = next((s for s, n in sc[1:] if n != sc[0][1]), -1.0)
            best = (sc[0][0], sc[0][1] if sc[0][0] - second >= VICTIM_MARGIN else None, w, v)
    s, name, w, v = best
    return (name if s >= MATCH["victim"] else None), w, v


# --- main --------------------------------------------------------------------

def label_all(out: Path, sheets: bool) -> dict:
    rows = sorted((out / "rows").glob("*.png"))
    templates = _badge_templates()
    if not templates:
        print("badge templates:", make_badge_templates(rows))
        templates = _badge_templates()
    examples = load_examples()
    owners = ability_owners()
    labels, unknown = {}, defaultdict(list)       # kind -> [(key, vec, crop)]
    by_label = defaultdict(list)                  # (kind, name) -> [(key, crop)]
    for p in rows:
        row = cv2.imread(str(p))
        lay = layout(row, examples["agent"])
        el = elements(row, lay, examples["icon"])
        b, _ = badge(row, lay.x0, templates)
        rec = {"badge": b, "weapon": None, "agent": None, "headshot": False, "wallbang": False,
               "ability": False, "victim": None}
        if examples["victim"]:
            rec["victim"], vw, vv = victim(row, examples["victim"])
            if rec["victim"]:
                by_label[("victim", rec["victim"])].append((p.stem, vw))
            else:
                unknown["victim"].append((p.stem, vv, vw))
        for kind in ("agent", "weapon"):      # the agent first: abilities depend on it
            if el[kind] is None:
                continue
            v = VEC[kind](el[kind])
            name, s = nearest(v, examples[kind])
            if s >= MATCH[kind]:
                rec[kind] = name
                by_label[(kind, name)].append((p.stem, el[kind]))
            elif kind == "weapon" and (ab := ability(el["weapon_raw"], rec["agent"], examples["ability"], owners)):
                # an ability kill: the ability's icon is in the weapon's place.
                # Filters and titles read "weapon", so it goes there too.
                rec["weapon"], rec["ability"] = ab, True
                by_label[("ability", ab)].append((p.stem, el["weapon_raw"]))
            else:
                unknown[kind].append((p.stem, v, el[kind]))
        for name, img in el["icons"]:
            if name:
                rec[name] = True
            else:      # no named icons yet
                unknown["icon"].append((p.stem, icon_vec(img), img))
        labels[p.stem] = rec
        by_label[("badge", str(b))].append((p.stem, row[:, max(0, lay.x0 - 70):lay.x0 + 10]))
    # leftovers: cluster them and save each cluster's first crop, so a whole
    # cluster can be named by copying one file to ~/.flashbacks/labels/<kind>/<Name>.png
    new = out / "labels" / "new"
    if new.exists():
        for f in new.glob("*/*"):
            f.unlink()
    index = []     # what the app's Names tab shows: one entry per cluster
    for kind, items in unknown.items():
        ids = cluster([v for _, v, _ in items], MATCH[kind])
        groups = defaultdict(list)
        for (key, v, img), i in zip(items, ids, strict=True):
            groups[i].append((key, v, img))
        d = new / kind
        d.mkdir(parents=True, exist_ok=True)
        for i, g in groups.items():
            f = d / f"c{i:02d}_n{len(g)}.png"
            cv2.imwrite(str(f), g[0][2])
            guess, score = nearest(g[0][1], examples[kind])
            index.append({"id": f"{kind}/{f.stem}", "kind": kind, "count": len(g),
                          "file": f.relative_to(out).as_posix(), "rows": [k for k, _, _ in g],
                          "guess": guess, "score": round(score, 3)})
            if sheets:
                sheet([c for _, _, c in g[:24]], d / f"c{i:02d}_n{len(g)}_sheet.jpg",
                      title=[display_name(k) for k, _, _ in g[:24]])
    new.mkdir(parents=True, exist_ok=True)
    index.sort(key=lambda c: (-c["count"], c["id"]))
    (new / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    if sheets:
        for (kind, name), g in by_label.items():
            sheet([c for _, c in g[:48]], out / "labels" / kind / f"{name}.jpg",
                  title=[display_name(k) for k, _ in g[:48]])
    return labels, {k: len(v) for k, v in unknown.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default="out", help="folder holding rows/ (from flashbacks.batch)")
    ap.add_argument("--sheets", action="store_true", help="write a contact sheet per label")
    a = ap.parse_args()
    out = Path(a.out)
    labels, unknown = label_all(out, a.sheets)
    (out / "labels.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
    print(f"{len(labels)} rows -> {out / 'labels.json'}")
    for k in ("badge", "weapon", "agent"):
        c = Counter(str(r[k]) for r in labels.values())
        print(f"  {k}: " + ", ".join(f"{n} x{c[n]}" for n in sorted(c, key=lambda n: -c[n])))
    print(f"  headshots: {sum(r['headshot'] for r in labels.values())}, "
          f"wallbangs: {sum(r['wallbang'] for r in labels.values())}")
    if any(unknown.values()):
        print(f"  unnamed: {unknown} -> {out / 'labels' / 'new'} (name a cluster by copying "
              f"one example into {home() / 'labels'}/<kind>/<Name>.png)")


if __name__ == "__main__":
    main()
