"""App extras: time left on jobs, "not my kill", and dropping clips into a project."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from flashbacks import plays as P
from flashbacks.app import projects
from flashbacks.app.runner import Job
from flashbacks.app.server import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHBACKS_HOME", str(tmp_path / "home"))
    with TestClient(create_app()) as c:
        yield c


def wait(client, job, timeout=120):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.1)
    raise TimeoutError(job)


# --- time left -------------------------------------------------------------------

def test_time_left_follows_the_current_step():
    j = Job("analyze", "p", "t", None)
    j.state = "running"
    j.progress(0, 10, "detecting")
    assert j.eta() is None                       # nothing done yet: no guess
    time.sleep(0.2)
    j.progress(2, 10)
    assert 0.4 < j.eta() < 2.0                   # 0.2 s for 2, so ~0.8 s for 8 more
    j.progress(0, 3, "next step")                # a new step starts its own clock
    assert j.eta() is None
    assert "eta" in j.view()


# --- not my kill -------------------------------------------------------------------

def fake_out(out, stem="Valorant 2025.01.01 - 00.00.00.01.DVR"):
    """kills.jsonl with one clip of three kills in one play (no rows saved)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "kills.jsonl").write_text(json.dumps({
        "clip": f"{stem}.mp4", "kills": [10.0, 12.0, 14.0], "deaths": [], "duration": 30.0,
        "hdr": False, "width": 1920, "height": 1080}) + "\n")
    return stem


def test_not_mine_kills_are_left_out_of_plays(tmp_path):
    stem = fake_out(tmp_path)
    assert [p["kills"] for p in P.build(tmp_path)[0]] == [[10.0, 12.0, 14.0]]
    P.write_not_mine(tmp_path, {P.kill_key(stem, 12.0)})
    assert P.read_not_mine(tmp_path) == {f"{stem}@012.00"}
    assert [p["kills"] for p in P.build(tmp_path)[0]] == [[10.0, 14.0]]


def test_not_mine_route_marks_and_puts_back(client, clips):
    p = client.post("/api/projects", json={"name": "T", "folder": str(clips)}).json()
    out = projects.root() / p["id"] / "out"
    stem = fake_out(out)
    key = P.kill_key(stem, 12.0)
    assert client.post(f"/api/projects/{p['id']}/not-mine", json={"keys": "x"}).status_code == 400
    j = wait(client, client.post(f"/api/projects/{p['id']}/not-mine", json={"keys": [key]}).json())
    assert j["state"] == "done" and j["result"]["not_mine"] == 1
    assert client.get(f"/api/projects/{p['id']}").json()["not_mine"] == [key]
    play = client.get(f"/api/projects/{p['id']}/plays").json()["plays"][0]
    assert [d["t"] for d in play["details"]] == [10.0, 14.0]
    j = wait(client, client.post(f"/api/projects/{p['id']}/not-mine", json={"keys": [key], "mine": True}).json())
    assert j["result"]["not_mine"] == 0
    assert len(client.get(f"/api/projects/{p['id']}/plays").json()["plays"][0]["kills"]) == 3


# --- dropping clips --------------------------------------------------------------------

def upload(client, pid, name, data, ct="application/octet-stream"):
    return client.post(f"/api/projects/{pid}/upload", params={"name": name}, content=data,
                       headers={"content-type": ct})


def test_a_project_of_dropped_clips(client, clips):
    p = client.post("/api/projects", json={"name": "Dropped", "own": True}).json()
    assert p["own_folder"] and p["folder"].endswith("clips")
    src = next(clips.glob("*.mp4"))
    r = upload(client, p["id"], src.name, src.read_bytes())
    assert r.status_code == 200 and r.json()["name"] == src.name
    # the same name again gets a number, never overwrites
    assert upload(client, p["id"], src.name, src.read_bytes()).json()["name"] == f"{src.stem} (2).mp4"
    names = [c["name"] for c in client.get(f"/api/projects/{p['id']}/clips").json()]
    assert sorted(names) == sorted([src.name, f"{src.stem} (2).mp4"])
    assert not list((projects.root() / p["id"] / "clips").glob("*.part.*"))


def test_uploads_are_checked(client, clips):
    p = client.post("/api/projects", json={"name": "Dropped", "own": True}).json()
    assert upload(client, p["id"], "notes.txt", b"hi").status_code == 400          # not a clip
    assert upload(client, p["id"], "..\\..\\evil.mp4", b"x").json()["name"] == "evil.mp4"   # name only
    # a cross-site form can't post: only raw bytes (or JSON) get through
    assert upload(client, p["id"], "a.mp4", b"x", ct="multipart/form-data; boundary=x").status_code == 415
    assert upload(client, p["id"], "a.mp4", b"x", ct="text/plain").status_code == 415
    # raw bytes only on the upload route
    r = client.post("/api/projects", content=b"{}", headers={"content-type": "application/octet-stream"})
    assert r.status_code == 415
