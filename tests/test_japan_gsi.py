"""Japan's terrain (sources/terrain/japan_gsi.py), against tiles made here in GSI's format (no network)."""

import io
import math

import numpy as np
import pytest
import rasterio
from PIL import Image

from acr_map_generator.core import registry, warp
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import HALF
from acr_map_generator.sources.terrain import japan_gsi as jp

CRS = "EPSG:32654"
X, Y = 312_800.0, 3_863_800.0  # Izu
COS = math.cos(math.radians(34.9))


@pytest.fixture(autouse=True)
def _forget():
    jp._tile.cache_clear()
    yield
    jp._tile.cache_clear()


@pytest.mark.parametrize(
    ("lon", "lat", "provider"),
    [(138.95, 34.90, "jp_gsi_dem"), (143.1, 42.8, "jp_gsi_dem"), (127.0, 37.5, "copernicus_dem30")],  # the last: Seoul
)
def test_where_it_is_used(lon, lat, provider):
    a = Area("j", "j", lon - 0.02, lat - 0.02, lon + 0.02, lat + 0.02, registry.utm_crs(lon, lat), 1.0)
    assert registry.select("terrain", a).info.id == provider


def png(h):
    v = np.where(np.isnan(h), 2**23, np.round(np.nan_to_num(h) * 100).astype(np.int64) % 2**24)
    buf = io.BytesIO()
    Image.fromarray(np.stack([v >> 16, (v >> 8) & 255, v & 255], -1).astype(np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def test_heights_from_colours():
    rgb = np.array([[[0, 0, 1], [1, 0, 0], [128, 0, 0], [255, 255, 255]]], np.uint8)
    assert jp.decode(rgb)[0] == pytest.approx([0.01, 655.36, warp.NODATA, -0.01])


def ground(mx):
    return 500 + 0.05 * (mx - MX)


MX = None


@pytest.fixture
def server(monkeypatch):
    """The 1 m tiles west of the middle, the 5 m ones 0.6 m higher west of 150 m east of it, the 10 m ones 3 m higher
    everywhere; no other. The ground rises to the east."""
    from pyproj import Transformer

    global MX
    MX = Transformer.from_crs(CRS, "EPSG:3857", always_xy=True).transform(X, Y)[0]
    asked = []

    def get(url):
        asked.append(url)
        name, z, x, _ = url.removesuffix(".png").split("/")[-4:]
        size = 2 * HALF / 2 ** int(z)
        mx = -HALF + int(x) * size + (np.arange(256) + 0.5) * size / 256
        limit, off = {"dem1a_png": (0, 0.0), "dem5a_png": (150, 0.6), "dem_png": (1e9, 3.0)}.get(name, (None, 0))
        if limit is None or mx[0] > MX + limit / COS:
            return None
        return png(np.tile(np.where(mx < MX + limit / COS, ground(mx) + off, np.nan), (256, 1)))

    monkeypatch.setattr(jp, "get", get)
    return asked


def fetch(tmp_path, box, res, name="t"):
    f = registry.get("terrain", "jp_gsi_dem").fetch_bbox(box, res, tmp_path / f"{name}.tif", CRS)
    with rasterio.open(f) as src:
        return src.read(1), src.tags()


def test_the_finest_of_each_place_and_no_step_between(tmp_path, server):
    a, tags = fetch(tmp_path, (X - 300, Y - 20, X + 300, Y + 20), 1.0)
    from pyproj import Transformer

    x = X - 300 + np.arange(600) + 0.5
    mx = Transformer.from_crs(CRS, "EPSG:3857", always_xy=True).transform(x, np.full(600, Y + 0.5))[0]
    off = a[19] - ground(mx)
    assert np.abs(off[:290]).max() < 0.03  # the 1 m model, left as it is
    assert np.abs(off[330:440] - 0.6).max() < 0.03  # the 5 m one, from BLEND metres on
    assert np.abs(off[480:] - 3.0).max() < 0.03  # the 10 m one
    assert np.abs(np.diff(off)).max() < 0.2  # 2.4 m over 20 m
    assert warp.BEYOND not in tags


def test_blocks_and_neighbours_agree(tmp_path, server, monkeypatch):
    whole, _ = fetch(tmp_path, (X - 100, Y - 50, X + 200, Y + 50), 1.0)
    part, _ = fetch(tmp_path, (X + 5, Y - 50, X + 105, Y + 50), 1.0, "p")
    assert np.abs(whole[:, 105:205] - part).max() < 0.03
    monkeypatch.setattr(jp, "BLOCK", 64)
    blocks, _ = fetch(tmp_path, (X - 100, Y - 50, X + 200, Y + 50), 1.0, "b")
    assert np.abs(whole - blocks).max() < 0.03


def test_a_coarse_grid_reads_coarse_tiles(tmp_path, server):
    fetch(tmp_path, (X - 1000, Y - 1000, X + 1000, Y + 1000), 25.0)
    assert {u.split("/")[-3] for u in server} == {"13"}


def test_the_sea_is_copernicus(tmp_path, monkeypatch):
    monkeypatch.setattr(jp, "get", lambda url: None)

    def beyond(bbox, res, out, crs, quiet=True):
        n = round((bbox[2] - bbox[0]) / res)
        return warp._write(out, np.zeros((n, n), np.float32), bbox, res, crs)

    monkeypatch.setattr(jp.JapanGsi.beyond, "fetch_bbox", beyond)
    a, tags = fetch(tmp_path, (X, Y, X + 50, Y + 50), 1.0)
    assert (a == 0).all() and tags[warp.BEYOND] == "copernicus_dem30"


def test_a_server_that_fails_is_said(monkeypatch):
    monkeypatch.setattr(jp.time, "sleep", lambda s: None)
    monkeypatch.setattr(jp.requests, "get", lambda *a, **k: type("R", (), {"status_code": 503})())
    with pytest.raises(RuntimeError, match="failed after 4 tries .HTTP 503"):
        jp.get("u")
