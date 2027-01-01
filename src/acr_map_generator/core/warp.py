"""Grids from rasters in any CRS: the shared way for a terrain or canopy provider to fill its fetch_bbox().

A provider whose data is not in the stage's working CRS, or comes as many files (Cloud Optimized GeoTIFFs over HTTP,
national tiles), hands their paths or URLs to write_grid(): each is read only where it overlaps the bbox, warped onto
the stage's grid, and the first one with a value wins in each cell. difference() makes a canopy height from a
surface model and a terrain model when a country publishes those but no canopy model.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

NODATA = -99999.0
BEYOND = "ACRMG_BEYOND"  # a grid's tag: the id of the provider that filled what its own one has no data for
EMPTY = "ACRMG_EMPTY"  # a grid's tag: write_empty's
HTTP_ENV = {  # remote files: one ranged read per window, no directory listing, a few retries
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff,.TIF,.TIFF",
}


def _write(
    out: Path,
    grid: np.ndarray,
    bbox: tuple[float, float, float, float],
    res: float,
    crs: str,
    tags: dict[str, str] | None = None,
) -> Path:
    """grid (float32, nodata NODATA) to out, written beside it and swapped in whole."""
    tmp = out.with_name(out.name + ".part")
    profile = {
        "driver": "GTiff", "width": grid.shape[1], "height": grid.shape[0], "count": 1, "dtype": "float32",
        "crs": crs, "transform": from_origin(bbox[0], bbox[3], res, res), "nodata": NODATA,
        "compress": "deflate", "predictor": 3, "tiled": True,
    }  # fmt: skip
    with rasterio.open(tmp, "w", **profile) as dst:
        dst.write(grid, 1)
        if tags:
            dst.update_tags(**tags)
    tmp.replace(out)
    return out


def _overview(src_path: str | Path, res: float) -> int | None:
    """The coarsest overview of a projected source still no coarser than `res` m (its index, for rasterio's
    overview_level), None for the full resolution: a coarse grid (the vista, 25 m) from a 1 m file reads a fraction
    of it. Read where WarpedVRT would not choose one by itself."""
    with rasterio.open(src_path) as src:
        if not (src.crs and src.crs.is_projected):
            return None
        factors = src.overviews(1)
        step = src.res[0]
    best = None
    for i, f in enumerate(factors):
        if step * f <= res:
            best = i
    return best


LARGE = 4_000_000  # cells: a source is read over its own part of a grid from this size on (_window)
WINDOW_PAD = 4  # cells kept around a source's box on the grid: its edge as warped, and the resampling's reach


def _window(src, crs: str, bbox: tuple[float, float, float, float], res: float, width: int, height: int):
    """The part of the grid a source can fill, as (row slice, column slice); None where it lies off the grid. All of
    the grid for a small one, or a source in another CRS: over a part of it GDAL chooses its steps differently, and the
    heights come out a little different (not at 0.5 and 1 m in the source's CRS, the large grids there are)."""
    if width * height < LARGE or src.crs != rasterio.crs.CRS.from_user_input(crs):
        return slice(0, height), slice(0, width)
    x0, y0, x1, y1 = src.bounds
    c0, c1 = np.floor((x0 - bbox[0]) / res) - WINDOW_PAD, np.ceil((x1 - bbox[0]) / res) + WINDOW_PAD
    r0, r1 = np.floor((bbox[3] - y1) / res) - WINDOW_PAD, np.ceil((bbox[3] - y0) / res) + WINDOW_PAD
    rows, cols = (slice(int(max(a, 0)), int(min(b, n))) for a, b, n in ((r0, r1, height), (c0, c1, width)))
    return (rows, cols) if rows.start < rows.stop and cols.start < cols.stop else None


class NoData(RuntimeError):
    """No source has a value anywhere on the grid: the sea, or beyond the data's edge. Not a failed download."""


def write_grid(
    sources: list[str | Path],
    bbox: tuple[float, float, float, float],
    res: float,
    crs: str,
    out: Path,
    resampling: Resampling = Resampling.bilinear,
    env: dict | None = None,
    workers: int = 1,
) -> Path:
    """Write out: band 1 of the sources (paths or URLs, in any CRS), warped onto the grid over bbox (minx, miny, maxx,
    maxy) at res m in crs; earlier sources first where they overlap, NODATA where none has a value. Raises NoData when
    none does anywhere. `workers` sources are read at once: for many remote files. On a large
    grid in its CRS a source is held only where it lies: a long stage's is some hundred million cells."""
    minx, miny, maxx, maxy = bbox
    width, height = round((maxx - minx) / res), round((maxy - miny) / res)
    grid = np.full((height, width), NODATA, np.float32)
    empty = np.ones(grid.shape, bool)
    transform = from_origin(minx, maxy, res, res)

    def read(src_path: str | Path):
        # rasterio's Env is a thread's own
        with rasterio.Env(**{**HTTP_ENV, **(env or {})}):
            with rasterio.open(src_path, overview_level=_overview(src_path, res)) as src:
                where = _window(src, crs, bbox, res, width, height)
                if where is None:
                    return None
                nodata = src.nodata if src.nodata is not None else NODATA
                with WarpedVRT(
                    src, crs=crs, transform=transform, width=width, height=height, resampling=resampling,
                    src_nodata=nodata, nodata=NODATA, dtype="float32",
                ) as vrt:  # fmt: skip
                    return where, vrt.read(1, window=Window.from_slices(*where))

    # `workers` at a time, so no more than that many sources are in memory, and none is read once the grid is full
    with ThreadPoolExecutor(workers) as pool:
        for i in range(0, len(sources), workers):
            for found in pool.map(read, sources[i : i + workers]):
                if found is None:
                    continue
                where, a = found
                got = empty[where] & (a != NODATA) & np.isfinite(a)
                grid[where][got] = a[got]  # a view of the grid
                empty[where] &= ~got
            if not empty.any():
                break
    if empty.all():
        raise NoData(f"no data over {bbox} in {len(sources)} source(s)")
    return _write(out, grid, bbox, res, crs)


def write_empty(out: Path, bbox: tuple[float, float, float, float], res: float, crs: str) -> Path:
    """Write out: a grid as write_grid's without a value (is_empty)."""
    shape = round((bbox[3] - bbox[1]) / res), round((bbox[2] - bbox[0]) / res)
    return _write(out, np.full(shape, NODATA, np.float32), bbox, res, crs, {EMPTY: "1"})


def is_empty(f: Path) -> bool:
    """Whether a grid is one of write_empty's."""
    with rasterio.open(f) as src:
        return src.tags().get(EMPTY) == "1"


def fetch_or_empty(provider, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str) -> bool:
    """One tile of many from a grid provider; an empty one where its source has nothing (NoData: the sea, or beyond its
    data), and then False. A failed download still raises. The caller says which tiles may be empty."""
    try:
        provider.fetch_bbox(bbox, res, out, crs)
    except NoData:
        write_empty(out, bbox, res, crs)
        return False
    return True


def difference(surface: Path, terrain: Path, out: Path, floor: float = 0.0) -> Path:
    """Write out: surface - terrain cell by cell (the same grid), at least `floor`; NODATA where either has none. A
    canopy height from a surface model (tree tops, roofs) and a terrain model (the ground)."""
    with rasterio.open(surface) as s, rasterio.open(terrain) as t:
        if (s.shape, s.transform, s.crs) != (t.shape, t.transform, t.crs):
            raise ValueError(f"{surface.name} and {terrain.name} are not on the same grid")
        a, b = s.read(1).astype(np.float32), t.read(1).astype(np.float32)
        bad = (a == (s.nodata if s.nodata is not None else NODATA)) | (
            b == (t.nodata if t.nodata is not None else NODATA)
        )
        res, crs = s.res[0], s.crs
        bbox = (s.bounds.left, s.bounds.bottom, s.bounds.right, s.bounds.top)
    h = np.where(bad, NODATA, np.maximum(a - b, floor)).astype(np.float32)
    return _write(out, h, bbox, res, str(crs))
