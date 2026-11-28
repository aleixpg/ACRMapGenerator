"""Route guide: chain OSM road ways through the stage waypoints.

The result follows OSM geometry, so it is OSM-derived (ODbL) and used internally only, as the
search guide for the LiDAR centreline. Ways whose `ref` is listed in the stage's `roads` are
preferred. Other ways (e.g. untagged roundabouts) cost OFF_ROUTE_PENALTY times their length.
"""

from __future__ import annotations

import heapq
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core import manifest
from ..core.stage import Stage

OFF_ROUTE_PENALTY = 8.0
SNAP_WARN_M = 50.0  # warn if a waypoint is further than this from the preferred roads
EXACT_SNAP_M = 0.5  # a waypoint this close to any road node is that node (e.g. written by import-route)

Node = tuple[float, float]


def _norm_ref(ref: str) -> set[str]:
    return {r.replace(" ", "").upper() for r in ref.split(";") if r.strip()}


def _key(x: float, y: float) -> Node:
    return (round(x, 3), round(y, 3))


def _build_graph(features: list[dict], roads: set[str]):
    adj: dict[Node, list[tuple[Node, float, float]]] = defaultdict(list)  # node -> (nbr, cost, length)
    preferred: set[Node] = set()
    edge_surface: dict[tuple[Node, Node], str] = {}  # OSM surface tag per edge (for suggestions only)
    for f in features:
        on_route = bool(_norm_ref(f["properties"].get("ref", "")) & roads)
        pen = 1.0 if on_route else OFF_ROUTE_PENALTY
        pts = [_key(*c[:2]) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            d = float(np.hypot(b[0] - a[0], b[1] - a[1]))
            # Stages run on closed roads, so oneway tags are ignored.
            adj[a].append((b, d * pen, d))
            adj[b].append((a, d * pen, d))
            tag = f["properties"].get("surface") or "untagged"
            edge_surface[(a, b)] = edge_surface[(b, a)] = tag
        if on_route:
            preferred.update(pts)
    return adj, preferred, edge_surface


def _dijkstra(adj, src: Node, dst: Node) -> list[Node]:
    dist = {src: 0.0}
    prev: dict[Node, Node] = {}
    pq = [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist[u]:
            continue
        for v, c, _ in adj[u]:
            nd = d + c
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if dst not in dist:
        raise RuntimeError("waypoints are not connected in the road graph")
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    return path[::-1]


class RoadGraph:
    """The road graph the route step searches, for a set of preferred road refs."""

    def __init__(self, features: list[dict], roads: list[str]):
        refs = set().union(*(_norm_ref(r) for r in roads)) if roads else set()
        self.adj, self.preferred, self.edge_surface = _build_graph(features, refs)
        self.nodes = np.array(sorted(self.adj.keys()))
        self.candidates = np.array(sorted(self.preferred)) if self.preferred else self.nodes

    def snap(self, x: float, y: float) -> tuple[Node, float]:
        """Graph node for a waypoint and its distance: the node itself if the waypoint is one, otherwise
        the nearest node on a preferred road (any road when there are none)."""
        d = np.hypot(self.nodes[:, 0] - x, self.nodes[:, 1] - y)
        i = int(d.argmin())
        if d[i] <= EXACT_SNAP_M:
            return (float(self.nodes[i, 0]), float(self.nodes[i, 1])), float(d[i])
        d = np.hypot(self.candidates[:, 0] - x, self.candidates[:, 1] - y)
        i = int(d.argmin())
        return (float(self.candidates[i, 0]), float(self.candidates[i, 1])), float(d[i])

    def place(self, x: float, y: float) -> Node:
        """A "line" waypoint: the road node it is on (within EXACT_SNAP_M), else the point itself."""
        d = np.hypot(self.nodes[:, 0] - x, self.nodes[:, 1] - y)
        i = int(d.argmin())
        if d[i] <= EXACT_SNAP_M:
            return (float(self.nodes[i, 0]), float(self.nodes[i, 1]))
        return _key(x, y)

    def route(self, nodes: list[Node], links: list[str] | None = None) -> list[Node]:
        """Path through the waypoints in order: cheapest along the roads, or a straight line to a "line" one."""
        links = links or ["road"] * len(nodes)
        path: list[Node] = [nodes[0]]
        for a, b, link in zip(nodes, nodes[1:], links[1:]):
            if link == "line":
                path.append(b)
            elif a not in self.adj or b not in self.adj:
                raise RuntimeError('a road waypoint must follow a waypoint on a road (use link = "line")')
            else:
                path += _dijkstra(self.adj, a, b)[1:]
        return path


def build_route(stage: Stage) -> Path:
    area = stage.area
    roads_path = manifest.layer_path(area, "roads")
    if roads_path is None:
        raise FileNotFoundError(f"no roads layer; run: build {stage.name}")
    features = json.loads(roads_path.read_text(encoding="utf-8"))["features"]

    graph = RoadGraph(features, stage.roads)
    edge_surface = graph.edge_surface
    t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)

    snapped: list[Node] = []
    snaps = []
    for w in stage.waypoints:
        x, y = t.transform(w.lon, w.lat)
        if w.link == "line":  # used where it is (a stretch OSM has no road for)
            node = graph.place(x, y)
            d = float(np.hypot(node[0] - x, node[1] - y))
        else:
            node, d = graph.snap(x, y)
        snapped.append(node)
        snaps.append({"waypoint": w.name, "snap_m": round(d, 1)})
        flag = "  <-- check waypoint" if d > SNAP_WARN_M else ""
        print(f"  snap {w.name}: {d:.1f} m{flag}")

    path = graph.route(snapped, [w.link for w in stage.waypoints])

    xy = np.array(path)
    length = float(np.hypot(*np.diff(xy, axis=0).T).sum())
    stats = {"length_m": round(length, 1), "snaps": snaps}

    # OSM surface tags along the route: a suggestion for [[route.surfaces]] only (OSM-derived, never exported)
    runs, pos = [], 0.0
    for a, b in zip(path, path[1:]):
        seg = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        tag = edge_surface.get((a, b), "untagged")
        if runs and runs[-1]["osm_surface"] == tag:
            runs[-1]["to_km"] = round((pos + seg) / 1000, 2)
        else:
            runs.append({"from_km": round(pos / 1000, 2), "to_km": round((pos + seg) / 1000, 2), "osm_surface": tag})
        pos += seg
    stats["osm_surface_runs"] = runs
    print(
        "  OSM surface tags (a hint for route.surface / [[route.surfaces]]): "
        + ", ".join(f"{r['osm_surface']} {r['from_km']}-{r['to_km']} km" for r in runs)
    )
    # the published length is start -> finish: measure that stretch when [timing] has both
    timed, what = length, "route"
    tm = stage.config.timing
    if tm.start and tm.finish:
        from ..core.placement import place_points

        s_xy = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
        a, b = place_points(stage, [(tm.start.lon, tm.start.lat), (tm.finish.lon, tm.finish.lat)], xy, s_xy, "timing")
        timed, what = b - a, "start to finish"
        stats["timed_length_m"] = round(timed, 1)
    if stage.length_km:
        ref = stage.length_km * 1000
        stats["reference_length_m"] = ref
        stats["length_diff_pct"] = round((timed - ref) / ref * 100, 2)
        print(
            f"  length {length / 1000:.3f} km, {what} {timed / 1000:.3f} km"
            f" (reference {stage.length_km} km, {stats['length_diff_pct']:+.2f}%)"
        )
    else:
        print(f"  length {length / 1000:.3f} km" + (f", {what} {timed / 1000:.3f} km" if timed != length else ""))

    out = area.kind_dir("route") / "guide.geojson"
    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": area.crs}},
        "features": [
            {
                "type": "Feature",
                "properties": {"role": "osm_guide", **stats},
                "geometry": {"type": "LineString", "coordinates": xy.tolist()},
            }
        ],
    }
    out.write_text(json.dumps(fc), encoding="utf-8")
    manifest.record_derived(area, "route", out, inputs=["roads"], osm_derived=True, stats=stats)
    return out
