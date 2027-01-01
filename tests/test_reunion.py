"""La Réunion on IGN's data (sources/ign.py): its own projection, layers and country, beside the mainland's. No network."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio

from acr_map_generator import weather
from acr_map_generator.core import crs, rally, registry
from acr_map_generator.core.area import Area
from acr_map_generator.export import scenery
from acr_map_generator.install import stage_spec
from acr_map_generator.native_terrain_texturing import COUNTRY_STYLE
from acr_map_generator.sources.imagery import ign_bdortho
from acr_map_generator.sources.terrain import ign_lidarhd

CILAOS = (55.46, -21.14)
KINDS = {
    "terrain": "ign_lidarhd",
    "canopy": "ign_lidarhd_mnh",
    "pointcloud": "ign_lidarhd_copc",
    "imagery": "ign_bdortho",
    "landuse": "ign_bdtopo_rpg",
}


def area(lon, lat, code):
    return Area("t", "t", lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01, code, 1.0)


@pytest.mark.parametrize("kind", KINDS)
def test_each_part_of_france_has_its_own_provider(kind):
    assert registry.select(kind, area(*CILAOS, "EPSG:2975")).info.id == KINDS[kind] + "_re"
    assert registry.select(kind, area(3.08, 44.86, "EPSG:2154")).info.id == KINDS[kind]
    assert registry.select(kind, area(9.15, 42.15, "EPSG:2154")).info.id == KINDS[kind]  # Corsica


def test_a_stage_there_is_in_the_islands_projection():
    assert crs.stage_crs(*CILAOS, "RE") == crs.stage_crs(*CILAOS, "FR") == crs.stage_crs(*CILAOS) == "EPSG:2975"
    assert crs.stage_crs(3.1, 44.9, "RE") == "EPSG:2154"  # the wrong country: the place's own


def test_the_country():
    assert registry.country_at(*CILAOS) == "RE" and registry.country_at(3.08, 44.86) == "FR"
    assert registry.country_at(57.55, -20.3) is None  # Mauritius
    assert stage_spec.sky_time_zone(CILAOS[1], CILAOS[0], "RE") == 4.0
    assert stage_spec.sky_time_zone(CILAOS[1], CILAOS[0], "FR") == 4.0  # a project of France: not Paris' time
    assert stage_spec.sky_time_zone(44.86, 3.08, "FR") == 2.0
    assert weather.auto_region("RE", CILAOS[1]) == "Greece" and weather.REGIONS["Greece"]["snow"] == 0
    assert scenery.auto_palette("RE") == ("temperate", True)
    assert COUNTRY_STYLE["RE"] == "alsace" and rally.livery_of("RE") == "france"


def _asked(monkeypatch, module, content, ctype):
    asked = []

    def get(url, params=None, **k):
        asked.append(params)
        return SimpleNamespace(ok=True, status_code=200, content=content, headers={"content-type": ctype}, text="")

    monkeypatch.setattr(module.requests, "get", get)
    return asked


def test_the_requests_name_the_islands_layers_and_projection(monkeypatch, tmp_path):
    buf = BytesIO()
    with rasterio.open(buf, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32") as dst:
        dst.write(np.full((1, 4, 4), 7.0, dtype=np.float32))
    asked = _asked(monkeypatch, ign_lidarhd, buf.getvalue(), "image/geotiff")
    box = (340000.0, 7661000.0, 340002.0, 7661002.0)
    for kind, model in (("terrain", "MNT"), ("canopy", "MNH")):
        for suffix, code, grid in (("", "EPSG:2154", "LAMB93"), ("_re", "EPSG:2975", "RGR92UTM40S")):
            p = registry.get(kind, KINDS[kind] + suffix)
            out = p.fetch_bbox(box, 0.5, tmp_path / f"{kind}{suffix}.tif", code)
            assert asked[-1]["CRS"] == code
            assert asked[-1]["LAYERS"] == f"IGNF_LIDAR-HD_{model}_ELEVATION.ELEVATIONGRIDCOVERAGE.{grid}"
            with rasterio.open(out) as src:
                assert src.crs.to_string() == code
        with pytest.raises(ValueError, match="EPSG:2975"):
            registry.get(kind, KINDS[kind] + "_re").fetch_bbox(box, 0.5, tmp_path / "x.tif", "EPSG:2154")

    asked = _asked(monkeypatch, ign_bdortho, b"jpeg", "image/jpeg")
    registry.get("imagery", "ign_bdortho_re").fetch_jpeg(box, 10, "EPSG:2975")
    assert asked[-1]["CRS"] == "EPSG:2975"


def test_the_point_clouds_tiles_are_asked_for_where_the_stage_is(monkeypatch, tmp_path):
    from acr_map_generator.sources.pointcloud import ign_lidarhd_copc

    asked = []

    def get(url, cache, params=None, **k):
        asked.append(params["BBOX"])
        return b'{"features": []}'

    monkeypatch.setattr(ign_lidarhd_copc._reader, "get", get)
    p = registry.get("pointcloud", "ign_lidarhd_copc_re")
    assert p.tiles((340000, 7661000, 340100, 7661100), tmp_path) == []
    lat0, lon0, lat1, lon1 = (float(v) for v in asked[0].split(",")[:4])
    assert -21.15 < lat0 < lat1 < -21.14 and 55.45 < lon0 < lon1 < 55.47


def test_the_land_cover():
    p, mainland = registry.get("landuse", "ign_bdtopo_rpg_re"), registry.get("landuse", "ign_bdtopo_rpg")
    names = {x.typename for x in mainland.layers} - {x.typename for x in p.layers}
    assert names == {"LANDCOVER.FORESTINVENTORY.V2:formation_vegetale"}
    assert "BD Forêt" not in p.info.attribution and "BCAE 2; {date}" in p.info.attribution
    assert p.crs == "EPSG:2975" and mainland.crs == "EPSG:2154"

    def sort(nature):
        return p.classify({"layer": "zone_de_vegetation", "type": nature})

    assert sort("Canne à sucre") == sort("Bananeraie") == "field" and sort("Zone arborée") == "forest"


def test_the_shore_has_no_pits(monkeypatch, tmp_path):
    """IGN's service mixes its nodata value into the cells beside the sea."""
    cells = np.array([[-99999.0, -876.6, 1.0], [-99999.0, -39.9, 2.0], [-0.9, -4.0, 3.0]], dtype=np.float32)
    monkeypatch.setattr(ign_lidarhd, "_get_tile", lambda *a: cells)
    out = registry.get("terrain", "ign_lidarhd_re").fetch_bbox((0.0, 0.0, 3.0, 3.0), 1.0, tmp_path / "a.tif")
    with rasterio.open(out) as src:
        got = src.read(1, masked=True)
    assert got.mask.tolist() == [[True, True, False], [True, True, False], [False, False, False]]
    assert got.min() == -4.0
