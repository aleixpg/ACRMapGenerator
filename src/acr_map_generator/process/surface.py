"""Road surface as an area: the cells of the 0.5 m point-cloud grid that are road, grown from the OSM lines.

The OSM lines (the route guide and the kept side roads) say where the roads are; the point cloud's ground intensity
says how far the surface goes. Per tile (with a margin from its neighbours):

1. Seeds: cells within SEED_M of a line that have ground points. Their intensity, averaged locally (a Gaussian of
   REF_SIGMA m, so tarmac and gravel stretches each get their own), is the road's intensity there.
2. Candidates: cells whose intensity is within K_SPREAD robust spreads of that local road intensity, no further from
   a line than MAX_MAIN_M (the route) or MAX_SIDE_M (a side road).
3. Road: the candidates connected to the seeds, closed (gaps of CLOSE_M), holes filled, thin spurs opened away.
4. Where there are few ground points (under trees), the band FALLBACK_M either side of the line is road.

Junction corners, widenings and lay-bys come out as they are, with no rule of their own. A first cut (issue #20): the
result is for seeing in the app (Surface view); paved yards next to the road can come with it.

Each road cell takes the surface of the nearest line: the route's at that point (route.surface and its changes),
a side road's own (its name's last word / OSM's).

Output: <stage>/build/surface/mask_<ix>_<iy>.tif (uint8: 0 = not road, k = surfaces[k - 1] in index.json; the point
cloud's tile grid) + index.json.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy import ndimage

from ..core import manifest
from ..core.curve import arc_length
from ..core.files import read_line
from ..core.stage import Stage

SEED_M = 1.0  # m either side of a line: surely road
REF_SIGMA = 8.0  # m: the local road intensity is a Gaussian average of the seeds this wide
K_SPREAD = 2.5  # robust spreads (MAD * 1.48) from the road intensity still count as road
MIN_SPREAD = 0.06  # of the road intensity: the spread is never taken smaller than this
MAX_MAIN_M = 7.0  # m from the route guide at most
MAX_SIDE_M = 5.0  # m from a side road at most
CLOSE_M = 1.0  # m: gaps this wide are closed
OPEN_M = 0.5  # m: spurs thinner than this go
FALLBACK_M = 2.5  # m either side of the line where there are few ground points
FEW_POINTS = 0.3  # share of cells with ground points (locally) under which the fallback band is used
MARGIN = 32  # cells taken from the neighbouring tiles (16 m: more than the furthest growth)


def _lines(stage: Stage) -> tuple[list[np.ndarray], list[np.ndarray], list[tuple[np.ndarray, str]]]:
    """The route, the side roads, and every line with its surface (the route cut into its surface runs)."""
    area = stage.area
    guide = manifest.layer_path(area, "route")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    main = read_line(guide)[:, :2]
    s = arc_length(main)
    surf = stage.surface_at(s, main, s)
    labelled: list[tuple[np.ndarray, str]] = []
    a = 0
    for i in range(1, len(main) + 1):
        if i == len(main) or surf[i] != surf[a]:
            labelled.append((main[a : min(i + 1, len(main))], str(surf[a])))
            a = i
    side = []
    path = manifest.layer_path(area, "junctions")
    if path is not None and path.exists():
        for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
            c = np.array(f["geometry"]["coordinates"], dtype=float)[:, :2]
            if not f["properties"].get("enabled", True) or len(c) < 2:
                continue
            side.append(c)
            labelled.append((c, f["properties"].get("acr_surface") or stage.config.route.surface))
    return [main], side, labelled


def _labels(labelled: list, names: list[str], x0: float, y1: float, shape, res: float) -> np.ndarray:
    """Per cell: 1 + the index in names of the nearest line's surface."""
    shapes = [
        ({"type": "LineString", "coordinates": ln.tolist()}, names.index(name) + 1)
        for ln, name in labelled
        if len(ln) > 1
    ]
    lab = rasterize(shapes, out_shape=shape, transform=from_origin(x0, y1, res, res), fill=0, all_touched=True)
    if not lab.any():
        return lab.astype(np.uint8)
    _, (ri, ci) = ndimage.distance_transform_edt(lab == 0, return_indices=True)
    return lab[ri, ci].astype(np.uint8)


