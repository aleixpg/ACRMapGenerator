"""IGN LiDAR HD terrain model (MNT, 50 cm native) via the Géoplateforme WMS-R.

The service returns raw float32 elevations as GeoTIFF, so no point-cloud processing is
needed for a first terrain. Licence: Etalab Licence Ouverte 2.0 (attribution: IGN).
"""

from __future__ import annotations

import math
import time
from io import BytesIO
from pathlib import Path

import numpy as np
import rasterio
import requests
from rasterio.transform import from_origin

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register
from ...core.warp import NoData
from ..ign import MAINLAND, TERRITORIES, Territory

WMS_URL = "https://data.geopf.fr/wms-r/wms"
TILE_PX = 2000  # pixels per request side
# The Géoplateforme sometimes never answers a request (about 1 in 10 at times) while the same one asked again comes
# at once: a request with no byte for this long is asked again straight away, not after 120 s.
# The read timeout of each try (s): a 2000 px GeoTIFF begins in 3-5 s, so two quick tries; then longer, as a busy
# server may take that long to render one (a stall and a slow render look the same).
WMS_READS = (20, 20, 60, 120)
NODATA = -99999.0
# m: no ground in France is lower (nor is a canopy height). The service mixes its nodata value into the cells next to
# where it has none, so at a coast they come back anywhere down to it: pits of hundreds of metres in the shore
LOWEST = -20.0


def _get_tile(minx: float, miny: float, maxx: float, maxy: float, w: int, h: int, layer: str, crs: str) -> np.ndarray:
    params = {
        "SERVICE": "WMS",
        "VERSION": "1.3.0",
        "REQUEST": "GetMap",
        "LAYERS": layer,
        "STYLES": "",
        "CRS": crs,
        "BBOX": f"{minx},{miny},{maxx},{maxy}",
        "WIDTH": w,
        "HEIGHT": h,
        "FORMAT": "image/geotiff",
    }
    r, err = None, None
    for attempt, read in enumerate(WMS_READS):
        try:
            r = requests.get(WMS_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=(10, read))
        except requests.Timeout as e:  # no answer: asked again at once (WMS_READS)
            r, err = None, e
            continue
        except requests.ConnectionError as e:  # dropped: a moment, then again
            r, err = None, e
        else:
            if r.ok and r.headers.get("content-type", "").startswith("image/"):
                with rasterio.open(BytesIO(r.content)) as src:
                    return src.read(1).astype(np.float32)
        time.sleep(2 * (attempt + 1))
    if r is None:
        raise RuntimeError(f"WMS request failed after {len(WMS_READS)} tries: {err!r}")
    raise RuntimeError(f"WMS request failed ({r.status_code}): {r.text[:300]}")


class IgnLidarHD:
    def __init__(self, territory: Territory = MAINLAND):
        self.territory = territory
        self.info = SourceInfo(
            id="ign_lidarhd" + territory.suffix,
            kind="terrain",
            title="IGN LiDAR HD MNT (50 cm)",
            res=0.5,
            coverage=f"{territory.coverage} (progressive national coverage)",
            licence="Etalab Licence Ouverte 2.0",
            attribution="© IGN – LiDAR HD (Etalab 2.0)",
            url="https://geoservices.ign.fr/lidarhd",
            country=territory.country,
            region=territory.region,
            envelope=territory.envelope,
            crs=territory.crs,
        )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        self.fetch_bbox(area.projected_bbox(), area.resolution, out, area.crs, quiet=False)
        return out

    def fetch_bbox(
        self,
        bbox: tuple[float, float, float, float],
        res: float,
        out: Path,
        crs: str | None = None,
        quiet: bool = True,
        model: str = "MNT",
    ) -> Path:
        """Fetch an arbitrary bbox (snapped to res) at res metres into a GeoTIFF (model: Territory.elevation, the
        terrain by default). The service serves it in the territory's CRS only."""
        served, layer = self.info.crs, self.territory.elevation(model)
        if (crs or served) != served:
            raise ValueError(f"IGN LiDAR HD is served in {served} here, not {crs}")
        minx, miny, maxx, maxy = bbox
        width = round((maxx - minx) / res)
        height = round((maxy - miny) / res)
        dtm = np.full((height, width), NODATA, dtype=np.float32)

        nx, ny = math.ceil(width / TILE_PX), math.ceil(height / TILE_PX)
        if not quiet:
            print(f"DTM {width}x{height} px @ {res} m, {nx * ny} request(s)")
        for j in range(ny):
            for i in range(nx):
                c0, r0 = i * TILE_PX, j * TILE_PX
                w, h = min(TILE_PX, width - c0), min(TILE_PX, height - r0)
                tminx = minx + c0 * res
                tmaxy = maxy - r0 * res
                tile = _get_tile(tminx, tmaxy - h * res, tminx + w * res, tmaxy, w, h, layer, served)
                dtm[r0 : r0 + h, c0 : c0 + w] = tile
                if not quiet:
                    print(f"  tile {j * nx + i + 1}/{nx * ny}")

        # The service fills areas without coverage with large negative values (LOWEST: and what it mixed with them)
        dtm[dtm < LOWEST] = NODATA
        valid = dtm != NODATA
        if not valid.any():
            raise NoData("no LiDAR HD coverage in this area")
        if not quiet:
            print(f"elevation {dtm[valid].min():.1f} .. {dtm[valid].max():.1f} m, coverage {valid.mean() * 100:.1f}%")

        # written beside it, then swapped in: a build stopped half-way never leaves a partial tile that the next build
        # would take for a fetched one
        tmp = out.with_name(out.name + ".part")
        with rasterio.open(
            tmp,
            "w",
            driver="GTiff",
            width=width,
            height=height,
            count=1,
            dtype="float32",
            crs=served,
            transform=from_origin(minx, maxy, res, res),
            nodata=NODATA,
            compress="deflate",
            predictor=3,
            tiled=True,
        ) as dst:
            dst.write(dtm, 1)
        tmp.replace(out)
        return out


for _t in TERRITORIES:
    register(IgnLidarHD(_t))
