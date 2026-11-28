"""import-route: a stage's route, timing points and surface changes from a route file (GPX, KML, KMZ, GeoJSON).

1. The stage's line (line start = where the road begins, line end = after the stop) is matched to the OSM road
   graph: a cheapest path whose edges cost their length times 1 + (distance to the line / MATCH_SIGMA_M)^2,
   through anchors every ANCHOR_M along it.
2. The roads it uses (OSM `ref`) become `route.roads`.
3. Waypoints: the line start and end, plus the fewest OSM nodes the route step (process/route.py, same graph and
   costs) needs to reproduce the matched path exactly. They are checked by running that router.
4. The stage's placemarks are projected onto the route and checked: timing points -> [timing], surface changes
   -> route.surface and [[route.surfaces]].
5. [route] (with its waypoints and surfaces), [timing] and [source] are replaced in stages/<id>.toml; the
   reference length is kept. A new stage file is made from the template.

The line itself is never stored: only OSM road nodes and points on the OSM route end up in the stage file.
See docs/route-import.md.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

from ..core import registry
from ..core.area import DATA_DIR, Area
from ..core.placement import MAX_OFF_M, MIN_AFTER_STOP_M, MIN_RUN_UP_M, project
from ..core.stage import STAGE_ID, STAGES_DIR, TEMPLATE, RouteConfig, StageError, Timing, parse_stage
from ..core.trace import (
    SURFACE_WORDS,
    TIMING_WORDS,
    Mark,
    Trace,
    TraceError,
    pick_trace,
    read_trace,
    stage_labels,
    surface_hint,
)
from .route import SNAP_WARN_M, Node, RoadGraph, _dijkstra, _key

MATCH_SIGMA_M = 20.0  # edge cost grows with (distance to trace / sigma)^2
MATCH_MAX_OFF_M = 150.0  # edges further than this from a line trace are left out of the match
ANCHOR_M = 200.0  # the match passes through the road node nearest the trace every this many metres (forces loops)
DENSIFY_M = 5.0
MIN_ROAD_M = 100.0  # a ref is listed in route.roads when the route follows it for at least this long
TRACE_WARN_M = 50.0  # warn when the trace is further than this from the matched route
OFF_ROAD_M = 60.0  # a stretch of the line further than this from the matched route ...
OFF_ROAD_MIN_M = 100.0  # ... over at least this length is not on the road network: import-route stops
FETCH_MARGIN_M = 1000.0  # roads fetched around the trace (as the stage's terrain margin)
RUN_OUT_M = 150.0  # road needed after the finish when there is no stop


class RouteImportError(ValueError):
    pass


# --- geometry helpers ---


def _densify(xy: np.ndarray, step: float = DENSIFY_M) -> np.ndarray:
    out = [xy[:1]]
    for a, b in zip(xy[:-1], xy[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        t = np.arange(1, n + 1)[:, None] / n
        out.append(a + (b - a) * t)
    return np.concatenate(out)


def _cumlen(xy: np.ndarray) -> np.ndarray:
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))])


def default_crs(lon: float, lat: float) -> str:
    """Lambert-93 for France and Corsica (the IGN providers), otherwise the UTM zone."""
    if -5.5 <= lon <= 10.0 and 41.0 <= lat <= 51.5:
        return "EPSG:2154"
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


# --- matching ---


@dataclass
class Match:
    path: list[Node]
    trace_xy: np.ndarray  # the trace in the working CRS
    trace_to_route_max_m: float
    trace_to_route_p95_m: float
    anchor_snap_m: list[float]
    off_road: list[tuple[float, float, float]] = field(default_factory=list)  # (from_m, to_m, max_off_m) along the line


def _remove_backtracks(path: list[Node]) -> list[Node]:
    """Drop out-and-back spurs (A, B, A -> A), e.g. where an anchor snapped to a side road."""
    out: list[Node] = []
    for n in path:
        if out and out[-1] == n:
            continue
        if len(out) >= 2 and out[-2] == n:
            out.pop()
            continue
        out.append(n)
    return out


def match_trace(features: list[dict], trace_xy: np.ndarray, kind: str) -> Match:
    """Cheapest road path along a trace (kind "line") or through points in order (kind "points")."""
    base = RoadGraph(features, [])
    edges = {}
    for a, nbrs in base.adj.items():
        for b, _, length in nbrs:
            if (b, a) not in edges:
                edges[(a, b)] = length
    pairs = list(edges)
    if not pairs:
        raise RouteImportError("no roads in the fetched area")
    A = np.array([p[0] for p in pairs])
    B = np.array([p[1] for p in pairs])
    L = np.array([edges[p] for p in pairs])

    if kind == "line":
        dense = _densify(trace_xy)
        tree = cKDTree(dense)
        d = np.maximum.reduce([tree.query(A)[0], tree.query((A + B) / 2)[0], tree.query(B)[0]])
        cost = L * (1 + (d / MATCH_SIGMA_M) ** 2)
        keep = d <= MATCH_MAX_OFF_M
        s = _cumlen(dense)
        at = np.unique(np.concatenate([np.arange(0, s[-1], ANCHOR_M), [s[-1]]]))
        anchors = dense[np.searchsorted(s, at).clip(0, len(dense) - 1)]
    else:
        dense = trace_xy
        cost, keep = L, np.ones(len(L), dtype=bool)
        anchors = trace_xy

    adj: dict[Node, list[tuple[Node, float, float]]] = {}
    for (a, b), c, ln, k in zip(pairs, cost, L, keep):
        if k:
            adj.setdefault(a, []).append((b, float(c), float(ln)))
            adj.setdefault(b, []).append((a, float(c), float(ln)))
    if not adj:
        raise RouteImportError(f"no road within {MATCH_MAX_OFF_M:.0f} m of the trace")
    nodes = np.array(list(adj))
    ntree = cKDTree(nodes)
    snap_d, idx = ntree.query(anchors)
    anchor_nodes = [(float(nodes[i, 0]), float(nodes[i, 1])) for i in idx]

    path: list[Node] = [anchor_nodes[0]]
    for i, (a, b) in enumerate(zip(anchor_nodes, anchor_nodes[1:])):
        if a == b:
            continue
        try:
            path += _dijkstra(adj, a, b)[1:]
        except RuntimeError:
            raise RouteImportError(
                f"the roads near trace anchors {i + 1} and {i + 2} do not connect"
                f" (OSM gap, or a road missing from OSM within {MATCH_MAX_OFF_M:.0f} m of the trace)"
            ) from None
    path = _remove_backtracks(path)
    if len(path) < 2:
        raise RouteImportError("the trace matches a single road node; is it a loop or too short?")

    route_tree = cKDTree(_densify(np.array(path), 2.0))
    dd = route_tree.query(dense)[0]
    off_road = []
    if kind == "line":  # stretches of the line the matched route does not follow
        s_dense, far = _cumlen(dense), dd > OFF_ROAD_M
        i = 0
        while i < len(far):
            if not far[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(far) and far[j + 1]:
                j += 1
            if s_dense[j] - s_dense[i] >= OFF_ROAD_MIN_M:
                off_road.append((float(s_dense[i]), float(s_dense[j]), float(dd[i : j + 1].max())))
            i = j + 1
    snaps = [float(x) for x in snap_d]
    return Match(path, trace_xy, float(dd.max()), float(np.percentile(dd, 95)), snaps, off_road)


# --- roads and waypoints ---


def _edge_tags(features: list[dict]) -> dict[tuple[Node, Node], dict]:
    from .route import _key

    tags = {}
    for f in features:
        pts = [_key(*c[:2]) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            tags[(a, b)] = tags[(b, a)] = f["properties"]
    return tags


def _label(props: dict) -> str:
    return props.get("ref") or props.get("name") or props.get("highway") or "road"


def roads_along(path: list[Node], tags: dict) -> list[str]:
    """OSM refs the path follows for at least MIN_ROAD_M, in order of first use."""
    length: dict[str, float] = {}
    for a, b in zip(path, path[1:]):
        for r in (tags.get((a, b), {}).get("ref") or "").split(";"):
            r = r.strip()
            if r:
                length[r] = length.get(r, 0.0) + float(np.hypot(b[0] - a[0], b[1] - a[1]))
    return [r for r, m in length.items() if m >= MIN_ROAD_M]


def road_runs(path: list[Node], tags: dict) -> list[dict]:
    """Consecutive stretches on one road: [{road, from_km, to_km}]."""
    runs, pos = [], 0.0
    for a, b in zip(path, path[1:]):
        seg = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        lab = _label(tags.get((a, b), {}))
        if runs and runs[-1]["road"] == lab:
            runs[-1]["to_km"] = round((pos + seg) / 1000, 2)
        else:
            runs.append({"road": lab, "from_km": round(pos / 1000, 2), "to_km": round((pos + seg) / 1000, 2)})
        pos += seg
    return runs


def minimal_waypoints(graph: RoadGraph, path: list[Node]) -> list[int]:
    """Indices into `path` of the fewest waypoints (start and finish included) whose route is `path`."""
    wps = [0, len(path) - 1]
    s = _cumlen(np.array(path))
    for _ in range(len(path)):
        got = graph.route([path[i] for i in wps])
        if got == path:
            return wps
        k = next((i for i in range(min(len(got), len(path))) if got[i] != path[i]), min(len(got), len(path)))
        later = set(got[k:])
        r = next((i for i in range(k, len(path)) if path[i] in later), len(path) - 1)
        # the middle of the stretch the router skipped forces it onto the trace's road
        m = int(np.argmin(np.abs(s[k : r + 1] - (s[k - 1] + s[r]) / 2))) + k if r > k else k
        m = min(max(m, 1), len(path) - 2)
        if m in wps:
            m = next((i for i in range(k, r + 1) if i not in wps and 0 < i < len(path) - 1), None)
            if m is None:
                break
        wps = sorted({*wps, m})
    raise RouteImportError("could not find waypoints that reproduce the matched route (ties in the road graph?)")


# --- stage file ---

_HEADER = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_.\-]+)\s*\]\]?\s*(#.*)?$")


def _blocks(text: str) -> list[tuple[str | None, list[str]]]:
    """Top-level TOML blocks (header name, lines). The comment paragraph right above a header (and the blank
    lines before the header) belong to that header; earlier comments stay with the block above."""
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.splitlines(keepends=True):
        m = _HEADER.match(line)
        if m:
            prev = blocks[-1][1]
            lead: list[str] = []
            while prev and not prev[-1].strip():
                lead.insert(0, prev.pop())
            while prev and prev[-1].lstrip().startswith("#"):
                lead.insert(0, prev.pop())
            while prev and not prev[-1].strip():
                lead.insert(0, prev.pop())
            blocks.append((m.group(1), lead + [line]))
        else:
            blocks[-1][1].append(line)
    return blocks


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def _point(lat: float, lon: float, note: str = "") -> str:
    """An inline TOML table for a point."""
    return "{ " + f"lat = {lat:.7f}, lon = {lon:.7f}" + (f", note = {_toml_str(note)}" if note else "") + " }"


def route_block(
    roads: list[str],
    length_line: str,
    surface: str,
    surface_note: str,
    waypoints: list[dict],
    surfaces: list[dict],
    comment: list[str],
) -> str:
    out = ["[route]\n", f"roads = [{', '.join(_toml_str(r) for r in roads)}]\n", length_line.rstrip("\n") + "\n"]
    out += [f"surface = {_toml_str(surface)}" + (f"    # {surface_note}" if surface_note else "") + "\n", "\n"]
    out += [f"# {c}\n" for c in comment]
    for w in waypoints:
        out += ["[[route.waypoints]]\n", f"name = {_toml_str(w['name'])}\n", f"lat = {w['lat']:.7f}\n"]
        out += [f"lon = {w['lon']:.7f}\n"]
        if w.get("link", "road") == "line":
            out.append('link = "line"\n')
        out.append("\n")
    for c in surfaces:
        out += ["[[route.surfaces]]\n", f"surface = {_toml_str(c['surface'])}\n", f"lat = {c['lat']:.7f}\n"]
        out += [f"lon = {c['lon']:.7f}\n", f"note = {_toml_str(c['note'])}\n", "\n"]
    return "".join(out)


def timing_block(timing: dict[str, list[dict]], comment: list[str]) -> str:
    out = [f"# {c}\n" for c in comment] + ["[timing]\n"]
    for role in ("start", "split", "finish", "stop"):
        pts = timing.get(role, [])
        if role == "split" and pts:
            out.append("splits = [\n")
            out += [f"  {_point(p['lat'], p['lon'], p['note'])},\n" for p in pts]
            out.append("]\n")
        elif pts:
            out.append(f"{role} = {_point(pts[0]['lat'], pts[0]['lon'], pts[0]['note'])}\n")
    return "".join(out) + "\n"


def source_block(file: str, line: str, note: str) -> str:
    out = ["[source]\n", f"file = {_toml_str(file)}\n"]
    if line:
        out.append(f"line = {_toml_str(line)}\n")
    out += [f"imported = {dt.date.today().isoformat()}\n", f"note = {_toml_str(note)}\n", "\n"]
    return "".join(out)


def length_line(text: str) -> str:
    """The [route] length_km line of a stage file (also when commented out), or ""."""
    for name, lines in _blocks(text):
        if name == "route":
            return next((ln for ln in lines if re.match(r"^\s*#?\s*length_km\s*=", ln)), "")
    return ""


def replace_blocks(text: str, new: dict[str, str]) -> str:
    """Stage-file text with each table family in `new` ("route" = [route], [[route.waypoints]], [[route.surfaces]];
    "timing"; "source"; ...) replaced by its text, together with the comments right above them. A family that is
    not in the file goes in before [terrain] (or at the end)."""

    def family(name: str | None) -> str | None:
        return next((f for f in new if name == f or (name or "").startswith(f + ".")), None)

    out, placed, after = "", set(), False

    def put(block: str) -> None:
        nonlocal out, after
        out = out.rstrip("\n") + "\n\n" + block if out.strip() else block
        after = True

    for name, lines in _blocks(text):
        fam = family(name)
        if fam is not None:
            if fam not in placed:
                put(new[fam])
                placed.add(fam)
            continue
        if name == "terrain":
            for f in new:
                if f not in placed:
                    put(new[f])
                    placed.add(f)
        if after:  # the inserted block ends with a blank line already
            lines = list(lines)
            while lines and not lines[0].strip():
                lines.pop(0)
            after = False
        out += "".join(lines)
    for f in new:
        if f not in placed:
            put(new[f])
    return out


_KEY_LINE = re.compile(r"""^(\s*)([A-Za-z_]+)(\s*=\s*)("[^"]*"|'[^']*')(.*)$""")


