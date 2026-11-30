"""Junctions along the route: where an OSM road leaves it, and that side road's first STUB_M metres.

A rally closes the side roads with tape a little way in, so the stage needs each one's start, not the whole road.
A side road is an OSM way at a route node that the route does not take. It is followed from the junction until
STUB_M m, the end of the road or the route again; where it forks within STUB_M m, each branch is followed on (one
side road per branch, each from the route's junction, so they share their first metres).

Output: data/<stage>/junctions/junctions.geojson, one LineString per side road (from the junction outward, working
CRS), with where it joins the route (m along the OSM route guide), which side, the angle to the direction of travel,
OSM's road class, surface and name, its length and why it stops. Paths and bridleways are found but off by default
(not roads for cars). OSM-derived (ODbL): used to measure and draw, never exported as is.

When the route file has a sideRoads folder for the stage ([junctions] from_file in the stage file), its lines are
the side roads instead, as drawn: from the end nearer the route (joined to it there) to the other end, the tape.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..core import manifest
from ..core.stage import Stage
from .route import _key

STUB_M = 40.0  # m of each side road kept (the tape is a little way in)
OFF_BY_DEFAULT = ("path", "bridleway", "footway", "cycleway", "steps")  # found, but not roads for cars
DIR_M = 10.0  # m of road either way that give the directions at a junction


def find_side_roads(features: list[dict], guide: np.ndarray, stub_m=STUB_M) -> list[dict]:
    """The side roads along guide (the route's OSM nodes, working CRS): one dict per side road, see the module doc.
    Junctions are numbered in route order; a junction with two side roads (a crossroads) has two entries."""
    adj: dict[tuple, set] = defaultdict(set)
    tags: dict[tuple, dict] = {}
    for f in features:
        p = f["properties"]
        pts = [_key(*c[:2]) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            adj[a].add(b)
            adj[b].add(a)
            tags[(a, b)] = tags[(b, a)] = p
    path = [_key(*c[:2]) for c in guide]
    on_route = set(path)
    xy = np.asarray(guide, dtype=float)[:, :2]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]

    def along(m: float) -> np.ndarray:
        return np.array([np.interp(m, s, xy[:, 0]), np.interp(m, s, xy[:, 1])])

    out: list[dict] = []
    junction = 0
    for i, u in enumerate(path):
        nb = {path[j] for j in (i - 1, i + 1) if 0 <= j < len(path)}
        starts = sorted(v for v in adj.get(u, ()) if v not in nb and v not in on_route)
        if not starts:
            continue
        travel = along(min(s[i] + DIR_M, s[-1])) - along(max(s[i] - DIR_M, 0.0))
        length = stub_m(u) if callable(stub_m) else stub_m  # per junction (a zone), or one for all
        for v in starts:
            for line, stop, edge in _follow(adj, u, v, on_route, length):
                arr = np.array(line)
                seg = np.hypot(*np.diff(arr, axis=0).T)
                ls = np.r_[0, np.cumsum(seg)]
                angle = _angle(travel, arr, ls)
                p = tags[edge]  # the branch's own road (after the last fork)
                hw = p.get("highway", "")
                out.append(
                    {
                        "junction": junction,
                        "m": round(float(s[i]), 1),
                        "side": "left" if angle > 0 else "right",
                        "angle_deg": round(angle, 1),  # 0 = straight on, +90 = square to the left, ±180 = back
                        "highway": hw,
                        "surface": p.get("surface"),  # OSM's tag
                        "acr_surface": acr_surface(p),
                        "name": p.get("name"),
                        "osm_id": p.get("osm_id"),
                        "length_m": round(float(ls[-1]), 1),
                        "stop": stop,
                        "enabled": hw not in OFF_BY_DEFAULT,
                        "coords": arr.tolist(),
                    }
                )
        junction += 1
    return _merge_shared(out)


def _merge_shared(rows: list[dict]) -> list[dict]:
    """Side roads that meet (a triangle junction, two lanes into one road): the road they share is kept once, on
    the first; a later one from another junction stops where it joins it (stop "joins"). A side road that only
    leads back to the route over roads the others already cover is dropped."""
    owner: dict[tuple, int] = {}  # an edge (node pair, either way) -> the junction whose side road has it

    def edges(c):
        k = [_key(*p[:2]) for p in c]
        return [(a, b) if a <= b else (b, a) for a, b in zip(k, k[1:])]

    kept = []
    for r in sorted(rows, key=lambda r: r["stop"] == "route"):  # roads back to the route last
        es = edges(r["coords"])
        if r["stop"] == "route" and all(e in owner for e in es):
            continue  # covered by the others
        cut = next((i for i, e in enumerate(es) if owner.get(e, r["junction"]) != r["junction"]), None)
        if cut is not None:
            if cut == 0:
                continue
            r = {**r, "coords": r["coords"][: cut + 1], "stop": "joins"}
            c = np.array(r["coords"])
            r["length_m"] = round(float(np.hypot(*np.diff(c, axis=0).T).sum()), 1)
            es = es[:cut]
            if any(k["junction"] == r["junction"] and edges(k["coords"]) == es for k in kept):
                continue  # two branches that join the same road at the same place: one is enough
        for e in es:
            owner.setdefault(e, r["junction"])
        kept.append(r)
    kept.sort(key=lambda r: (r["m"], r["junction"]))
    return kept


def acr_surface(props: dict, gravel: str = "GravelHard") -> str:
    """The ACR surface of an OSM side road: tarmac when OSM says paved (surface tag, else the road type), else
    `gravel` (the same rule as the route's surfaces, process/route_import.osm_paved)."""
    from .route_import import osm_paved

    paved, _ = osm_paved(props)
    return "TarmacSmooth" if paved is not False else gravel


def _angle(travel: np.ndarray, arr: np.ndarray, ls: np.ndarray) -> float:
    """Signed angle (deg) of a side road's first DIR_M m against the direction of travel (+ = to the left)."""
    t = min(DIR_M, ls[-1])
    out_dir = np.array([np.interp(t, ls, arr[:, 0]), np.interp(t, ls, arr[:, 1])]) - arr[0]
    cross = travel[0] * out_dir[1] - travel[1] * out_dir[0]
    return float(np.degrees(np.arctan2(cross, float(travel @ out_dir))))


def drawn_side_roads(lines: list[tuple], guide: np.ndarray, join_m: float = 30.0) -> list[dict]:
    """Side roads drawn in the route file (name, points in the working CRS[, ACR surface]), as find_side_roads
    returns them: each
    turned to start at the end nearer the route and joined to it there (the nearest point of the guide). Lines
    neither of whose ends is within join_m of the route are left out. Junctions numbered in route order."""
    xy = np.asarray(guide, dtype=float)[:, :2]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    dense_s = np.arange(0, s[-1] + 1e-9, 0.5)
    dense = np.column_stack([np.interp(dense_s, s, xy[:, 0]), np.interp(dense_s, s, xy[:, 1])])

    def nearest(p: np.ndarray) -> tuple[float, int]:
        d = np.hypot(*(dense - p).T)
        k = int(d.argmin())
        return float(d[k]), k

    rows = []
    for name, pts, *rest in lines:
        surface = rest[0] if rest else None
        pts = np.asarray(pts, dtype=float)[:, :2]
        (d0, k0), (d1, k1) = nearest(pts[0]), nearest(pts[-1])
        if min(d0, d1) > join_m:
            print(f"  side road {name or '(no name)'}: {min(d0, d1):.0f} m from the route, left out")
            continue
        if d1 < d0:
            pts, d0, k0 = pts[::-1], d1, k1
        if d0 > 0.25:
            pts = np.vstack([dense[k0], pts])
        m = float(dense_s[k0])
        travel = dense[min(k0 + int(10 / 0.5), len(dense) - 1)] - dense[max(k0 - int(10 / 0.5), 0)]
        ls = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
        angle = _angle(travel, pts, ls)
        rows.append(
            {
                "m": round(m, 1),
                "side": "left" if angle > 0 else "right",
                "angle_deg": round(angle, 1),
                "highway": "drawn",
                "surface": None,
                "acr_surface": surface,  # None: not given in the route file
                "name": name or None,
                "osm_id": None,
                "length_m": round(float(ls[-1]), 1),
                "stop": "length",  # the drawn end is the tape
                "enabled": True,
                "coords": pts.tolist(),
            }
        )
    rows.sort(key=lambda r: r["m"])
    junction, last = -1, None
    for r in rows:
        if last is None or r["m"] - last > 1.0:
            junction += 1
        r["junction"] = junction
        last = r["m"]
    return rows


MAX_BRANCHES = 8  # side roads one junction road may fork into within its length (a dense lane network stops there)


def _follow(adj, u, v, on_route: set, stub_m: float) -> list[tuple[list, str, tuple]]:
    """The road from u through v to stub_m, branch by branch where it forks: per branch its points (from u), why it
    stops (length, end, route, or branches when there are too many) and the edge after its last fork (its tags)."""
    out: list[tuple[list, str, tuple]] = []
    todo = [([u, v], float(np.hypot(v[0] - u[0], v[1] - u[1])), (u, v))]
    while todo:
        line, total, edge = todo.pop()
        stop = "length"
        while total < stub_m:
            prev, cur = line[-2], line[-1]
            if cur in on_route:
                stop = "route"
                break
            nxt = sorted(w for w in adj[cur] if w != prev and w not in line)
            if not nxt:
                stop = "end"
                break
            if len(nxt) > 1:
                if len(out) + len(todo) + len(nxt) > MAX_BRANCHES:
                    stop = "branches"
                    break
                for w in nxt[1:]:  # the other branches go on later, from this fork
                    todo.append((line + [w], total + float(np.hypot(w[0] - cur[0], w[1] - cur[1])), (cur, w)))
                edge = (cur, nxt[0])
            line = line + [nxt[0]]
            total += float(np.hypot(nxt[0][0] - cur[0], nxt[0][1] - cur[1]))
        if total > stub_m:  # cut the last segment at stub_m
            a, b = np.array(line[-2]), np.array(line[-1])
            over = total - stub_m
            seg = float(np.hypot(*(b - a)))
            line = line[:-1] + [tuple(b - (b - a) * (over / seg))]
            stop = "length"
        out.append(([list(p) for p in line], stop, edge))
    return out


def build_junctions(stage: Stage) -> Path:
    area = stage.area
    roads = manifest.layer_path(area, "roads")
    guide_path = manifest.layer_path(area, "route")
    if roads is None or guide_path is None:
        raise FileNotFoundError(f"needs the roads and the route guide first; run: build {stage.name}")
    features = json.loads(roads.read_text(encoding="utf-8"))["features"]
    guide = np.array(json.loads(guide_path.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])
    jc = stage.config.junctions
    if jc.from_file:  # the route file's sideRoads folder: these and only these
        from pyproj import Transformer

        t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
        lines = [(sr.name, np.column_stack(t.transform(*np.array(sr.points).T)), sr.surface) for sr in jc.side_roads]
        side = drawn_side_roads(lines, guide)
        source = "route file (sideRoads folder)"
    else:
        side = find_side_roads(features, guide)
        source = "OSM"
    print(f"  side roads from {source}")
    n_j = len({r["junction"] for r in side})
    kinds: dict[str, int] = defaultdict(int)
    for r in side:
        kinds[r["highway"]] += 1
    stats = {
        "junctions": n_j,
        "side_roads": len(side),
        "enabled": sum(r["enabled"] for r in side),
        "by_highway": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
        "stub_m": STUB_M,
        "source": "file" if jc.from_file else "osm",
    }
    print(
        f"  {n_j} junctions, {len(side)} side roads ({stats['enabled']} kept): "
        + ", ".join(f"{k} {v}" for k, v in stats["by_highway"].items())
    )
    out = area.kind_dir("junctions") / "junctions.geojson"
    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": area.crs}},
        "features": [
            {
                "type": "Feature",
                "properties": {k: v for k, v in r.items() if k != "coords"},
                "geometry": {"type": "LineString", "coordinates": r["coords"]},
            }
            for r in side
        ],
    }
    out.write_text(json.dumps(fc), encoding="utf-8")
    manifest.record_derived(area, "junctions", out, inputs=["roads", "route"], osm_derived=True, stats=stats)
    return out


def side_road_points(stage: Stage, step: float) -> np.ndarray:
    """Points every step m along the kept side roads (working CRS), for the point cloud; empty when none."""
    path = manifest.layer_path(stage.area, "junctions")
    if path is None or not path.exists():
        return np.empty((0, 2))
    pts = []
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        if not f["properties"].get("enabled", True):
            continue
        a = np.array(f["geometry"]["coordinates"], dtype=float)[:, :2]
        ls = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
        t = np.arange(0, ls[-1] + 1e-9, step)
        pts.append(np.column_stack([np.interp(t, ls, a[:, 0]), np.interp(t, ls, a[:, 1])]))
    return np.vstack(pts) if pts else np.empty((0, 2))
