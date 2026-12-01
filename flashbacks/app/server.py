"""The local homepage's web server: a JSON API over flashbacks.api, plus the page.

Bound to 127.0.0.1 only. Two guards keep other websites in your browser from
driving it: requests must name a local Host (no DNS rebinding), and anything
that changes state must be sent as JSON (a cross-site form post can't do that
without a CORS preflight, which this server never allows).
"""
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import api, media
from .. import labels as _labels
from .. import plays as _plays
from .. import select as _select
from ..plays import thumbnail
from . import projects as P
from .presets import PRESETS
from .runner import Runner

STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
DEFAULT_SETTINGS = {"workers": max(1, min(4, (os.cpu_count() or 2) // 2)), "render_workers": 2,
                    "height": 1080, "encoder": "auto"}


# --- settings -----------------------------------------------------------------

def settings() -> dict:
    f = media.home() / "settings.json"
    s = dict(DEFAULT_SETTINGS)
    if f.exists():
        try:
            s.update({k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items()
                      if k in DEFAULT_SETTINGS})
        except ValueError:
            pass
    return s


def save_settings(changes: dict) -> dict:
    s = settings()
    for k, v in changes.items():
        if k not in DEFAULT_SETTINGS:
            raise P.ProjectError(f"unknown setting {k!r}")
        s[k] = v
    if not (isinstance(s["workers"], int) and 1 <= s["workers"] <= 32):
        raise P.ProjectError("workers must be 1-32")
    if not (isinstance(s["render_workers"], int) and 1 <= s["render_workers"] <= 8):
        raise P.ProjectError("render workers must be 1-8")
    if s["height"] not in (720, 1080, 1440, 2160):
        raise P.ProjectError("height must be 720, 1080, 1440 or 2160")
    if s["encoder"] != "auto" and s["encoder"] not in media.capabilities()["encoders"]:
        raise P.ProjectError(f"encoder {s['encoder']!r} doesn't work on this machine")
    f = media.home() / "settings.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


# --- helpers ------------------------------------------------------------------

FOLDER_PICKER = """
import tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
print(filedialog.askdirectory(title='Choose the folder your clips are saved in') or '')
"""


def pick_folder() -> str:
    """The OS folder picker, in its own process (Tk wants its own main thread)."""
    p = subprocess.run([sys.executable, "-c", FOLDER_PICKER], capture_output=True, text=True,
                       timeout=600)
    return p.stdout.strip()


def reveal(path: Path):
    """Show a file or folder in Explorer / Finder / the file manager."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(path)] if path.is_file() else ["explorer", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])


def hostname(host: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1'; '[::1]:8765' -> '[::1]'."""
    if host.startswith("["):
        return host[:host.find("]") + 1]
    return host.split(":", 1)[0].lower()


def inside(base: Path, rel: str) -> Path:
    """base/rel, refusing anything that escapes base."""
    p = (base / rel).resolve()
    if not p.is_relative_to(base.resolve()) or not p.is_file():
        raise HTTPException(404, "no such file")
    return p


def load_plays(out: Path) -> list[dict]:
    f = out / "plays.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def load_unnamed(out: Path) -> list[dict]:
    """The clusters of unnamed crops the last labelling left (see labels.label_all)."""
    try:
        return json.loads((out / "labels" / "new" / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def veto_set(p: dict, plays: list[dict]) -> dict[str, set[str]]:
    """Your vetoes, plus every play from a clip you excluded after analyzing it."""
    excluded = set(p.get("excluded", []))
    return {"*": set(p.get("vetoes", [])) | {x["id"] for x in plays if x["clip"] in excluded}}


def summary(play: dict, vetoed: set[str]) -> dict:
    labs = [l for l in play.get("labels", []) if l]
    return {"id": play["id"], "clip": play["clip"], "start": play["start"], "end": play["end"],
            "kills": play["kills"], "score": play["score"], "date": play.get("date"),
            "hdr": play.get("hdr", False),
            "badge": max((l["badge"] for l in labs), default=0),
            "weapons": sorted({l["weapon"] for l in labs if l.get("weapon")}),
            "agent": (Counter(l["agent"] for l in labs if l.get("agent")).most_common(1) or [[None]])[0][0],
            "victims": [l["victim"] for l in labs if l.get("victim")],
            # each kill, for the preview: when, with what, on whom; key flags it "not mine"
            "details": [{"t": t, "key": _plays.kill_key(Path(play["clip"]).stem, t),
                         **{k: (l or {}).get(k) for k in ("weapon", "victim", "headshot")}}
                        for t, l in zip(play["kills"], play.get("labels") or [None] * len(play["kills"]), strict=True)],
            "headshots": sum(bool(l.get("headshot")) for l in labs),
            "vetoed": play["id"] in vetoed}


def facets(plays: list[dict]) -> dict:
    w, a, v = Counter(), Counter(), Counter()
    for p in plays:
        v.update({l["victim"] for l in p.get("labels", []) or [] if l and l.get("victim")})
        for l in p.get("labels", []) or []:
            if l and l.get("weapon"):
                w[l["weapon"]] += 1
        agents = {l["agent"] for l in p.get("labels", []) or [] if l and l.get("agent")}
        a.update(agents)
    dates = sorted(p["date"][:10] for p in plays if p.get("date"))
    return {"weapons": dict(w.most_common()), "agents": dict(a.most_common()),
            "victims": dict(v.most_common()),
            "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None}


# --- the app ------------------------------------------------------------------

def create_app() -> FastAPI:
    app = FastAPI(title="Flashbacks", docs_url=None, redoc_url=None, openapi_url=None)
    runner = Runner()
    app.state.runner = runner

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if hostname(request.headers.get("host", "")) not in LOCAL_HOSTS:
            return JSONResponse({"error": "Flashbacks only answers on localhost"}, 403)
        ct = request.headers.get("content-type", "")
        # a clip upload is raw bytes: like JSON, a cross-site page can't send
        # application/octet-stream without a preflight this server never allows
        upload = request.url.path.endswith("/upload") and ct.startswith("application/octet-stream")
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and \
                not ct.startswith("application/json") and not upload:
            return JSONResponse({"error": "send JSON"}, 415)
        return await call_next(request)

    @app.exception_handler(P.ProjectError)
    async def project_error(_, e: P.ProjectError):
        return JSONResponse({"error": str(e)}, 400)

    @app.exception_handler(ValueError)
    async def value_error(_, e: ValueError):
        return JSONResponse({"error": str(e)}, 400)

    def project(pid: str) -> tuple[dict, Path]:
        p = P.load(pid)
        return p, P.out_dir(p)

    # system and settings
    @app.get("/api/system")
    def system(refresh: bool = False):
        try:
            caps = media.capabilities(refresh)
        except FileNotFoundError as e:
            return {"ok": False, "problems": [str(e)], "capabilities": None}
        problems = media.check()
        return {"ok": not problems, "problems": problems,
                "capabilities": {k: v for k, v in caps.items() if k != "key"},
                "home": str(media.home())}

    @app.get("/api/settings")
    def get_settings():
        return settings()

    @app.put("/api/settings")
    async def put_settings(request: Request):
        return save_settings(await request.json())

    @app.post("/api/pick-folder")
    def api_pick_folder():
        return {"folder": pick_folder()}

    @app.get("/api/presets")
    def presets():
        return PRESETS

    # projects
    @app.get("/api/projects")
    def list_projects():
        out = []
        for p in P.list_all():
            plays = load_plays(P.root() / p["id"] / "out")
            out.append({**p, "plays": len(plays),
                        "kills": sum(len(x["kills"]) for x in plays),
                        "renders": len(list((P.root() / p["id"] / "out" / "renders").glob("*.mp4")))})
        return out

    @app.post("/api/projects")
    async def new_project(request: Request):
        b = await request.json()
        return P.create(b.get("name", ""), b.get("folder", ""), own=bool(b.get("own")))

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        p, out = project(pid)
        plays = load_plays(out)
        return {**p, "plays": len(plays), "kills": sum(len(x["kills"]) for x in plays),
                "analyzed": len(P.analyzed(p)), "has_labels": (out / "labels.json").exists(),
                "unnamed": len(load_unnamed(out)),
                "not_mine": sorted(_plays.read_not_mine(out)),
                "jobs": [j.view() for j in runner.recent(pid, 5)]}

    @app.patch("/api/projects/{pid}")
    async def patch_project(pid: str, request: Request):
        b = await request.json()
        allowed = {"name", "excluded", "vetoes"}
        if bad := set(b) - allowed:
            raise P.ProjectError(f"can't change {sorted(bad)}")
        for k in ("excluded", "vetoes"):
            if k in b and not (isinstance(b[k], list) and all(isinstance(x, str) for x in b[k])):
                raise P.ProjectError(f"{k} must be a list of names")
        return P.update(pid, **b)

    @app.get("/api/projects/{pid}/clips")
    def get_clips(pid: str, refresh: bool = False):
        p, _ = project(pid)
        return P.clips(p, refresh)

    @app.post("/api/projects/{pid}/upload")
    async def upload(pid: str, name: str, request: Request):
        """One dropped clip, as the raw request body, copied into the project's
        clip folder. ?name= is its file name."""
        p, _ = project(pid)
        dest_name = await _store(p, name, request)     # streamed to disk, chunk by chunk
        return {"name": dest_name}

    async def _store(p: dict, name: str, request: Request) -> str:
        import asyncio
        import queue
        q: queue.Queue = queue.Queue(maxsize=8)
        done = object()

        def feed():
            while (c := q.get()) is not done:
                yield c

        loop = asyncio.get_running_loop()
        writer = loop.run_in_executor(None, P.add_clip, p, name, feed())
        try:
            async for chunk in request.stream():
                if chunk:
                    await loop.run_in_executor(None, q.put, chunk)
        finally:
            await loop.run_in_executor(None, q.put, done)
        return await writer

    @app.get("/api/projects/{pid}/clip/{name}")
    def get_clip(pid: str, name: str):
        """A source clip, streamed with range requests so the page can seek."""
        p, _ = project(pid)
        names = {c.name for c in media.list_clips(Path(p["folder"]))}
        if name not in names:
            raise HTTPException(404, "no such clip")
        return FileResponse(Path(p["folder"]) / name)

    @app.get("/api/projects/{pid}/file/{rel:path}")
    def get_file(pid: str, rel: str):
        """A file the pipeline wrote (debug sheets, renders, storyboards)."""
        _, out = project(pid)
        return FileResponse(inside(out, rel))

    @app.get("/api/projects/{pid}/thumb")
    def get_thumb(pid: str, play: str):
        p, out = project(pid)
        x = next((x for x in load_plays(out) if x["id"] == play), None)
        if not x:
            raise HTTPException(404, "no such play")
        clip = Path(p["folder"]) / x["clip"]
        t = min(x["kills"][-1] + 0.5, x["end"])
        (out / "thumbs").mkdir(exist_ok=True)
        thumbnail(clip, t, x.get("hdr", False), out / "thumbs")
        return FileResponse(out / "thumbs" / f"{clip.stem}@{t:06.2f}.jpg",
                            headers={"Cache-Control": "max-age=86400"})

    @app.post("/api/projects/{pid}/reveal")
    async def post_reveal(pid: str, request: Request):
        p, out = project(pid)
        rel = (await request.json()).get("path")
        if rel:
            target = inside(out, rel)
        else:
            target = out / "renders"
            target.mkdir(exist_ok=True)
        reveal(target)
        return {"ok": True}

    # analysis
    def start(kind: str, pid: str, title: str, fn):
        return runner.submit(kind, pid, title, fn).view()

    @app.post("/api/projects/{pid}/calibrate")
    def calibrate(pid: str):
        p, out = project(pid)
        clips = P.included_clips(p)
        if not clips:
            raise P.ProjectError("every clip is excluded")
        workers = settings()["workers"]

        def fn(progress, cancel):
            recs = api.calibrate(clips, out, n=3, workers=min(3, workers),
                                 progress=progress, cancel=cancel)
            return [{"clip": r["clip"], "kills": r["kills"], "deaths": r["deaths"],
                     "note": r.get("note"), "sheet": f"sheets/{Path(r['sheet']).name}"}
                    for r in recs]
        return start("calibrate", pid, "Quick check of the first 3 clips", fn)

    @app.post("/api/projects/{pid}/analyze")
    def analyze(pid: str):
        p, out = project(pid)
        clips = P.included_clips(p)
        if not clips:
            raise P.ProjectError("every clip is excluded")
        workers = settings()["workers"]

        def fn(progress, cancel):
            plays = api.analyze(clips, out, workers, progress, cancel)
            return {"plays": len(plays), "kills": sum(len(x["kills"]) for x in plays)}
        return start("analyze", pid, f"Analyzing {len(clips)} clips", fn)

    @app.get("/api/projects/{pid}/plays")
    def get_plays(pid: str):
        p, out = project(pid)
        plays = load_plays(out)
        excluded = set(p.get("excluded", []))
        plays = [x for x in plays if x["clip"] not in excluded]
        vetoed = set(p.get("vetoes", []))
        return {"plays": [summary(x, vetoed) for x in plays], "facets": facets(plays)}

    @app.post("/api/projects/{pid}/not-mine")
    async def not_mine(pid: str, request: Request):
        """Mark kills as not yours (a row wrongly counted as yours), or put
        them back; then rebuild the plays without them. Body: {"keys": [...],
        "mine": false} to mark, true to put back."""
        _, out = project(pid)
        b = await request.json()
        keys = b.get("keys")
        if not isinstance(keys, list) or not all(isinstance(k, str) and "@" in k for k in keys):
            raise P.ProjectError("keys must be a list of kill ids")
        marked = _plays.read_not_mine(out)
        marked = marked - set(keys) if b.get("mine") else marked | set(keys)
        _plays.write_not_mine(out, marked)

        def fn(progress, cancel):
            plays = api.plays(out)
            return {"plays": len(plays), "not_mine": len(marked)}
        return start("plays", pid, "Rebuilding plays", fn)

    # naming what Flashbacks couldn't
    @app.get("/api/projects/{pid}/unnamed")
    def get_unnamed(pid: str):
        _, out = project(pid)
        # analyzed before groups were indexed: the page offers to look again
        indexed = (out / "labels" / "new" / "index.json").exists()
        return {"clusters": load_unnamed(out), "indexed": indexed,
                "names": _labels.known_names(), "yours": _labels.user_examples()}

    @app.post("/api/projects/{pid}/unnamed/name")
    async def name_cluster(pid: str, request: Request):
        """Save a cluster's example crop to your labels folder under a name.
        Takes effect on the next labelling (POST .../relabel)."""
        _, out = project(pid)
        b = await request.json()
        c = next((c for c in load_unnamed(out) if c["id"] == b.get("cluster")), None)
        if not c:
            raise HTTPException(404, "no such group: analyze again and reload")
        dest = _labels.save_user_example(c["kind"], b.get("name", ""), inside(out, c["file"]))
        return {"kind": c["kind"], "name": dest.stem.split("__")[0],
                "file": dest.relative_to(media.home() / "labels").as_posix()}

    @app.post("/api/projects/{pid}/relabel")
    def relabel(pid: str):
        """Name every kill again with the examples as they are now, and rebuild the plays."""
        _, out = project(pid)
        if not (out / "rows").exists():
            raise P.ProjectError("analyze your clips first")

        def fn(progress, cancel):
            from ..jobs import report
            report(progress, 0, 0, "naming weapons, agents and badges")
            r = api.label(out)
            report(progress, 0, 0, "grouping kills into plays")
            plays = api.plays(out)
            return {**r, "plays": len(plays), "groups": len(load_unnamed(out))}
        return start("relabel", pid, "Naming kills with your examples", fn)

    @app.get("/api/labels/{rel:path}")
    def get_label(rel: str):
        """One of your own example crops, to show in the Names tab."""
        return FileResponse(inside(media.home() / "labels", rel))

    @app.delete("/api/labels/{rel:path}")
    def delete_label(rel: str):
        """Remove one of your own examples (never a shipped one)."""
        _labels.delete_user_example(rel)
        return {"ok": True, "yours": _labels.user_examples()}

    # montages
    def picked(p: dict, out: Path, spec: dict) -> dict:
        plays = load_plays(out)
        if not plays:
            raise P.ProjectError("analyze your clips first")
        _select.validate(spec)
        vetoes = veto_set(p, plays)
        doc, st = _select.montage_doc(plays, spec, vetoes)
        return {"doc": doc, "stats": st, "vetoes": vetoes}

    @app.post("/api/projects/{pid}/preview")
    async def preview(pid: str, request: Request):
        p, out = project(pid)
        spec = await request.json()
        r = picked(p, out, spec)
        doc = r["doc"]
        return {"plays": [summary(x, set()) for x in doc["plays"]], "total_s": doc["total_s"],
                "kills": sum(len(x["kills"]) for x in doc["plays"]), **r["stats"]}

    @app.post("/api/projects/{pid}/render")
    async def render(pid: str, request: Request):
        p, out = project(pid)
        spec = await request.json()
        r = picked(p, out, spec)
        if not r["doc"]["plays"]:
            raise P.ProjectError("no plays match this montage")
        saved = [m for m in p.get("montages", []) if m.get("name") != spec["name"]] + [spec]
        P.update(pid, montages=saved)
        s = settings()

        def fn(progress, cancel):
            doc = api.montage(out, spec, r["vetoes"])
            res = api.render(doc, Path(p["folder"]), out, height=s["height"], encoder=s["encoder"],
                             workers=s["render_workers"], progress=progress, cancel=cancel)
            return {"name": spec["name"], "plays": res["plays"], "seconds": res["seconds"],
                    "path": Path(res["path"]).relative_to(out).as_posix()}
        return start("render", pid, f"Rendering {spec['name']}", fn)

    @app.get("/api/projects/{pid}/renders")
    def renders(pid: str):
        _, out = project(pid)
        d = out / "renders"
        items = []
        if d.exists():
            for f in sorted(d.glob("*.mp4"), key=lambda f: -f.stat().st_mtime):
                items.append({"name": f.stem, "kind": "video", "file": f"renders/{f.name}",
                              "size": f.stat().st_size, "time": f.stat().st_mtime})
            for sub in sorted((s for s in d.iterdir() if s.is_dir()), key=lambda s: -s.stat().st_mtime):
                files = sorted(sub.glob("*.mp4"))
                if files:
                    items.append({"name": sub.name, "kind": "shorts", "time": sub.stat().st_mtime,
                                  "files": [f"renders/{sub.name}/{f.name}" for f in files],
                                  "size": sum(f.stat().st_size for f in files)})
        return items

    # jobs
    @app.get("/api/jobs")
    def jobs(project: str | None = None):
        return [j.view() for j in runner.recent(project)]

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        if jid not in runner.jobs:
            raise HTTPException(404, "no such job")
        return runner.jobs[jid].view()

    @app.post("/api/jobs/{jid}/cancel")
    def cancel(jid: str):
        if jid not in runner.jobs:
            raise HTTPException(404, "no such job")
        return runner.cancel(jid).view()

    @app.get("/api/jobs/{jid}/events")
    def events(jid: str):
        """Server-Sent Events: the job's state each time it changes, until it ends."""
        if jid not in runner.jobs:
            raise HTTPException(404, "no such job")
        j = runner.jobs[jid]

        def stream():
            v = -1
            while True:
                v2 = j.wait(v, 15)
                view = j.view()
                yield f"data: {json.dumps(view)}\n\n" if v2 != v else ": keep-alive\n\n"
                v = v2
                if view["state"] not in ("queued", "running"):
                    return
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    # the page
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