def set_keys(text: str, table: str, values: dict[str, str]) -> str:
    """Stage-file text with string keys of one table set (the key lines replaced, comments kept)."""
    out = []
    for name, lines in _blocks(text):
        if name == table:
            for i, ln in enumerate(lines):
                m = _KEY_LINE.match(ln.rstrip("\n"))
                if m and m.group(2) in values:
                    lines[i] = f"{m.group(1)}{m.group(2)}{m.group(3)}{_toml_str(values[m.group(2)])}{m.group(5)}\n"
        out.append("".join(lines))
    return "".join(out)


def replace_route(text: str, block: str) -> str:
    """Stage-file text with the [route] family replaced by `block`."""
    return replace_blocks(text, {"route": block})


DEFAULT_LENGTH_LINE = (
    "# length_km = 0.0     # published timed length (start to finish); the route step reports the difference"
)
DEFAULT_SURFACE = "GravelHard"
START_SURFACE_M = 25.0  # a surface placemark this close to the line start sets route.surface
MIN_SURFACE_M = 50.0  # warn about shorter surface stretches


@dataclass
class PlacedMark:
    mark: Mark
    s: float  # metres along the matched route
    off: float  # metres from it
    lon: float  # projected onto the route
    lat: float


def place_marks(marks: list[Mark], path: list[Node], t: Transformer, inv: Transformer) -> list[PlacedMark]:
    route = _densify(np.array(path), 1.0)
    s_route = _cumlen(route)
    out = []
    for m in marks:
        x, y = t.transform(m.lon, m.lat)
        s, d = project(np.array([[x, y]]), route, s_route)
        q = np.array([np.interp(s[0], s_route, route[:, 0]), np.interp(s[0], s_route, route[:, 1])])
        lon, lat = inv.transform(*q)
        out.append(PlacedMark(m, float(s[0]), float(d[0]), lon, lat))
    return sorted(out, key=lambda p: p.s)


