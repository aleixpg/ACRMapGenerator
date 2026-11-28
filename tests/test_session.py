import json
import tomllib

import numpy as np
import pytest
from pyproj import Transformer

from acr_map_generator.process import route_import
from acr_map_generator.process.route_import import osm_paved
from acr_map_generator.session import Session

X0, Y0 = 700000.0, 6400000.0  # Lambert-93, in France
TO_LL = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


def _ll(x, y):
    lon, lat = TO_LL.transform(X0 + x, Y0 + y)
    return f"{lon:.7f},{lat:.7f}"


def _files(tmp_path, surface_marks=()):
    """A 2 km road along y = 0: D 1 (secondary, tarmac) to x = 1000, then a track. One stage folder."""
    xs = np.arange(0, 2001, 50.0)
    roads = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:2154"}},
        "features": [
            {
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "LineString", "coordinates": [[X0 + x, Y0] for x in part]},
            }
            for props, part in (
                ({"highway": "secondary", "ref": "D 1"}, xs[xs <= 1000]),
                ({"highway": "track", "name": "Chemin"}, xs[xs >= 1000]),
            )
        ],
    }
    marks = [("start", 200), ("finish", 1800), ("stop", 1900), *surface_marks]
    placemarks = "".join(
        f"<Placemark><name>{n}</name><Point><coordinates>{_ll(x, 0)}</coordinates></Point></Placemark>"
        for n, x in marks
    )
    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Testville</name>
<Folder><name>SS1 Test</name>
<Placemark><name>route</name><LineString><coordinates>{" ".join(_ll(x, 0) for x in np.arange(0, 2001, 100.0))}</coordinates></LineString></Placemark>
{placemarks}
</Folder></Document></kml>"""
    (tmp_path / "roads.geojson").write_text(json.dumps(roads), encoding="utf-8")
    (tmp_path / "test.kml").write_text(kml, encoding="utf-8")
    return tmp_path / "test.kml", tmp_path / "roads.geojson"


def test_osm_paved():
    assert osm_paved({"highway": "secondary"}) == (True, "highway=secondary")
    assert osm_paved({"highway": "track"}) == (False, "highway=track")
    assert osm_paved({"highway": "track", "tracktype": "grade1"})[0] is True
    assert osm_paved({"highway": "unclassified", "surface": "gravel"}) == (False, "surface=gravel")
    assert osm_paved({"highway": "track", "surface": "asphalt"}) == (True, "surface=asphalt")
    assert osm_paved({}) == (None, "no OSM road")


def test_surfaces_from_osm_without_placemarks(tmp_path):
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    assert [(st.label, st.stage_id, st.marks) for st in s.stages] == [("SS1 Test", "testville_ss1", 3)]
    p = s.preview("SS1 Test")
    assert p["errors"] == [] and p["surfaces"]["source"] == "OSM"
    assert p["surfaces"]["start"] == "TarmacSmooth"
    (change,) = p["surfaces"]["changes"]
    assert change["surface"] == "GravelHard" and abs(change["km"] - 1.0) < 0.01 and "highway=track" in change["note"]
    assert s.preview("SS1 Test", gravel="GravelFine")["surfaces"]["changes"][0]["surface"] == "GravelFine"
    assert [m["timing"] for m in p["marks"]] == ["start", "finish", "stop"]
    assert {seg["style"] for seg in p["segments"]} == {"runup", "TarmacSmooth", "GravelHard", "runout"}


def test_placemarks_decide_and_osm_differences_are_reported(tmp_path):
    kml, roads = _files(tmp_path, surface_marks=[("GravelFine", 0)])
    p = Session(kml, roads_file=roads).preview("testville_ss1")
    assert p["surfaces"]["source"] == "placemarks" and p["surfaces"]["start"] == "GravelFine"
    assert p["surfaces"]["changes"] == []
    assert p["osm_surfaces"]["start"] == "TarmacSmooth"  # still there to compare
    (w,) = [w for w in p["warnings"] if "placemarks say GravelFine, OSM says tarmac" in w["text"]]
    assert w["from_km"] < 0.1 and abs(w["to_km"] - 1.0) < 0.02  # the stretch: the tarmac road, 0-1 km


def test_write_stage_file(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "STAGES_DIR", tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    res = Session(kml, roads_file=roads).write("SS1 Test")
    raw = tomllib.loads((tmp_path / "testville_ss1.toml").read_text(encoding="utf-8"))
    assert res.written and raw["location"]["name"] == "Testville" and raw["stage"]["title"] == "SS1 Test"
    assert raw["route"]["surface"] == "TarmacSmooth" and raw["route"]["roads"] == ["D 1"]
    assert [c["surface"] for c in raw["route"]["surfaces"]] == ["GravelHard"]
    assert set(raw["timing"]) == {"start", "finish", "stop"}


def test_unknown_stage(tmp_path):
    kml, roads = _files(tmp_path)
    with pytest.raises(KeyError):
        Session(kml, roads_file=roads).stage("SS9")