def _canvas(index: dict, folder: Path, ix: int, iy: int, n: int, m: int) -> np.ndarray:
    """The tile's intensity with m cells of its neighbours around it (NaN where none)."""
    out = np.full((n + 2 * m, n + 2 * m), np.nan, np.float32)
    files = {(t["ix"], t["iy"]): t["file"] for t in index["tiles"]}
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            f = files.get((ix + dx, iy + dy))
            if f is None:
                continue
            with rasterio.open(folder / f) as r:
                a = r.read(1)
            # rows go down (north-up): the tile north of this one (dy = +1) is above it
            r0, c0 = m + (-dy) * n, m + dx * n
            rs, cs = slice(max(r0, 0), min(r0 + n, n + 2 * m)), slice(max(c0, 0), min(c0 + n, n + 2 * m))
            out[rs, cs] = a[rs.start - r0 : rs.stop - r0, cs.start - c0 : cs.stop - c0]
    return out


def road_mask(inten: np.ndarray, d_main: np.ndarray, d_side: np.ndarray, res: float) -> np.ndarray:
    """Road cells (bool) of an intensity grid (NaN: no ground points) given each cell's distance (m) to the route
    and to the nearest side road. See the module doc."""
    have = np.isfinite(inten)
    d_line = np.minimum(d_main, d_side)
    seed = have & (d_line <= SEED_M)
    road = np.zeros(inten.shape, bool)
    if seed.any():
        sig = REF_SIGMA / res
        w = ndimage.gaussian_filter(seed.astype(np.float32), sig)
        ref = ndimage.gaussian_filter(np.where(seed, inten, 0).astype(np.float32), sig) / np.maximum(w, 1e-6)
        dev = np.abs(inten[seed] - ref[seed])
        spread = max(1.48 * float(np.median(dev)), MIN_SPREAD * float(np.median(ref[seed])))
        allowed = (d_main <= MAX_MAIN_M) | (d_side <= MAX_SIDE_M)
        cand = (have & (np.abs(inten - ref) <= K_SPREAD * spread) & allowed & (w > 1e-3)) | seed
        lab, _ = ndimage.label(cand)
        keep = np.unique(lab[seed])
        road = np.isin(lab, keep[keep > 0])
    # few ground points (under trees): the band along the line
    dense = ndimage.uniform_filter(have.astype(np.float32), size=int(round(6 / res)) | 1)
    road |= (dense < FEW_POINTS) & (d_line <= FALLBACK_M)
    k_close = max(1, int(round(CLOSE_M / res)))
    road = ndimage.binary_closing(road, structure=np.ones((2 * k_close + 1,) * 2), border_value=0)
    road = ndimage.binary_fill_holes(road)
    k_open = max(1, int(round(OPEN_M / res)))
    road = ndimage.binary_opening(road, structure=np.ones((2 * k_open + 1,) * 2))
    return road & ((d_main <= MAX_MAIN_M + CLOSE_M) | (d_side <= MAX_SIDE_M + CLOSE_M))