def check_marks(placed: list[PlacedMark], length: float) -> tuple[list[str], list[str]]:
    """Errors and warnings for a stage's placemarks along a route of `length` metres (docs/route-import.md).
    Errors only where the import cannot tell what was meant (a placemark off the route, two starts, timing out of
    order, more than two splits); everything it can fix itself is a warning."""
    errors, warnings = [], []
    for p in placed:
        if p.off > MAX_OFF_M:
            errors.append(f"{p.mark.name!r} is {p.off:.0f} m from the route (at most {MAX_OFF_M:.0f})")
    timing = [p for p in placed if p.mark.timing]
    by = {r: [p for p in timing if p.mark.timing == r] for r in ("start", "split", "finish", "stop")}
    for r in ("start", "finish", "stop"):
        if len(by[r]) > 1:
            errors.append(f"{len(by[r])} {r} placemarks: " + ", ".join(repr(p.mark.name) for p in by[r]))
    if len(by["split"]) > 2:
        errors.append(f"{len(by['split'])} split placemarks: give none or two (ACR has three sectors)")
    elif len(by["split"]) == 1:
        warnings.append("one split placemark: ignored, the build puts two at 1/3 and 2/3 (ACR has three sectors)")
    rank = {"start": 0, "split": 1, "finish": 2, "stop": 3}
    seq = [p.mark.timing for p in timing]
    if seq != sorted(seq, key=rank.__getitem__):
        errors.append("timing placemarks out of order along the route: " + " < ".join(seq))
    if by["start"] and by["start"][0].s < MIN_RUN_UP_M:
        warnings.append(
            f"only {by['start'][0].s:.0f} m of road before the start (the road ends there):"
            " the build moves the start forward"
        )
    if by["stop"] and length - by["stop"][0].s < MIN_AFTER_STOP_M:
        warnings.append(f"only {length - by['stop'][0].s:.0f} m of road after the stop (the road ends there)")
    if by["finish"] and not by["stop"] and length - by["finish"][0].s < RUN_OUT_M:
        warnings.append(f"only {length - by['finish'][0].s:.0f} m after the finish and no stop")
    surf = [p for p in placed if p.mark.surface]
    for a, b in zip(surf, [*surf[1:], None]):
        end = b.s if b else length
        if end - a.s < MIN_SURFACE_M:
            warnings.append(f"{a.mark.name!r}: surface stretch of only {end - a.s:.0f} m")
    return errors, warnings


