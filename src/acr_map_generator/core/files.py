"""Writing files safely while other threads or processes (the app) may be reading them."""

from __future__ import annotations

import time
from pathlib import Path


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
