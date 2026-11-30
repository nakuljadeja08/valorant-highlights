"""The local homepage's API, on synthetic clips, with its own ~/.flashbacks."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from flashbacks import media, select
from flashbacks.app import projects
from flashbacks.app.presets import PRESETS
from flashbacks.app.server import create_app, hostname


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path / "home"))
    with TestClient(create_app()) as c:
        yield c


def wait(client, job, timeout=180):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.2)
    raise TimeoutError(job)


def new_project(client, clips):
    r = client.post("/api/projects", json={"name": "Test Clips", "folder": str(clips)})
    assert r.status_code == 200, r.text
    return r.json()


def test_only_local_hosts_and_json(client):
    assert client.get("/api/presets", headers={"host": "evil.example:8765"}).status_code == 403
    assert client.get("/api/presets", headers={"host": "127.0.0.1:8765"}).status_code == 200
    # a cross-site form post can't send JSON without a preflight
    r = client.post("/api/projects", content="name=x", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415
    assert hostname("[::1]:8765") == "[::1]" and hostname("LOCALHOST:1") == "localhost"


def test_page_and_system(client):
    assert "Flashbacks" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    s = client.get("/api/system").json()
    assert s["ok"] and "x264" in s["capabilities"]["encoders"]


def test_settings(client):
    assert client.get("/api/settings").json()["height"] == 1080
    assert client.put("/api/settings", json={"height": 1440}).json()["height"] == 1440
    assert client.put("/api/settings", json={"height": 1000}).status_code == 400
    assert client.put("/api/settings", json={"encoder": "nope"}).status_code == 400


def test_presets_are_valid_specs():
    for p in PRESETS:
        select.validate({**p["spec"], "name": p["id"]})


def test_project_errors(client, tmp_path):
    assert client.post("/api/projects", json={"name": "x", "folder": str(tmp_path / "nope")}).status_code == 400
    (tmp_path / "empty").mkdir()
    r = client.post("/api/projects", json={"name": "x", "folder": str(tmp_path / "empty")})
    assert r.status_code == 400 and "no .mp4" in r.json()["error"]
    assert client.get("/api/projects/../../etc").status_code == 404
    assert client.get("/api/projects/nope").status_code == 400


def test_project_clips_and_exclusion(client, clips):
    p = new_project(client, clips)
    assert p["id"] == "test-clips"
    assert new_project(client, clips)["id"] == "test-clips-2"
    cs = client.get(f"/api/projects/{p['id']}/clips").json()
    assert [c["name"] for c in cs] == ["2025-06-01 20-15-00.mkv", "Valorant 2025.05.10 - 03.38.00.03.DVR.mp4"]
    assert cs[0]["date"] == "2025.06.01 20.15.00" and not cs[0]["analyzed"]
    client.patch(f"/api/projects/{p['id']}", json={"excluded": [cs[0]["name"]]})
    assert [c["excluded"] for c in client.get(f"/api/projects/{p['id']}/clips").json()] == [True, False]
    assert client.patch(f"/api/projects/{p['id']}", json={"folder": "C:/"}).status_code == 400


def test_analyze_job_and_events(client, clips):
    p = new_project(client, clips)
    job = client.post(f"/api/projects/{p['id']}/analyze", json={}).json()
    j = wait(client, job)
    assert j["state"] == "done", j
    assert j["result"] == {"plays": 0, "kills": 0}
    # the event stream of a finished job sends its final state and ends
    with client.stream("GET", f"/api/jobs/{job['id']}/events") as r:
        body = "".join(r.iter_text())
    assert json.loads(body.split("data: ", 1)[1])["state"] == "done"
    cs = client.get(f"/api/projects/{p['id']}/clips").json()
    assert all(c["analyzed"] and c["note"] == "no kill-feed rows found" for c in cs)
    # nothing to make a montage from yet
    r = client.post(f"/api/projects/{p['id']}/preview", json={"name": "x", "pick": {}})
    assert r.status_code == 400


def fake_plays(clips):
    return [{"id": f"{c.stem}#2.00", "clip": c.name, "start": 1.0, "end": 5.0, "kills": [2.0, 3.5],
             "hdr": False, "width": 1280, "height": 720, "date": media.clip_date(c),
             "score": 3.0 - i, "labels": [{"badge": 0, "weapon": "Sheriff", "agent": "Jett",
                                           "headshot": True, "wallbang": False}] * 2}
            for i, c in enumerate(media.list_clips(clips))]


def test_plays_preview_render_and_files(client, clips):
    p = new_project(client, clips)
    out = projects.out_dir(p)
    (out / "plays.json").write_text(json.dumps(fake_plays(clips)), encoding="utf-8")
    r = client.get(f"/api/projects/{p['id']}/plays").json()
    assert len(r["plays"]) == 2 and r["facets"]["weapons"] == {"Sheriff": 4}
    first = r["plays"][0]["id"]
    assert client.get(f"/api/projects/{p['id']}/thumb", params={"play": first}).status_code == 200

    # leaving a play out, and excluding a clip, both drop plays from montages
    client.patch(f"/api/projects/{p['id']}", json={"vetoes": [first]})
    spec = {"name": "hs", "pick": {"headshots": True}, "title": "Headshots", "height": 720}
    pv = client.post(f"/api/projects/{p['id']}/preview", json=spec).json()
    assert len(pv["plays"]) == 1 and pv["vetoed"] == 1
    assert client.post(f"/api/projects/{p['id']}/preview", json={"name": "a/b"}).status_code == 400

    job = client.post(f"/api/projects/{p['id']}/render", json=spec).json()
    j = wait(client, job)
    assert j["state"] == "done", j
    assert j["result"]["path"] == "renders/hs.mp4"
    assert client.get(f"/api/projects/{p['id']}").json()["montages"][-1]["name"] == "hs"
    items = client.get(f"/api/projects/{p['id']}/renders").json()
    assert items[0]["name"] == "hs" and items[0]["kind"] == "video"
    # served with range requests, so the page can seek
    r = client.get(f"/api/projects/{p['id']}/file/renders/hs.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    r_clip = client.get(f"/api/projects/{p['id']}/clip/{fake_plays(clips)[0]['clip']}",
                               headers={"Range": "bytes=0-9"})
    assert r_clip.status_code == 206
    # nothing outside the project's folders
    assert client.get(f"/api/projects/{p['id']}/file/../project.json").status_code == 404
    assert client.get(f"/api/projects/{p['id']}/clip/..%2F..%2Fsecret.txt").status_code == 404


def test_cancel_a_queued_job(client, clips):
    p = new_project(client, clips)
    runner = client.app.state.runner
    import threading
    gate = threading.Event()
    blocker = runner.submit("block", "x", "blocker", lambda progress, cancel: gate.wait(30))
    job = client.post(f"/api/projects/{p['id']}/analyze", json={}).json()
    assert job["state"] == "queued"
    assert client.post(f"/api/jobs/{job['id']}/cancel", json={}).json()["state"] == "cancelled"
    gate.set()
    assert wait(client, blocker.view())["state"] == "done"


def test_name_what_flashbacks_couldnt(client, clips, tmp_path):
    """The Names tab: list the unnamed groups, save a name to your own labels
    folder (never the repo), list and remove your names, refuse bad input."""
    import cv2
    import numpy as np
    p = new_project(client, clips)
    out = projects.root() / p["id"] / "out"
    assert client.get(f"/api/projects/{p['id']}/unnamed").json()["indexed"] is False
    assert client.post(f"/api/projects/{p['id']}/relabel", json={}).status_code == 400   # no rows yet

    d = out / "labels" / "new" / "weapon"
    d.mkdir(parents=True)
    cv2.imwrite(str(d / "c00_n2.png"), np.full((30, 90, 3), 255, np.uint8))
    (out / "labels" / "new" / "index.json").write_text(json.dumps([
        {"id": "weapon/c00_n2", "kind": "weapon", "count": 2, "file": "labels/new/weapon/c00_n2.png",
         "rows": ["a@1.00", "b@2.00"], "guess": "Vandal", "score": 0.5}]))
    r = client.get(f"/api/projects/{p['id']}/unnamed").json()
    assert r["indexed"] and [c["id"] for c in r["clusters"]] == ["weapon/c00_n2"]
    assert "Vandal" in r["names"]["weapon"] and r["names"]["icon"] == ["headshot", "wallbang"]
    assert client.get(f"/api/projects/{p['id']}").json()["unnamed"] == 1

    name = lambda n, c="weapon/c00_n2": client.post(f"/api/projects/{p['id']}/unnamed/name",
                                                     json={"cluster": c, "name": n})
    for bad in ("", "Van__dal", "../x", "x" * 41):
        assert name(bad).status_code == 400, bad
    assert name("Vandal", "weapon/nope").status_code == 404
    first, second = name("  Hush  Knife ").json(), name("Hush Knife").json()
    assert first["name"] == "Hush Knife" and first["file"] == "weapon/Hush Knife__u1.png"
    assert second["file"] == "weapon/Hush Knife__u2.png"
    home = media.home() / "labels"
    assert (home / "weapon" / "Hush Knife__u1.png").exists()

    yours = client.get(f"/api/projects/{p['id']}/unnamed").json()["yours"]
    assert [y["file"] for y in yours] == ["weapon/Hush Knife__u1.png", "weapon/Hush Knife__u2.png"]
    assert client.get("/api/labels/weapon/Hush Knife__u1.png").status_code == 200
    r = client.request("DELETE", "/api/labels/weapon/Hush Knife__u1.png", json={})
    assert r.status_code == 200 and [y["file"] for y in r.json()["yours"]] == ["weapon/Hush Knife__u2.png"]
    # only your own examples, only inside your labels folder
    (media.home() / "settings.json").write_text("{}")
    assert client.request("DELETE", "/api/labels/..%2Fsettings.json", json={}).status_code == 400
    assert (media.home() / "settings.json").exists()
