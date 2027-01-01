"""import-route <id> <file>: the stage's code is its folder's, whatever its line is called, so the app finds it."""

import json
from pathlib import Path

import pytest
from pyproj import Transformer

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.route_store import project_stages, read_project, route_file
from acr_map_generator.process import route_import
from acr_map_generator.process.route_import import named_in_folder

LINE = [(3.5, 44.8 + i * 0.0003) for i in range(100)]


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path / "projects")
    return stage_mod.new_project("Rally", "FR")


def _import(tmp_path: Path, stage: str, name: str, marks=()) -> dict:
    """The stage's route file after its import from a GPX with one track of this name."""
    t = Transformer.from_crs(4326, 2154, always_xy=True)
    road = {"type": "LineString", "coordinates": [list(t.transform(*c)) for c in LINE]}
    way = {"type": "Feature", "properties": {"highway": "tertiary", "surface": "asphalt", "id": 1}, "geometry": road}
    roads = tmp_path / "roads.geojson"
    roads.write_text(json.dumps({"type": "FeatureCollection", "features": [way]}), encoding="utf-8")
    pts = "".join(f'<trkpt lat="{lat:.6f}" lon="{lon:.6f}"/>' for lon, lat in LINE)
    wpt = "".join(f'<wpt lat="{LINE[i][1]:.6f}" lon="{LINE[i][0]:.6f}"><name>{n}</name></wpt>' for n, i in marks)
    gpx = tmp_path / f"{stage}.gpx"
    gpx.write_text(
        f'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">{wpt}'
        f"<trk><name>{name}</name><trkseg>{pts}</trkseg></trk></gpx>",
        encoding="utf-8",
    )
    route_import.import_route(stage, gpx, surface="TarmacSmooth", roads_file=roads, log=lambda *a: None)
    folder = stage_mod.stage_path(stage).parent
    return json.loads(route_file(folder).read_text(encoding="utf-8"))


def test_the_app_finds_the_stages_by_their_codes(project, tmp_path):
    for stage, name in (("rally_ss1", "Test road"), ("rally_ss2", "Test road 2"), ("rally_ss3", "SS3 Maurines")):
        _import(tmp_path, stage, name)
    tf = read_project(stage_mod.location_file(project))  # two with the code "Test" could not be read
    assert [sid for sid, _ in project_stages(tf, [], "rally")] == ["rally_ss1", "rally_ss2", "rally_ss3"]
    names = [stage_mod.load_stage(sid).config.stage.name for sid in ("rally_ss1", "rally_ss2", "rally_ss3")]
    assert names == ["Test road", "Test road 2", "Maurines"]


def test_the_placemarks_of_another_code_are_kept(project, tmp_path):
    doc = _import(tmp_path, "rally_ss1", "SS8 Maurines", [("SS8 start", 20), ("SS8 finish", 80)])
    assert (doc["properties"]["code"], doc["properties"]["place"]) == ("SS1", "Maurines")
    marks = [f["properties"]["name"] for f in doc["features"] if f["properties"]["role"] == "mark"]
    assert marks == ["start", "finish"]


@pytest.mark.parametrize(
    "folder, label, place, named",
    [
        ("ss1", "SS1 Maurines", None, ("SS1 Maurines", None)),  # the folder's already: as it is
        ("ss1", "SS1", "Maurines", ("SS1", "Maurines")),
        ("ss1", "ss1", None, ("ss1", None)),
        ("ss1", "SS8", "Maurines", ("SS1 Maurines", "Maurines")),
        ("ss1", "SS8", None, ("SS1", None)),
        ("ss1", "GI-543 Arbucies - Viladrau", None, ("SS1 GI-543 Arbucies - Viladrau", "GI-543 Arbucies - Viladrau")),
        ("ss1", "D21 Vals", None, ("SS1 D21 Vals", "D21 Vals")),
        ("ss1", "Test road", "road", ("SS1 Test road", "Test road")),  # the place as read_trace takes it from the name
        ("ss1", "SS8 Maurines", "Maurines", ("SS1 Maurines", "Maurines")),
        ("ss1", "Vals", None, ("SS1 Vals", "Vals")),
        ("ss1_2", "SS1 Vals", None, ("SS1_2 Vals", "Vals")),  # the second SS1 of a file (plan_file)
        (
            "stage",
            "伊豆 スカイライン",
            "スカイライン",
            ("伊豆 スカイライン", "スカイライン"),
        ),  # no Latin letter: stage_id_for's folder
        ("stage", "伊豆", None, ("伊豆", None)),
        ("ss1", "伊豆", None, ("SS1 伊豆", "伊豆")),
    ],
)
def test_named_in_folder(folder, label, place, named):
    assert named_in_folder(folder, label, place) == named
