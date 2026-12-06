"""The road's edges as drawn by hand: <stage>.edges.geojson beside the stage file.

Where the measured edge is wrong (a grassy track the imagery hardly shows, a flat field the terrain cannot tell from
the road), a stretch of the left or right edge is drawn in the app. The file is a FeatureCollection (WGS84 lon / lat)
of LineStrings, each with "side": "left" or "right" (of the driving direction). Along a stretch the edge is where it
crosses each cross-section of the line; elsewhere the measured edge stays (process/centreline.py). A stretch is
drawn from the measured edge and back to it, so it joins the rest.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

SCHEMA = "acrmg/edges"
VERSION = 1
SIDES = ("left", "right")
SUFFIX = ".edges.geojson"
DENSE = 0.25  # m between the points of a stretch where it is crossed
REACH = 0.6  # m: a cross-section takes the stretch's point within this of it (along the line)


def edges_path(stage_file: Path) -> Path:
    return stage_file.with_name(f"{stage_file.stem}{SUFFIX}")


def read_edges(stage_file: Path) -> list[dict]:
    """The stretches drawn: [{"side": "left" | "right", "coords": [[lon, lat], ...]}] (none when there is no file)."""
    path = edges_path(stage_file)
    if not path.is_file():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for f in doc.get("features", []):
        side = f.get("properties", {}).get("side")
        coords = f.get("geometry", {}).get("coordinates", [])
        if side in SIDES and len(coords) >= 2:
            out.append({"side": side, "coords": [[float(c[0]), float(c[1])] for c in coords]})
    return out


def write_edges(stage_file: Path, edges: list[dict]) -> Path:
    """Write the stretches (as read_edges gives them); no stretch removes the file."""
    from .files import write_atomic

    path = edges_path(stage_file)
    kept = [e for e in edges if e.get("side") in SIDES and len(e.get("coords", [])) >= 2]
    if not kept:
        path.unlink(missing_ok=True)
        return path
    rows = []
    for e in kept:
        coords = [[round(float(c[0]), 7), round(float(c[1]), 7)] for c in e["coords"]]
        rows.append(
            json.dumps(
                {
                    "type": "Feature",
                    "properties": {"side": e["side"]},
                    "geometry": {"type": "LineString", "coordinates": coords},
                }
            )
        )
    head = json.dumps({"schema": SCHEMA, "version": VERSION})
    text = '{"type": "FeatureCollection", "properties": ' + head + ', "features": [\n ' + ",\n ".join(rows) + "\n]}\n"
    write_atomic(path, text)
    return path


def _dense(p: np.ndarray) -> np.ndarray:
    seg = np.hypot(*np.diff(p, axis=0).T)
    s = np.r_[0, np.cumsum(seg)]
    t = np.arange(0, s[-1] + 1e-9, DENSE)
    return np.column_stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])])


def drawn_offsets(xy: np.ndarray, left: np.ndarray, stretch: np.ndarray, side: str) -> tuple[np.ndarray, np.ndarray]:
    """Where a stretch (projected points) crosses the cross-sections of the line xy (every few metres, `left` the
    unit normals to its left): (index of each cross-section it crosses, m from the line to it there)."""
    from scipy.spatial import cKDTree

    p = _dense(stretch)
    tan = np.column_stack([left[:, 1], -left[:, 0]])  # the driving direction
    sign = 1.0 if side == "left" else -1.0
    near = cKDTree(xy).query_ball_point(p, r=15.0)  # the cross-sections the stretch passes by
    idx = sorted({i for lst in near for i in lst})
    out_i, out_w = [], []
    for i in idx:
        d = p - xy[i]
        t, n = d @ tan[i], sign * (d @ left[i])
        ok = (np.abs(t) <= REACH) & (n > 0)
        if ok.any():
            k = np.where(ok)[0][np.abs(t[ok]).argmin()]
            out_i.append(i)
            out_w.append(n[k])
    return np.array(out_i, dtype=int), np.array(out_w, dtype=float)
