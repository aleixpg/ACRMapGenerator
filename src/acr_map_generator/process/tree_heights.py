"""Trees beside the road from a map of tree heights, where no classified point cloud covers the stage ([scenery]; with
one, process/scenery.py finds the real trees in it).

Two sorts of map, the better first (source()):
- the country's measured canopy height (kind "canopy": Wales, 1 m). A tree at each local peak, as in the point cloud,
  then the woods filled between them: at 1 m, crowns that touch are one peak. Its surface has the roofs in it too: a flat
  patch is one (as process/scenery.py tells a roof without its class), and so is what the worldwide map below, which
  knows trees from houses, sees no tree near. No tree stands on them.
- worldwide, heights estimated from satellite images (kind "treeheight"). They show where the woods are and about how
  high, not one tree from the next: only filled.

Filled: about DENSITY trees a hectare under tree cover, as the point clouds give, each as high as the map says there.
A height does not tell a conifer from a broadleaf: [scenery] conifer_pct says how many are, in patches; where a land use
map knows the wood, the export takes its word (export/scenery.as_mapped).

Trees only: no buildings and no ground cover. None on a kept side road, or on the road (the estimated map has trees over
most narrow roads); the export keeps the clearance from the road's edge.

Output as process/scenery.py's, in <stage>/build/scenery/: trees.json, buildings.json and cover.json (empty), index.json
("heights": the provider), and the heights kept, h_<provider>_<ix>_<iy>.tif."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ..core import manifest, registry, warp
from ..core.curve import arc_length, resample
from ..core.raster import load_terrain, open_raster
from ..core.stage import Stage
from .centreline import centreline_inputs
from .corridor import route_tiles, tile_fits
from .junctions import side_road_lines
from .pointcloud import MARGIN
from .scenery import CROWN_CAP, SIDE_ROAD_HALF, EdgeDistance, _within_reach, data_support

RES = 1.0  # m
TILE = 256.0  # m
WORKERS = 4  # tiles asked for at once
PAD = 8.0  # m around a tile: a crown on its edge is seen whole
TREE_MIN_H = 3.0  # m above the ground, as in the point cloud (process/scenery.py)
MAX_H = 90.0  # m: higher is no height (a map's own mark for no data)
PEAK_WINDOW = 3  # cells: one tree per local maximum of the smoothed height
DENSITY = 200.0  # trees a hectare under tree cover
FILL_GAP = 0.6  # of the lattice's step: no filled tree nearer a peak's than this
FILL_VARY = (0.85, 1.1)  # of the height there: a wood's trees are not all one height
ROOF_MIN_H = 2.5  # m
ROOF_FLAT = 0.2  # m: a roof's surface bends less than this (Laplacian, 3 x 3 cells)
ROOF_MIN_AREA = 20.0  # m²
# ... or where the estimated map has nothing over UNSEEN_H m within UNSEEN_AROUND cells. In Wales, on 69 buildings beside
# a stage: 130 trees on them by the flat test alone, 22 with this one, and 3 % of the trees elsewhere lost
UNSEEN_H = 2.0
UNSEEN_AROUND = 7
CROWN = {"conifer": 0.2, "broadleaf": 0.35}  # a crown's radius per m of height (core/planting.CROWN)
PATCH = 50.0  # m: about how wide a patch of one kind is
STRAY = 0.2  # how much of a tree's kind is its own chance, not its patch's


def source(stage: Stage) -> registry.Provider | None:
    """The map of heights the stage's trees come from; None with a point cloud (or without either)."""
    try:
        registry.select("pointcloud", stage.area)
        return None
    except LookupError:
        pass
    for kind in ("canopy", "treeheight"):
        try:
            return registry.select(kind, stage.area)
        except LookupError:
            continue
    return None


def support(stage: Stage) -> dict:
    """process/scenery.data_support, and where no point cloud covers the stage, what a map of heights gives: "heights"
    (the provider, None with a point cloud), "heights_title", "estimated" (from satellite images, not measured)."""
    out = data_support(stage) | {"heights": None, "heights_title": None, "estimated": False}
    p = source(stage)
    if p is None:
        return out
    notes = ["no classified LiDAR point cloud covers this stage: trees only, no buildings or ground cover"]
    a = stage.area
    mid = (a.west + a.east) / 2, (a.south + a.north) / 2
    if any(q.info.by_hand and q.info.contains(*mid) for q in registry.providers("pointcloud")):
        notes.append("the country's LiDAR files, downloaded by hand, would give the real trees and buildings (Fetch)")
    return out | {"ok": True, "trees": True, "buildings": False, "notes": notes, "heights": p.info.id,
                  "heights_title": p.info.title, "estimated": p.info.kind == "treeheight"}  # fmt: skip


