"""Pick and order the plays for each montage (M3), from montages.toml.

Reads OUT/plays.json (from flashbacks.plays), montages.toml (or, if you have
none yet, montages.example.toml) and vetoes.txt,
and writes one play list per montage to OUT/montages/<name>.json, plus a
storyboard per montage (OUT/montages/<name>.jpg) with --clips.

usage: flashbacks select [--config montages.toml] [--vetoes vetoes.txt]
                                   [--out out] [--clips FOLDER] [--only NAME]
"""
import argparse
import json
import re
import tomllib
from pathlib import Path

from .media import clip_date
from .plays import storyboard
from .render import SLOW_SPEEDS, SLOWMO, TRANSITIONS

ORDERS = ("build", "score", "date")
PICK_KEYS = {"top", "length", "min_kills", "max_kills", "min_badge", "min_score",
             "weapon", "agent", "victim", "headshots", "from", "to"}
# Everything else a [[montage]] may set, and what select passes on to render.
RENDER_KEYS = {"aspect", "credit", "music", "slowmo", "slowmo_speed", "transition", "title",
               "subtitle", "outro", "height"}
MONTAGE_KEYS = {"name", "pick", "order"} | RENDER_KEYS
EXAMPLE_CONFIG = Path(__file__).parent / "assets" / "montages.example.toml"


def validate(m: dict) -> dict:
    """Check one montage spec (a [[montage]] table, or the app's form); returns
    it unchanged or raises ValueError naming the problem."""
    name = m.get("name")
    if not name or not isinstance(name, str) or any(c in name for c in '\\/:*?"<>|'):
        raise ValueError(f"montage name {name!r}: needs a name usable as a file name")
    if bad := set(m) - MONTAGE_KEYS:
        raise ValueError(f"montage {name!r}: unknown keys {sorted(bad)}")
    pick = m.get("pick", {})
    if not isinstance(pick, dict):
        raise ValueError(f"montage {name!r}: pick must be a table")
    if bad := set(pick) - PICK_KEYS:
        raise ValueError(f"montage {name!r}: unknown pick keys {sorted(bad)}")
    if "length" in pick:
        seconds(pick["length"])
    for k in ("top", "min_kills", "max_kills", "min_badge"):
        if k in pick and (not isinstance(pick[k], int) or pick[k] < 0):
            raise ValueError(f"montage {name!r}: {k} must be a whole number >= 0")
    if m.get("order", "build") not in ORDERS:
        raise ValueError(f"montage {name!r}: order must be one of {ORDERS}")
    if m.get("aspect", "16:9") not in ("16:9", "9:16"):
        raise ValueError(f"montage {name!r}: aspect must be \"16:9\" or \"9:16\"")
    if "height" in m and m["height"] not in (720, 1080, 1440, 2160):
        raise ValueError(f"montage {name!r}: height must be 720, 1080, 1440 or 2160")
    if m.get("slowmo", True) not in SLOWMO:
        raise ValueError(f"montage {name!r}: slowmo must be true, false, \"last\" or \"every\"")
    if "slowmo_speed" in m and m["slowmo_speed"] not in SLOW_SPEEDS:
        raise ValueError(f"montage {name!r}: slowmo_speed must be 2, 3 or 4 (half, a third, a quarter)")
    if m.get("transition", "fade") not in TRANSITIONS:
        raise ValueError(f"montage {name!r}: transition must be one of {sorted(TRANSITIONS)}")
    return m


def load_config(path: Path | None = None) -> list[dict]:
    """The [[montage]] list from path, else montages.toml, else the example."""
    if path is None:
        path = Path("montages.toml")
        if not path.exists():
            path = EXAMPLE_CONFIG
    montages = tomllib.loads(Path(path).read_text(encoding="utf-8")).get("montage", [])
    names = [m.get("name") for m in montages]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: montage names must be unique")
    return [validate(m) for m in montages]


def seconds(s: str | int | float) -> float:
    """'3m30s' / '90s' / '2m' / 90 -> seconds."""
    if isinstance(s, (int, float)):
        return float(s)
    m = re.fullmatch(r"\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?\s*", s)
    if not m or not any(m.groups()):
        raise ValueError(f"bad length {s!r}: use e.g. '3m30s', '90s' or '2m'")
    return int(m[1] or 0) * 60 + float(m[2] or 0)