# --- route plan: OSM roads where there are some, the drawn line where there are none ---

FREE_STEP_M = 20.0  # point spacing where the route follows the drawn line
MIN_ROAD_PIECE_M = 30.0  # shorter on-road pieces between off-road stretches are followed as drawn too
RUN_UP_TARGET_M = 100.0  # a short run-up is extended along the road to this
AFTER_STOP_TARGET_M = 30.0  # ... and the road after the stop to this


@dataclass
class Plan:
    path: list[Node]  # road nodes and (off-road) drawn points, in driving order
    free: list[bool]  # free[i]: path[i] is reached from path[i - 1] by a straight line; free[0]: path[0] is no node
    off_road: list[tuple[float, float]]  # (from_m, to_m) along the line where it is followed as drawn
    trace_to_route_max_m: float
    trace_to_route_p95_m: float
    end_snap_m: tuple[float, float]  # line start / end to the nearest road node (on-road ends only)


def _road_distance(features: list[dict], pts: np.ndarray) -> np.ndarray:
    segs = [_densify(np.array(f["geometry"]["coordinates"], dtype=float)[:, :2], 10.0) for f in features]
    return cKDTree(np.concatenate(segs)).query(pts)[0]


def plan_route(features: list[dict], trace_xy: np.ndarray, kind: str) -> Plan:
    """Match the line to OSM roads. Stretches further than OFF_ROAD_M from any road for OFF_ROAD_MIN_M or more are
    followed as drawn (a point every FREE_STEP_M); the rest is matched piece by piece (match_trace)."""
    if kind != "line":
        m = match_trace(features, trace_xy, kind)
        snaps = (m.anchor_snap_m[0], m.anchor_snap_m[-1])
        return Plan(m.path, [False] * len(m.path), [], m.trace_to_route_max_m, m.trace_to_route_p95_m, snaps)
    dense = _densify(trace_xy)
    s = _cumlen(dense)
    far = _road_distance(features, dense) > OFF_ROAD_M
    runs, i = [], 0
    while i < len(far):
        if far[i]:
            j = i
            while j + 1 < len(far) and far[j + 1]:
                j += 1
            if s[j] - s[i] >= OFF_ROAD_MIN_M:
                runs.append((i, j))
            i = j + 1
        else:
            i += 1
    pieces, pos = [], 0
    for a, b in runs:
        if a > pos:
            pieces.append(["road", pos, a - 1])
        pieces.append(["free", a, b])
        pos = b + 1
    if pos < len(dense):
        pieces.append(["road", pos, len(dense) - 1])
    for p in pieces:  # tiny road pieces between off-road stretches: follow as drawn
        if p[0] == "road" and (p[2] - p[1] < 2 or s[p[2]] - s[p[1]] < MIN_ROAD_PIECE_M) and len(pieces) > 1:
            p[0] = "free"

    path: list[Node] = []
    free: list[bool] = []
    snaps = [0.0, 0.0]
    step = max(1, int(round(FREE_STEP_M / DENSIFY_M)))
    for k, (kind_, a, b) in enumerate(pieces):
        sub = dense[a : b + 1]
        if kind_ == "road":
            m = match_trace(features, sub, "line")
            if k == 0:
                snaps[0] = m.anchor_snap_m[0]
            if k == len(pieces) - 1:
                snaps[1] = m.anchor_snap_m[-1]
            p = m.path[1:] if path and path[-1] == m.path[0] else m.path
            free += [bool(path)] + [False] * (len(p) - 1)  # reached from a drawn point: straight line
            path += p
        else:
            pts = list(sub[::step])
            if not np.allclose(pts[-1], sub[-1]):
                pts.append(sub[-1])
            for q in pts:
                node = _key(float(q[0]), float(q[1]))
                if not path or path[-1] != node:
                    path.append(node)
                    free.append(True)
    route = _densify(np.array(path), 2.0)
    dd = cKDTree(route).query(dense)[0]
    off = [(float(s[a]), float(s[b])) for kind_, a, b in pieces if kind_ == "free"]
    return Plan(path, free, off, float(dd.max()), float(np.percentile(dd, 95)), (snaps[0], snaps[1]))


