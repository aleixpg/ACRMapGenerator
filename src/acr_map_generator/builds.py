"""Stage builds as the GUI runs them: a background BuildJob around pipeline.build, and what a built stage looks
like on the map (the LiDAR centre line with its width and grade, the timing points, where the start goes).

    job = BuildJob(["lozere_ss1"], log=print).start()
    job.snapshot()      # {"running": True, "stage": ..., "step": "corridor", "progress": [40, 120], ...}
    job.cancel()        # stops before the next step (a step that is running finishes)
    built_view("lozere_ss1")
"""

from __future__ import annotations

import io
import json
import re
import sys
import threading
import time
from collections.abc import Callable

import numpy as np
from pyproj import Transformer

from . import pipeline
from .core import manifest
from .core.stage import load_stage

PROGRESS = re.compile(r"(\d+)\s*/\s*(\d+)\s*$")  # "  40/120", "  tile 3/8": the steps' download progress
GRADE_BASE = 20.0  # m over which the grade is measured


class Cancelled(Exception):
    pass


class _ThreadOut(io.TextIOBase):
    """sys.stdout that sends a thread's prints to that thread's sink (the steps report progress with print)."""

    def __init__(self, base):
        self.base = base
        self.sinks: dict[int, Callable[[str], None]] = {}
        self._buf: dict[int, str] = {}

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        tid = threading.get_ident()
        sink = self.sinks.get(tid)
        if sink is None:
            return self.base.write(s) if self.base else len(s)
        buf = self._buf.get(tid, "") + s
        *lines, self._buf[tid] = buf.split("\n")
        for line in lines:
            sink(line)
        return len(s)

    def flush(self) -> None:
        if self.base:
            self.base.flush()


def _sink_stdout(sink: Callable[[str], None] | None) -> None:
    """Route this thread's prints to sink (None: back to the console)."""
    if not isinstance(sys.stdout, _ThreadOut):
        sys.stdout = _ThreadOut(sys.stdout)
    out = sys.stdout
    tid = threading.get_ident()
    if sink is None:
        rest = out._buf.pop(tid, "")
        if rest and tid in out.sinks:
            out.sinks[tid](rest)
        out.sinks.pop(tid, None)
    else:
        out.sinks[tid] = sink


