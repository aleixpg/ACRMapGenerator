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
from pathlib import Path

import numpy as np
from pyproj import Transformer

from . import pipeline
from .core import manifest
from .core.stage import load_stage

PROGRESS = re.compile(r"(\d+)\s*/\s*(\d+)\s*$")  # "  40/120", "  tile 3/8": the steps' download progress
GRADE_BASE = 20.0  # m over which the grade is measured
SUGGEST_M = 1.5  # m: the LiDAR suggestion differs from the line by more than this: offered as a stretch
SUGGEST_PAD = 10.0  # m of the line kept at both ends of an offered stretch (it joins the line there)
CHECK_OFF_M = 4.0  # m from the OSM road: a stretch worth checking when the point cloud shows no road there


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
        targets: list[str] | None = None,
    ):
        self.stage_ids = list(stage_ids)
        self.force = force
        self.targets = targets  # the steps to bring up to date (with what they need); None: all (a build)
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
                "fetch": self.targets is not None,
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
                    res = pipeline.build(sid, targets=self.targets, force=self.force, on_event=self._event)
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
    feats = json.loads(path.read_text(encoding="utf-8"))["features"]
    feat = feats[0]
    sug_feat = next((f for f in feats[1:] if f["properties"].get("role") == "lidar_suggestion"), None)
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
    # the stretches worth checking against the imagery

    def arr(key, default=0):
        return np.array(props.get(key, np.full(n, default)), dtype=float)

    offset, low_c, seen, trees = (
        np.abs(arr("offset_m")),
        arr("low_confidence") > 0,
        arr("road_seen") > 0,
        arr("under_trees") > 0,
    )

    def runs(mask, min_len):
        out_, i = [], 0
        while i < n:
            if mask[i]:
                j = i
                while j < n and mask[j]:
                    j += 1
                if s[j - 1] - s[i] >= min_len:
                    out_.append((i, j - 1))
                i = j
            else:
                i += 1
        return out_

    checks = []
    for kind, mask, min_len, text in (
        (
            "off",
            (offset > CHECK_OFF_M) & ~seen,
            20.0,
            "the terrain suggests the road {max:.0f} m to the side",
        ),
        ("low", low_c, 30.0, "no clear road bed under the line"),
        ("trees", trees, 100.0, "under trees: check the line against the terrain"),
    ):
        for i, j in runs(mask, min_len):
            checks.append(
                {
                    "kind": kind,
                    "from_m": round(float(s[i]), 1),
                    "to_m": round(float(s[j]), 1),
                    "text": text.format(max=float(offset[i : j + 1].max())),
                    "coords": [[round(float(lon[k]), 7), round(float(lat[k]), 7)] for k in range(i, j + 1, 2)],
                }
            )
    checks.sort(key=lambda c: c["from_m"])

    # the LiDAR suggestion: the road bed the terrain search finds (advice only), and the stretches where it differs
    suggestion, suggested = None, []
    if sug_feat is not None:
        from scipy.spatial import cKDTree

        sug = np.array(sug_feat["geometry"]["coordinates"], dtype=float)[:, :2]
        slon, slat = inv.transform(sug[:, 0], sug[:, 1])
        suggestion = {"lon": np.round(slon, 7).tolist(), "lat": np.round(slat, 7).tolist()}
        ss = np.r_[0, np.cumsum(np.hypot(*np.diff(sug, axis=0).T))]
        dense = np.arange(0, ss[-1], 0.5)
        sd = np.column_stack([np.interp(dense, ss, sug[:, 0]), np.interp(dense, ss, sug[:, 1])])
        d, k = cKDTree(sd).query(cl[:, :2])
        for i, j in runs(d > SUGGEST_M, 20.0):
            a = max(0, int(np.searchsorted(s, s[i] - SUGGEST_PAD)))
            b = min(n - 1, int(np.searchsorted(s, s[j] + SUGGEST_PAD)))
            ka, kb = int(k[i]), int(k[j])
            mid = sd[min(ka, kb) : max(ka, kb) + 1 : 4]
            pts = np.vstack([cl[a, :2], mid if ka <= kb else mid[::-1], cl[b, :2]])
            pts = _thin(pts, 0.25)
            plon, plat = inv.transform(pts[:, 0], pts[:, 1])
            suggested.append(
                {
                    "from_m": round(float(s[i]), 1),
                    "to_m": round(float(s[j]), 1),
                    "max_m": round(float(d[i : j + 1].max()), 1),
                    "points": [[round(float(x), 7), round(float(y), 7)] for x, y in zip(plon, plat)],
                }
            )

    # junctions: the side roads that leave the route (OSM, first metres), to see and check on the map
    junctions = []
    jpath = manifest.layer_path(st.area, "junctions")
    if jpath is not None and jpath.exists():
        for f in json.loads(jpath.read_text(encoding="utf-8"))["features"]:
            a = np.array(f["geometry"]["coordinates"], dtype=float)
            jlon, jlat = inv.transform(a[:, 0], a[:, 1])
            junctions.append({**f["properties"], "lon": np.round(jlon, 7).tolist(), "lat": np.round(jlat, 7).tolist()})

    # what the game gets: the Stage IR, if it was made from this centre line
    steps = {r["step"]: r for r in out["status"]}
    ir_paths = [q for q in _ir_paths(st) if q.exists()]
    ir_time = max((q.stat().st_mtime for q in ir_paths), default=None)
    out.update(
        {
            "centreline_time": path.stat().st_mtime,
            "ir_time": ir_time,
            # made from this centre line: the Stage IR step is built from the centre line's record (fingerprints)
            "ir_current": bool(ir_paths) and steps.get("stage_ir", {}).get("state") == "ok",
            "checks": checks,
            "suggestion": suggestion,
            "suggested": suggested,
            "junctions": junctions,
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
                "seen": [int(v) for v in props.get("road_seen", np.zeros(n))],
                "trees": [int(v) for v in props.get("under_trees", np.zeros(n))],
            },
            "timing": timing,
            "start": start,
        }
    )
    return out


def _check_json(c: dict) -> dict:
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}


