"""A file opened while the app is open already (a double click on a project's .acrmg): the app started for it hands the
file to the one that is open and ends, so there is one window, which opens it in place of its project. Windows only: a
named pipe, which only the same user can write to. Another copy of the app (another folder, another ACRMG_HOME) has a
pipe of its own."""

from __future__ import annotations

import hashlib
import json
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..core import paths

ANSWER_S = 5.0  # the app open answers at once; one that does not is taken as gone
PAGE_S = 30.0  # its page may still be loading, or opening the project it was started with


def address(app: str = "acr-map-generator") -> str:
    key = hashlib.sha256(f"{paths.INSTALL_DIR}|{paths.app_data_dir()}".lower().encode()).hexdigest()[:16]
    return rf"\\.\pipe\{app}-{key}"


def hand_over(file: str, pipe: str | None = None) -> bool:
    """Give the file to the app that is open. False: none is, or it is just closing: open it here."""
    if sys.platform != "win32":
        return False
    import ctypes
    from multiprocessing.connection import Client

    try:
        with Client(pipe or address(), "AF_PIPE") as c:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # this one was just clicked: it may pass the front on
            c.send_bytes(str(Path(file).resolve()).encode())
            return c.poll(ANSWER_S) and c.recv_bytes() == b"ok"
    except (OSError, EOFError):
        return False


def listen(take: Callable[[str], bool], address_: str | None = None) -> None:
    """Take the files of apps started later, in the background: take(file) says whether it does. With another window of
    this copy open already (started without a file), that one takes them."""
    if sys.platform != "win32":
        return
    from multiprocessing.connection import Listener

    try:
        pipe = Listener(address_ or address(), "AF_PIPE")
    except OSError:
        return

    def run():
        while True:
            try:
                with pipe.accept() as c:
                    if c.poll(ANSWER_S):
                        c.send_bytes(b"ok" if take(c.recv_bytes().decode()) else b"no")
            except (OSError, EOFError, UnicodeDecodeError):
                time.sleep(0.1)  # one that went away: the next

    threading.Thread(target=run, daemon=True).start()


def taker(api) -> Callable[[str], bool]:
    """What the open app does with a file: its window to the front, and the page opens the file as Open… does (changes
    not saved are asked about first). The project that is open already only comes to the front."""

    def take(file: str) -> bool:
        window = getattr(api, "_window", None)
        if window is None or getattr(api, "_closed", False):
            return False
        to_front(window)
        if not is_open(api, file):
            threading.Thread(target=open_in_page, args=(api, file), daemon=True).start()
        return True

    return take


def is_open(api, file: str) -> bool:
    session = getattr(api, "_session", None)
    p = Path(file)
    folder = p if p.is_dir() else p.parent if p.suffix.lower() == ".acrmg" else None
    return bool(session and folder and session.save_path.parent.resolve() == folder.resolve())


def open_in_page(api, file: str, seconds: float = PAGE_S) -> bool:
    """openHanded in the page (wiring.js), there once the page is up."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and not getattr(api, "_closed", False):
        try:
            if api._window.evaluate_js(f"typeof openHanded === 'function' && openHanded({json.dumps(file)})") is True:
                return True
        except Exception:  # noqa: BLE001 - the page is not up yet
            pass
        time.sleep(0.3)
    return False


def to_front(window) -> None:
    import ctypes
    from ctypes import wintypes

    try:
        user32 = ctypes.windll.user32
        h = wintypes.HWND(int(window.native.Handle.ToInt64()))
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)  # SW_RESTORE: only a minimised one, a maximised one stays so
        user32.SetForegroundWindow(h)
    except Exception:  # noqa: BLE001 - it opens the file all the same, its button flashing
        pass