def plan_waypoints(graph: RoadGraph, path: list[Node], free: list[bool]) -> list[int]:
    """Indices of the waypoints: both ends, every drawn point and the nodes next to it (link "line" where
    free), and in each road stretch the fewest nodes the router needs (minimal_waypoints)."""
    keep = {0, len(path) - 1}
    for i, f in enumerate(free):
        if f:
            keep.update({i, i - 1} if i > 0 else {i})
    i = 0
    while i < len(path) - 1:
        if free[i + 1]:
            i += 1
            continue
        a = b = i
        while b + 1 < len(path) and not free[b + 1]:
            b += 1
        keep.update(a + k for k in minimal_waypoints(graph, path[a : b + 1]))
        i = b
    return sorted(keep)


def extend_path(graph: RoadGraph, path: list[Node], free: list[bool], at_start: bool, need_m: float):
    """Extend the route along the roads at one end by about need_m, going straight on at junctions.
    Returns (path, free, metres added); nothing when that end is a drawn point or the road ends there."""
    end, inner = (path[0], path[1]) if at_start else (path[-1], path[-2])
    if (free[0] if at_start else free[-1]) or end not in graph.adj:
        return path, free, 0.0
    used = set(path)
    prev, cur, new, added = inner, end, [], 0.0
    while added < need_m:
        heading = np.subtract(cur, prev)
        heading = heading / (np.linalg.norm(heading) or 1.0)
        cands = [(nb, ln) for nb, _, ln in graph.adj[cur] if nb not in used]
        if not cands:
            break
        nb, ln = max(cands, key=lambda c: float(np.dot(np.subtract(c[0], cur) / (c[1] or 1.0), heading)))
        new.append(nb)
        used.add(nb)
        added += ln
        prev, cur = cur, nb
    if at_start:
        return new[::-1] + path, [False] * len(new) + free, added
    return path + new, free + [False] * len(new), added


def split_start_surface(
    placed: list[PlacedMark], surface: str | None, lead_m: float = 0.0
) -> tuple[str, str, list[PlacedMark]]:
    """(surface at the line start, where it came from, the later surface placemarks). lead_m: road added before
    the drawn line start (a run-up extension), so a placemark at the drawn start still counts."""
    changes = [p for p in placed if p.mark.surface]
    if changes and changes[0].s <= START_SURFACE_M + lead_m:
        return changes[0].mark.surface, f"from {changes[0].mark.name!r}", changes[1:]
    note = "--surface" if surface else "default; no surface placemark at the line start"
    return surface or DEFAULT_SURFACE, note, changes


def route_segments(
    path: list[Node], placed: list[PlacedMark], start_surface: str, lead_m: float = 0.0
) -> list[tuple[np.ndarray, str]]:
    """The route cut into pieces for the check view: "runup" (before the start), each surface, "runout" (after
    the finish)."""
    r = _densify(np.array(path), 2.0)
    s = _cumlen(r)
    start = next((p.s for p in placed if p.mark.timing == "start"), None)
    finish = next((p.s for p in placed if p.mark.timing == "finish"), None)
    changes = sorted((p.s, p.mark.surface) for p in placed if p.mark.surface and p.s > START_SURFACE_M + lead_m)

    def style(at: float) -> str:
        if start is not None and at < start:
            return "runup"
        if finish is not None and at > finish:
            return "runout"
        return next((sf for a, sf in reversed(changes) if a <= at), start_surface)

    cuts = sorted({0.0, float(s[-1]), *(x for x in (start, finish) if x is not None), *(a for a, _ in changes)})
    pieces: list[tuple[float, float, str]] = []
    for a, b in zip(cuts, cuts[1:]):
        st = style((a + b) / 2)
        if pieces and pieces[-1][2] == st:
            pieces[-1] = (pieces[-1][0], b, st)
        elif b > a:
            pieces.append((a, b, st))
    out = []
    for a, b, st in pieces:
        k = (s > a) & (s < b)
        ends = [np.array([np.interp(x, s, r[:, 0]), np.interp(x, s, r[:, 1])]) for x in (a, b)]
        out.append((np.vstack([ends[0], r[k], ends[1]]), st))
    return out


