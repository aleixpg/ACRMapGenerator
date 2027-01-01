"""Trees from a map of tree heights, where no point cloud covers the stage (process/tree_heights.py). No network."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator import pipeline
from acr_map_generator.core import registry
from acr_map_generator.core.area import Area
from acr_map_generator.process import tree_heights as th
from acr_map_generator.sources.treeheight import meta_chm


def _stage(w, s, crs, **sources):
    a = Area("a", "a", w, s, w + 0.06, s + 0.04, crs, 1.0)
    a.sources.update(sources)
    return SimpleNamespace(area=a)


def _cone(h, r, c, top):
    y, x = np.indices(h.shape)
    np.maximum(h, top - np.hypot(y - r, x - c) * 2, out=h)


def test_the_point_cloud_first_then_the_measured_heights_then_the_estimated():
    assert th.source(_stage(5.62, 45.05, "EPSG:2154")) is None  # France: its point cloud
    assert th.source(_stage(-3.72, 52.44, "EPSG:27700")).info.id == "wales_lidar_chm"
    assert th.source(_stage(138.95, 34.88, "EPSG:32654")).info.id == "meta_chm_v2"


def test_the_estimated_heights_are_no_canopy():
    """They show trees over most narrow roads: the centre line and the side roads must not go by them."""
    with pytest.raises(LookupError):
        registry.select("canopy", _stage(138.95, 34.88, "EPSG:32654").area)


def test_a_wood_is_filled_to_its_density_and_open_ground_is_not():
    h = np.zeros((300, 300), np.float32)
    h[:, :150] = 12.0
    t = th.find(h, 1000.0, 5000.0, measured=False)
    assert (t[:, 0] < 1150).all()
    assert len(t) == pytest.approx(th.DENSITY * 300 * 150 / 1e4, rel=0.1)
    assert t[:, 2].min() >= 12 * th.FILL_VARY[0] - 1e-6 and t[:, 2].max() <= 12 * th.FILL_VARY[1] + 1e-6


def test_the_same_trees_whatever_the_tile():
    h = np.full((200, 200), 10.0)
    a = th.find(h, 1000.0, 5000.0, measured=False)
    b = th.find(h, 1050.0, 5000.0, measured=False)  # the next grid over the same wood
    both = lambda t: {tuple(x) for x in t[(t[:, 0] > 1060) & (t[:, 0] < 1190)].round(6)}  # noqa: E731
    assert both(a) and both(a) == both(b)


def test_single_trees_at_their_peaks_where_the_heights_are_measured():
    h = np.zeros((60, 60), np.float32)
    _cone(h, 20, 20, 12.0)
    _cone(h, 42, 40, 9.0)
    t = th.find(h, 0.0, 60.0, measured=True)
    for x, y, top in ((20.5, 39.5, 12.0), (40.5, 17.5, 9.0)):
        assert ((np.abs(t - (x, y, top)) < (0.01, 0.01, 0.01)).all(axis=1)).sum() == 1


def test_no_tree_on_a_roof():
    h = np.zeros((60, 60), np.float32)
    h[20:32, 20:36] = 6.0  # flat
    assert len(th.find(h, 0.0, 60.0, measured=True)) == 0
    # a steep roof: only the estimated map, which sees no tree there, tells
    h[20:32, 20:36] = 4.0 + 1.5 * (6 - np.abs(np.arange(12) - 5.5))[:, None]
    assert len(th.find(h, 0.0, 60.0, measured=True)) > 0
    assert len(th.find(h, 0.0, 60.0, measured=True, estimate=np.zeros_like(h))) == 0
    assert len(th.find(h, 0.0, 60.0, measured=True, estimate=h)) > 0


def test_a_map_s_mark_for_no_data_is_no_tree():
    h = np.full((50, 50), 255.0)
    h[:, 25:] = np.nan
    assert len(th.find(h, 0.0, 50.0, measured=False)) == 0


@pytest.mark.parametrize("pct", [0, 30, 50, 100])
def test_the_share_of_conifers_in_patches(pct):
    xy = np.random.default_rng(1).uniform(0, 1000, (4000, 2))
    c = th.conifers(xy, pct)
    assert c.sum() == 40 * pct
    if 0 < pct < 100:  # a neighbour is of the same kind more often than by chance
        from scipy.spatial import cKDTree

        near = cKDTree(xy).query(xy, k=2)[1][:, 1]
        p = pct / 100
        assert (c == c[near]).mean() > p * p + (1 - p) ** 2 + 0.1


def test_the_files_over_a_place():
    assert meta_chm.quadkeys((138.95, 34.89, 138.96, 34.90), "EPSG:4326") == ["1330021213"]
    assert len(meta_chm.quadkeys((138.9, 34.89, 139.3, 34.90), "EPSG:4326")) == 2


def test_the_sea_has_no_file_and_a_failing_server_is_an_error(monkeypatch, tmp_path):
    import rasterio
    import requests

    code = {"now": 404}

    def head(url, **_):
        r = requests.Response()
        r.status_code = code["now"]
        return r

    monkeypatch.setattr(meta_chm.requests, "head", head)
    monkeypatch.setattr(meta_chm, "_there", {})
    p = meta_chm.MetaCanopyHeight()
    out = p.fetch_bbox((300000, 3800000, 300010, 3800020), 1.0, tmp_path / "h.tif", "EPSG:32654")
    with rasterio.open(out) as r:
        assert r.shape == (20, 10) and (r.read(1) == r.nodata).all()
    code["now"] = 503
    monkeypatch.setattr(meta_chm, "_there", {})
    with pytest.raises(requests.HTTPError):
        p.fetch_bbox((300000, 3800000, 300010, 3800020), 1.0, tmp_path / "i.tif", "EPSG:32654")
    assert not (tmp_path / "i.tif").exists()


def test_a_tile_at_sea_has_no_trees_and_a_failed_download_stops(tmp_path, monkeypatch):
    """Wales' measured heights end at the coast: a tile without any is empty, the fetch goes on (a coast road)."""
    from acr_map_generator.core import warp

    def fetch_bbox(bbox, res, out, crs, quiet=True):
        if bbox[0] < 0:
            raise warp.NoData("no data over the sea")
        if bbox[0] > 1000:
            raise RuntimeError("the server is away")
        return warp._write(out, np.full((272, 272), 9.0, np.float32), bbox, res, crs)

    provider = SimpleNamespace(info=SimpleNamespace(id="x"), fetch_bbox=fetch_bbox)
    stage = SimpleNamespace(area=SimpleNamespace(crs="EPSG:27700"))
    files = th._tiles(stage, provider, [(-1, 5), (1, 5)], tmp_path)
    sea, land = (th.open_raster(files[k]).z for k in ((-1, 5), (1, 5)))
    assert sea.shape == land.shape and np.isnan(sea).all() and (land == 9).all()
    assert len(th.find(sea, 0.0, 0.0, measured=True, estimate=sea)) == 0
    with pytest.raises(RuntimeError, match="away"):
        th._tiles(stage, provider, [(9, 5)], tmp_path)


def test_each_step_knows_its_own_trees(tmp_path):
    """Both write scenery/: the point cloud's files do not count as the heights' or the other way round."""
    st = SimpleNamespace(area=SimpleNamespace(data_dir=tmp_path))
    d = tmp_path / "scenery"
    assert not all(p.exists() for p in pipeline._scenery_outputs(st, True))  # none yet: missing for both
    d.mkdir()
    for f in ("trees.json", "buildings.json", "cover.json"):
        (d / f).write_text("{}")
    for heights in (None, "meta_chm_v2"):
        (d / "index.json").write_text(json.dumps({"heights": heights}))
        assert pipeline._scenery_outputs(st, heights is None) == [None]
        assert all(p.exists() for p in pipeline._scenery_outputs(st, heights is not None))


def test_the_conifers_share_is_out_of_the_stage_ir_s_own_parameters():
    """A stage with a point cloud keeps its Stage IR when only this changes; the others get it from tree_heights."""
    from acr_map_generator.core.stage import SceneryConfig

    assert "conifer_pct" in SceneryConfig.model_fields
    assert "tree_heights" in pipeline.BY_NAME["stage_ir"].deps
