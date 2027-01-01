"""The first stage drawn before there is a project: the roads without one, then the project made for it (gui/api.py)."""

import numpy as np

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.gui.api import Api
from acr_map_generator.process import draw

LINE = [[4.40, 44.60], [4.41, 44.605], [4.42, 44.61]]
# a road 5 km off, in Lambert-93: too far for the line to go onto
ROAD = {"type": "Feature", "properties": {"highway": "track"}}
ROAD["geometry"] = {"type": "LineString", "coordinates": [[806000.0, 6393000.0], [806100.0, 6393000.0]]}


def test_a_stage_drawn_first_goes_into_the_project_made_after(tmp_path, monkeypatch):
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(draw, "_cached_roads", lambda provider, area, log: [ROAD])
    api = Api()
    assert np.allclose(api.draw_snap(LINE[0])["coords"][0], LINE[0])  # no road there: the point itself
    assert api.draw_leg(LINE[0], LINE[1], False)["coords"] == LINE[:2]
    assert list(tmp_path.iterdir()) == []  # nothing in the projects folder until it is named
    assert api.draw_country(LINE[0]) == {"country": "FR"}
    drawer = api._drawer()

    info = api.new_project("Ardèche", "FR", True)
    assert info["stages"] == [] and api._drawer() is drawer  # the roads fetched are kept
    assert drawer.root == tmp_path / "ardeche" / "_cache" / "draw"  # those to come go to the project
    assert api.add_stage("SS1", LINE)["label"] == "SS1"
    assert [o["label"] for o in api.outlines()["stages"]] == ["SS1"]


def test_the_weather_goes_by_where_the_first_stage_is(tmp_path, monkeypatch):
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path)
    api = Api()
    info = api.new_project("Tatry", "PL")
    assert info["weather"]["auto_by"]["lat"] is None
    info = api.add_stage("SS1", [[20.0, 49.3], [20.01, 49.31]])["file"]
    assert info["weather"]["auto_by"]["lat"] == 49.3 and info["weather"]["region"] == "Alsace"
