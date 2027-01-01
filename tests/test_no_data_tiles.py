"""A tile where a source has nothing (the sea beside a coast road) does not stop the Fetch; the road's own ground does."""

from types import SimpleNamespace

import numpy as np
import pytest
import rasterio

from acr_map_generator.core import manifest, registry, warp
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import SourceInfo
from acr_map_generator.process import canopy, corridor, junctions
from acr_map_generator.sources.canopy import from_pointcloud as fp
from acr_map_generator.sources.canopy.poland_gugik import PolandCanopy
from acr_map_generator.sources.pointcloud import ign_lidarhd_copc as copc
from acr_map_generator.sources.pointcloud.spain_pnoa import SpainPnoa
from acr_map_generator.sources.terrain import ign_lidarhd

X, Y = 2048.0 * 256, 900.0 * 256  # a tile's corner


class Coast:
    """Land north of `shore`, the sea south of it."""

    def __init__(self, kind: str, shore: float):
        self.info = SourceInfo(id="coast", kind=kind, title="Coast", coverage="", licence="", attribution="")
        self.shore, self.asked = shore, 0

    def covers(self, area):
        return True

    def fetch_bbox(self, bbox, res, out, crs, quiet=True):
        self.asked += 1
        h, w = round((bbox[3] - bbox[1]) / res), round((bbox[2] - bbox[0]) / res)
        y = bbox[3] - (np.arange(h) + 0.5) * res
        a = np.where((y > self.shore)[:, None], 5.0, warp.NODATA) * np.ones((1, w))
        if (a == warp.NODATA).all():
            raise warp.NoData("no data over it")
        return warp._write(out, a.astype(np.float32), bbox, res, crs)


@pytest.fixture
def stage(tmp_path, monkeypatch):
    """A road 600 m along the coast, 30 m north of a tile's edge."""
    area = Area("p", "p", 19.95, 49.95, 19.99, 49.99, "EPSG:2180", 1.0, root=tmp_path)
    monkeypatch.setattr(manifest, "layer_path", lambda a, kind: "line")
    line = np.array([[X + 5, Y + 20, 0], [X + 600, Y + 20, 0]])
    for m in (canopy, corridor):
        monkeypatch.setattr(m, "read_line", lambda f: line)
    monkeypatch.setattr(junctions, "side_road_lines", lambda st, layer=None: [])
    monkeypatch.setattr(fp, "_pointcloud", lambda area: None)
    return SimpleNamespace(area=area, name="p")


def use(monkeypatch, provider):
    monkeypatch.setattr(registry, "select", lambda kind, area, provider_id=None: provider)
    return provider


def test_the_sea_beside_the_road_is_an_empty_tile(stage, monkeypatch, capsys):
    p = use(monkeypatch, Coast("terrain", shore=Y + 10))
    index = corridor.fetch_corridor(stage, res=4.0)
    tiles = sorted(index.parent.glob("tile_*.tif"))
    assert {t.stem.split("_")[2] for t in tiles if warp.is_empty(t)} == {"899"}
    assert {t.stem.split("_")[2] for t in tiles if not warp.is_empty(t)} == {"900"}
    assert "have no heights in coast" in capsys.readouterr().out
    asked = p.asked
    corridor.fetch_corridor(stage, res=4.0)
    assert p.asked == asked  # nothing asked again


def test_a_road_without_any_ground_stops_the_fetch(stage, monkeypatch):
    """Also when its tile was an empty one beside the road before the line was moved."""
    use(monkeypatch, Coast("terrain", shore=Y + 1000))
    with pytest.raises(warp.NoData):
        corridor.fetch_corridor(stage, res=4.0)
    folder = stage.area.kind_dir("terrain_fine")
    for k in corridor.route_tiles(np.array([[X + 5, Y + 20], [X + 600, Y + 20]]), corridor.BUFFER, corridor.TILE):
        box = (k[0] * 256 - 2, k[1] * 256 - 2, (k[0] + 1) * 256 + 2, (k[1] + 1) * 256 + 2)
        warp.write_empty(folder / f"tile_{k[0]}_{k[1]}.tif", box, 4.0, "EPSG:2180")
    with pytest.raises(warp.NoData):
        corridor.fetch_corridor(stage, res=4.0)


