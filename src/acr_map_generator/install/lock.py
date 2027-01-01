"""One install at a time on this PC: ACRMG and ACRMG Hub share the builder's work folder and the record of what is in the
game. Held by the system for as long as the job runs, so an app that crashes does not leave it."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

TAKEN = "another app (ACR Map Generator or ACRMG Hub) is installing: try again once it is done"


@contextlib.contextmanager
def held(work: Path) -> Iterator[None]:
    """RuntimeError when another job has it."""
    with waited(Path(work) / "acr" / "install" / "running.lock", TAKEN, wait=0):
        yield


@contextlib.contextmanager
def waited(path: Path, taken: str, wait: float) -> Iterator[None]:
    """The lock of this file, between processes and threads; RuntimeError(taken) when another still has it after `wait`
    seconds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    until = time.monotonic() + wait
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        while not _locked(fd):
            if time.monotonic() >= until:
                raise RuntimeError(taken)
            time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # and with it the lock


def _locked(fd: int) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True