class _Viewer:
    """The map's and 3D view's images in <stage>/build/viewer/, each remade when what it was made from changed: the
    build step's record in the manifest (fingerprint and when it was built), kept in viewer/manifest.json. Not file
    times, so a copied or moved project keeps its images."""

    _lock = threading.Lock()

    def __init__(self, st, step: str, extra: str = ""):
        self.dir = st.area.data_dir / "viewer"
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = manifest.load(st.area).get("steps", {}).get(step) or {}
        self.key = f"{step}:{rec.get('fingerprint')}:{rec.get('built_at')}{extra}"
        self._path = self.dir / "manifest.json"
        try:
            self._made = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
        except ValueError:
            self._made = {}
        self._changed = False

    def current(self, png: Path, src: Path | None = None) -> bool:
        """Is png there and made from what is built now? An image from before these records (0.2.0) counts as made
        from it when it is newer than its source, once."""
        if not png.exists():
            return False
        made = self._made.get(png.name)
        if made is None and src is not None and src.exists() and png.stat().st_mtime >= src.stat().st_mtime:
            self.made(png)
            return True
        return made == self.key

    def made(self, png: Path) -> None:
        self._made[png.name] = self.key
        self._changed = True

    def save(self) -> None:
        if not self._changed:
            return
        from .core.files import write_atomic

        with self._lock:  # views of one stage are made from several threads
            try:
                on_disk = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
            except ValueError:
                on_disk = {}
            write_atomic(self._path, json.dumps({**on_disk, **self._made}, indent=1, sort_keys=True))


def _ir_paths(st) -> list[Path]:
    irc = st.config.export.stage_ir
    if irc is None:
        return []
    from .core.stage import ir_dir

    return [ir_dir(st, irc.variant_id(v)) / "stage.json" for v in irc.variants]