def test_a_failed_download_still_stops_the_fetch(stage, monkeypatch):
    p = use(monkeypatch, Coast("terrain", shore=Y + 10))
    monkeypatch.setattr(p, "fetch_bbox", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no answer")))
    with pytest.raises(RuntimeError, match="no answer"):
        corridor.fetch_corridor(stage, res=4.0)


def test_the_canopy_over_the_sea(stage, monkeypatch):
    use(monkeypatch, Coast("canopy", shore=Y + 10))
    index = canopy.fetch_canopy(stage)
    assert sum(warp.is_empty(t) for t in index.parent.glob("tile_*.tif")) == 4
    use(monkeypatch, Coast("canopy", shore=Y + 1000))  # none anywhere: said, and nothing kept of it
    for t in index.parent.glob("tile_*.tif"):
        t.unlink()
    for _ in range(2):
        with pytest.raises(warp.NoData):
            canopy.fetch_canopy(stage)
        assert not list(index.parent.glob("tile_*.tif"))


def test_the_ign_service_says_where_it_has_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ign_lidarhd, "_get_tile", lambda *a: np.full((a[5], a[4]), -99999.0, np.float32))
    with pytest.raises(warp.NoData):
        ign_lidarhd.IgnLidarHD().fetch_bbox((0, 0, 10, 10), 1.0, tmp_path / "x.tif")


def test_polish_canopy_tiles_of_the_sea_are_empty(tmp_path, monkeypatch):
    p, coast = PolandCanopy(), Coast("canopy", shore=Y)
    monkeypatch.setattr(PolandCanopy, "fetch_bbox", lambda self, *a, **k: coast.fetch_bbox(*a, **k))
    boxes = [((X, Y + d, X + 64, Y + d + 64), tmp_path / f"{i}.tif") for i, d in enumerate((0.0, -64.0, -9000.0))]
    p.fetch_bboxes(boxes, 1.0, "EPSG:2180")
    assert [warp.is_empty(f) for _, f in boxes] == [False, True, True]
    with rasterio.open(boxes[0][1]) as src:
        assert (src.read(1) == 5).all()


def test_the_ign_tiles_are_asked_for_all_around_the_box(monkeypatch, tmp_path):
    """Its grid is turned against north in Corsica: from two corners the box lost tiles, or had its north below its
    south."""
    from pyproj import Transformer

    asked = {}
    monkeypatch.setattr(
        copc, "_reader", SimpleNamespace(get=lambda u, c, params: asked.update(params) or b'{"features": []}')
    )
    box = (1_200_000.0, 6_120_000.0, 1_210_000.0, 6_120_300.0)
    copc.IgnLidarHDPointCloud().tiles(box, tmp_path)
    south, west, north, east = (float(v) for v in asked["BBOX"].split(",")[:4])
    assert south < north and west < east
    to = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    for x in np.linspace(box[0], box[2], 11):
        for y in (box[1], box[3]):
            lon, lat = to.transform(x, y)
            assert west - 1e-9 <= lon <= east + 1e-9 and south - 1e-9 <= lat <= north + 1e-9


def test_a_canary_stage_takes_the_files_of_its_zone(monkeypatch):
    """Its CRS is WGS 84 / UTM 28N, its files are in REGCAN95's: the same to less than a millimetre."""
    monkeypatch.setattr(SpainPnoa, "_over", lambda self, bbox, there: ["a tile"])
    for crs in ("EPSG:32628", "EPSG:4083"):
        tenerife = Area("t", "t", -16.65, 28.25, -16.55, 28.32, crs, 1.0)
        assert SpainPnoa(28).covers(tenerife)
        assert not SpainPnoa(30).covers(tenerife)
