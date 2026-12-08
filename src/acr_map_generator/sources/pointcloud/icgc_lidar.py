"""ICGC LiDAR Territorial (Catalonia, third coverage 2021-2023): classified point cloud, LAZ per 1 x 1 km tile.

About 25 points/m² (measured on Perafort, 2026-12). Classes: 2 ground, 3/4/5 low/medium/high vegetation, 6 building,
7 noise, plus the ICGC's own 8 (model key points), 12 (overlap), 75-77. The files have no spatial index (not COPC), so a
tile the road comes near is downloaded whole (250-420 MB) into the stage's cache and read there (core/laz.py). The tile
list (1 km squares, their 10 km folder) is the ICGC's GeoJSON index, fetched once per stage.

Licence: CC BY 4.0 (commercial use allowed, with attribution), as the ICGC terrain model (sources/terrain/icgc_met.py).
Product page: https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Elevacions/Elevacions-territorial
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import requests
from scipy.spatial import cKDTree

from ...core import laz
from ...core.area import Area
from ...core.copc import Points
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.icgc_met import ATTRIBUTION, ENVELOPE, LICENCE

BASE = "https://datacloud.icgc.cat/datacloud/lidar-territorial/"
INDEX = BASE + "json_EPSG25831/lidar-territorial-v3r1-tall-2021-2023.json"
FILE = BASE + "laz_unzip/full10km{k10}/lidar-territorial-v3r1-full1km{k1}-2021-2023.laz"
CRS = "EPSG:25831"
TILE = 1000.0  # m
PAGE = "https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Elevacions/Elevacions-territorial"


def _get(url: str, out: Path) -> Path:
    """Download url to out once (through a .part file)."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    with requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=900, stream=True) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    tmp.replace(out)
    return out


def tiles_index(cache: Path) -> dict[str, str]:
    """1 km tile id ("354560": x km, y km) -> its 10 km folder ("3556"), from the ICGC's index (cached)."""
    feats = json.loads(_get(INDEX, cache / "lidar-territorial-index.json").read_text(encoding="utf-8"))["features"]
    return {f["properties"]["ID1K"]: f["properties"]["ID10K"] for f in feats}


class IcgcLidar:
    info = SourceInfo(
        id="icgc_lidar_laz",
        kind="pointcloud",
        title="ICGC LiDAR Territorial classified point cloud (Catalonia, 2021-2023, LAZ per 1 km tile)",
        coverage="Catalonia",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="ES",
        region="ES-CT",
        envelope=ENVELOPE,
        crs=CRS,
        density=25.0,
        classes=(2, 3, 4, 5, 6),
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError(
            "the point cloud is read along the road only: process/pointcloud.py, process/scenery.py"
        )

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The 1 km tiles over an EPSG:25831 bbox that the ICGC has: [{"name", "url", "x0", "y0"}]."""
        index = tiles_index(cache)
        out = []
        for ix in range(int(bbox[0] // TILE), int(bbox[2] // TILE) + 1):
            for iy in range(int(bbox[1] // TILE), int(bbox[3] // TILE) + 1):
                k1 = f"{ix}{iy % 1000:03d}"  # the ICGC's id: x km and the last three digits of y km ("354560")
                if k1 in index:
                    url = FILE.format(k10=index[k1], k1=k1)
                    out.append({"name": k1, "url": url, "x0": ix * TILE, "y0": iy * TILE})
        return out

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The tile's points within `band` m of any of the points, downloading the file once when the road comes that
        near its square."""
        name = tile_url.rsplit("/", 1)[1]
        k1 = name.split("full1km")[1][:6]
        x0, y0 = int(k1[:3]) * TILE, (4000 + int(k1[3:])) * TILE
        cost = {"chunks": 1, "requests": 0, "bytes": 0, "cached": 0}
        dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + TILE)), 0)
        dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + TILE)), 0)
        if not (np.hypot(dx, dy) <= band).any():
            return Points.concat([]), {**cost, "chunks": 0}
        f = cache / name
        if f.exists():
            cost["cached"] = 1
        else:
            print(f"  downloading {name} (about 350 MB)", flush=True)
            _get(tile_url, f)
            cost["requests"], cost["bytes"] = 1, f.stat().st_size
        p = laz.read(f)
        d, _ = cKDTree(pts).query(np.column_stack([p.x, p.y]), distance_upper_bound=band)
        k = np.isfinite(d)
        return Points(p.x[k], p.y[k], p.z[k], p.intensity[k], p.classification[k], p.last_return[k]), cost


register(IcgcLidar())