def ir_view(stage_id: str, variant: str | None = None) -> dict:
    """The Stage IR the build made, for the map: the road edges from the gates, the timing gates, the end trigger
    box, surface stretches, steep gate steps, bridged spans and the pacenote calls (lon, lat), and a summary."""
    st = load_stage(stage_id)
    paths = [p for p in _ir_paths(st) if p.exists()]
    out: dict = {"stage_id": stage_id, "variants": [p.parent.name for p in paths], "exists": bool(paths)}
    if not paths:
        return out
    path = next((p for p in paths if p.parent.name == variant), paths[0])
    j = json.loads(path.read_text(encoding="utf-8"))
    o = j["coordinates"]["origin"]
    inv = Transformer.from_crs(o["crs"], "EPSG:4326", always_xy=True)

    def lonlat(pts) -> list[list[float]]:
        a = np.asarray(pts, dtype=float).reshape(-1, 3)
        lon, lat = inv.transform(o["easting"] + a[:, 0], o["northing"] - a[:, 2])
        return np.column_stack([np.round(lon, 7), np.round(lat, 7)]).tolist()

    gates = j["gates"]
    gd = np.array([g["distance"] for g in gates])
    left = lonlat([g["left"] for g in gates])
    right = lonlat([g["right"] for g in gates])
    mid = lonlat([g["crossing"] for g in gates])
    start_d = next((t["distance"] for t in j["timing"] if t["type"] == "start"), 0.0)

    def along(a: float, b: float) -> list[list[float]]:
        k = np.nonzero((gd >= a - 1e-6) & (gd <= b + 1e-6))[0]
        return [mid[i] for i in k]

    def point(d: float) -> list[float]:
        i = int(np.clip(np.searchsorted(gd, d), 0, len(gd) - 1))
        return mid[i]

    # steep gate steps, joined into stretches (gate steps are ~10 m)
    steep = []
    for x in j.get("validation", {}).get("steep_gate_steps", []):
        if steep and x["distance"] - steep[-1]["to"] <= 15.0:
            steep[-1]["to"] = x["distance"]
            steep[-1]["max_grade"] = max(steep[-1]["max_grade"], x["grade"])
        else:
            steep.append({"from": x["distance"] - 10.0, "to": x["distance"], "max_grade": x["grade"]})
    for x in steep:
        x["coords"] = along(x["from"], x["to"])

    # pacenote calls: the tokens of one call read together ("4R DC 110"), as the game shows them
    from .export.pacenotes import call_label

    calls: dict[int, dict] = {}
    for t in j.get("pacenotes", {}).get("tokens", []):
        c = calls.setdefault(
            t["call"], {"call": t["call"], "gate_distance": t["gate_distance"], "words": [], "kinds": []}
        )
        c["words"].append(call_label(t))
        c["kinds"].append(t["kind"])
    for c in calls.values():
        c["text"] = " ".join(c.pop("words"))
        c["km"] = round((c["gate_distance"] - start_d) / 1000, 3) + 0.0  # no -0.0
        c["at"] = point(c["gate_distance"])

    triggers = []
    for t in j.get("triggers", []):
        p, f = np.asarray(t["position"], float), np.asarray(t["forward"], float)
        w, _, length = t["size_whl"]
        side = np.array([-f[2], 0.0, f[0]])  # horizontal, square to forward
        corners = [p + f * (length / 2) * a + side * (w / 2) * b for a, b in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        triggers.append(
            {
                "name": t["name"],
                "type": t["type"],
                "polygon": lonlat(corners),
                **{k: t[k] for k in ("distance", "distance_from_finish") if k in t},
            }
        )

    val = j.get("validation", {})
    out.update(
        {
            "variant": path.parent.name,
            "path": str(path),
            "built_at": path.stat().st_mtime,
            "summary": {
                "name": j.get("name"),
                "length_m": j.get("length_m"),
                "total_distance_m": j.get("total_distance_m"),
                "track_type": j.get("track_type"),
                "gates": len(gates),
                "gate_spacing_m": j.get("respawn", {}).get("median_gate_spacing_m"),
                "surface_mix": j.get("surface_mix", {}),
                "max_grade": val.get("max_grade"),
                "steep_steps": len(val.get("steep_gate_steps", [])),
                "collision_triangles": j.get("collision", {}).get("triangles"),
                "ground_tiles": j.get("ground_bake", {}).get("tiles"),
                "calls": len(calls),
            },
            "edges": {"left": left, "right": right},
            "gates": [[left[i], right[i], round(float(gd[i]), 1)] for i in range(len(gates))],
            "timing": [
                {
                    "type": t["type"],
                    "split_id": t.get("split_id"),
                    "km": round(t.get("distance_from_start", 0.0) / 1000, 3),
                    "line": lonlat([t["left"], t["right"]]),
                }
                for t in j["timing"]
            ],
            "triggers": triggers,
            "surfaces": [
                {
                    **{k: s[k] for k in ("surface", "code")},
                    "look": s.get("look"),  # the stretch's look (None: its kind's own, or an IR from before)
                    "from_km": round(s["from_start_m"] / 1000, 3),
                    "to_km": round(s["to_start_m"] / 1000, 3),
                    "coords": along(s["from"], s["to"]),
                }
                for s in j.get("surface_segments", [])
            ],
            "steep": steep,
            "structures": [{**s, "coords": along(s["from_m"], s["to_m"])} for s in j.get("structures", [])],
            "calls": sorted(calls.values(), key=lambda c: c["call"]),
        }
    )
    return out


GROUND_PX = 8192  # the 3D view's ground texture, longer side

TREE_TEMPLATE = "acrmg_tree"  # the IR's scenery templates: trees, and the buildings (game houses, boxes, façades)
BUILDING_TEMPLATES = ("acrmg_house", "acrmg_building")


def ir_scenery(ir: dict, scenery_dir: Path) -> dict:
    """The trees and buildings a Stage IR places, as simple shapes for the 3D view, in IR coordinates: trees
    [[x, y, z, height, crown_r, conifer]] (y the ground under it), buildings [[x, y, z, length, width, angle, height]]
    (y its base, angle about y: the length along (cos, 0, -sin)). Both as the IR has them: a tree of the build's
    scenery/trees.json at an IR tree's place (the IR has the game's mesh, not the tree's measured height); a building
    piece from its IR instance (cut back from the road, split when long): a box's size is its scale, a game house's its
    mesh's extents (game_assets.HOUSES) times its scale. Trees only with the build's scenery."""
    from .export.game_assets import HOUSES
    from .export.scenery import house_template

    o = ir["coordinates"]["origin"]
    e0, n0 = o["easting"], o["northing"]
    inst = ir.get("objects", {}).get("instances", [])
    out_t = []
    try:
        trees = json.loads((scenery_dir / "trees.json").read_text(encoding="utf-8"))["trees"]
    except (OSError, ValueError, KeyError):
        trees = []
    if trees:
        placed = {
            (round(i["transform"]["position"][0], 1), round(i["transform"]["position"][2], 1)): (
                i["transform"]["position"][1]
            )
            for i in inst
            if i["template"].startswith(TREE_TEMPLATE)
        }
        for t in trees:
            x, z = round(t["x"] - e0, 1), round(n0 - t["y"], 1)
            if (x, z) in placed:
                out_t.append([x, round(placed[x, z], 2), z, t["height"], t["crown_r"], t["kind"] == "conifer"])
    houses = {house_template(n): v for n, v in HOUSES.items()}
    out_b = []
    for i in inst:
        tpl = i["template"]
        if not tpl.startswith(BUILDING_TEMPLATES):
            continue
        tr = i["transform"]
        (x, y, z), (sx, sy, sz), q = tr["position"], tr["scale"], tr["rotation"]
        if tpl in houses:  # the game's house: its extents, as the IR's preview box of it
            _, ex, ey, _z0, top, *_ = houses[tpl]
            length, width, height = ex * sx, ey * sz, top * sy
        else:  # a box (or one with façades): the unit box scaled
            length, width, height = sx, sz, sy
        angle = 2 * float(np.arctan2(q[1], q[3]))  # a turn about y (export.scenery._yaw_quat)
        out_b.append([x, y, z, round(length, 2), round(width, 2), round(angle, 5), round(height, 2)])
    return {"trees": out_t, "buildings": out_b}


def ir_roadside(ir: dict) -> dict | None:
    """What stands beside the road in a Stage IR (guardrails, parapets, walls, rockfaces, fences, barriers), for the 3D
    view: the preview meshes' file (render/objects.glb, a node per template) and per template its pieces as
    [x, y, z, qx, qy, qz, qw, sx, sy, sz] (IR coordinates). None when the IR places none."""
    from .export import roadside as rs

    kinds = (rs.GUARD_TEMPLATE, rs.WALL_TEMPLATE, rs.PARAPET_TEMPLATE, rs.ROCK_TEMPLATE, rs.LINE_TEMPLATE)
    obj = ir.get("objects") or {}
    pieces: dict[str, list] = {}
    for i in obj.get("instances", []):
        if not i["template"].startswith(kinds):
            continue
        tr = i["transform"]
        sc = tr.get("scale") or [1.0, 1.0, 1.0]
        pieces.setdefault(i["template"], []).append(
            [round(float(v), 4) for v in (*tr["position"], *tr["rotation"], *sc)]
        )
    file = (obj.get("render") or {}).get("file")
    return {"file": file, "pieces": pieces} if pieces and file else None


def ir_scene(stage_id: str, variant: str | None = None) -> dict:
    """What the 3D view loads for a Stage IR: its folder and files (collision.glb, render/vista.glb), one aerial
    texture for the ground (made from the imagery tiles and kept in <stage>/build/viewer/), and the centre line,
    gates, timing and steep stretches in IR coordinates (x east, y up, z south, metres from the origin)."""
    st = load_stage(stage_id)
    paths = [p for p in _ir_paths(st) if p.exists()]
    if not paths:
        return {"stage_id": stage_id, "exists": False}
    path = next((p for p in paths if p.parent.name == variant), paths[0])
    j = json.loads(path.read_text(encoding="utf-8"))
    ir_dir = path.parent
    b = j["collision"]["bounds"]
    o = j["coordinates"]["origin"]
    # the ground texture covers the collision mesh: easting / northing of its corners
    area = [
        o["easting"] + b["min"][0],
        o["northing"] - b["max"][2],
        o["easting"] + b["max"][0],
        o["northing"] - b["min"][2],
    ]
    out = st.area.data_dir / "viewer" / f"{ir_dir.name}_ground.jpg"
    ground = _ground_texture(st, area, out, path)
    return {
        "stage_id": stage_id,
        "exists": True,
        "variant": ir_dir.name,
        "dir": str(ir_dir),
        "origin": {"crs": o["crs"], "easting": o["easting"], "northing": o["northing"]},
        "collision": "collision.glb",
        "vista": next((r["file"] for r in j.get("render", []) if r.get("kind") == "vista"), None),
        "ground": {"path": str(ground), "bounds_xz": [b["min"][0], b["min"][2], b["max"][0], b["max"][2]]}
        if ground
        else None,
        "centreline": j["centreline"],
        "gates": [[g["left"], g["right"], g["distance"]] for g in j["gates"]],
        "timing": [
            {"type": t["type"], "split_id": t.get("split_id"), "left": t["left"], "right": t["right"]}
            for t in j["timing"]
        ],
        "steep": [x["distance"] for x in j.get("validation", {}).get("steep_gate_steps", [])],
        "length_m": j.get("length_m"),
        "name": j.get("name"),
        "scenery": ir_scenery(j, st.area.data_dir / "scenery"),
        "roadside": ir_roadside(j),
    }


def _ground_texture(st, area: list[float], out: Path, ir_json: Path) -> Path | None:
    """One north-up JPEG of the imagery tiles over area (E0, N0, E1, N1): the coarse tier first, then the sharp
    tiles along the road. Remade when the Stage IR was built again."""
    from PIL import Image

    index = manifest.layer_path(st.area, "imagery")
    if index is None or not index.exists():
        return None
    viewer = _Viewer(st, "stage_ir")
    if viewer.current(out, ir_json):
        viewer.save()
        return out
    idx = json.loads(index.read_text(encoding="utf-8"))
    e0, n0, e1, n1 = area
    scale = GROUND_PX / max(e1 - e0, n1 - n0)  # px per metre
    img = Image.new("RGB", (round((e1 - e0) * scale), round((n1 - n0) * scale)), (96, 110, 80))
    order = {t["name"]: k for k, t in enumerate(idx["tiers"])}
    for t in sorted(idx["tiles"], key=lambda t: -order.get(t["tier"], 0)):  # the coarse tier (listed last) first
        te0, tn0, te1, tn1 = t["bounds"]
        # only the part of the tile over the area: a Sentinel-2 tile is 20 km across, scaled whole to the texture's
        # metres it would be tens of thousands of pixels wide (gigabytes)
        ce0, cn0, ce1, cn1 = max(te0, e0), max(tn0, n0), min(te1, e1), min(tn1, n1)
        x0, y0 = round((ce0 - e0) * scale), round((n1 - cn1) * scale)
        x1, y1 = round((ce1 - e0) * scale), round((n1 - cn0) * scale)
        if x1 - x0 < 1 or y1 - y0 < 1:
            continue
        with Image.open(index.parent / t["file"]) as tile:
            px_m = tile.width / (te1 - te0)  # tile pixels per metre
            box = ((ce0 - te0) * px_m, (tn1 - cn1) * px_m, (ce1 - te0) * px_m, (tn1 - cn0) * px_m)
            part = tile.convert("RGB").resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR, box=box)
            img.paste(part, (x0, y0))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=85)
    viewer.made(out)
    viewer.save()
    return out