@dataclass
class ImportResult:
    stage_path: Path
    created: bool
    written: bool
    text: str
    roads: list[str]
    waypoints: list[dict]
    marks: list[PlacedMark]
    trace_km: float
    route_km: float
    plan: Plan
    runs: list[dict]
    views: list[Path]


def import_route(
    stage_id: str,
    trace_file: str | Path,
    *,
    pick: str | None = None,
    use_points: bool = False,
    reverse: bool = False,
    surface: str | None = None,
    crs: str | None = None,
    roads_file: str | Path | None = None,
    dry_run: bool = False,
    location: dict[str, str] | None = None,  # [location] keys for a new stage file (id, name, country)
    log=print,
) -> ImportResult:
    if not STAGE_ID.match(stage_id):
        raise StageError(f"stage id {stage_id!r} must match {STAGE_ID.pattern}")
    path = STAGES_DIR / f"{stage_id}.toml"
    created = not path.exists()
    text = (
        TEMPLATE.read_text(encoding="utf-8").replace("{{stage_id}}", stage_id) if created else path.read_text("utf-8")
    )
    raw = tomllib.loads(text)
    margin = float(raw.get("terrain", {}).get("margin", FETCH_MARGIN_M))

    tf = read_trace(trace_file)
    trace: Trace = pick_trace(tf, pick=pick, use_points=use_points, reverse=reverse)
    lon0, lat0 = trace.coords[0]
    crs = crs or (default_crs(lon0, lat0) if created else raw.get("terrain", {}).get("crs", "EPSG:2154"))
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    xy = np.array([t.transform(lon, lat) for lon, lat in trace.coords])
    log(f"trace: {tf.path.name} ({tf.format}), {trace.description}, {len(xy)} points, CRS {crs}")
    if trace.marks:
        log("placemarks: " + ", ".join(repr(m.name) for m in trace.marks))
    if trace.skipped:
        log("not used: " + ", ".join(repr(n) for n in trace.skipped))
    for n in trace.unknown:
        hint = surface_hint(n)
        if hint:
            log(f"  WARNING: {n!r} is ignored: surface placemarks use the stage file's names; write {hint}")
        else:
            log(
                f"  WARNING: {n!r} has this stage's code but is not a placemark name, so it is ignored. Names:"
                f" {', '.join(sorted(set(TIMING_WORDS.values())))}; surfaces {', '.join(SURFACE_WORDS.values())}"
            )

    # roads around the trace
    if roads_file:
        fc = json.loads(Path(roads_file).read_text(encoding="utf-8"))
        rcrs = ((fc.get("crs") or {}).get("properties") or {}).get("name")
        if rcrs and rcrs != crs:
            raise RouteImportError(f"{roads_file} is in {rcrs}, the stage works in {crs}")
        features = fc["features"]
    else:
        x0, y0 = xy.min(axis=0) - margin
        x1, y1 = xy.max(axis=0) + margin
        lons, lats = zip(*(inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
        area = Area(stage_id, stage_id, min(lons), min(lats), max(lons), max(lats), crs, 1.0)
        provider = registry.select("roads", area)
        log(f"roads: {provider.info.title}")
        features = json.loads(provider.fetch(area, area.kind_dir("import")).read_text(encoding="utf-8"))["features"]

    plan = plan_route(features, xy, trace.kind)
    desc = " ".join(f"{tf.path.name}, {trace.description}".split())  # names from the file may hold newlines
    tags = _edge_tags(features)
    roads = roads_along(plan.path, tags)
    graph = RoadGraph(features, roads)
    warnings: list[str] = []
    if plan.off_road:
        where = ", ".join(f"{a / 1000:.2f}-{b / 1000:.2f} km" for a, b in plan.off_road)
        warnings.append(f"no OSM road at {where} along the line: the route follows the drawn line there")

    # placemarks on the route; a short run-up / room after the stop is extended along the road
    placed = place_marks(trace.marks, plan.path, t, inv)
    start = next((p.s for p in placed if p.mark.timing == "start"), None)
    stop = next((p.s for p in placed if p.mark.timing == "stop"), None)
    finish = next((p.s for p in placed if p.mark.timing == "finish"), None)
    length = float(_cumlen(np.array(plan.path))[-1])
    lead = 0.0  # road added before the drawn line start
    if start is not None and start < MIN_RUN_UP_M:
        plan.path, plan.free, added = extend_path(graph, plan.path, plan.free, True, RUN_UP_TARGET_M - start)
        lead = added
        if added:
            warnings.append(f"run-up {start:.0f} m: the route now starts {added:.0f} m earlier along the road")
    room, want = (length - stop, AFTER_STOP_TARGET_M) if stop is not None else (None, None)
    if room is None and finish is not None:
        room, want = length - finish, RUN_OUT_M + 10
    if room is not None and room < want:
        plan.path, plan.free, added = extend_path(graph, plan.path, plan.free, False, want - room)
        if added:
            warnings.append(f"{room:.0f} m of road at the end: the route now ends {added:.0f} m later along the road")
    placed = place_marks(trace.marks, plan.path, t, inv)
    route_len = float(_cumlen(np.array(plan.path))[-1])
    errors, mark_warnings = check_marks(placed, route_len)
    warnings += mark_warnings
    if any(p.mark.timing == "split" for p in placed) and sum(p.mark.timing == "split" for p in placed) == 1:
        placed = [p for p in placed if p.mark.timing != "split"]  # one split: the build puts two at 1/3 and 2/3

    idx = plan_waypoints(graph, plan.path, plan.free)
    links = ["line" if plan.free[i] else "road" for i in idx]
    waypoints = []
    road_count = 0
    for j, i in enumerate(idx):
        if j == 0:
            name = "line start"
        elif j == len(idx) - 1:
            name = "line end"
        elif links[j] == "line" or (i + 1 < len(plan.path) and plan.free[i + 1]):
            name = "no OSM road"
        else:
            road_count += 1
            name = "via"
        if links[j] == "road" or (i + 1 < len(plan.path) and not plan.free[i + 1]):
            a, b = (plan.path[i], plan.path[i + 1]) if i + 1 < len(plan.path) else (plan.path[i - 1], plan.path[i])
            if (a, b) in tags:
                name += f" ({_label(tags[(a, b)])})"
        lon, lat = inv.transform(*plan.path[i])
        waypoints.append({"name": name, "lat": lat, "lon": lon, "link": links[j]})

    def write_views(placed_marks: list, wp_nodes: list, wps: list[dict]) -> list[Path]:
        """Check views (not part of the stage): data/<stage>/import/route.png and route.html (OSM map)."""
        from ..preview import render_import, render_import_html

        view_dir = DATA_DIR / stage_id / "import"
        title = f"{stage_id}: {desc}"
        vm = [
            {
                "name": f"{p.mark.name} ({p.s / 1000:.2f} km)",
                "lat": p.lat,
                "lon": p.lon,
                "xy": t.transform(p.lon, p.lat),
                "kind": p.mark.timing or "surface",
            }
            for p in placed_marks
        ]
        route_ll = [inv.transform(x, y) for x, y in plan.path]
        return [
            render_import(
                features,
                xy,
                np.array(plan.path),
                wp_nodes,
                view_dir / "route.png",
                title,
                marks=vm,
                segments=route_segments(
                    plan.path, placed_marks, split_start_surface(placed_marks, surface, lead)[0], lead
                ),
                crs=crs,
            ),
            render_import_html(trace.coords, route_ll, wps, view_dir / "route.html", title, marks=vm),
        ]

    if errors:
        views = write_views(placed, [plan.path[i] for i in idx], waypoints)
        raise RouteImportError(f"{desc}:\n  " + "\n  ".join(errors) + f"\n  See {views[1]}.")

    # the waypoints as written (7 decimals) must give the same route
    written_nodes = []
    for w in waypoints:
        x, y = t.transform(round(w["lon"], 7), round(w["lat"], 7))
        written_nodes.append(graph.place(x, y) if w["link"] == "line" else graph.snap(x, y)[0])
    again = graph.route(written_nodes, [w["link"] for w in waypoints])
    if len(again) != len(plan.path) or not np.allclose(np.array(again), np.array(plan.path), atol=0.05):
        raise RouteImportError("the written waypoints do not reproduce the matched route (rounding?)")

    route_km, trace_km = route_len / 1000, float(_cumlen(xy)[-1]) / 1000
    runs = road_runs(plan.path, tags)

    timing: dict[str, list[dict]] = {}
    for p in placed:
        if p.mark.timing:
            note = f"{p.mark.name}, {p.s / 1000:.2f} km"
            timing.setdefault(p.mark.timing, []).append({"lat": p.lat, "lon": p.lon, "note": note})
    start_surface, surface_note, changes = split_start_surface(placed, surface, lead)
    surfaces = []
    current = start_surface
    for p in changes:
        if p.mark.surface == current:
            warnings.append(f"{p.mark.name!r} repeats the surface before it ({current})")
            continue
        surfaces.append(
            {"surface": p.mark.surface, "lat": p.lat, "lon": p.lon, "note": f"{p.mark.name}, {p.s / 1000:.2f} km"}
        )
        current = p.mark.surface

    comment = [
        f"Waypoints from `import-route` ({desc}): route on OSM roads {route_km:.2f} km",
        "from the line start to the line end. All are OSM road nodes: the ends and the fewest points the",
        "router needs to follow the line.",
    ]
    blocks = {
        "route": route_block(
            roads, length_line(text) or DEFAULT_LENGTH_LINE, start_surface, surface_note, waypoints, surfaces, comment
        ),
        "source": source_block(tf.path.name, trace.name, "Route hint only: geometry comes from OSM and LiDAR."),
    }
    if timing:
        s_of = {p.mark.timing: p.s for p in placed if p.mark.timing}
        info = []
        if "start" in s_of:
            info.append(f"run-up {s_of['start']:.0f} m")
        if "start" in s_of and "finish" in s_of:
            info.append(f"timed {(s_of['finish'] - s_of['start']) / 1000:.2f} km")
        if "finish" in s_of and "stop" in s_of:
            info.append(f"stop {s_of['stop'] - s_of['finish']:.0f} m after the finish")
        blocks["timing"] = timing_block(timing, [f"Timing from the placemarks: {', '.join(info)}."] if info else [])
    else:
        blocks["timing"] = "[timing]\n\n"
    new_text = replace_blocks(text, blocks)
    if created and trace.name:  # "SS1 Maurines": stage name "Maurines", stage code "SS1"
        code, _, place = trace.name.partition(" ")
        new_text = set_keys(new_text, "stage", {"name": place.strip() or trace.name, "title": trace.name})
        if place.strip():
            new_text = set_keys(new_text, "event", {"code": code})
    if created and location:
        new_text = set_keys(new_text, "location", location)
    if created and crs != "EPSG:2154":
        new_text = re.sub(r'(?m)^crs = "EPSG:2154"', f'crs = "{crs}"', new_text, count=1)

    # checks: the result parses and the written tables are valid
    new_raw = tomllib.loads(new_text)
    RouteConfig.model_validate(new_raw["route"])
    Timing.model_validate(new_raw.get("timing", {}))
    try:
        parse_stage(text, str(path))
        complete = True
    except StageError:
        complete = False  # a new or half-filled stage (TODOs left): only the written tables are checked
    if complete:
        parse_stage(new_text, str(path))

    log(
        f"match: trace within {plan.trace_to_route_p95_m:.1f} m of the route (95 %), max {plan.trace_to_route_max_m:.1f} m"
    )
    if plan.trace_to_route_max_m > TRACE_WARN_M:
        log(f"  <-- the trace is up to {plan.trace_to_route_max_m:.0f} m from the route: check the route")
    for end, d in (("start", plan.end_snap_m[0]), ("end", plan.end_snap_m[1])):
        if d > SNAP_WARN_M:
            log(f"  <-- line {end} is {d:.0f} m from the nearest road node")
    log(f"length: trace {trace_km:.2f} km, route {route_km:.2f} km")
    log("roads: " + (", ".join(roads) or "- (no OSM refs)"))
    log("along: " + ", ".join(f"{r['road']} {r['from_km']}-{r['to_km']}" for r in runs))
    for w in waypoints:
        log(f"  waypoint {w['name']}: {w['lat']:.7f}, {w['lon']:.7f}")
    log(f"  surface from the line start: {start_surface} ({surface_note})")
    for p in placed:
        what = " + ".join(x for x in (p.mark.timing, p.mark.surface) if x)
        log(f"  {p.s / 1000:6.2f} km  {p.mark.name!r}: {what} ({p.off:.1f} m off the route)")
    for w in warnings:
        log(f"  warning: {w}")

    views = write_views(placed, [plan.path[i] for i in idx], waypoints)
    log("check: " + "  ".join(str(v) for v in views))

    written = not dry_run
    if written:
        path.write_text(new_text, encoding="utf-8")
        log(f"{'created' if created else 'updated'} {path}")
        if created:
            log(f"fill in the TODOs, then: validate {stage_id} / build {stage_id}")
        else:
            log(f"next: build {stage_id} --to route (the route step checks the waypoints)")
    return ImportResult(
        path, created, written, new_text, roads, waypoints, placed, trace_km, route_km, plan, runs, views
    )


# --- a whole file: one location, one stage per folder ---


def slug(text: str) -> str:
    """Lowercase ASCII id: "Lozère" -> "lozere", "SS1" -> "ss1"."""
    import unicodedata

    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_.lower()).strip("_")


def country_at(lon: float, lat: float) -> str | None:
    """ISO country for a point where we can tell cheaply (France: the IGN providers' area), else None."""
    return "FR" if default_crs(lon, lat) == "EPSG:2154" else None


def import_all(
    trace_file: str | Path,
    *,
    location: str | None = None,
    prefix: str | None = None,
    country: str | None = None,
    log=print,
    **kw,
) -> list[ImportResult]:
    """Import every stage of a file: the file is one location (its name, or `location`), each folder (or line) one
    stage, written as stages/<location id>_<stage code>.toml. Lines without any placemark (liaisons) are skipped.
    A new stage file gets [location] filled in; existing ones keep theirs."""
    tf = read_trace(trace_file)
    labels = stage_labels(tf)
    name = location or tf.document or ""
    loc_id = prefix or slug(name) or slug(tf.path.stem)
    lon0, lat0 = tf.lines[0].coords[0] if tf.lines else (tf.points[0].lon, tf.points[0].lat)
    loc = {"id": loc_id}
    if name:
        loc["name"] = name
    if country or country_at(lon0, lat0):
        loc["country"] = country or country_at(lon0, lat0)
    log(f"{tf.path.name}: location {name or '-'} (id {loc_id}), {len(labels)} stage line(s)")
    results, failed, used = [], [], set()
    for label in labels:
        trace = pick_trace(tf, pick=label)
        if not trace.marks:
            log(f"\n{label}: no placemarks, skipped (a liaison?)")
            continue
        code, _, place = label.partition(" ")
        sid = f"{loc_id}_{slug(code if place.strip() else label) or 'stage'}"
        base, n = sid, 2
        while sid in used:
            sid, n = f"{base}_{n}", n + 1
        used.add(sid)
        log(f"\n{label} -> stages/{sid}.toml")
        try:
            results.append(import_route(sid, trace_file, pick=label, location=loc, log=log, **kw))
        except (RouteImportError, TraceError, StageError) as e:
            failed.append(label)
            log(f"  FAILED: {e}")
    log(f"\n{len(results)} imported" + (f", failed: {', '.join(failed)}" if failed else ""))
    if failed:
        raise RouteImportError(f"{len(failed)} of {len(results) + len(failed)} stages failed: {', '.join(failed)}")
    return results
