"""Run long steps (analyze, render) one at a time on a background thread.

The page starts a job, then follows it over Server-Sent Events. Only one job
runs at a time: analysis already uses every core, and two renders would fight
over the GPU encoder. Others wait in the queue.
"""
import itertools
import queue
import threading
import time
import traceback
from collections.abc import Callable

from ..jobs import Cancelled


class Job:
    _ids = itertools.count(1)

    def __init__(self, kind: str, project: str, title: str, fn: Callable):
        self.id = str(next(self._ids))
        self.kind, self.project, self.title, self.fn = kind, project, title, fn
        self.state = "queued"          # queued | running | done | failed | cancelled
        self.done = self.total = 0
        self.message = ""
        self.log: list[str] = []
        self.result = None
        self.error = None
        self.created = time.time()
        self.started = self.finished = None
        self._step = (0.0, 0, 0)       # when the current step began, its done count then, its total
        self.cancel = threading.Event()
        self.version = 0
        self.changed = threading.Condition()

    def progress(self, done: int, total: int, msg: str = ""):
        with self.changed:
            if total:
                # a new step (another total, or the count going back) restarts the clock
                if total != self._step[2] or done < self.done:
                    self._step = (time.time(), done, total)
                self.done, self.total = done, total
            if msg:
                self.message = msg
                self.log = (self.log + [msg])[-200:]
            self.version += 1
            self.changed.notify_all()

    def finish(self, state: str, result=None, error: str | None = None):
        with self.changed:
            self.state, self.result, self.error = state, result, error
            self.finished = time.time()
            self.version += 1
            self.changed.notify_all()

    def wait(self, version: int, timeout: float) -> int:
        """Block until the job changes past `version` (or timeout); returns the version."""
        with self.changed:
            if self.version == version and self.state in ("queued", "running"):
                self.changed.wait(timeout)
            return self.version

    def eta(self) -> float | None:
        """Seconds left in the current step, from its pace so far (None until
        one item of it is done)."""
        t0, done0, total = self._step
        if self.state != "running" or not total or self.done <= done0:
            return None
        return (time.time() - t0) / (self.done - done0) * (total - self.done)

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "project": self.project, "title": self.title,
                "state": self.state, "done": self.done, "total": self.total,
                "message": self.message, "log": self.log[-30:], "result": self.result,
                "error": self.error, "created": self.created, "finished": self.finished,
                "eta": self.eta()}


class Runner:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.q: queue.Queue[Job] = queue.Queue()
        self.thread = threading.Thread(target=self._work, daemon=True, name="flashbacks-jobs")
        self.thread.start()

    def submit(self, kind: str, project: str, title: str,
               fn: Callable[[Callable, threading.Event], object]) -> Job:
        """fn(progress, cancel) -> result (JSON-able)."""
        for j in self.jobs.values():
            if j.project == project and j.kind == kind and j.state in ("queued", "running") \
                    and kind != "render":
                return j            # already analyzing this project
        job = Job(kind, project, title, fn)
        self.jobs[job.id] = job
        self.q.put(job)
        return job

    def cancel(self, jid: str) -> Job:
        job = self.jobs[jid]
        job.cancel.set()
        if job.state == "queued":
            job.finish("cancelled")
        return job

    def active(self, project: str | None = None) -> list[Job]:
        return [j for j in self.jobs.values()
                if j.state in ("queued", "running") and (project is None or j.project == project)]

    def recent(self, project: str | None = None, n: int = 20) -> list[Job]:
        js = [j for j in self.jobs.values() if project is None or j.project == project]
        return sorted(js, key=lambda j: -j.created)[:n]

    def _work(self):
        while True:
            job = self.q.get()
            if job.state != "queued":       # cancelled while waiting
                continue
            job.state, job.started = "running", time.time()
            job.progress(0, 0, "starting")
            try:
                result = job.fn(job.progress, job.cancel)
                job.finish("done", result)
            except Cancelled:
                job.finish("cancelled")
            except Exception as e:
                traceback.print_exc()
                job.finish("failed", error=str(e)[-1500:] or type(e).__name__)
