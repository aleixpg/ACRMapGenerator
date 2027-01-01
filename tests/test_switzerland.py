"""Switzerland: swisstopo's own elevation before Copernicus, the newest year of a tile, a LAS file in a zip (no network)."""

import os
import struct
import time
import zipfile

import numpy as np
import pytest
import rasterio
import requests
from rasterio.transform import from_origin

from acr_map_generator.core import laz, registry, warp
from acr_map_generator.core.area import Area
from acr_map_generator.sources import swisstopo
from acr_map_generator.sources.pointcloud.switzerland_swisstopo import SwitzerlandPointCloud

BASE = "https://data.geo.admin.ch/x/"


def _item(product, year, tile, *endings):
    name = f"{product}_{year}_{tile}"
    return {"id": name, "assets": {e: {"href": f"{BASE}{name}_{e}"} for e in endings}}


@pytest.fixture(autouse=True)
def _forget():
    swisstopo._known.clear()
    yield
    swisstopo._known.clear()


def test_switzerland_uses_its_own_data():
    champex = Area("c", "c", 7.10, 46.02, 7.13, 46.04, "EPSG:2056", 1.0)
    assert registry.select("terrain", champex).info.id == "ch_swissalti3d"
    assert registry.select("canopy", champex).info.id == "ch_swisstopo_chm"
    assert registry.select("pointcloud", champex).info.id == "ch_swisssurface3d"
    chamonix = Area("f", "f", 6.86, 45.91, 6.88, 45.93, "EPSG:2154", 1.0)  # in Switzerland's box, not in it
    assert registry.select("terrain", chamonix).info.country == "FR"


def test_the_newest_year_of_each_tile_over_the_pages(monkeypatch, tmp_path):
    tif = ("0.5_2056_5728.tif", "2_2056_5728.tif", "0.5_2056_5728.xyz.zip")
    pages = {
        None: {
            "features": [_item("swissalti3d", 2019, "2574-1097", *tif), _item("swissalti3d", 2024, "2574-1097", *tif)],
            "links": [{"rel": "next", "href": "page2"}],
        },
        "page2": {
            "features": [
                _item("swissalti3d", 2019, "2573-1097", *tif),
                _item("swissalti3d", 2019, "2575-1097", *tif),  # the next square's: the box touches it
            ],
            "links": [],
        },
    }
    asked = []

    def get(url, params):
        asked.append(url)
        return pages[url if params is None else None]

    monkeypatch.setattr(swisstopo, "_get", get)
    box = (2_573_100, 1_097_100, 2_574_900, 1_097_900)
    names = [u.rpartition("/")[2] for u in swisstopo.rasters(swisstopo.TERRAIN, box, 0.5, "EPSG:2056")]
    assert names == ["swissalti3d_2019_2573-1097_0.5_2056_5728.tif", "swissalti3d_2024_2574-1097_0.5_2056_5728.tif"]
    assert len(asked) == 2
    assert all("_2_2056" in u for u in swisstopo.rasters(swisstopo.TERRAIN, box, 25, "EPSG:2056"))  # the 2 m files
    assert len(asked) == 2  # listed once

    first = swisstopo.tiles(swisstopo.TERRAIN, box, r"\.tif", tmp_path)
    swisstopo._known.clear()
    n = len(asked)
    assert swisstopo.tiles(swisstopo.TERRAIN, box, r"\.tif", tmp_path) == first and len(asked) == n  # from the cache


def _las(points) -> bytes:
    """A LAS 1.2 file (point format 1, 28 bytes) of (x, y, z, intensity, class), as swisstopo's."""
    h = bytearray(227)
    h[:4], h[24], h[25] = b"LASF", 1, 2
    struct.pack_into("<HII", h, 94, 227, 227, 0)
    h[104] = 1
    struct.pack_into("<HI", h, 105, 28, len(points))
    struct.pack_into("<3d", h, 131, 0.01, 0.01, 0.01)
    struct.pack_into("<3d", h, 155, 2_612_000, 1_189_000, 0)
    body = b"".join(
        struct.pack("<iiiHBB", round((x - 2_612_000) * 100), round((y - 1_189_000) * 100), round(z * 100), i, 0b1001, c)
        + bytes(12)
        for x, y, z, i, c in points
    )
    return bytes(h) + body


