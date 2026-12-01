"""Progress reporting and cancelling for long-running stages.

Every stage takes an optional `progress(done, total, message)` callback and an
optional `cancel` event (anything with is_set(), e.g. threading.Event). The
CLIs print progress; the app streams it to the page.
"""
from collections.abc import Callable
from typing import Protocol

Progress = Callable[[int, int, str], None]


class Event(Protocol):
    def is_set(self) -> bool: ...


class Cancelled(Exception):
    """Raised by a stage when its cancel event is set. Work already finished
    (cached segments, analyzed clips) is kept, so running again resumes."""


def check(cancel: Event | None):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def report(progress: Progress | None, done: int, total: int, msg: str = ""):
    if progress:
        progress(done, total, msg)


def printer(prefix: str = "") -> Progress:
    """A progress callback for the command line."""
    def p(done: int, total: int, msg: str):
        print(f"{prefix}[{done}/{total}] {msg}" if total else f"{prefix}{msg}", flush=True)
    return p
