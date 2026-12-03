"""A project's route as one GeoJSON file per stage (core/route_store.py); 0.3.0 projects' route file moved in."""

import json
import shutil

from conftest import EXAMPLE

from acr_map_generator.core import route_store
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.trace import pick_trace, read_trace, stage_entries


def _old_project(tmp_path):
    """The example as a 0.3.0 project: its route in <project>.acrmg.kml (the route file it was imported from)."""
    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    for f in p.glob("*/*.route.geojson"):
        f.unlink()
    (p / "la_fauge.kml").rename(p / "la_fauge.acrmg.kml")
    return p


def test_a_0_3_project_route_file_moves_into_its_stages(tmp_path):
    p = _old_project(tmp_path)
    kml = read_trace(p / "la_fauge.acrmg.kml")
    assert stage_mod.project_route_file(p) == p / "la_fauge.acrmg"  # opening it moves the route
    assert not (p / "la_fauge.acrmg.kml").exists()
    assert [f.name for f in route_store.stage_folders(p)] == ["ss1", "ss2", "ss3"]
    tf = read_trace(p / "la_fauge.acrmg")
    places = [(e.label, e.place) for e in stage_entries(tf)]
    assert places == [("SS1", "Maurines"), ("SS2", "Fridefont"), ("SS3", "Chambon")]
    for e in stage_entries(kml):
        a, b = pick_trace(kml, pick=e.label), pick_trace(tf, pick=e.label)
        assert len(a.coords) == len(b.coords) and [m.name for m in a.marks] == [m.name for m in b.marks]
        assert [s.name for s in a.side_roads or []] == [s.name for s in b.side_roads or []]
    assert not route_store.migrate_kml(p)  # once


def test_a_route_file_that_does_not_read_back_stays(tmp_path, monkeypatch):
    p = _old_project(tmp_path)

    def differs(a, b):
        raise ValueError("differs")

    monkeypatch.setattr(route_store, "_same", differs)
    assert not route_store.migrate_kml(p, log=lambda *_: None)
    assert (p / "la_fauge.acrmg.kml").is_file() and route_store.stage_folders(p) == []  # nothing half-made


def test_a_stage_renamed_or_gone_leaves_no_route_file(tmp_path):
    from acr_map_generator.session import Session

    p = _old_project(tmp_path)
    stage_mod.project_route_file(p)
    s = Session(p / "la_fauge.acrmg")
    s.rename("SS3", "SS4")  # its stage folder moves first (apply_moves), then Save writes its route file
    s.apply_moves()
    s.save()
    assert [f.name for f in route_store.stage_folders(p)] == ["ss1", "ss2", "ss4"]
    assert not (p / "ss3").exists() and (p / "ss4" / "ss4.toml").is_file()
    doc = json.loads((p / "ss4" / "ss4.route.geojson").read_text(encoding="utf-8"))
    assert doc["properties"]["code"] == "SS4" and doc["properties"]["place"] == "Chambon"


def test_project_description_and_new_stage(tmp_path):
    from acr_map_generator.session import Session

    p = stage_mod.new_project("Lozère", "FR")
    s = Session(stage_mod.project_route_file(p))
    assert s.stages == []
    s.add_stage("SS1 Mende", [[3.5, 44.5], [3.51, 44.51]])
    s.edit_location(description="Spring rally")
    s.save()
    s2 = Session(p / "lozere.acrmg")
    assert [st.label for st in s2.stages] == ["SS1"] and s2.location_description == "Spring rally"
    assert s2.outline("SS1")["place"] == "Mende" and s2.location["country"] == "FR"


def test_the_example_opens_as_it_is(tmp_path):
    from acr_map_generator.session import Session

    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(stage_mod.project_route_file(p))
    assert [(st.label, st.stage_id, st.marks) for st in s.stages] == [
        ("SS1", "la_fauge_ss1", 8),
        ("SS2", "la_fauge_ss2", 11),
        ("SS3", "la_fauge_ss3", 10),
    ]
    assert (p / "la_fauge.kml").is_file()  # the route file it was imported from: not the project's, left alone


def test_export_kml_imports_as_the_same_location(tmp_path):
    from acr_map_generator.core.kml_edit import line_colors, read_author
    from acr_map_generator.session import Session

    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(stage_mod.project_route_file(p))
    s.set_place("SS3", "Chambon bis")  # edits not saved go too
    out = s.export_kml(tmp_path / "out.kml")
    kml, mine = read_trace(out), read_trace(p / "la_fauge.acrmg")
    assert kml.document == "La Fauge" and read_author(kml)["name"] == read_author(mine)["name"]
    assert [(e.label, e.place) for e in stage_entries(kml)][2] == ("SS3", "Chambon bis")
    assert line_colors(kml) == line_colors(mine)
    for e in stage_entries(mine):
        a, b = pick_trace(mine, pick=e.label), pick_trace(kml, pick=e.label)
        assert a.coords == b.coords and [m.name for m in a.marks] == [m.name for m in b.marks]
        assert [(r.name, r.coords) for r in a.side_roads] == [(r.name, r.coords) for r in b.side_roads]
