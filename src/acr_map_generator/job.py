"""A job the app runs in a background thread (a build, an install): its state, the stage and step it is on, how long it
took, and a cancel its work checks between steps. BuildJob (builds/build_job.py) and InstallJob (install/jobs.py) are ones."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Self


class Cancelled(Exception):
    """Raised by a job's work when it sees the job cancelled."""


class Job:
    """A job's state: waiting, then running, then done, failed or cancelled. A job runs `_run` in its thread and adds
    what else the app shows of it to the snapshot (`_more`)."""

    thread_name = "acrmg-job"

    def __init__(self, log: Callable[[str], None] | None = None):
        self.log = log or (lambda line: None)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = "waiting"  # running, done, failed, cancelled
        self.stage: str | None = None
        self.step: str | None = None
        self.started = time.time()
        self.finished: float | None = None

    def start(self) -> Self:
        self.state = "running"
        self._thread = threading.Thread(target=self._run, name=self.thread_name, daemon=True)
        self._thread.start()
        return self

    @property
    def running(self) -> bool:
        return self.state == "running"

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def cancel(self) -> None:
        self._cancel.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "running": self.running,
                "cancelling": self.running and self._cancel.is_set(),
                "stage": self.stage,
                "step": self.step,
                **self._more(),
                "seconds": round((self.finished or time.time()) - self.started, 1),
            }

    def _more(self) -> dict:
        """What else the snapshot holds (called with the lock held)."""
        return {}

    def _run(self) -> None:
        raise NotImplementedError