def date(play: dict) -> str:
    """'2025.05.10 03.38.00': the clip's recording date (see media.clip_date)."""
    return play.get("date") or clip_date(Path(play["clip"])) or play["clip"]


def labels(play: dict) -> list[dict]:
    return [l for l in play.get("labels", []) if l]


def _only(play: dict, key: str, wanted, strict: bool) -> bool:
    """Every kill's `key` is one of the wanted values.

    strict: a kill with no label (or none read) fails. Weapons need it: an
    unnamed weapon is often a different gun (a Sheriff burst opened with an
    Outlaw). Agents don't: you play one agent per clip, and a missing agent
    only means the crop missed the portrait.
    """
    wanted = {wanted} if isinstance(wanted, str) else set(wanted)
    labs = play.get("labels") or []
    if strict and (len(labs) != len(play["kills"]) or not all(labs)):
        return False
    seen = [l.get(key) for l in labs if l]
    if strict and not all(seen):
        return False
    known = {s for s in seen if s}
    return bool(known) and known <= wanted


def all_headshots(play: dict) -> bool:
    """Every kill in the play was read as a headshot (a kill with no label fails)."""
    labs = play.get("labels") or []
    return len(labs) == len(play["kills"]) and all(l and l.get("headshot") for l in labs)


def on_victim(play: dict, wanted) -> bool:
    """At least one kill in the play was on one of the wanted agents ("kills on
    Jett": the play counts if Jett is among its victims)."""
    wanted = {wanted} if isinstance(wanted, str) else set(wanted)
    return any(l.get("victim") in wanted for l in labels(play))


def matches(play: dict, pick: dict) -> bool:
    k = len(play["kills"])
    badge = max((l["badge"] for l in labels(play)), default=0)
    return all([
        k >= pick.get("min_kills", 0),
        k <= pick.get("max_kills", 99),
        badge >= pick.get("min_badge", 0),
        play["score"] >= pick.get("min_score", float("-inf")),
        "weapon" not in pick or _only(play, "weapon", pick["weapon"], strict=True),
        "agent" not in pick or _only(play, "agent", pick["agent"], strict=False),
        "victim" not in pick or on_victim(play, pick["victim"]),
        not pick.get("headshots") or all_headshots(play),
        # dates compare as text: "2025.04" <= "2025.04.29 ..." < "2025.05"
        "from" not in pick or date(play) >= str(pick["from"]),
        "to" not in pick or date(play)[:len(str(pick["to"]))] <= str(pick["to"]),
    ])


def order(plays: list[dict], how: str) -> list[dict]:
    """'score': best first. 'date': as played. 'build': open strong with the
    second best, then rising, and end on the best."""
    best = sorted(plays, key=lambda p: (-p["score"], p["id"]))
    if how == "score":
        return best
    if how == "date":
        return sorted(plays, key=lambda p: (date(p), p["start"]))
    if len(best) <= 2:
        return best[::-1]
    return [best[1]] + best[:1:-1] + [best[0]]


