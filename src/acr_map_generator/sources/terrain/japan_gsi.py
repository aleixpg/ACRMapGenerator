"""GSI elevation tiles (Japan): the ground at 1 m, 5 m or 10 m, the finest there is at each place.

PNG web map tiles, 256 px, a height in each pixel's colour, for the pixel's centre. A set of tiles per model, tried in
this order: DEM1A (1 m) and DEM5A (5 m) from airborne laser, DEM5B and DEM5C (5 m) from photographs, DEM10B (10 m) from
contour lines, which has all the land. A zoom below a set's last holds the mean of four pixels: a coarse grid (the
vista) reads that. The models have no buildings; water can have no value, and the sea has no tiles: Copernicus there.

The models differ by some decimetres, metres for the 10 m one. So that no step crosses a road where one ends, the coarser
one is raised or lowered to meet it, less and less over BLEND metres; the finer one is left as it is.

Only the tiles: GSI lists them as data that needs its credit and no application. The files of its download site
(基盤地図情報) are Basic Survey Results: a 3D model made from those needs an approval (Survey Act, article 30).

Licence: Public Data License 1.0. https://maps.gsi.go.jp/development/ichiran.html#dem
"""

from __future__ import annotations

import io
import math
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
import requests
from pyproj import Transformer
from rasterio.transform import from_origin
from scipy.ndimage import distance_transform_edt

from ...core import borders, warp
from ...core.area import Area
from ...core.registry import HALF, USER_AGENT, SourceInfo, register
from .copernicus_dem import CopernicusDem

URL = "https://cyberjapandata.gsi.go.jp/xyz/{set}/{z}/{x}/{y}.png"
SETS = (  # finest first: the tiles' name, their last zoom, what the Log calls them
    ("dem1a_png", 17, "1 m"),
    ("dem5a_png", 15, "5 m"),
    ("dem5b_png", 15, "5 m (photographs)"),
    ("dem5c_png", 15, "5 m (photographs)"),
    ("dem_png", 14, "10 m"),
)
TILE = 256
WORKERS = 6  # tiles asked for at once
TRIES = 4
BLOCK = 1024  # cells a side made at once: a stage's whole grid can be some hundred million
BLEND = 20.0  # m
PAD = 2 * BLEND  # m read around a block, so that two blocks agree on their edge


def decode(rgb: np.ndarray) -> np.ndarray:
    """Heights (m) of a tile's colours (h, w, 3), NODATA where it has none."""
    c = rgb.astype(np.int32)
    v = (c[..., 0] << 16) + (c[..., 1] << 8) + c[..., 2]
    h = np.where(v < 2**23, v, v - 2**24) * 0.01
    return np.where(v == 2**23, warp.NODATA, h).astype(np.float32)


def get(url: str) -> bytes | None:
    """The tile, None where there is none; asked again where the server fails."""
    err = ""
    for n in range(TRIES):
        if n:
            time.sleep(2 * n)
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=(10, 60))
        except (requests.ConnectionError, requests.Timeout) as e:
            err = type(e).__name__
            continue
        if r.status_code == 404:
            return None
        if r.status_code < 500 and r.status_code != 429:
            r.raise_for_status()
            return r.content
        err = f"HTTP {r.status_code}"
    raise RuntimeError(f"cyberjapandata.gsi.go.jp failed after {TRIES} tries ({err}): {url}")


@lru_cache(maxsize=512)  # 256 KB each; the corridor's squares share them
def _tile(name: str, z: int, x: int, y: int) -> np.ndarray | None:
    from PIL import Image

    body = get(URL.format(set=name, z=z, x=x, y=y))
    if body is None:
        return None
    return decode(np.asarray(Image.open(io.BytesIO(body)).convert("RGB")))


def zoom(res: float, lat: float, last: int) -> int:
    """The coarsest zoom whose pixels are no larger than `res` m on the ground, at most a set's last."""
    return max(0, min(last, math.ceil(math.log2(2 * HALF / TILE * math.cos(math.radians(lat)) / res))))


def _mosaic(name: str, z: int, box: tuple[float, float, float, float], out: Path) -> bool:
    """A set's tiles over an EPSG:3857 box as a GeoTIFF; False where it has none."""
    size = 2 * HALF / 2**z
    x0, x1 = math.floor((box[0] + HALF) / size), math.floor((box[2] + HALF) / size)
    y0, y1 = math.floor((HALF - box[3]) / size), math.floor((HALF - box[1]) / size)
    cells = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    with ThreadPoolExecutor(WORKERS) as pool:
        got = list(pool.map(lambda c: _tile(name, z, *c), cells))
    if all(g is None or (g == warp.NODATA).all() for g in got):
        return False
    a = np.full(((y1 - y0 + 1) * TILE, (x1 - x0 + 1) * TILE), warp.NODATA, np.float32)
    for (x, y), g in zip(cells, got, strict=True):
        if g is not None:
            r, c = (y - y0) * TILE, (x - x0) * TILE
            a[r : r + TILE, c : c + TILE] = g
    with rasterio.open(
        out, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="float32", crs="EPSG:3857",
        transform=from_origin(-HALF + x0 * size, HALF - y0 * size, size / TILE, size / TILE), nodata=warp.NODATA,
    ) as dst:  # fmt: skip
        dst.write(a, 1)
    return True


