"""PackJob: the export of a stage pack (export/stage_pack.py) for the GUI, in a background thread."""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from pathlib import Path

from ..export import stage_pack
from ..job import Cancelled, Job


class PackJob(Job):
    thread_name = "acrmg-pack"

    def __init__(
        self,
        project: Path,
        stage_ids: list[str],
        folder: Path,
        email: bool = False,
        access: str = stage_pack.FREE,
        log: Callable[[str], None] | None = None,
    ):
        super().__init__(log)
        self.what = (project, stage_ids, folder, email, access)
        self.progress: list[int] | None = None  # bytes written, of all; None while the files are read
        self.result: dict | None = None
        self.problem: dict | None = None

    def _more(self) -> dict:
        return {"progress": self.progress, "result": self.result, "problem": self.problem}

    def _progress(self, done: int, total: int) -> None:
        with self._lock:
            self.progress = [done, total]

    def _run(self) -> None:
        state, result, problem = "done", None, None
        try:
            result = stage_pack.export(*self.what, progress=self._progress)
            self.log(f".acrmgpack: {result['path']}, {result['bytes']:,} bytes, SHA-256 {result['sha256']}")
        except Cancelled:
            state = "cancelled"
        except Exception as e:  # noqa: BLE001 - shown in the page; in the console whole
            if not isinstance(e, stage_pack.PackError):
                traceback.print_exc()
            state, problem = "failed", stage_pack.problem_of(e)
            self.log(f".acrmgpack FAILED: {problem['text']}")
        with self._lock:
            self.result, self.problem = result, problem
            self.finished = time.time()
            self.state = state
