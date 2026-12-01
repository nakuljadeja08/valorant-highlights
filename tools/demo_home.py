"""A made-up Flashbacks home for screenshots: one project of invented plays
(agents, weapons, victims, dates), with no clips, footage or player names.

    python tools/demo_home.py DEST
    set FLASHBACKS_HOME=DEST & flashbacks --no-browser --port 8767

The Plays and Create tabs work from plays.json alone; the clip folder shown is
only a name (nothing reads it), so Clips and Analyze stay empty, and playing or
rendering a play fails. The same seed always gives the same project.
"""
import argparse
import json
import random
import time
from pathlib import Path

AGENTS = {   # the agent you play: your weapons, with how often; an ability counts as one
    "Jett": {"Vandal": 6, "Operator": 3, "Sheriff": 1, "Blade Storm": 2},
    "Reyna": {"Phantom": 5, "Vandal": 3, "Spectre": 2, "Sheriff": 1},
    "Sova": {"Vandal": 5, "Phantom": 3, "Hunter's Fury": 1, "Ghost": 1},
    "Omen": {"Phantom": 5, "Vandal": 2, "Sheriff": 2, "Judge": 1},
}
PLAYED = {"Jett": 5, "Reyna": 3, "Sova": 2, "Omen": 2}
ENEMIES = ["Raze", "Cypher", "Killjoy", "Sage", "Chamber", "Skye", "Fade", "Clove",
           "Breach", "Viper", "Neon", "Iso", "Deadlock", "Harbor", "Yoru", "Gekko"]


def pick(rng: random.Random, weights: dict[str, int]) -> str:
    return rng.choices(list(weights), list(weights.values()))[0]


def make_plays(n: int = 120, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    day0 = time.mktime((2025, 3, 1, 20, 0, 0, 0, 0, -1))
    plays = []
    for _ in range(n):
        when = time.localtime(day0 + rng.randrange(0, 200) * 86400 + rng.randrange(0, 4 * 3600))
        stamp = time.strftime("%Y.%m.%d - %H.%M.%S", when) + f".{rng.randrange(1, 9):02d}"
        clip = f"Valorant {stamp}.DVR.mp4"
        agent = pick(rng, PLAYED)
        n_kills = rng.choices([1, 2, 3, 4, 5], [3, 5, 4, 2, 1])[0]
        start = round(rng.uniform(20, 90) * 4) / 4
        t, kills = start + rng.uniform(1.5, 3), []
        for _ in range(n_kills):
            kills.append(round(t, 2))
            t += rng.uniform(0.4, 2.5)
        end = round(t + 1.5, 2)
        before = rng.choices([0, 1, 2], [12, 3, 1])[0]          # kills earlier in the round
        main = pick(rng, AGENTS[agent])
        labels = []
        for i in range(n_kills):
            weapon = main if rng.random() < 0.8 else pick(rng, AGENTS[agent])
            badge = before + i + 1
            labels.append({"badge": badge if badge >= 2 else 0, "weapon": weapon, "agent": agent,
                           "headshot": rng.random() < 0.45, "wallbang": False,
                           "ability": weapon not in {"Vandal", "Phantom", "Operator", "Sheriff",
                                                     "Spectre", "Ghost", "Judge"},
                           "victim": rng.choice(ENEMIES)})
        hs = sum(l["headshot"] for l in labels)
        top = max(l["badge"] for l in labels)
        score = round(n_kills * 2.2 + (top >= 4) * 2 + (top == 5) * 1.5 + hs * 0.2
                      + rng.uniform(0, 1.5), 3)
        plays.append({"id": f"{Path(clip).stem}#{kills[0]:.2f}", "clip": clip,
                      "start": start, "end": end, "kills": kills, "hdr": False,
                      "width": 1920, "height": 1080, "date": time.strftime("%Y.%m.%d %H.%M.%S", when),
                      "score": score, "labels": labels})
    plays.sort(key=lambda p: p["date"])
    return plays


def build(dest: Path, seed: int = 7) -> Path:
    proj = dest / "projects" / "ranked-season"
    out = proj / "out"
    out.mkdir(parents=True, exist_ok=True)
    plays = make_plays(seed=seed)
    (out / "plays.json").write_text(json.dumps(plays, indent=1), encoding="utf-8")
    (out / "labels.json").write_text("{}", encoding="utf-8")
    now = time.time()
    (proj / "project.json").write_text(json.dumps(
        {"id": "ranked-season", "name": "Ranked season", "folder": r"D:\Videos\Valorant",
         "created": now, "updated": now, "excluded": [], "vetoes": [], "montages": []},
        indent=1), encoding="utf-8")
    return proj


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dest", help="folder to use as FLASHBACKS_HOME (made if missing)")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    proj = build(Path(a.dest), a.seed)
    print(f"wrote {proj}: set FLASHBACKS_HOME={Path(a.dest).resolve()} and run flashbacks")


if __name__ == "__main__":
    main()