def test_a_las_file_in_a_zip_is_read_near_the_road(tmp_path):
    name = "swisssurface3d_2023_2612-1189_2056_5728.las.zip"
    pts = [(2_612_100, 1_189_100, 900, 12, 2), (2_612_103, 1_189_100, 912, 9, 3), (2_612_500, 1_189_500, 905, 5, 6)]
    with zipfile.ZipFile(tmp_path / name, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("2612_1189.las", _las(pts))
    assert laz.read(tmp_path / name).classification.tolist() == [2, 3, 6]

    cloud = SwitzerlandPointCloud()
    line = np.array([[2_612_100.0, 1_189_095.0], [2_612_100.0, 1_189_105.0]])
    p, cost = cloud.read_near(BASE + name, line, 20, tmp_path)
    assert p.classification.tolist() == [2, 5] and p.z.tolist() == [900, 912] and p.last_return.all()
    assert cost["cached"] == 1 and not cost["bytes"]  # the file was there
    far, cost = cloud.read_near(BASE + "swisssurface3d_2023_2620-1189_2056_5728.las.zip", line, 20, tmp_path)
    assert not len(far.x) and not cost["chunks"]  # nothing downloaded: the road does not come near it


def test_its_vegetation_is_found_as_trees(monkeypatch, tmp_path):
    """swisstopo has all vegetation in class 3, which the scenery takes as low: given as 5 from both kinds of file."""
    from acr_map_generator.core.copc import Points
    from acr_map_generator.process import scenery
    from acr_map_generator.sources.pointcloud import switzerland_swisstopo as ch

    assert set(SwitzerlandPointCloud.info.classes) & set(scenery.TREE_CLASSES)
    assert SwitzerlandPointCloud.info.density >= scenery.min_density(SwitzerlandPointCloud.info)
    a = np.zeros(3)
    raw = Points(a, a, a, a.astype(np.uint16), np.array([2, 3, 6], np.uint8), a == 0)
    monkeypatch.setattr(ch._reader, "read_near", lambda *_: (raw, {"chunks": 1}))
    line = np.array([[2_628_500.0, 1_261_500.0]])
    url = BASE + "swisssurface3d_2026_2628-1261_2056_5728.copc.laz"
    p, _ = SwitzerlandPointCloud().read_near(url, line, 20, tmp_path)
    assert p.classification.tolist() == [2, 5, 6] and raw.classification.tolist() == [2, 3, 6]


def test_a_zip_without_one_las_file_is_refused(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.las.zip", "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(ValueError, match="0 LAS/LAZ files"):
        laz.read(tmp_path / "a.las.zip")


def test_a_kept_listing_gains_tiles_and_keeps_the_years_it_has(monkeypatch, tmp_path):
    ending = "2056_5728.las.zip"
    answer = [_item("swisssurface3d", 2021, "2574-1097", ending)]
    monkeypatch.setattr(swisstopo, "_get", lambda *_: {"features": answer, "links": []})

    def names():
        swisstopo._known.clear()  # a new session
        found = swisstopo.tiles(swisstopo.POINTS, (2_574_100, 1_096_100, 2_574_900, 1_097_900), r"\.las\.zip", tmp_path)
        return [u.split("_")[1] + " " + u.split("_")[2] for _, u in found]

    assert names() == ["2021 2574-1097"]
    answer = [_item("swisssurface3d", 2026, t, ending) for t in ("2574-1096", "2574-1097")]
    assert names() == ["2021 2574-1097"]  # asked for lately
    kept = next((tmp_path / "swisstopo").glob("*_2570_1095.json"))
    old = time.time() - (swisstopo.KEPT_DAYS + 1) * 86400
    os.utime(kept, (old, old))
    assert names() == ["2026 2574-1096", "2021 2574-1097"]  # the file downloaded for 2021 stays in use

    os.utime(kept, (old, old))

    def down(*_):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(swisstopo, "_get", down)
    assert names() == ["2026 2574-1096", "2021 2574-1097"]  # a build without a connection


def test_every_project_keeps_its_own_listing_and_an_empty_one_is_asked_again(monkeypatch, tmp_path):
    answer = []
    monkeypatch.setattr(swisstopo, "_get", lambda *_: {"features": answer, "links": []})
    box = (2_574_100, 1_097_100, 2_574_900, 1_097_900)
    assert swisstopo.tiles(swisstopo.POINTS, box, "zip", tmp_path / "a") == []
    answer = [_item("swisssurface3d", 2021, "2574-1097", "2056_5728.las.zip")]
    swisstopo._known.clear()
    assert len(swisstopo.tiles(swisstopo.POINTS, box, "zip", tmp_path / "a")) == 1
    assert len(swisstopo.tiles(swisstopo.POINTS, box, "zip", tmp_path / "b")) == 1  # in the same session
    assert list((tmp_path / "b" / "swisstopo").glob("*.json"))


def test_only_a_zipped_tile_near_the_road_is_downloaded_and_once(monkeypatch, tmp_path):
    got = []

    def download(url, out, **_):
        got.append(url)
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("2612_1189.las", _las([(2_612_100, 1_189_100, 900, 12, 2)]))
        return out

    monkeypatch.setattr(laz, "download", download)
    cloud, line = SwitzerlandPointCloud(), np.array([[2_612_100.0, 1_189_100.0]])
    near = BASE + "swisssurface3d_2023_2612-1189_2056_5728.las.zip"
    assert not cloud.download(near.replace("2612-1189", "2615-1189"), line, 50, tmp_path)
    assert not cloud.download(near.replace(".las.zip", ".copc.laz"), line, 50, tmp_path)
    assert got == []
    assert cloud.download(near, line, 50, tmp_path) and not cloud.download(near, line, 50, tmp_path)
    p, cost = cloud.read_near(near, line, 50, tmp_path)
    assert len(p.x) == 1 and cost["cached"] == 1 and got == [near]


def _grid(path, x0, y1, values, crs="EPSG:2056", res=1.0):
    a = np.asarray(values, np.float32)
    with rasterio.open(path, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="float32",
                       crs=crs, transform=from_origin(x0, y1, res, res), nodata=-9999.0) as f:  # fmt: skip
        f.write(a, 1)
    return str(path)


def test_the_canopy_is_the_surface_minus_the_terrain(monkeypatch, tmp_path):
    from acr_map_generator.sources.canopy import switzerland_swisstopo as canopy

    files = {
        swisstopo.SURFACE: _grid(tmp_path / "s.tif", 2_600_000, 1_200_020, np.full((20, 20), 512.0)),
        swisstopo.TERRAIN: _grid(tmp_path / "t.tif", 2_600_000, 1_200_020, np.full((20, 20), 500.0)),
    }
    monkeypatch.setattr(canopy, "rasters", lambda collection, *_: [files[collection]])
    box = (2_600_000, 1_200_000, 2_600_020, 1_200_020)
    out = canopy.SwitzerlandCanopy().fetch_bbox(box, 1.0, tmp_path / "c.tif", "EPSG:2056")
    with rasterio.open(out) as f:
        assert (f.read(1) == 12.0).all()


def test_beyond_the_border_the_worldwide_terrain_and_it_says_so(monkeypatch, tmp_path):
    from acr_map_generator.sources.terrain import switzerland_swisstopo as terrain

    mine = _grid(tmp_path / "ch.tif", 2_600_000, 1_200_020, np.full((20, 20), 500.0))
    world = _grid(tmp_path / "w.tif", 2_599_000, 1_201_000, np.full((200, 200), 480.0), res=10.0)

    class World:
        info = registry.get("terrain", "copernicus_dem30").info

        def fetch_bbox(self, bbox, res, out, crs, quiet=True):
            return warp.write_grid([world], bbox, res, crs, out)

    monkeypatch.setattr(terrain.SwitzerlandTerrain, "beyond", World())
    monkeypatch.setattr(terrain, "rasters", lambda *_: [mine])
    swiss = terrain.SwitzerlandTerrain()

    def fetch(x0, x1):
        out = swiss.fetch_bbox((x0, 1_200_000, x1, 1_200_020), 1.0, tmp_path / "o.tif", "EPSG:2056")
        with rasterio.open(out) as f:
            return f.read(1), f.tags().get(warp.BEYOND)

    a, tag = fetch(2_600_000, 2_600_020)
    assert (a == 500).all() and tag is None  # inside: nothing of the other
    a, tag = fetch(2_600_000, 2_600_040)
    assert (a[:, :20] == 500).all() and (a[:, 20:] == 480).all() and tag == "copernicus_dem30"
    a, tag = fetch(2_600_100, 2_600_120)
    assert (a == 480).all() and tag  # a tile wholly beyond
    monkeypatch.setattr(terrain, "rasters", lambda *_: [])
    assert (fetch(2_600_100, 2_600_120)[0] == 480).all()  # no tile listed at all


def test_a_grid_in_another_crs_and_the_surface_model_s_one_resolution(monkeypatch):
    end = "0.5_2056_5728.tif"
    answer = {"features": [_item("swisssurface3d-raster", 2023, "2600-1200", end)], "links": []}
    monkeypatch.setattr(swisstopo, "_get", lambda *_: answer)
    from pyproj import Transformer

    x, y = Transformer.from_crs("EPSG:2056", "EPSG:32632", always_xy=True).transform(2_600_500, 1_200_500)
    urls = swisstopo.rasters(swisstopo.SURFACE, (x - 50, y - 50, x + 50, y + 50), 2, "EPSG:32632")
    assert [u.rpartition("/")[2] for u in urls] == [f"swisssurface3d-raster_2023_2600-1200_{end}"]


def test_files_of_two_intensity_scales_are_brought_to_one():
    """The two files a road near Basel crosses: its intensity is about 12 in one, 49000 in the other."""
    from acr_map_generator.process.pointcloud import level_files
    from acr_map_generator.process.surface import road_mask

    assert (
        SwitzerlandPointCloud.info.file_scales and not registry.get("pointcloud", "ign_lidarhd_copc").info.file_scales
    )
    rng = np.random.default_rng(1)
    d = np.broadcast_to(np.abs(np.arange(160) - 79.5) * 0.5, (600, 160))  # m from a line down the middle, 0.5 m cells
    scene = np.where(d <= 3.0, 1.0, 1.7) * rng.normal(1, 0.03, d.shape)  # a road 6 m wide, brighter ground beside it
    north, south = (scene[:300] * 12).ravel(), (scene[300:] * 49_000).ravel()
    dist = [d[:300].ravel(), d[300:].ravel()]

    def widths(parts):
        mask = road_mask(np.concatenate(parts).reshape(d.shape), d, np.full(d.shape, np.inf), 0.5)
        return mask.sum(1)[5:-5] * 0.5  # the canvas' own edge aside

    assert np.abs(widths([north, south]) - 6).max() > 1.5  # as it was
    levelled = level_files([north, south], dist)
    assert np.abs(widths(levelled) - 6).max() <= 1.0
    same = level_files([north, north * 1.2], dist)
    assert same[0] is north and np.array_equal(same[1], north * 1.2)  # one scale, a road a little brighter: as it is


def test_a_file_the_road_only_passes_beside_keeps_its_scale():
    """A tile edge 3 m from the line: beyond it only grass, which was darkened to the road's intensity (10 m wide)."""
    from acr_map_generator.process.pointcloud import level_files
    from acr_map_generator.process.surface import road_mask

    rng = np.random.default_rng(1)
    x = (np.arange(160) - 79.5) * 0.5
    d = np.broadcast_to(np.abs(x), (600, 160))
    scene = 12 * np.where(d <= 3.0, 1.0, 2.0) * rng.normal(1, 0.03, d.shape)
    other = np.broadcast_to(x > 3.0, d.shape)
    for scale in (1, 4000):  # one survey; another one, on its own scale
        a, b = level_files([scene[~other], scene[other] * scale], [d[~other], d[other]])
        grid = np.empty(d.shape)
        grid[~other], grid[other] = a, b
        width = road_mask(grid, d, np.full(d.shape, np.inf), 0.5).sum(1)[5:-5] * 0.5
        assert np.abs(width - 6).max() <= 1.0


def test_a_failed_fill_leaves_no_file(monkeypatch, tmp_path):
    """Half a grid left there would be taken as whole by the next build."""
    from acr_map_generator.sources.terrain import switzerland_swisstopo as terrain

    class Down:
        def fetch_bbox(self, *a, **k):
            raise ConnectionError("no network")

    def write(urls, bbox, res, crs, out, **kw):
        a = np.full((10, 10), 500.0, np.float32)
        a[:, 5:] = terrain.warp.NODATA
        terrain.warp._write(out, a, bbox, res, crs)

    monkeypatch.setattr(terrain.SwitzerlandTerrain, "beyond", Down())
    monkeypatch.setattr(terrain, "rasters", lambda *a: ["x"])
    monkeypatch.setattr(terrain.warp, "write_grid", write)
    out = tmp_path / "tile.tif"
    with pytest.raises(ConnectionError):
        terrain.SwitzerlandTerrain().fetch_bbox((0, 0, 10, 10), 1.0, out, "EPSG:2056")
    assert not list(tmp_path.iterdir())


def test_its_trees_are_those_of_a_temperate_country():
    from acr_map_generator.export import scenery

    assert scenery.auto_palette("CH") == ("temperate", True)
