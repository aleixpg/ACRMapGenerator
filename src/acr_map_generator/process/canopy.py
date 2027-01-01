"""Canopy height along the route: tiles of the canopy height model (vegetation height above the ground) within
BUFFER m of the route guide (the stage's line). The centre line search uses it to tell road under trees (where the terrain model
is interpolated from few ground points) from open road.

Where there is no such model, or its server fails, the canopy is made from the point cloud, if one covers the stage
(sources/canopy/from_pointcloud.py)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import requests
from rasterio.errors import RasterioIOError

from ..core import manifest, registry, warp
from ..core.curve import resample
from ..core.files import read_line
from ..core.stage import Stage
from .corridor import kept_tiles, route_tiles, tile_fits

RES = 1.0  # m (the model is 0.5 m; 1 m is enough to tell trees over the road)
TILE = 256.0  # m
BUFFER = 25.0  # m either side of the route guide (the centre line search looks up to 12 m away)
OVERLAP = 2.0  # m
# Road under trees: vegetation over CANOPY_H m on at least CANOPY_SHARE of the samples CANOPY_ACROSS m either side
# of the line; covered stretches are widened by COVERED_PAD m at both ends.
CANOPY_H = 3.0
CANOPY_ACROSS = 3.0
CANOPY_SHARE = 0.5
COVERED_PAD = 10.0


def covered_along(area, pts: np.ndarray, nrm: np.ndarray, step: float = 2.0) -> np.ndarray:
    """Per point of a line sampled every `step` m (with its normals): is the road under trees? All False without a
    canopy layer."""
    from ..core.raster import load_tiles

    canopy = load_tiles(area, "canopy")
    if canopy is None or not len(pts):
        return np.zeros(len(pts), dtype=bool)
    across = np.arange(-CANOPY_ACROSS, CANOPY_ACROSS + 1e-9, 1.0)
    h = canopy.sample(pts[:, 0:1] + nrm[:, 0:1] * across, pts[:, 1:2] + nrm[:, 1:2] * across)
    cov = np.nanmean(np.where(np.isnan(h), 0.0, h > CANOPY_H), axis=1) >= CANOPY_SHARE
    pad = int(round(COVERED_PAD / step))
    if pad and cov.any():
        cov = np.convolve(cov.astype(float), np.ones(2 * pad + 1), mode="same") > 0
    return cov


def _box(ix: int, iy: int) -> tuple[float, float, float, float]:
    return (ix * TILE - OVERLAP, iy * TILE - OVERLAP, (ix + 1) * TILE + OVERLAP, (iy + 1) * TILE + OVERLAP)


def _fetch_model(provider, area, keys: list[tuple[int, int]], out_dir: Path, other: bool) -> None:
    """The tiles not there yet, from a canopy height model; one of the sea is empty. Raises warp.NoData when it has none
    of them, or not all and there is an other source (the point cloud may know more: a model is made after it)."""
    files = {k: out_dir / f"tile_{k[0]}_{k[1]}.tif" for k in keys}
    todo = [k for k, f in files.items() if not tile_fits(f, RES, TILE + 2 * OVERLAP)]
    if todo and hasattr(provider, "fetch_bboxes"):
        provider.fetch_bboxes([(_box(*k), files[k]) for k in todo], RES, area.crs)
    else:
        for n, k in enumerate(keys, 1):
            if k in todo:
                if other:  # no need to ask for the rest
                    provider.fetch_bbox(_box(*k), RES, files[k], area.crs)
                else:
                    warp.fetch_or_empty(provider, _box(*k), RES, files[k], area.crs)
            if n % 10 == 0 or n == len(keys):
                print(f"  {n}/{len(keys)}")
    empty = [f for f in files.values() if warp.is_empty(f)]
    if empty and (other or len(empty) == len(files)):
        for f in empty:  # not kept: asked for again the next time
            f.unlink()
        raise warp.NoData(f"no data in {len(empty)} of {len(files)} tiles along the road")
    if empty:
        print(f"  {len(empty)} tiles have no canopy in {provider.info.id}: the sea, or beyond its data")


def fetch_canopy(stage: Stage) -> Path:
    area = stage.area
    guide = manifest.layer_path(area, "reach")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    line = read_line(guide)[:, :2]
    provider = registry.select("canopy", area)
    from ..sources.canopy.from_pointcloud import PointcloudCanopy
    from .junctions import SIDE_BUFFER, side_road_lines

    keys = set(route_tiles(line, BUFFER, TILE))
    sides = side_road_lines(stage, "side_candidates")
    for side in sides:  # and around the side roads that may be kept
        keys |= set(route_tiles(side, SIDE_BUFFER, TILE))
    keys = sorted(keys)
    out_dir = area.kind_dir("canopy")
    manifest.drop_other_source(area, "canopy", provider.info.id, list(out_dir.glob("*tile_*.tif")))
    print(f"  canopy: {len(keys)} tiles of {TILE:.0f} m at {RES} m")

    def from_cloud(cloud):
        near = [resample(li, 2.0)[1] for li in (line, *sides) if len(li) > 1]
        band = max(BUFFER, SIDE_BUFFER) + OVERLAP
        cloud.fetch_tiles(area, keys, np.vstack(near), band, RES, TILE, OVERLAP, out_dir)
        return cloud.for_area(area)

    cloud = PointcloudCanopy()
    made, extra = provider, {}
    try:
        if hasattr(provider, "fetch_tiles"):
            made = from_cloud(provider)
        else:
            _fetch_model(provider, area, keys, out_dir, cloud.covers(area))
    except (
        RuntimeError,
        requests.RequestException,
        RasterioIOError,
    ) as e:  # its server's; the point cloud's may answer
        if provider.info.id == cloud.info.id or not cloud.covers(area):
            raise
        print(f"  canopy: WARNING: {provider.info.id} failed ({e}); made from the point cloud instead", flush=True)
        made, extra = from_cloud(cloud), {"fallback_from": provider.info.id}
    tiles = [{"file": f"tile_{ix}_{iy}.tif", "ix": ix, "iy": iy} for ix, iy in keys]
    index = out_dir / "index.json"
    index.write_text(
        json.dumps(
            {
                "res": RES,
                "tile_m": TILE,
                "buffer_m": BUFFER,
                "tiles": tiles,
                "kept": kept_tiles(out_dir, "tile_", tiles),
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    manifest.record(area, made, index, extra={"resolution_m": RES, "tiles": len(tiles), **extra})
    return index