def _hash(ix: np.ndarray, iy: np.ndarray, salt: int) -> np.ndarray:
    """0..1 from whole numbers, the same wherever it is asked: a tree does not move when the line does."""
    h = (np.asarray(ix, np.int64) * 73856093) ^ (np.asarray(iy, np.int64) * 19349663) ^ (salt * 83492791)
    h = (h ^ (h >> 13)) * 1274126177 & 0x7FFFFFFF
    h = (h ^ (h >> 16)) * 668265263 & 0x7FFFFFFF
    return ((h ^ (h >> 15)) & 0xFFFFFF) / 0x1000000


def roofs(h: np.ndarray) -> np.ndarray:
    """Where a surface model's height above the ground is a roof's: flat patches of ROOF_MIN_AREA m² and more."""
    from scipy import ndimage as ndi

    rough = ndi.uniform_filter(np.abs(ndi.laplace(h)), 3)
    flat = ndi.binary_opening((h >= ROOF_MIN_H) & (rough < ROOF_FLAT))
    lab, n = ndi.label(flat)
    if not n:
        return flat
    size = ndi.sum(flat, lab, range(1, n + 1)) * RES * RES
    # out to its walls: the flat test fails within a cell or two of an edge
    return ndi.binary_dilation(np.isin(lab, np.flatnonzero(size >= ROOF_MIN_AREA) + 1), iterations=2)


def find(h: np.ndarray, x0: float, y1: float, measured: bool, estimate: np.ndarray | None = None) -> np.ndarray:
    """The trees on a grid of heights above the ground (its top left corner at x0, y1; NaN: none known): (n, 3) of x, y,
    height. measured: a tree at each peak first, and no tree on a roof (estimate: the estimated heights on the same grid, which
    tell one); else only filled."""
    from scipy import ndimage as ndi

    h = np.where(np.isfinite(h) & (h <= MAX_H), h, 0.0)
    tree = h >= TREE_MIN_H
    if measured:
        tree &= ~roofs(h)
        if estimate is not None:
            seen = np.where(np.isfinite(estimate) & (estimate <= MAX_H), estimate, 0.0)
            tree &= ndi.maximum_filter(seen, size=UNSEEN_AROUND) >= UNSEEN_H
    tree = ndi.binary_opening(tree)
    tops = np.zeros((0, 3))
    if measured and tree.any():
        s = ndi.gaussian_filter(np.where(tree, h, 0), 0.7)
        lab, n = ndi.label((s == ndi.maximum_filter(s, size=PEAK_WINDOW)) & tree)
        rc = np.array(ndi.maximum_position(s, lab, range(1, n + 1))).reshape(-1, 2)
        tops = np.column_stack([x0 + (rc[:, 1] + 0.5) * RES, y1 - (rc[:, 0] + 0.5) * RES, h[rc[:, 0], rc[:, 1]]])
    # the lattice's cells are the same whatever the tile, each with its point somewhere in its middle
    step = 100.0 / np.sqrt(DENSITY)
    rows, cols = h.shape
    ix, iy = np.meshgrid(np.arange(np.floor(x0 / step), np.ceil((x0 + cols * RES) / step)).astype(np.int64),
                         np.arange(np.floor((y1 - rows * RES) / step), np.ceil(y1 / step)).astype(np.int64))  # fmt: skip
    ix, iy = ix.ravel(), iy.ravel()
    x = (ix + 0.1 + 0.8 * _hash(ix, iy, 1)) * step
    y = (iy + 0.1 + 0.8 * _hash(ix, iy, 2)) * step
    c, r = np.floor((x - x0) / RES).astype(int), np.floor((y1 - y) / RES).astype(int)
    on = (c >= 0) & (c < cols) & (r >= 0) & (r < rows)
    on[on] = tree[r[on], c[on]]
    if len(tops) and on.any():
        from scipy.spatial import cKDTree

        d, _ = cKDTree(tops[:, :2]).query(np.column_stack([x[on], y[on]]))
        on[on] = d >= FILL_GAP * step
    vary = FILL_VARY[0] + (FILL_VARY[1] - FILL_VARY[0]) * _hash(ix[on], iy[on], 3)
    filled = np.column_stack([x[on], y[on], np.maximum(h[r[on], c[on]] * vary, TREE_MIN_H)])
    return np.vstack([tops, filled])