def read_vetoes(path: Path) -> dict[str, set[str]]:
    """'<play id>' vetoes a play everywhere; '<montage>: <play id>' only there.

    Play ids contain '#' ('...DVR#75.00'), so a comment is a line starting
    with '#', or anything after ' # ' (with spaces).
    """
    out: dict[str, set[str]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split(" # ", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        name, _, pid = line.rpartition(": ") if ": " in line else ("*", "", line)
        out.setdefault(name.strip(), set()).add(pid.strip())
    return out


def select(plays: list[dict], m: dict, vetoed: set[str]) -> tuple[list[dict], dict]:
    validate(m)
    pick = m.get("pick", {})
    matched = [p for p in plays if matches(p, pick)]
    pool = [p for p in matched if p["id"] not in vetoed]
    pool.sort(key=lambda p: (-p["score"], p["id"]))        # best first
    if "top" in pick:
        pool = pool[:pick["top"]]
    if "length" in pick:          # best plays, in score order, until one doesn't fit
        budget, kept, total = seconds(pick["length"]), [], 0.0
        for p in pool:            # (skipping ahead would fill the gap with filler)
            d = p["end"] - p["start"]
            if total + d > budget:
                break
            kept.append(p)
            total += d
        pool = kept
    chosen = order(pool, m.get("order", "build"))
    stats = {"matched": len(matched), "vetoed": len(matched) - len(
                 [p for p in matched if p["id"] not in vetoed]),
             "total_s": round(sum(p["end"] - p["start"] for p in chosen), 2)}
    return chosen, stats


def montage_doc(plays: list[dict], m: dict, vetoes: dict[str, set[str]]) -> tuple[dict, dict]:
    """The play list for one montage spec, as render reads it, and its stats."""
    vetoed = vetoes.get("*", set()) | vetoes.get(m["name"], set())
    chosen, st = select(plays, m, vetoed)
    doc = {"name": m["name"], **{k: m[k] for k in sorted(RENDER_KEYS | {"order"}) if k in m},
           "length_s": seconds(m["pick"]["length"]) if "length" in m.get("pick", {}) else None,
           "total_s": st["total_s"], "plays": chosen}
    return doc, st


def select_all(out: Path, montages: list[dict], vetoes: dict[str, set[str]] | None = None,
               only: str | None = None, clips: Path | None = None) -> list[dict]:
    """Write OUT/montages/<name>.json (and, with clips, a storyboard) for each
    montage. Returns [{"name", "plays", "kills", "total_s", "matched", "vetoed"}]."""
    plays = json.loads((out / "plays.json").read_text(encoding="utf-8"))
    vetoes = vetoes or {}
    dest = out / "montages"
    dest.mkdir(exist_ok=True)
    summary = []
    for m in montages:
        if only and m["name"] != only:
            continue
        doc, st = montage_doc(plays, m, vetoes)
        (dest / f"{m['name']}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        chosen = doc["plays"]
        if chosen and clips:
            storyboard(chosen, Path(clips), out, dest / f"{m['name']}.jpg")
        summary.append({"name": m["name"], "plays": len(chosen),
                        "kills": sum(len(p["kills"]) for p in chosen), **st})
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", help="montages file (default: montages.toml, else the example)")
    ap.add_argument("--vetoes", default="vetoes.txt")
    ap.add_argument("--out", default="out", help="folder holding plays.json")
    ap.add_argument("--clips", help="folder of the source clips (for the storyboards)")
    ap.add_argument("--only", help="only this montage")
    ap.add_argument("--init", action="store_true",
                    help="write montages.toml here from the example, to edit, and stop")
    a = ap.parse_args()
    if a.init:
        dest = Path(a.config or "montages.toml")
        if dest.exists():
            raise SystemExit(f"{dest} already exists: edit it, or delete it first")
        dest.write_text(EXAMPLE_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"wrote {dest.resolve()}: one [[montage]] per video, every option explained")
        return
    out = Path(a.out)
    try:
        montages = load_config(Path(a.config) if a.config else None)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    names = [m["name"] for m in montages]
    plays = json.loads((out / "plays.json").read_text(encoding="utf-8"))
    vetoes = read_vetoes(Path(a.vetoes))
    for name in set(vetoes) - set(names) - {"*"}:
        print(f"warning: vetoes.txt names unknown montage {name!r}")
    known = {p["id"] for p in plays}
    for ids in vetoes.values():
        for pid in ids - known:
            print(f"warning: vetoes.txt names unknown play {pid!r}")
    for r in select_all(out, montages, vetoes, a.only, Path(a.clips) if a.clips else None):
        mins, secs = divmod(round(r["total_s"]), 60)
        print(f"{r['name']}: {r['plays']} plays, {r['kills']} kills, {mins}m{secs:02d}s "
              f"({r['matched']} matched, {r['vetoed']} vetoed)")
        if not r["plays"]:
            print("  warning: nothing picked")
    if a.clips:
        print(f"storyboards -> {out / 'montages'}")


if __name__ == "__main__":
    main()