class SurfaceLabels:
    """The surface step's tiles for lookups: name_at(e, n) -> the ACR surface there, or None (not road)."""

    def __init__(self, area):
        index = manifest.layer_path(area, "surface")
        self.ok = index is not None and index.exists()
        if not self.ok:
            return
        meta = json.loads(index.read_text(encoding="utf-8"))
        self.res, self.tile = float(meta["res"]), float(meta["tile_m"])
        self.names = np.array([None, *meta.get("surfaces", ["road"])], dtype=object)
        self.ok = bool(meta["tiles"])
        if not self.ok:
            return
        labels = []
        for t in meta["tiles"]:
            with rasterio.open(index.parent / t["file"]) as r:
                labels.append(r.read(1))
        # all the tiles in one array, and which of them lies at each tile position (-1: none)
        self._labels = np.stack(labels)
        keys = np.array([(t["ix"], t["iy"]) for t in meta["tiles"]])
        self._origin = keys.min(axis=0)
        self._at = np.full(np.ptp(keys, axis=0) + 1, -1, dtype=np.int64)
        self._at[tuple((keys - self._origin).T)] = np.arange(len(keys))

    def label_at(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        """Label per point (0: not road), nearest cell."""
        e, n = np.asarray(e, float), np.asarray(n, float)
        out = np.zeros(e.shape, np.uint8)
        if not self.ok:
            return out
        ix, iy = np.floor(e / self.tile).astype(np.int64), np.floor(n / self.tile).astype(np.int64)
        k = int(round(self.tile / self.res))
        (x0, y0), (nx, ny) = self._origin, self._at.shape
        near = (ix >= x0) & (ix < x0 + nx) & (iy >= y0) & (iy < y0 + ny)
        which = self._at[ix[near] - x0, iy[near] - y0]
        on = which >= 0
        near[near] = on
        ix, iy = ix[near], iy[near]
        col = np.clip(((e[near] - ix * self.tile) / self.res).astype(np.int64), 0, k - 1)
        row = np.clip((((iy + 1) * self.tile - n[near]) / self.res).astype(np.int64), 0, k - 1)
        out[near] = self._labels[which[on], row, col]
        return out

    def name_at(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        return self.names[self.label_at(e, n)]


def _distance(lines: list[np.ndarray], x0: float, y1: float, shape: tuple[int, int], res: float) -> np.ndarray:
    """Distance (m) from each cell to the nearest of the lines (inf without any)."""
    if not lines:
        return np.full(shape, np.inf)
    geoms = [{"type": "LineString", "coordinates": ln.tolist()} for ln in lines if len(ln) > 1]
    on = rasterize(
        [(g, 1) for g in geoms], out_shape=shape, transform=from_origin(x0, y1, res, res), fill=0, all_touched=True
    )
    if not on.any():
        return np.full(shape, np.inf)
    return ndimage.distance_transform_edt(on == 0) * res


def build_surface(stage: Stage) -> Path:
    area = stage.area
    pc_index = manifest.layer_path(area, "pointcloud")
    if pc_index is None or not pc_index.exists():
        raise FileNotFoundError(f"needs the point cloud first; run: build {stage.name}")
    index = json.loads(pc_index.read_text(encoding="utf-8"))
    res, tile = float(index["res"]), float(index["tile_m"])
    n = int(round(tile / res))
    main, side, labelled = _lines(stage)
    names = sorted({name for _, name in labelled})
    out_dir = area.kind_dir("surface")
    tiles, cells = [], 0
    m = MARGIN
    for t in index["tiles"]:
        ix, iy = t["ix"], t["iy"]
        inten = _canvas(index, pc_index.parent, ix, iy, n, m)
        x0, y1 = ix * tile - m * res, (iy + 1) * tile + m * res
        shape = inten.shape
        d_main = _distance(main, x0, y1, shape, res)
        d_side = _distance(side, x0, y1, shape, res)
        if np.minimum(d_main, d_side).min() > MAX_MAIN_M + m * res:
            continue
        road = road_mask(inten, d_main, d_side, res)
        if not road[m : m + n, m : m + n].any():
            continue
        road = np.where(road, _labels(labelled, names, x0, y1, shape, res), 0)[m : m + n, m : m + n]
        f = out_dir / f"mask_{ix}_{iy}.tif"
        part = f.with_name(f.name + ".part")
        with rasterio.open(
            part,
            "w",
            driver="GTiff",
            width=n,
            height=n,
            count=1,
            dtype="uint8",
            crs=area.crs,
            transform=from_origin(ix * tile, (iy + 1) * tile, res, res),
            nodata=0,
            compress="deflate",
        ) as dst:
            dst.write(road.astype(np.uint8), 1)
        part.replace(f)
        tiles.append({"file": f.name, "ix": ix, "iy": iy})
        cells += int((road > 0).sum())
    stats = {"res": res, "tile_m": tile, "road_m2": round(cells * res * res), "tiles": len(tiles)}
    out = out_dir / "index.json"
    out.write_text(json.dumps({**stats, "surfaces": names, "tiles": tiles}, indent=1), encoding="utf-8")
    manifest.record_derived(
        area, "surface", out, inputs=["pointcloud", "route", "junctions"], osm_derived=False, stats=stats
    )
    print(f"  road surface: {stats['road_m2'] / 10000:.2f} ha in {len(tiles)} tiles")
    return out