def conifers(xy: np.ndarray, pct: float) -> np.ndarray:
    """Which trees are conifers: pct % of them, in patches about PATCH m wide with some of the other kind among them."""
    if not len(xy):
        return np.zeros(0, bool)
    u, v = xy[:, 0] / PATCH, xy[:, 1] / PATCH
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    a, b = (t * t * (3 - 2 * t) for t in (u - i, v - j))
    patch = (_hash(i, j, 4) * (1 - a) + _hash(i + 1, j, 4) * a) * (1 - b) + (
        _hash(i, j + 1, 4) * (1 - a) + _hash(i + 1, j + 1, 4) * a
    ) * b
    own = _hash(np.round(xy[:, 0] * 10), np.round(xy[:, 1] * 10), 5)
    order = np.argsort((1 - STRAY) * patch + STRAY * own, kind="stable")
    out = np.zeros(len(xy), bool)
    out[order[: round(len(xy) * pct / 100)]] = True
    return out


def _off_side_roads(stage: Stage, xy: np.ndarray) -> np.ndarray:
    """Per tree, whether it stands clear of the kept side roads."""
    from scipy.spatial import cKDTree

    lines = [resample(ln, 1.0)[1] for ln in side_road_lines(stage) if arc_length(ln)[-1] > 1]
    if not lines or not len(xy):
        return np.ones(len(xy), bool)
    d, _ = cKDTree(np.vstack(lines)).query(xy)
    return d > SIDE_ROAD_HALF


def _tiles(stage: Stage, provider, keys: list[tuple[int, int]], out_dir: Path) -> dict[tuple[int, int], Path]:
    """The tiles' heights, fetched where they are not there yet."""
    pid = provider.info.id
    files = {k: out_dir / f"h_{pid}_{k[0]}_{k[1]}.tif" for k in keys}
    todo = [
        ((k[0] * TILE - PAD, k[1] * TILE - PAD, (k[0] + 1) * TILE + PAD, (k[1] + 1) * TILE + PAD), f)
        for k, f in files.items()
        if not tile_fits(f, RES, TILE + 2 * PAD)
    ]
    print(
        f"  tree heights: {len(keys)} tiles of {TILE:.0f} m at {RES:g} m ({len(todo)} to download) from {pid}",
        flush=True,
    )

    def fetch(bbox, f: Path) -> None:
        warp.fetch_or_empty(provider, bbox, RES, f, stage.area.crs)  # empty: no trees known there

    if todo and hasattr(provider, "fetch_bboxes"):
        provider.fetch_bboxes(todo, RES, stage.area.crs)
    else:
        with ThreadPoolExecutor(WORKERS) as pool:
            jobs = pool.map(lambda b: fetch(*b), todo)
            for n, _ in enumerate(jobs, 1):
                if n % 10 == 0 or n == len(todo):
                    print(f"    {n}/{len(todo)}", flush=True)
    return files


