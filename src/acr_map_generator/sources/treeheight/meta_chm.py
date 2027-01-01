"""Meta and WRI's Canopy Height Maps v2: tree height worldwide on a grid of about 1 m, estimated from satellite images
by a model trained on airborne LiDAR (not measured). Licence: CC BY 4.0. One GeoTIFF (EPSG:3857, whole metres) per
web map tile of level 10, on a public bucket, no account."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from rasterio.warp import transform_bounds

from ...core import warp
from ...core.area import Area
from ...core.registry import HALF, USER_AGENT, SourceInfo, register

ROOT = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v2/global/dinov3_global_chm_v2_ml3/chm"
ZOOM = 10
WORKERS = 6  # tiles read at once

_there: dict[str, bool] = {}
_lock = threading.Lock()


def quadkeys(bbox: tuple[float, float, float, float], crs: str) -> list[str]:
    """The files over a bbox: the quadkeys of the level 10 web map tiles it touches."""
    x0, y0, x1, y1 = transform_bounds(crs, "EPSG:3857", *bbox)
    size, last = 2 * HALF / 2**ZOOM, 2**ZOOM - 1
    cols = range(max(int((x0 + HALF) // size), 0), min(int((x1 + HALF) // size), last) + 1)
    rows = range(max(int((HALF - y1) // size), 0), min(int((HALF - y0) // size), last) + 1)
    return ["".join(str((x >> i & 1) + 2 * (y >> i & 1)) for i in range(ZOOM - 1, -1, -1)) for y in rows for x in cols]


def _is_there(key: str) -> bool:
    """Whether the map has this file (none over the sea). Any answer but yes or no is an error, not "no trees"."""
    with _lock:
        if key not in _there:
            r = requests.head(f"{ROOT}/{key}.tif", headers={"User-Agent": USER_AGENT}, timeout=30)
            if r.status_code != 404:
                r.raise_for_status()
            _there[key] = r.status_code == 200
        return _there[key]


class MetaCanopyHeight:
    info = SourceInfo(
        id="meta_chm_v2",
        kind="treeheight",
        title="Canopy Height Maps v2 (Meta and WRI, worldwide, about 1 m, estimated from satellite images)",
        coverage="Worldwide (land)",
        licence="CC BY 4.0",
        attribution="Canopy Height Maps v2 (CHMv2), Meta and World Resources Institute, 2026. "
        "Source imagery © 2016 Vantor",
        url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
        res=1.2,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("tree height is fetched along the route only: process/tree_heights.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        files = [f"{ROOT}/{k}.tif" for k in quadkeys(bbox, crs) if _is_there(k)]
        try:
            return warp.write_grid(files, bbox, res, crs, out)
        except warp.NoData:  # no file, or one without a value here: the sea
            return warp.write_empty(out, bbox, res, crs)

    def fetch_bboxes(self, boxes: list[tuple[tuple[float, float, float, float], Path]], res: float, crs: str) -> None:
        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(lambda b: self.fetch_bbox(b[0], res, b[1], crs), boxes))


register(MetaCanopyHeight())
