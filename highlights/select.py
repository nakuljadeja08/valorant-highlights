"""Pick and order the plays for each montage (M3), from montages.toml.

Reads OUT/plays.json (from highlights.plays), montages.toml and vetoes.txt,
and writes one play list per montage to OUT/montages/<name>.json, plus a
storyboard per montage (OUT/montages/<name>.jpg) with --clips.

usage: python -m highlights.select [--config montages.toml] [--vetoes vetoes.txt]
                                   [--out out] [--clips FOLDER] [--only NAME]
"""
import argparse
import json
import re
import tomllib
from pathlib import Path

from .plays import storyboard

ORDERS = ("build", "score", "date")
PICK_KEYS = {"top", "length", "min_kills", "max_kills", "min_badge", "min_score",
             "weapon", "agent", "from", "to"}


def seconds(s: str | int | float) -> float:
    """'3m30s' / '90s' / '2m' / 90 -> seconds."""
    if isinstance(s, (int, float)):
        return float(s)
    m = re.fullmatch(r"\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?\s*", s)
    if not m or not any(m.groups()):
        raise ValueError(f"bad length {s!r}: use e.g. '3m30s', '90s' or '2m'")
    return int(m[1] or 0) * 60 + float(m[2] or 0)


def date(play: dict) -> str:
    """'2025.05.10 03.38.00' from 'Valorant 2025.05.10 - 03.38.00.03.DVR.mp4'."""
    m = re.search(r"(\d{4}\.\d\d\.\d\d) - (\d\d\.\d\d\.\d\d)", play["clip"])
    return f"{m[1]} {m[2]}" if m else play["clip"]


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
    pick = m.get("pick", {})
    unknown = set(pick) - PICK_KEYS
    if unknown:
        raise ValueError(f"montage {m['name']!r}: unknown pick keys {sorted(unknown)}")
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
    how = m.get("order", "build")
    if how not in ORDERS:
        raise ValueError(f"montage {m['name']!r}: order must be one of {ORDERS}")
    chosen = order(pool, how)
    stats = {"matched": len(matched), "vetoed": len(matched) - len(
                 [p for p in matched if p["id"] not in vetoed]),
             "total_s": round(sum(p["end"] - p["start"] for p in chosen), 2)}
    return chosen, stats


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default="montages.toml")
    ap.add_argument("--vetoes", default="vetoes.txt")
    ap.add_argument("--out", default="out", help="folder holding plays.json")
    ap.add_argument("--clips", help="folder of the source clips (for the storyboards)")
    ap.add_argument("--only", help="only this montage")
    a = ap.parse_args()
    out = Path(a.out)
    plays = json.loads((out / "plays.json").read_text(encoding="utf-8"))
    montages = tomllib.loads(Path(a.config).read_text(encoding="utf-8")).get("montage", [])
    names = [m["name"] for m in montages]
    if len(set(names)) != len(names):
        raise SystemExit("montages.toml: montage names must be unique")
    vetoes = read_vetoes(Path(a.vetoes))
    for name in set(vetoes) - set(names) - {"*"}:
        print(f"warning: vetoes.txt names unknown montage {name!r}")
    known = {p["id"] for p in plays}
    for ids in vetoes.values():
        for pid in ids - known:
            print(f"warning: vetoes.txt names unknown play {pid!r}")
    dest = out / "montages"
    dest.mkdir(exist_ok=True)
    for m in montages:
        if a.only and m["name"] != a.only:
            continue
        vetoed = vetoes.get("*", set()) | vetoes.get(m["name"], set())
        chosen, st = select(plays, m, vetoed)
        doc = {"name": m["name"],
               **{k: m[k] for k in ("aspect", "credit", "music", "order", "slowmo", "title", "subtitle", "outro")
                  if k in m},
               "length_s": seconds(m["pick"]["length"]) if "length" in m.get("pick", {}) else None,
               "total_s": st["total_s"], "plays": chosen}
        (dest / f"{m['name']}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        kills = sum(len(p["kills"]) for p in chosen)
        mins, secs = divmod(round(st["total_s"]), 60)
        print(f"{m['name']}: {len(chosen)} plays, {kills} kills, {mins}m{secs:02d}s "
              f"({st['matched']} matched, {st['vetoed']} vetoed)")
        if not chosen:
            print("  warning: nothing picked")
        elif a.clips:
            storyboard(chosen, Path(a.clips), out, dest / f"{m['name']}.jpg")
    if a.clips:
        print(f"storyboards -> {dest}")


if __name__ == "__main__":
    main()