def _overlay(
    png: Path, make: Callable[[], np.ndarray] | None, origin: tuple[float, float], res: float, crs: str
) -> dict:
    """A map overlay tile: png (made by make(): RGBA, north at the top, on the stage's grid from origin (x0, y1, its
    top-left corner) at res m) warped to EPSG:3857, the map's own, so the picture lies where it is whatever its grid's
    turn against north (the British grid in Wales: about 1.3°; Lambert-93 near 3° E: none). make None: png is there
    already; its corners are read beside it (.json). Returns {"path", "south_west", "north_east"} ([lat, lon])."""
    from PIL import Image
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    corners = png.with_suffix(".json")
    if make is None and corners.exists():
        return {"path": str(png), **json.loads(corners.read_text(encoding="utf-8"))}
    rgba = make()
    h, w = rgba.shape[:2]
    src_t = from_origin(origin[0], origin[1], res, res)
    left, top = origin
    dst_t, dw, dh = calculate_default_transform(crs, "EPSG:3857", w, h, left, top - h * res, left + w * res, top)
    out = np.zeros((4, dh, dw), np.uint8)
    for b in range(4):  # colours smoothly, transparency as it is
        method = Resampling.bilinear if b < 3 else Resampling.nearest
        reproject(rgba[..., b], out[b], src_transform=src_t, src_crs=crs, dst_transform=dst_t, dst_crs="EPSG:3857",
                  resampling=method)  # fmt: skip
    Image.fromarray(np.moveaxis(out, 0, -1), "RGBA").save(png)
    inv = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    lon0, lat0 = inv.transform(dst_t.c, dst_t.f + dh * dst_t.e)
    lon1, lat1 = inv.transform(dst_t.c + dw * dst_t.a, dst_t.f)
    c = {"south_west": [lat0, lon0], "north_east": [lat1, lon1]}
    corners.write_text(json.dumps(c), encoding="utf-8")
    return {"path": str(png), **c}


