"""Writing files safely while other threads or processes (the app) may be reading them, and reading a layer's line."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np


def read_feature(path: Path) -> dict:
    """The first feature of a GeoJSON file (a layer that holds one line: the route, the centreline)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))["features"][0]


def read_line(path: Path) -> np.ndarray:
    """The vertices of the first feature of a GeoJSON file, as written (x, y and z when it has one)."""
    return np.array(read_feature(path)["geometry"]["coordinates"])


def write_atomic(path: Path, text: str) -> None:
    """Write text to path whole or not at all: a temporary file swapped in. Windows refuses the swap while another
    reader has the file open, so it is retried for up to two seconds."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    for _ in range(40):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.05)
    tmp.replace(path)


def console_text(raw: bytes | None) -> str:
    """A program's output as text: UTF-8 (Rust tools, the builder, Piper), else the console's code page that Windows
    tools write in (dotnet; cp949 on a Korean Windows), the way it was read before UTF-8 was the rule."""
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        import locale

        for codec in ("oem", locale.getencoding()):  # "oem": Windows only
            try:
                return raw.decode(codec, errors="replace")
            except LookupError:
                continue
        return raw.decode("utf-8", errors="replace")


def run_text(args, **kw):
    """subprocess.run with its output read by console_text (stdout and stderr as str)."""
    import subprocess

    done = subprocess.run(args, capture_output=True, **kw)
    done.stdout, done.stderr = console_text(done.stdout), console_text(done.stderr)
    return done


def beside(folder: Path, name: str, within: Path | None = None) -> Path:
    """`folder` / `name`, for a name read from a project's own build files (an index, a Stage IR): a project can come
    from anyone, and one that names a file elsewhere (an absolute path, another PC's \\\\host\\share, ..) is refused before
    the file is looked at. within: the folder it must be in (else `folder`). Raises ValueError."""
    top = os.path.normpath(os.path.abspath(within or folder))
    path = os.path.normpath(os.path.join(os.path.abspath(folder), str(name)))
    if os.path.splitdrive(name)[0] or not path.startswith(top + os.sep):
        raise ValueError(f"a file outside the project is named in its build files: {name!r}")
    return Path(folder) / name