class BuildJob:
    """Builds stages one after the other in a background thread. `prepare(stage_id)` runs first for each stage
    (the GUI writes the stage file from the route there)."""

    def __init__(
        self,
        stage_ids: list[str],
        *,
        force: bool = False,
        prepare: Callable[[str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ):
        self.stage_ids = list(stage_ids)
        self.force = force
        self.prepare = prepare
        self.log = log or (lambda line: None)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = "waiting"  # running, done, failed, cancelled
        self.stage: str | None = None
        self.step: str | None = None
        self.progress: list[int] | None = None
        self.steps: dict[str, dict[str, str]] = {s: {} for s in self.stage_ids}  # stage -> step -> status
        self.errors: dict[str, str] = {}
        self.started = time.time()
        self.finished: float | None = None

    def start(self) -> BuildJob:
        self.state = "running"
        self._thread = threading.Thread(target=self._run, name="acrmg-build", daemon=True)
        self._thread.start()
        return self

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def running(self) -> bool:
        return self.state == "running"

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "running": self.running,
                "cancelling": self.running and self._cancel.is_set(),
                "stage": self.stage,
                "step": self.step,
                "progress": self.progress,
                "stages": self.stage_ids,
                "steps": {k: dict(v) for k, v in self.steps.items()},
                "errors": dict(self.errors),
                "seconds": round((self.finished or time.time()) - self.started, 1),
            }

    def _line(self, line: str) -> None:
        if not line.strip():
            return
        m = PROGRESS.search(line)
        if m:
            with self._lock:
                self.progress = [int(m.group(1)), int(m.group(2))]
        self.log(line)

    def _event(self, e: dict) -> None:
        name, ev = e["step"], e["event"]
        if ev == "start" and self._cancel.is_set():
            raise Cancelled()
        with self._lock:
            row = self.steps[self.stage]
            if ev == "start":
                self.step, self.progress = name, None
                row[name] = "running"
            elif ev == "skip":
                row[name] = "skipped"
            elif ev == "done":
                row[name] = "built"
            elif ev == "error":
                row[name] = "failed"
                self.errors[self.stage] = f"{name}: {e['error']}"
        if ev == "start":
            self.log(f"{self.stage}: {name}" + (f" ({e['reason']})" if e.get("reason") else ""))
        elif ev == "done":
            self.log(f"{self.stage}: {name} done in {e['seconds']} s")
        elif ev == "error":
            self.log(f"{self.stage}: {name} FAILED: {e['error']}")

    def _run(self) -> None:
        _sink_stdout(self._line)
        state = "done"
        try:
            for sid in self.stage_ids:
                if self._cancel.is_set():
                    state = "cancelled"
                    break
                with self._lock:
                    self.stage, self.step, self.progress = sid, None, None
                try:
                    if self.prepare:
                        with self._lock:
                            self.step = "stage file"
                        self.prepare(sid)
                    res = pipeline.build(sid, force=self.force, on_event=self._event)
                except Cancelled:
                    state = "cancelled"
                    self.log(f"{sid}: cancelled")
                    break
                except Exception as e:  # noqa: BLE001 - shown in the app; the next stage still builds
                    with self._lock:
                        self.errors[sid] = f"{type(e).__name__}: {e}"
                    self.log(f"{sid}: FAILED: {type(e).__name__}: {e}")
                    state = "failed"
                    continue
                if any(r["status"] == "failed" for r in res):
                    state = "failed"
        finally:
            _sink_stdout(None)
            with self._lock:
                self.state, self.step, self.progress = state, None, None
                self.finished = time.time()


def built_view(stage_id: str, start_lonlat: tuple[float, float] | None = None) -> dict:
    """The built stage for the map: the LiDAR centre line (lon, lat) with per-point distance, height, width,
    grade and confidence; the timing points on it; the start as the build places it, and why.

    start_lonlat: the start placemark as it is now (moved in the app since the stage file was written); the start
    is judged from there at once, and "pending" says a build is needed to use it."""
    from .core.placement import PlacementError, place_points, place_timing
    from .export import stage_ir as ir

    st = load_stage(stage_id)
    status = pipeline.status(st)
    path = manifest.layer_path(st.area, "centreline")
    out: dict = {"stage_id": stage_id, "status": status, "built": path is not None and path.exists()}
    if not out["built"]:
        return out
    feat = json.loads(path.read_text(encoding="utf-8"))["features"][0]
    props = feat["properties"]
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))]
    hw = np.array(props.get("half_width_m", np.full(n, 3.0)), dtype=float)
    half = GRADE_BASE / 2
    grade = (np.interp(s + half, s, cl[:, 2]) - np.interp(s - half, s, cl[:, 2])) / (
        np.minimum(s + half, s[-1]) - np.maximum(s - half, 0)
    )
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    lon, lat = inv.transform(cl[:, 0], cl[:, 1])

    def at(m: float) -> dict:
        return {
            "m": round(float(m), 1),
            "lon": round(float(np.interp(m, s, lon)), 7),
            "lat": round(float(np.interp(m, s, lat)), 7),
        }

    timing: dict = {}
    start: dict = {}
    try:
        plan = place_timing(st, cl[:, :2], s)
    except PlacementError as e:
        plan = None
        timing["error"] = str(e)
    if plan is not None:
        requested = plan.start if plan.start is not None else 0.0
        pending, off_road = False, None
        if start_lonlat is not None:
            try:
                (moved,) = place_points(st, [tuple(start_lonlat)], cl[:, :2], s, what="start")
                pending = plan.start is None or abs(moved - plan.start) > 1.0
                requested = moved
            except PlacementError as e:
                off_road = str(e)  # judged from the stage file's start meanwhile
        if plan.finish is not None:
            finish = plan.finish
        else:
            finish = float(s[-1]) - ir.RUN_OUT if s[-1] - ir.RUN_OUT > requested + ir.RUN_OUT else float(s[-1])
        timing = {
            "splits": [at(x) for x in plan.splits],
            "finish": at(finish),
            "finish_given": plan.finish is not None,
            "stop": at(plan.stop) if plan.stop is not None else None,
        }
        req = max(requested, ir.RUN_UP)
        start = {
            "requested": at(requested),
            "requested_given": plan.start is not None or start_lonlat is not None,
            "pending": pending,
            "off_road": off_road,
            "check": _check_json(ir.start_check(s, cl, hw, req)),
            "rules": {
                "plain_m": ir.START_PLAIN,
                "max_sag_m": ir.START_MAX_SAG,
                "max_grade": ir.START_MAX_GRADE,
                "min_width_m": ir.START_MIN_WIDTH,
                "search_m": ir.START_SEARCH,
            },
        }
        given = start["requested_given"]
        m, note = ir.place_start(s, cl, hw, requested, given)
        start["at"] = at(m)
        start["moved_m"] = round(m - requested, 1)
        start["note"] = note
        start["at_check"] = _check_json(ir.start_check(s, cl, hw, max(m, ir.RUN_UP)))
        c = start["check"]
        if not (c["straight"] and c["level"] and c["wide"]):
            # where the rule would put it: the first plain spot after the placemark, else the first straight, level one
            try:
                x = ir._plain_start(s, cl, hw, requested)
                start["plain_alternative"] = {**at(x), "check": _check_json(ir.start_check(s, cl, hw, x))}
            except ValueError:
                for x in np.arange(req, min(requested + ir.START_SEARCH, s[-1] - ir.START_PLAIN), 5.0):
                    cx = ir.start_check(s, cl, hw, float(x))
                    if cx["straight"] and cx["level"]:
                        start["plain_alternative"] = {**at(x), "check": _check_json(cx)}
                        break
    out.update(
        {
            "stats": {k: v for k, v in props.items() if not isinstance(v, list) or k == "elevation_m"},
            "structures": props.get("structures", []),
            "line": {
                "lon": np.round(lon, 7).tolist(),
                "lat": np.round(lat, 7).tolist(),
                "m": np.round(s, 1).tolist(),
                "z": np.round(cl[:, 2], 1).tolist(),
                "width": np.round(2 * hw, 2).tolist(),
                "grade": np.round(grade, 4).tolist(),
                "low": [int(v) for v in props.get("low_confidence", np.zeros(n))],
            },
            "timing": timing,
            "start": start,
        }
    )
    return out


def _check_json(c: dict) -> dict:
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
