"""Projects: one clip folder, its analysis, and its montages.

~/.flashbacks/projects/<id>/
    project.json   name, clip folder, excluded clips, vetoes, saved montages
    out/           what the pipeline writes (kills.jsonl, rows/, plays.json, renders/...)
The clips themselves stay where they are and are only read.
"""
import json
import re
import threading
import time
from pathlib import Path

from .. import media

_lock = threading.Lock()


def root() -> Path:
    return media.home() / "projects"


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return s or "project"


class ProjectError(ValueError):
    pass


def _path(pid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", pid or ""):
        raise ProjectError(f"no project {pid!r}")
    return root() / pid


def load(pid: str) -> dict:
    f = _path(pid) / "project.json"
    if not f.exists():
        raise ProjectError(f"no project {pid!r}")
    return json.loads(f.read_text(encoding="utf-8"))


def save(p: dict) -> dict:
    d = _path(p["id"])
    d.mkdir(parents=True, exist_ok=True)
    p["updated"] = time.time()
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(p, indent=1), encoding="utf-8")
    tmp.replace(d / "project.json")
    return p


def out_dir(p: dict) -> Path:
    d = _path(p["id"]) / "out"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create(name: str, folder: str, own: bool = False) -> dict:
    """A project reading clips from FOLDER, or (own) from a clips/ folder of
    its own, filled by dropping clips on the page."""
    name = (name or "").strip()
    if not name:
        raise ProjectError("give the project a name")
    if not own:
        f = Path(folder or "").expanduser()
        if not folder or not f.is_dir():
            raise ProjectError(f"not a folder: {folder!r}")
        if not media.list_clips(f):
            raise ProjectError(f"no .mp4, .mkv or .mov clips in {f}")
    with _lock:
        base, pid, n = slug(name), slug(name), 2
        while (root() / pid).exists():
            pid, n = f"{base}-{n}", n + 1
        if own:
            f = root() / pid / "clips"
            f.mkdir(parents=True)
        return save({"id": pid, "name": name, "folder": str(f.resolve()), "created": time.time(),
                     "excluded": [], "vetoes": [], "montages": [], "own_folder": own})


def add_clip(p: dict, name: str, chunks) -> str:
    """Copy one uploaded clip into the project's clip folder; returns its file
    name (a number is added if the name is taken). While it copies it's
    <name>.part.<ext>, which list_clips() skips, so a half-copied clip is never
    analyzed."""
    base = Path(str(name).replace("\\", "/")).name.strip()
    stem, ext = Path(base).stem, Path(base).suffix.lower()
    if ext not in media.VIDEO_EXTS or not stem or stem.startswith("."):
        raise ProjectError(f"not a clip Flashbacks reads (.mp4, .mkv, .mov): {base!r}")
    folder = Path(p["folder"])
    if not folder.is_dir():
        raise ProjectError(f"the clip folder is gone: {folder}")
    with _lock:
        dest, n = folder / f"{stem}{ext}", 2
        while dest.exists():
            dest, n = folder / f"{stem} ({n}){ext}", n + 1
        part = dest.with_name(f"{dest.stem}.part{ext}")
        part.touch(exist_ok=False)
    try:
        with open(part, "wb") as f:
            for chunk in chunks:
                f.write(chunk)
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return dest.name


def list_all() -> list[dict]:
    if not root().exists():
        return []
    out = []
    for f in root().glob("*/project.json"):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
    return sorted(out, key=lambda p: -p.get("updated", 0))


def update(pid: str, **changes) -> dict:
    with _lock:
        p = load(pid)
        p.update(changes)
        return save(p)


# --- clips -------------------------------------------------------------------

def clips(p: dict, refresh: bool = False) -> list[dict]:
    """Every clip in the folder with its probe info (cached in out/clips.json),
    marked excluded or not, and whether it has been analyzed."""
    folder = Path(p["folder"])
    if not folder.is_dir():
        raise ProjectError(f"the clip folder is gone: {folder}")
    out = out_dir(p)
    cache_f = out / "clips.json"
    cache = {} if refresh or not cache_f.exists() else json.loads(cache_f.read_text(encoding="utf-8"))
    files = media.list_clips(folder)
    changed = False
    for c in files:
        st = c.stat()
        key = f"{st.st_size}:{st.st_mtime:.0f}"
        if cache.get(c.name, {}).get("key") != key:
            try:
                cache[c.name] = {"key": key, **media.probe(c)}
            except Exception as e:      # unreadable file: show it, don't analyze it
                cache[c.name] = {"key": key, "error": str(e)[:200]}
            changed = True
    names = {c.name for c in files}
    for gone in set(cache) - names:
        del cache[gone]
        changed = True
    if changed:
        cache_f.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    done = analyzed(p)
    excluded = set(p.get("excluded", []))
    return [{"name": c.name, "size": c.stat().st_size, **{k: v for k, v in cache[c.name].items() if k != "key"},
             "excluded": c.name in excluded, "analyzed": c.name in done,
             "kills": len(done[c.name]["kills"]) if c.name in done else None,
             "note": done.get(c.name, {}).get("note")}
            for c in files]


def analyzed(p: dict) -> dict[str, dict]:
    from ..batch import done_clips
    return done_clips(out_dir(p))


def included_clips(p: dict) -> list[Path]:
    folder, excluded = Path(p["folder"]), set(p.get("excluded", []))
    return [c for c in media.list_clips(folder) if c.name not in excluded]


def vetoes(p: dict) -> dict[str, set[str]]:
    return {"*": set(p.get("vetoes", []))}