def pointcloud_view(stage_id: str) -> dict:
    """The point cloud's ground intensity for the map: one grey PNG per tile (made once into <stage>/build/viewer/),
    with its corners in lon/lat, and how much was read. A cell with no ground point (under trees: few reach the
    ground) takes the mean of its GAP_BLOCK x GAP_BLOCK block, half transparent; transparent where that is empty too."""

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "pointcloud")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    lo, hi = meta.get("intensity_p5_p95") or (0.0, 1.0)
    viewer = _Viewer(st, "pointcloud")
    out_dir = viewer.dir
    tiles = []
    for s in meta.get("sheets", []):  # whole files a provider downloaded (Estonia): under the road's tiles
        src = index.parent / s["file"]
        if not src.exists():
            continue
        png = out_dir / f"pcs_{src.stem}.png"

        def make_sheet(src=src):
            import rasterio

            with rasterio.open(src) as r:
                v = r.read(1)
            filled = _block_fill(v, GAP_BLOCK)
            g = np.clip((filled - lo) / max(hi - lo, 1e-6), 0, 1)
            rgba = np.zeros((*v.shape, 4), np.uint8)
            rgba[..., :3] = (np.nan_to_num(g) * 255).astype(np.uint8)[..., None]
            rgba[..., 3] = np.where(np.isfinite(v), 255, np.where(np.isfinite(filled), 150, 0))  # as the road's own
            return rgba

        fresh = viewer.current(png, src)
        tiles.append(_overlay(png, None if fresh else make_sheet, (s["x0"], s["y1"]), float(s["res"]), st.area.crs))
        if not fresh:
            viewer.made(png)
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = index.parent / t["file"]
        if not src.exists():
            continue
        old = "old_" if t["file"].startswith("old_") else ""
        png = out_dir / f"pc3_{old}{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection

        def make(src=src):
            import rasterio

            with rasterio.open(src) as r:
                v = r.read(1)
            filled = _block_fill(v, GAP_BLOCK)
            g = np.clip((filled - lo) / max(hi - lo, 1e-6), 0, 1)
            rgba = np.zeros((*v.shape, 4), np.uint8)
            rgba[..., :3] = (np.nan_to_num(g) * 255).astype(np.uint8)[..., None]
            rgba[..., 3] = np.where(np.isfinite(v), 255, np.where(np.isfinite(filled), 150, 0))
            return rgba

        fresh = viewer.current(png, src)
        x0, y1 = t["ix"] * meta["tile_m"], (t["iy"] + 1) * meta["tile_m"]
        tiles.append(_overlay(png, None if fresh else make, (x0, y1), float(meta["res"]), st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "stats": {
            k: meta.get(k)
            for k in ("route_km", "open_km", "ground_points", "tiles", "requests", "bytes", "band_m", "res")
        },
    }


GAP_BLOCK = 4  # cells (2 m at 0.5 m): the block whose mean fills an empty cell in the point cloud view


def _block_fill(v: np.ndarray, k: int) -> np.ndarray:
    """v with each NaN cell set to the mean of the finite cells in its k x k block (NaN where there are none)."""
    h, w = v.shape
    hp, wp = -(-h // k) * k, -(-w // k) * k
    p = np.full((hp, wp), np.nan, np.float32)
    p[:h, :w] = v
    b = p.reshape(hp // k, k, wp // k, k)
    ok = np.isfinite(b)
    n = ok.sum(axis=(1, 3))
    mean = np.where(n > 0, np.where(ok, b, 0).sum(axis=(1, 3)) / np.maximum(n, 1), np.nan)
    m = np.repeat(np.repeat(mean, k, axis=0), k, axis=1)[:h, :w]
    return np.where(np.isfinite(v), v, m).astype(np.float32)


def pacenote_view(stage_id: str) -> dict:
    """The co-driver's calls for the map (the app's Pacenotes step): computed from the line the build uses, as the Stage IR
    export does, with the stage file's edits. Each corner with its span (lon, lat), its middle point and the point
    where it is read; the edits themselves (the deleted calls show there)."""
    from .core.pacenote_words import (
        CHANGES,
        CUTS,
        GRADE_ORDER,
        GRADES,
        LENGTHS,
        PACENOTE_WORDS,
        PLUS_MINUS,
        PRE_WORDS,
        SPECIAL_GRADES,
        modifier_words,
    )
    from .core.placement import PlacementError, place_timing
    from .core.stage import PacenoteEdit
    from .export import stage_ir as ir
    from .export.pacenotes import make_pacenotes

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False}
    draft = pacenote_draft(stage_id)  # the edits not saved yet, when there are
    in_use = [PacenoteEdit.model_validate(e) for e in draft] if draft is not None else st.config.pacenotes.edits
    feat = json.loads(path.read_text(encoding="utf-8"))["features"][0]
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))]
    hw = np.array(feat["properties"].get("half_width_m", np.full(n, 3.0)), dtype=float)
    try:
        plan = place_timing(st, cl[:, :2], s)
    except PlacementError as e:
        return {"stage_id": stage_id, "built": True, "error": str(e)}
    requested = plan.start if plan.start is not None else 0.0
    start, _ = ir.place_start(s, cl, hw, requested, plan.start is not None)
    if plan.finish is not None:
        finish = plan.finish
    else:
        finish = float(s[-1]) - ir.RUN_OUT if s[-1] - ir.RUN_OUT > requested + ir.RUN_OUT else float(s[-1])
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    edits = []
    for k, e in enumerate(in_use):
        x, y = fwd.transform(*e.at)
        edits.append({**e.model_dump(exclude={"at"}), "xy": (float(x), float(y)), "index": k})
    pn = make_pacenotes(cl[:, :2], s, start, finish, 0.0, edits=edits)

    def ll(m) -> list[float]:
        m = np.atleast_1d(np.asarray(m, dtype=float))
        lon, lat = inv.transform(np.interp(m, s, cl[:, 0]), np.interp(m, s, cl[:, 1]))
        return [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lon, lat)]

    # the same places in the Stage IR's frame (x east, z south, metres from its origin), for the 3D drive
    origin = _ir_origin(st)

    def xz(m) -> list[list[float]]:
        if origin is None:
            return []
        m = np.atleast_1d(np.asarray(m, dtype=float))
        x = np.interp(m, s, cl[:, 0]) - origin[0]
        z = -(np.interp(m, s, cl[:, 1]) - origin[1])
        return [[round(float(a), 2), round(float(b), 2)] for a, b in zip(x, z)]

    from .export.pacenotes import link_words

    link_words(pn["tokens"])  # "into" / "and" between the corners of a call, as the builder says them
    calls = []
    for tok in pn["tokens"]:
        c = {k: v for k, v in tok.items() if k not in ("corner_start_gate", "corner_end_gate")}
        c["read"] = ll(tok["gate_distance"])[0]
        c["read_xz"] = (xz(tok["gate_distance"]) or [None])[0]
        if tok["kind"] in ("corner", "note"):  # a note: words alone, at its place
            a, b = start + tok["corner_start_m"], start + tok["corner_end_m"]
            span = np.linspace(a, b, max(2, int((b - a) / 2) + 1))
            c["coords"] = ll(span)
            c["coords_xz"] = xz(span)
            c["s0_m"], c["s1_m"] = round(a, 1), round(b, 1)  # along the line (as gate_distance): the 3D drive's hint
            c["mid"] = ll((a + b) / 2)[0]
            c["at_m"] = round((a + b) / 2, 1)
        else:
            c["at_m"] = round(float(tok["gate_distance"]), 1)
        calls.append(c)
    # the surface along the road (route.surface and its changes, as the build uses them): one tag where each starts
    surfaces = [
        {"from_m": round(r["from_m"], 1), "surface": r["surface"], "at": ll(r["from_m"])[0]}
        for r in st.surface_runs(0.0, float(s[-1]), cl[:, :2], s)
    ]
    along = np.arange(0, s[-1], 4.0)
    return {
        "stage_id": stage_id,
        "built": True,
        "line": ll(along),
        "line_xz": xz(along),  # empty without a Stage IR
        # the timeline under the map: heights of those points (m) and where the stage starts and ends on it (m)
        "line_z": [round(float(z), 1) for z in np.interp(along, s, cl[:, 2])],
        "start_m": round(float(start), 1),
        "finish_m": round(float(finish), 1),
        "start": ll(start)[0],
        "finish": ll(finish)[0],
        # the stop zone's place (the stage file's stop placemark), where the car stops after the finish; None: none
        "stop_m": round(float(plan.stop), 1) if plan.stop is not None else None,
        "stop": ll(plan.stop)[0] if plan.stop is not None else None,
        "calls": calls,
        "edits": [{**e.model_dump(), "index": k} for k, e in enumerate(in_use)],
        "words": PACENOTE_WORDS,
        # the grades (value: [label, spoken, game token, has a side]), cuts and plus / minus, as the game has them
        "grades": GRADES,
        "special_grades": SPECIAL_GRADES,
        "grade_order": GRADE_ORDER,
        "pre_words": PRE_WORDS,
        # every corner modifier in the order said: value -> [label, spoken, game tokens]; and the shape choices
        "mods": {**modifier_words(), "late": ("Late", "late", ("Late",))},
        "lengths": LENGTHS,
        "changes": CHANGES,
        "cuts": CUTS,
        "plus_minus": PLUS_MINUS,
        "surfaces": surfaces,
        "based_on": (based := pacenote_based_on(stage_id)),  # the named version the edits in use come from
        # the edits shown differ from that version (Keep as version keeps them under a name)
        "changed": _changed_from_version(stage_id, based, in_use),
        "unsaved": draft is not None,  # changes not saved yet (the draft): Save puts them in use
    }


