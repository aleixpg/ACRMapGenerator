"""swisstopo swissSURFACE3D (Switzerland), the classified point cloud, per 1 x 1 km tile (EPSG:2056).

A tile's file is of one of two forms, by the year it was flown:
- COPC (`.copc.laz`, seen from 2025 on; 165-227 MB, 30-40 points/m²): only the chunks near the road are read (core/copc.py);
- before, a LAS file in a zip (`.las.zip`; 138-203 MB in the Jura and near Bern, up to 630 MB in the Valais; 13-36
  points/m²): it has no index, so a tile the road comes near is downloaded whole into the project's shared cache
  (<project>/_cache/lidar/). It stays zipped there (unzipped it is over twice as large) and is read from the zip.

Classes: 1 unclassified, 2 ground, 3 vegetation, 6 building, 9 water. Its 3 is all the vegetation, trees too, where ASPRS
has low (3), medium (4) and high (5): it is given as 5, as Estonia has it, or no tree would be found. The intensity's scale differs
from survey to survey (3-13 near Bern, 25000-50000 in the COPC ones; both on one stage near Basel): file_scales. Tiles, terms: sources/swisstopo.py.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import numpy as np

from ...core import laz
from ...core.area import Area
from ...core.copc import Points, Reader
from ...core.registry import USER_AGENT, SourceInfo, register
from ..swisstopo import ATTRIBUTION, CRS, ENVELOPE, LICENCE, POINTS, TERMS, TILE, tiles

_reader = Reader(gap=0.1, workers=6)  # 400 m of road: 9 s, one request at a time 26 s


def _vegetation(p: Points) -> Points:
    """The points with swisstopo's vegetation (3) as class 5."""
    return dataclasses.replace(p, classification=np.where(p.classification == 3, 5, p.classification).astype(np.uint8))


class SwitzerlandPointCloud:
    info = SourceInfo(
        id="ch_swisssurface3d",
        kind="pointcloud",
        title="swisstopo swissSURFACE3D classified point cloud (Switzerland)",
        coverage="Switzerland",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=TERMS,
        country="CH",
        envelope=ENVELOPE,
        crs=CRS,
        density=12.0,  # along the roads of a tile near Bern (2023); the others looked at have more
        file_scales=True,
        classes=(2, 5, 6),  # as read_near gives them: 5 all the vegetation
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("the point cloud is read along the road only: process/pointcloud.py")

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The tiles over an EPSG:2056 bbox: [{"name", "url"}], the newest year of each."""
        found = tiles(POINTS, bbox, r"\.copc\.laz|\.las\.zip", cache)
        return [{"name": f"{e}-{n}", "url": url} for (e, n), url in found]

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The tile's points within `band` m of any of the points (EPSG:2056; of a COPC file, its chunks there)."""
        cost = {"chunks": 1, "requests": 0, "bytes": 0, "cached": 0}
        if not self._near(tile_url, pts, band):
            return Points.concat([]), {**cost, "chunks": 0}
        if tile_url.endswith(".copc.laz"):
            p, cost = _reader.read_near(tile_url, pts, band, cache)
            return _vegetation(p), cost
        f, got = self._file(tile_url, cache)
        if got:
            cost["requests"], cost["bytes"] = 1, f.stat().st_size
        else:
            cost["cached"] = 1
        return _vegetation(laz.near_kept(f, pts, band, cache / "near")), cost

    def download(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> bool:
        """The tile's file into the cache when the road comes within `band` m of its square, without reading it; whether
        it was downloaded now. A COPC tile's chunks are not: they are read when they are needed."""
        if tile_url.endswith(".copc.laz") or not self._near(tile_url, pts, band):
            return False
        return self._file(tile_url, cache)[1]

    @staticmethod
    def _near(tile_url: str, pts: np.ndarray, band: float) -> bool:
        """Whether any of the points is within `band` m of the tile's square."""
        x0, y0 = (int(v) * TILE for v in re.search(r"_(\d{4})-(\d{4})_", tile_url).groups())
        dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + TILE)), 0)
        dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + TILE)), 0)
        return bool((np.hypot(dx, dy) <= band).any())

    @staticmethod
    def _file(tile_url: str, cache: Path) -> tuple[Path, bool]:
        """The tile's zip in the cache, downloaded once; whether it was downloaded now."""
        f = cache / tile_url.rpartition("/")[2]
        if f.exists():
            return f, False
        print(f"  downloading {f.name}", flush=True)
        laz.download(tile_url, f, user_agent=USER_AGENT)
        return f, True


register(SwitzerlandPointCloud())
