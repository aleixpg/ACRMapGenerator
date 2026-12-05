"""The map's satellite background: tiles made on request and cached, none where IGN serves (no network)."""

import urllib.error
import urllib.request

import pytest

from acr_map_generator.gui import satellite
from acr_map_generator.gui.files import FileServer
from acr_map_generator.sources.imagery import sentinel2


def test_tile_bounds():
    b = satellite.bounds(1, 0, 0)  # the north-west quarter of the world
    assert b == pytest.approx((-satellite.HALF, 0, 0, satellite.HALF))


@pytest.fixture
def made(monkeypatch):
    """Counts what tile() asks for: IGN checks, scene searches, scene reads."""
    calls = {"ign": [], "search": [], "read": []}
    monkeypatch.setattr(satellite, "_ign_has", lambda z, x, y: calls["ign"].append((z, x, y)) or x == 1)
    satellite._scenes.cache_clear()
    monkeypatch.setattr(sentinel2, "search", lambda bbox: calls["search"].append(bbox) or [{"id": "s"}])
    monkeypatch.setattr(
        sentinel2.Sentinel2, "fetch_jpeg", lambda self, bbox, px, crs, scenes=None: calls["read"].append(crs) or b"jpg"
    )
    return calls


def test_tiles_are_made_once_and_cached(tmp_path, made):
    z, x, y = satellite.MIN_ZOOM + 1, 2**12 - 1, 100  # a zoom-12 tile with x != 1: IGN has none
    assert satellite.tile(z, x, y, tmp_path) == b"jpg"
    assert satellite.tile(z, x, y, tmp_path) == b"jpg"  # from the cache
    assert made["read"] == ["EPSG:3857"] and len(made["search"]) == 1
    assert (tmp_path / str(z) / str(x) / f"{y}.jpg").read_bytes() == b"jpg"
    assert satellite.tile(z, x - 1, y, tmp_path) == b"jpg"  # its neighbour in the same zoom-11 tile: no new search
    assert len(made["search"]) == 1


def test_no_tile_where_ign_serves_or_out_of_range(tmp_path, made):
    assert satellite.tile(satellite.MIN_ZOOM, 1, 5, tmp_path) is None  # IGN has it (x == 1 here)
    assert satellite.tile(satellite.MIN_ZOOM, 1, 5, tmp_path) is None  # remembered: IGN not asked again
    assert made["ign"] == [(satellite.MIN_ZOOM, 1, 5)] and made["read"] == []
    assert satellite.tile(satellite.MIN_ZOOM - 1, 0, 0, tmp_path) is None  # zoomed out too far
    assert satellite.tile(satellite.NATIVE_ZOOM + 1, 0, 0, tmp_path) is None  # finer than Sentinel-2: enlarged
    assert satellite.from_path("12/a/3.jpg") is None


def test_file_server_answers_made_paths():
    asked = []

    def make(rest):
        asked.append(rest)
        return b"tile" if rest == "1/2/3.jpg" else None

    files = FileServer()
    try:
        url = files.made_url(make, "image/jpeg")
        assert files.made_url(make, "image/jpeg") == url  # one token per maker
        with urllib.request.urlopen(url + "1/2/3.jpg") as r:
            assert r.read() == b"tile" and r.headers["Content-Type"] == "image/jpeg"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(url + "9/9/9.jpg")
        assert asked == ["1/2/3.jpg", "9/9/9.jpg"]
    finally:
        files.close()