def _ir_origin(st) -> tuple[float, float] | None:
    """The first Stage IR's origin (easting, northing) in the stage's CRS, or None before one is built."""
    for p in _ir_paths(st):
        if p.exists():
            o = json.loads(p.read_text(encoding="utf-8"))["coordinates"]["origin"]
            return float(o["easting"]), float(o["northing"])
    return None


def pacenote_guess(stage_id: str, lonlat: tuple[float, float]) -> dict:
    """The bend of the line the build uses at a point: a new call's direction and grade (export/pacenotes.guess_corner)."""
    from .export.pacenotes import guess_corner

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {}
    cl = np.array(json.loads(path.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"], dtype=float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))]
    x, y = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True).transform(*lonlat)
    return guess_corner(cl[:, :2], s, (float(x), float(y)))


def _norm_edits(edits) -> list[dict]:
    from .core.stage import PacenoteEdit

    return [PacenoteEdit.model_validate(e).model_dump() for e in edits or []]


def pacenote_draft(stage_id: str) -> list[dict] | None:
    """The pacenote edits not saved yet (<stage>.pacenotes.~draft.json beside the stage file), or None."""
    from .core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return None if data is None else data.get("edits", [])


def pacenote_based_on(stage_id: str) -> str | None:
    """The named version the edits in use are (saved or loaded last), or None. A file written before versions were
    tracked says none: then the version with the same edits, if one has them."""
    from .core.stage import pacenotes_path, read_pacenote_edits, read_pacenotes_file

    try:
        data = read_pacenotes_file(pacenotes_path(stage_id))
    except ValueError:
        return None
    if data is None:
        return None
    if data.get("based_on"):
        return data["based_on"]
    mine = _norm_edits(data.get("edits"))
    for v in sorted(pacenote_versions(stage_id), key=lambda v: -v["modified"]):
        try:
            if _norm_edits(read_pacenote_edits(stage_id, v["name"])) == mine:
                return v["name"]
        except ValueError:
            continue
    return None


def _changed_from_version(stage_id: str, name: str | None, edits) -> bool:
    """Whether these edits differ from the named version's (no version: whether there are any)."""
    from .core.stage import read_pacenote_edits

    mine = _norm_edits([e.model_dump() if hasattr(e, "model_dump") else e for e in edits])
    if not name:
        return bool(mine)
    try:
        theirs = read_pacenote_edits(stage_id, name)
    except ValueError:
        return True
    return theirs is None or _norm_edits(theirs) != mine


def change_pacenote_edits(stage_id: str, edits: list[dict]) -> Path | None:
    """An edit in the app: into the edits not saved yet (the draft, <stage>.pacenotes.~draft.json), for the app's one
    Save (save_pacenote_drafts) to put in use. Back to the edits in use (Ctrl+Z): the draft goes, None."""
    from .core.stage import load_stage

    if _norm_edits(edits) == _norm_edits(load_stage(stage_id).config.pacenotes.edits):
        discard_pacenote_draft(stage_id)
        return None
    return set_pacenote_edits(stage_id, edits, draft=True)


def revert_pacenotes(stage_id: str) -> None:
    """Back to the named version the edits in use come from; a draft goes too. Raises without one (there is
    nothing to go back to: Ctrl+Z undoes a change)."""
    name = pacenote_based_on(stage_id)
    if not name:
        raise ValueError("no named version to go back to: Save as keeps one")
    load_pacenote_version(stage_id, name)


def discard_pacenote_draft(stage_id: str) -> None:
    """The edits not saved are dropped: the saved ones show again."""
    from .core.stage import pacenotes_draft_path

    pacenotes_draft_path(stage_id).unlink(missing_ok=True)


def save_pacenotes(stage_id: str, name: str) -> Path:
    """Save: the edits shown (the draft, else the ones in use) written as the named version
    <stage>.pacenotes.<name>.json (new, or over it) and put in use (<stage>.pacenotes.json, which the build
    reads); the draft goes."""
    from .core.stage import load_stage

    edits = pacenote_draft(stage_id)
    if edits is None:
        edits = [e.model_dump() for e in load_stage(stage_id).config.pacenotes.edits]
    out = set_pacenote_edits(stage_id, edits, name=name)
    set_pacenote_edits(stage_id, edits, based_on=name)
    discard_pacenote_draft(stage_id)
    return out


def set_pacenote_edits(
    stage_id: str, edits: list[dict], name: str | None = None, based_on: str | None = None, draft: bool = False
) -> Path:
    """Write the stage's pacenote edits (each {at: [lon, lat], severity?, direction?, cut?, plus_minus?, extras?, delete?,
    add?}) to <stage>.pacenotes.json beside its stage file, the ones in use (the next Stage IR export applies them;
    based_on names the version they are), or, with a name, to a named version, <stage>.pacenotes.<name>.json, or
    with draft, to the edits not saved yet (<stage>.pacenotes.~draft.json). Edits still in the stage file
    ([[pacenotes.edits]], the earlier place) move out of it."""
    from .core.files import write_atomic
    from .core.stage import PacenoteEdit, pacenotes_draft_path, pacenotes_path, parse_stage_file, stage_path
    from .process.route_import import replace_blocks

    checked = [PacenoteEdit.model_validate(e) for e in edits]
    if draft:
        based_on = pacenote_based_on(stage_id)
    rows = []
    for e in checked:
        d = {"at": [round(e.at[0], 7), round(e.at[1], 7)]}
        d.update({k: v for k, v in e.model_dump(exclude={"at"}).items() if v not in (None, False, [])})
        rows.append("    " + json.dumps(d, ensure_ascii=False))
    head = {
        "schema": "acrmg/pacenotes",
        "version": 1,
        "stage": stage_id,
        **({"name": name} if name else {}),
        **({"based_on": based_on} if based_on and not name else {}),
        **({"draft": True} if draft else {}),
        "note": "The co-driver's calls changed by hand (the app's Pacenotes step): the corner at each point.",
    }
    body = "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in head.items())
    edits_text = ("\n" + ",\n".join(rows) + "\n  ") if rows else ""
    text = "{\n" + body + '  "edits": [' + edits_text + "]\n}\n"
    out = pacenotes_draft_path(stage_id) if draft else pacenotes_path(stage_id, name)
    write_atomic(out, text)
    if name is None and not draft:  # the earlier place: [[pacenotes.edits]] in the stage file goes
        path = stage_path(stage_id)
        toml = path.read_text(encoding="utf-8")
        if "[[pacenotes." in toml:
            new = replace_blocks(toml, {"pacenotes": ""}).rstrip("\n") + "\n"
            parse_stage_file(new, path)
            write_atomic(path, new)
    return out


def pacenote_versions(stage_id: str) -> list[dict]:
    """The named versions of a stage's pacenote edits: [{name, edits (count), modified}]."""
    from .core.stage import stage_path

    out = []
    path = stage_path(stage_id)
    if path is None:
        return out
    prefix = f"{path.stem}.pacenotes."
    for f in sorted(path.parent.glob(f"{prefix}*.json")):
        name = f.name[len(prefix) : -len(".json")]
        if not name or name.startswith("~"):  # ~draft: the edits not saved yet
            continue
        try:
            n = len(json.loads(f.read_text(encoding="utf-8")).get("edits", []))
        except (OSError, ValueError):
            n = None
        out.append({"name": name, "edits": n, "modified": f.stat().st_mtime})
    return out


def load_pacenote_version(stage_id: str, name: str) -> Path:
    """Put a named version in use: its edits become the stage's (<stage>.pacenotes.json); the edits not saved
    (the draft) go."""
    from .core.stage import read_pacenote_edits

    edits = read_pacenote_edits(stage_id, name)
    if edits is None:
        raise FileNotFoundError(f"no pacenote version {name!r} for {stage_id}")
    out = set_pacenote_edits(stage_id, edits, based_on=name)
    discard_pacenote_draft(stage_id)
    return out


def save_pacenote_drafts(stage_ids: list[str]) -> list[str]:
    """The app's Save, for the pacenotes: each of these stages' edits not saved yet (a draft) put in use, still from
    the named version they come from (that version stays as kept: Keep as version writes one). Returns the stage
    ids."""
    from .core.stage import pacenotes_draft_path, stage_exists

    done = []
    for sid in stage_ids:
        if not stage_exists(sid) or not pacenotes_draft_path(sid).exists():
            continue
        set_pacenote_edits(sid, pacenote_draft(sid) or [], based_on=pacenote_based_on(sid))
        discard_pacenote_draft(sid)
        done.append(sid)
    return done


def unsaved_pacenotes() -> list[str]:
    """The stages with pacenote edits not saved (a draft)."""
    from .core.stage import stage_files

    return sorted(sid for sid, f in stage_files().items() if f.with_name(f"{f.stem}.pacenotes.~draft.json").exists())


def _shade(z: np.ndarray, res: float) -> np.ndarray:
    """Hillshade for seeing a road bed: light from the north-west and the north-east (so a cut shows whichever way
    the road runs), relief exaggerated 2x, 0..1."""
    dy, dx = np.gradient(z * 2.0, res)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    alt = np.radians(40.0)
    out = 0.0
    for az in (315.0, 45.0):
        out = out + np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(np.radians(az) - aspect)
    return np.clip(out / 2, 0, 1)


def terrain_view(stage_id: str) -> dict:
    """The 0.5 m LiDAR terrain along the route, shaded (trees and buildings removed: road cuts, banks and ditches
    show), one PNG per corridor tile made once into <stage>/build/viewer/, with its corners in lon/lat."""
    import rasterio

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "terrain_fine")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    viewer = _Viewer(st, "corridor")
    out_dir = viewer.dir
    tiles = []
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = index.parent / t["file"]
        if not src.exists():
            continue
        png = out_dir / f"hs3_{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection
        with rasterio.open(src) as r:
            b, res = r.bounds, abs(r.transform.a)

            def make(r=r):
                z = r.read(1).astype(np.float64)
                if r.nodata is not None:
                    z[z == r.nodata] = np.nan
                ok = np.isfinite(z)
                g = _shade(np.where(ok, z, np.nanmean(z) if ok.any() else 0.0), abs(r.transform.a))
                rgba = np.zeros((*z.shape, 4), np.uint8)
                rgba[..., :3] = (g * 255).astype(np.uint8)[..., None]
                rgba[..., 3] = np.where(ok, 255, 0)
                return rgba

            fresh = viewer.current(png, src)
            tiles.append(_overlay(png, None if fresh else make, (b.left, b.top), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "res": meta.get("res"),
        "buffer_m": meta.get("buffer_m"),
    }


CANOPY_SHOW_M = 0.5  # vegetation lower than this is not drawn (grass, crops)
CANOPY_FULL_M = 20.0  # the darkest green from this height on


def surface_view(stage_id: str) -> dict:
    """The road surface (process/surface.py) for the map: one PNG per tile, each road cell in its surface's colour (the
    route's colours), transparent elsewhere (made once into <stage>/build/viewer/), with its corners in lon/lat."""
    import rasterio

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "surface")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    from .preview import surface_color

    # a cell holds 1 + the index of its surface in meta["surfaces"] (0: not road); an index from before has no names
    names = meta.get("surfaces") or ["road"]
    lut = np.zeros((256, 4), np.uint8)
    for k, name in enumerate(names, start=1):
        hexc = surface_color(name) if name != "road" else "#ff8a3d"
        lut[k] = (int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16), 170)
    viewer = _Viewer(st, "surface")
    out_dir = viewer.dir
    tiles = []
    for t in meta["tiles"]:
        src = index.parent / t["file"]
        png = out_dir / f"sf3_{t['ix']}_{t['iy']}.png"  # sf3: by surface, warped to the map's projection

        def make(src=src):
            with rasterio.open(src) as r:
                return lut[r.read(1)]

        fresh = viewer.current(png, src if src.stat().st_mtime >= index.stat().st_mtime else index)
        x0, y1 = t["ix"] * meta["tile_m"], (t["iy"] + 1) * meta["tile_m"]
        with rasterio.open(src) as r:
            res = abs(r.transform.a)
        tiles.append(_overlay(png, None if fresh else make, (x0, y1), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "road_m2": meta.get("road_m2"),
        "surfaces": [{"surface": n, "color": surface_color(n) if n != "road" else "#ff8a3d"} for n in names],
    }


def canopy_colours(h: np.ndarray) -> np.ndarray:
    """RGBA for canopy heights (m): transparent below CANOPY_SHOW_M, light green for shrubs, darker green for taller
    trees (CANOPY_FULL_M and more darkest); trees over the road threshold (process/canopy.CANOPY_H) more opaque."""
    from .process.canopy import CANOPY_H

    t = np.clip((np.nan_to_num(h) - CANOPY_SHOW_M) / (CANOPY_FULL_M - CANOPY_SHOW_M), 0, 1)[..., None]
    low, high = np.array([186, 228, 150]), np.array([18, 92, 34])
    rgba = np.zeros((*h.shape, 4), np.uint8)
    rgba[..., :3] = (low + (high - low) * t).astype(np.uint8)
    show = np.isfinite(h) & (h >= CANOPY_SHOW_M)
    rgba[..., 3] = np.where(show, np.where(h >= CANOPY_H, 210, 120), 0)
    return rgba


def canopy_view(stage_id: str) -> dict:
    """The canopy height model along the route (vegetation height above the ground, IGN LiDAR HD MNH) for the map:
    one PNG per tile (made once into <stage>/build/viewer/), green by height, with its corners in lon/lat."""
    import rasterio

    from .process.canopy import CANOPY_H

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "canopy")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    viewer = _Viewer(st, "canopy")
    out_dir = viewer.dir
    tiles = []
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = index.parent / t["file"]
        if not src.exists():
            continue
        png = out_dir / f"cv3_{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection
        with rasterio.open(src) as r:
            b, res = r.bounds, abs(r.transform.a)

            def make(r=r):
                h = r.read(1).astype(np.float64)
                if r.nodata is not None:
                    h[h == r.nodata] = np.nan
                return canopy_colours(h)

            fresh = viewer.current(png, src)
            tiles.append(_overlay(png, None if fresh else make, (b.left, b.top), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "res": meta.get("res"),
        "buffer_m": meta.get("buffer_m"),
        "tree_m": CANOPY_H,
        "show_m": CANOPY_SHOW_M,
        "full_m": CANOPY_FULL_M,
    }


def _thin(pts: np.ndarray, tol: float) -> np.ndarray:
    """Douglas-Peucker: the points that keep the polyline within tol m."""
    if len(pts) < 3:
        return pts
    keep = np.zeros(len(pts), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ab = pts[b] - pts[a]
        n_ = np.hypot(*ab) or 1e-9
        d = np.abs(ab[0] * (pts[a + 1 : b, 1] - pts[a, 1]) - ab[1] * (pts[a + 1 : b, 0] - pts[a, 0])) / n_
        i = int(d.argmax())
        if d[i] > tol:
            keep[a + 1 + i] = True
            stack += [(a, a + 1 + i), (a + 1 + i, b)]
    return pts[keep]


def fetch_view(stage_id: str, line: list[tuple[float, float]], answers: dict | None = None) -> dict:
    """What the stage's data covers (the app's Fetch): `state` none (nothing fetched), update (a fetch step out of
    date, or the line now strays more than REACH_M from the line the data was fetched around) or current; `missing`:
    the stretches of the line ([[lon, lat], ...] each) farther than that from it, so not covered.

    `imagery_fallback`: where the imagery came from Sentinel-2 because its national server failed ({"failed",
    "made", "title", "res"}). Fetching it again is something to do only once that server answers again: `answers`
    (provider id -> True / False, what the app found); not known or False: the imagery is not counted to fetch."""
    from scipy.spatial import cKDTree

    from .core import stage as stage_mod

    never = [
        {"step": n, "state": "missing", "reason": "never fetched", "doc": pipeline.BY_NAME[n].doc}
        for n in pipeline.FETCH_STEPS
    ]
    whole = {
        "state": "none",
        "missing": [[list(c) for c in line]] if len(line) > 1 else [],
        "todo": [],
        "steps": never,
        "have": [],
    }
    if stage_mod.stage_path(stage_id) is None or len(line) < 2:
        return whole
    st = load_stage(stage_id)
    every = pipeline.status(st)
    have = [r["step"] for r in every if r["state"] in ("ok", "stale")]  # made once at least: its view can show
    none = [r["step"] for r in every if r["state"] == "n/a"]  # no provider here (e.g. canopy in a country without)
    steps = [r for r in every if r["step"] in pipeline.FETCH_STEPS and r["state"] != "n/a"]
    rows = {r["step"]: r["state"] for r in steps}
    reach = st.area.data_dir.joinpath(*stage_mod.REACH_FILE)
    if not reach.is_file() or all(v == "missing" for v in rows.values()):
        return {**whole, "todo": list(rows), "steps": steps, "have": have, "none": none}
    ref = np.array(json.loads(reach.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])[:, :2]
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    ll = np.asarray(line, dtype=float)
    xy = np.column_stack(fwd.transform(ll[:, 0], ll[:, 1]))

    def dense(a: np.ndarray, step: float) -> np.ndarray:
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
        t = np.union1d(s, np.arange(0, s[-1], step))
        return np.column_stack([np.interp(t, s, a[:, 0]), np.interp(t, s, a[:, 1])])

    pts = dense(xy, 2.0)
    off = cKDTree(dense(ref, 0.5)).query(pts)[0] > stage_mod.REACH_M
    missing, a = [], None
    for i, o in enumerate(np.r_[off, False]):
        if o and a is None:
            a = max(i - 1, 0)
        elif not o and a is not None:
            seg = pts[a : min(i + 1, len(pts))]
            lon, lat = inv.transform(seg[:, 0], seg[:, 1])
            missing.append([[round(float(x), 7), round(float(y), 7)] for x, y in zip(lon, lat)])
            a = None
    todo = [k for k, v in rows.items() if v != "ok"]
    fb = _imagery_fallback_view(st)
    if fb and "imagery" in todo:
        fb["answers"] = (answers or {}).get(fb["failed"])
        if not fb["answers"]:
            todo.remove("imagery")
    state = "update" if missing or todo else "current"
    out = {"state": state, "missing": missing, "todo": todo, "steps": steps, "have": have, "none": none}
    return {**out, "imagery_fallback": fb} if fb else out


def _imagery_fallback_view(st) -> dict | None:
    from .core import registry
    from .process.imagery import fallback

    fb = fallback(st.area)
    if fb is None:
        return None
    try:
        info = registry.get("imagery", fb["failed"]).info
    except KeyError:
        return None
    return {**fb, "title": info.title, "res": info.res}


def road_edges_view(stage_id: str) -> dict:
    """The road's edges for the map: each side as [lat, lon] points along the line, with where each comes from (0 the
    DTM, 1 the imagery, 2 drawn), and the stretches drawn by hand (core/road_edges.py). From the last Fetch."""
    from .core.road_edges import read_edges
    from .process.centreline import _normals, edges

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    drawn = [{k: [[c[1], c[0]] for c in v] if k != "side" else v for k, v in e.items()} for e in read_edges(st.path)]
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False, "drawn": drawn}
    feat = json.loads(path.read_text(encoding="utf-8"))["features"][0]
    props = feat["properties"]
    xy = np.array(feat["geometry"]["coordinates"], dtype=float)[:, :2]
    n = len(xy)
    left_m, right_m = edges(props, n)
    nrm = _normals(xy)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)

    def side(w: np.ndarray, sign: float) -> list[list[float]]:
        p = xy + nrm * (sign * w)[:, None]
        lon, lat = inv.transform(p[:, 0], p[:, 1])
        return [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lat, lon)]

    return {
        "stage_id": stage_id,
        "built": True,
        "left": side(left_m, 1.0),
        "right": side(right_m, -1.0),
        "left_source": props.get("left_source", [0] * n),
        "right_source": props.get("right_source", [0] * n),
        "drawn": drawn,
    }