def build_tree_heights(stage: Stage) -> Path:
    """Fetch the heights within reach of the road and write the trees found."""
    t0 = time.time()
    cfg, area = stage.config.scenery, stage.area
    provider = source(stage)
    ci = centreline_inputs(stage)
    if provider is None or ci is None:
        raise FileNotFoundError(f"needs a map of tree heights and the centre line first; run: build {stage.name}")
    measured = provider.info.kind == "canopy"
    out_dir = area.kind_dir("scenery")
    line = ci["cl"][:, :2]
    hw = float(max(np.max(h) for h in (ci["hw"] if isinstance(ci["hw"], tuple) else (ci["hw"],))))
    reach = max(cfg.max_distance_m, cfg.far_m)
    keys = route_tiles(line, hw + reach + MARGIN, TILE)
    files = _tiles(stage, provider, keys, out_dir)
    second = registry.select("treeheight", area) if measured else None  # tells the roofs from the trees
    seen = _tiles(stage, second, keys, out_dir) if second else {}
    for f in set(out_dir.glob("h_*.tif")) - set(files.values()) - set(seen.values()):
        f.unlink()  # another provider's, or beside a line that is no longer there
    found = []
    for (ix, iy), f in files.items():
        r = open_raster(f)
        t = find(r.z, ix * TILE - PAD, (iy + 1) * TILE + PAD, measured,
                 open_raster(seen[ix, iy]).z if seen else None)  # fmt: skip
        here = (np.floor(t[:, 0] / TILE) == ix) & (np.floor(t[:, 1] / TILE) == iy)  # its own, not its pad's
        found.append(t[here])
    t = np.vstack(found) if found else np.zeros((0, 3))
    edge = EdgeDistance(ci["cl"], ci["hw"], ci["s"])
    d = edge(t[:, :2]) if len(t) else np.zeros(0)
    t = t[(d > cfg.clearance_m) & (d <= reach + MARGIN)]
    t = t[_off_side_roads(stage, t[:, :2])]
    ground = load_terrain(area).sample(t[:, 0], t[:, 1]) if len(t) else np.zeros(0)
    t, ground = t[np.isfinite(ground)], ground[np.isfinite(ground)]
    needle = conifers(t[:, :2], cfg.conifer_pct)
    rows = []
    for (x, y, h), g, c in zip(t.tolist(), ground.tolist(), needle.tolist()):
        kind = "conifer" if c else "broadleaf"
        rows.append([x, y, g, h, min(CROWN[kind] * h, CROWN_CAP[0] + CROWN_CAP[1] * h), kind])
    trees, _ = _within_reach(edge, rows, [], cfg.max_distance_m, cfg.far_m)

    (out_dir / "cover.json").write_text(json.dumps({"crs": area.crs, "grass": [], "shrub": [], "stone": []}), "utf-8")
    (out_dir / "trees.json").write_text(json.dumps({"crs": area.crs, "trees": trees}), "utf-8")
    (out_dir / "buildings.json").write_text(json.dumps({"crs": area.crs, "buildings": []}), "utf-8")
    for f in out_dir.glob("rock_*.npz"):  # a point cloud's, from before
        f.unlink()
    hs = [x["height"] for x in trees] or [0.0]
    index = {
        "res": RES,
        "tile_m": TILE,
        "max_distance_m": cfg.max_distance_m,
        "pointcloud": None,
        "landcover": None,
        "heights": provider.info.id,
        "estimated": not measured,
        "trees": len(trees),
        "far_trees": sum(x["edge_m"] - x["crown_r"] > cfg.max_distance_m for x in trees),
        "far_trees_m": cfg.far_m,
        "trees_by_kind": {k: n for k in CROWN if (n := sum(x["kind"] == k for x in trees))},
        "tree_height_p10_p50_p90": [round(float(q), 1) for q in np.percentile(hs, [10, 50, 90])],
        "buildings": 0,
        "cover_samples": {},
        "building_m2": 0,
        "cover_pct": {},
        "seconds": round(time.time() - t0, 1),
    }
    idx = out_dir / "index.json"
    idx.write_text(json.dumps(index, indent=1), "utf-8")
    manifest.record(area, provider, idx, kind="tree_heights", extra={"resolution_m": RES})  # its credit
    if second:
        manifest.record(area, second, idx, kind="tree_heights_roofs", extra={"resolution_m": RES})
    else:
        manifest.drop(area, "tree_heights_roofs")
    manifest.record_derived(area, "scenery", idx, inputs=["tree_heights", "centreline"], osm_derived=False,
                            stats={k: index[k] for k in ("trees", "buildings")})  # fmt: skip
    print(f"  tree heights: {len(trees)} trees {index['trees_by_kind']}, {index['seconds']} s")
    if not measured:
        print("  NOTE: the tree heights are estimated from satellite images: the woods are about right, not each tree")
    return idx


def made_here(stage: Stage) -> bool:
    """Whether the trees in the stage's folder are this step's, not the point cloud's."""
    try:
        idx = json.loads((stage.area.data_dir / "scenery" / "index.json").read_text("utf-8"))
        return idx.get("heights") is not None
    except (OSError, ValueError):
        return False
