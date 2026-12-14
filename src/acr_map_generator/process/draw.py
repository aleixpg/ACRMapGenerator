"""Drawing a new stage's line on a map: legs between clicked points that follow the OSM roads.

The first point fixes the working CRS. Roads are fetched (and cached, see route_import._cached_roads) around the
points with a margin; a point near the edge of what was fetched fetches a larger area. Each leg goes from the road
node nearest one point to the one nearest the next, by the shortest way along the roads; where there is no road
near a point, or no way between them, or roads are not wanted, the leg is a straight line.
"""

from __future__ import annotations

import threading

import numpy as np
from pyproj import Transformer

from ..core import registry
from ..core.area import Area
from .route import RoadGraph, _dijkstra
from .route_import import _cached_roads, default_crs

DRAW_MARGIN_M = 6000.0  # roads fetched this far around the points (a larger area costs Overpass little more time)
EDGE_M = 500.0  # a point closer than this to the edge of the fetched area fetches a larger one
SNAP_MAX_M = 150.0  # a point further than this from any road node is not snapped: the leg is straight
# (road nodes are OSM vertices, sparse on long straight roads)


class Drawer:
    def __init__(self, name: str, log=print, root=None):
        self.name = name
        self.root = root  # the roads cache: <root>/import/ (a project's _cache/draw/; None: the app cache)
        self.log = log
        self.crs: str | None = None
        self.t = self.inv = None
        self.bbox: tuple[float, float, float, float] | None = None  # fetched area, working CRS
        self.graph: RoadGraph | None = None
        self._lock = threading.Lock()  # the GUI calls from several threads (a prefetch and the first click)

    def _project(self, lonlat) -> np.ndarray:
        if self.crs is None:
            self.crs = default_crs(*lonlat)
            self.t = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
            self.inv = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        return np.array(self.t.transform(*lonlat))

    def _covers(self, xy: np.ndarray) -> bool:
        if self.bbox is None:
            return False
        x0, y0, x1, y1 = self.bbox
        return x0 + EDGE_M <= xy[0] <= x1 - EDGE_M and y0 + EDGE_M <= xy[1] <= y1 - EDGE_M

    def _ensure(self, pts: list[np.ndarray]) -> None:
        if all(self._covers(p) for p in pts) and self.graph is not None:
            return
        xs = [p[0] for p in pts] + ([self.bbox[0], self.bbox[2]] if self.bbox else [])
        ys = [p[1] for p in pts] + ([self.bbox[1], self.bbox[3]] if self.bbox else [])
        x0, y0 = min(xs) - DRAW_MARGIN_M, min(ys) - DRAW_MARGIN_M
        x1, y1 = max(xs) + DRAW_MARGIN_M, max(ys) + DRAW_MARGIN_M
        lons, lats = zip(*(self.inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
        area = Area(self.name, self.name, min(lons), min(lats), max(lons), max(lats), self.crs, 1.0, root=self.root)
        features = _cached_roads(registry.select("roads", area), area, self.log)
        self.graph = RoadGraph(features, [])
        self.bbox = (x0, y0, x1, y1)

    def snap(self, lonlat) -> dict:
        """The point on the nearest road node (within SNAP_MAX_M), for the first point of a line."""
        with self._lock:
            return self._snap(lonlat)

    def leg(self, a, b, follow_roads: bool = True) -> dict:
        """The way from a to b (lon, lat): along the roads, or straight. Returns {coords: [[lon, lat], ...] from a
        to b, on_roads: bool}."""
        with self._lock:
            return self._leg(a, b, follow_roads)

    def _snap(self, lonlat) -> dict:
        p = self._project(lonlat)
        self._ensure([p])
        node, d = self.graph.snap(*p)
        if d > SNAP_MAX_M:
            return {"coords": [list(lonlat)], "on_road": False}
        return {"coords": [list(self.inv.transform(*node))], "on_road": True}

    def _leg(self, a, b, follow_roads: bool) -> dict:
        if not follow_roads:
            return {"coords": [list(a), list(b)], "on_roads": False}
        pa, pb = self._project(a), self._project(b)
        self._ensure([pa, pb])
        (na, da), (nb, db) = self.graph.snap(*pa), self.graph.snap(*pb)
        if da > SNAP_MAX_M or db > SNAP_MAX_M:
            return {"coords": [list(a), list(b)], "on_roads": False}
        try:
            path = [na] if na == nb else _dijkstra(self.graph.adj, na, nb)
        except RuntimeError:  # no way between them along the roads
            return {"coords": [list(a), list(b)], "on_roads": False}
        return {"coords": [list(self.inv.transform(x, y)) for x, y in path], "on_roads": True}