def fill(fine: np.ndarray, coarse: np.ndarray, res: float) -> np.ndarray:
    """`fine`, and `coarse` where it has no value: near `fine` by the difference at its nearest cell that both have,
    less and less over BLEND metres."""
    empty = fine == warp.NODATA
    out = np.where(empty, coarse, fine)
    both = ~empty & (coarse != warp.NODATA)
    if not both.any() or not (empty & (coarse != warp.NODATA)).any():
        return out
    far, (r, c) = distance_transform_edt(~both, sampling=res, return_indices=True)
    near = empty & (coarse != warp.NODATA) & (far < BLEND)
    r, c = r[near], c[near]
    out[near] += (fine[r, c] - coarse[r, c]) * (1 - far[near] / BLEND).astype(np.float32)
    return out


class JapanGsi:
    beyond = CopernicusDem()
    info = SourceInfo(
        id="jp_gsi_dem",
        kind="terrain",
        title="GSI elevation tiles (Japan, 1 to 10 m)",
        res=1.0,
        coverage="Japan",
        licence="Public Data License 1.0 (commercial use allowed)",
        attribution="地理院タイル（標高タイル（基盤地図情報数値標高モデル））を加工して作成 "
        "(GSI Tiles, elevation, processed by ACR Map Generator)",
        url="https://maps.gsi.go.jp/development/ichiran.html",
        country="JP",
        envelope=borders.bounds("JP"),
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        return self.fetch_bbox(area.projected_bbox(), area.resolution, out, area.crs, quiet=False)

    def _block(
        self, bbox: tuple[float, float, float, float], res: float, crs: str, tmp: Path, cells: dict[str, int]
    ) -> np.ndarray:
        """The sets over a bbox, NODATA where none has a value; the cells each gave are added to `cells`."""
        pad = math.ceil(PAD / res)
        wide = (bbox[0] - pad * res, bbox[1] - pad * res, bbox[2] + pad * res, bbox[3] + pad * res)
        x0, y0, x1, y1 = Transformer.from_crs(crs, "EPSG:3857", always_xy=True).transform_bounds(*wide)
        lat = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform(x0, (y0 + y1) / 2)[1]
        shape = round((wide[3] - wide[1]) / res), round((wide[2] - wide[0]) / res)
        a, inner = np.full(shape, warp.NODATA, np.float32), np.s_[pad:-pad, pad:-pad]
        for name, last, label in SETS:
            z = zoom(res, lat, last)
            edge = 2 * 2 * HALF / 2**z / TILE  # the resampling's reach
            src, grid = tmp / "src.tif", tmp / "grid.tif"
            if not _mosaic(name, z, (x0 - edge, y0 - edge, x1 + edge, y1 + edge), src):
                continue
            try:
                warp.write_grid([src], wide, res, crs, grid)
            except warp.NoData:  # values in the tiles, none of them here
                continue
            with rasterio.open(grid) as ds:
                b = ds.read(1)
            cells[label] += int(((a == warp.NODATA) & (b != warp.NODATA))[inner].sum())
            a = fill(a, b, res)
            if (a != warp.NODATA).all():
                break
        return a[inner]

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        minx, _, _, maxy = bbox
        height, width = round((bbox[3] - bbox[1]) / res), round((bbox[2] - bbox[0]) / res)
        if not quiet:
            print(f"GSI elevation tiles at {res} m in {crs}")
        a, cells = np.empty((height, width), np.float32), {label: 0 for _, _, label in SETS}  # in the Log's order
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as d:  # `out` is written whole or not at all
            tmp = Path(d)
            for r in range(0, height, BLOCK):
                for c in range(0, width, BLOCK):
                    r1, c1 = min(r + BLOCK, height), min(c + BLOCK, width)
                    box = (minx + c * res, maxy - r1 * res, minx + c1 * res, maxy - r * res)
                    a[r:r1, c:c1] = self._block(box, res, crs, tmp, cells)
            empty = a == warp.NODATA
            if not quiet:
                shares = [f"{n / a.size:.0%} from {label}" for label, n in cells.items() if n]
                print(f"  {', '.join(shares) or 'none of it is on their land'}")
            if empty.any():
                if not quiet:
                    print(f"  {empty.mean():.0%} has no value there (the sea): the worldwide 30 m terrain")
                b = self.beyond.fetch_bbox(bbox, res, tmp / "fill.tif", crs)
                with rasterio.open(b) as ds:
                    a = np.where(empty, ds.read(1), a)
            part = warp._write(tmp / out.name, a, bbox, res, crs)
            if empty.any():
                with rasterio.open(part, "r+") as dst:
                    dst.update_tags(**{warp.BEYOND: self.beyond.info.id})
            part.replace(out)
        return out


register(JapanGsi())
