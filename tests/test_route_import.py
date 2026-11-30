import tomllib

import numpy as np
import pytest

from acr_map_generator.core.stage import parse_stage
from acr_map_generator.core.trace import Mark
from acr_map_generator.process.route import RoadGraph
from acr_map_generator.process.route_import import (
    PlacedMark,
    _edge_tags,
    check_marks,
    country_at,
    extend_path,
    length_line,
    match_trace,
    minimal_waypoints,
    package_id,
    plan_route,
    plan_waypoints,
    replace_blocks,
    roads_along,
    route_block,
    set_keys,
    slug,
    source_block,
    timing_block,
)


def _way(coords, **props):
    return {"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": coords}}


def _ladder():
    """Road R1 along y=0 and an unnumbered road along y=100, x 0..2000, joined at x = 0, 1000, 2000."""
    xs = np.arange(0, 2001, 100.0)
    return [
        _way([[x, 0.0] for x in xs], ref="R1", highway="secondary"),
        _way([[x, 100.0] for x in xs], name="Chemin haut", highway="unclassified"),
        *(_way([[x, 0.0], [x, 50.0], [x, 100.0]], highway="track") for x in (0.0, 1000.0, 2000.0)),
    ]


def test_trace_on_the_unnumbered_road_needs_waypoints():
    feats = _ladder()
    rng = np.random.default_rng(0)
    trace = np.array([[0, 0], [0, 100], *[[x, 100] for x in range(50, 2000, 50)], [2000, 100], [2000, 0]], float)
    trace += rng.normal(0, 5, trace.shape)
    m = match_trace(feats, trace, "line")
    assert m.path[0] == (0.0, 0.0) and m.path[-1] == (2000.0, 0.0)
    assert all(y == 100.0 for _, y in m.path[3:-3])  # stays on the upper road
    assert m.trace_to_route_max_m < 25

    tags = _edge_tags(feats)
    assert roads_along(m.path, tags) == []  # R1 is never driven
    graph = RoadGraph(feats, [])
    wps = minimal_waypoints(graph, m.path)
    assert wps[0] == 0 and wps[-1] == len(m.path) - 1 and len(wps) >= 3  # start/finish alone take R1
    assert graph.route([m.path[i] for i in wps]) == m.path


def test_trace_on_the_numbered_road_needs_only_start_and_finish():
    feats = _ladder()
    trace = np.array([[x, 3.0] for x in range(0, 2001, 40)], float)
    m = match_trace(feats, trace, "line")
    tags = _edge_tags(feats)
    roads = roads_along(m.path, tags)
    assert roads == ["R1"]
    assert minimal_waypoints(RoadGraph(feats, roads), m.path) == [0, len(m.path) - 1]


def test_points_trace_goes_through_the_points():
    feats = _ladder()
    m = match_trace(feats, np.array([[0, 0], [1000, 100], [2000, 0]], float), "points")
    assert (1000.0, 100.0) in m.path


STAGE = """schema = "acrmg/stage"
version = 1

[location]
id = "x"
name = "X"
country = "FR"

[stage]
name = "T"

# about the route
[route]
roads = ["D 1"]
length_km = 12.5   # published
surface = "GravelHard"

# start and finish
[[route.waypoints]]
name = "start"
lat = 42.0
lon = 9.0

[[route.waypoints]]
name = "finish"
lat = 42.1
lon = 9.1

# a gravel bit
[[route.surfaces]]
surface = "GravelFine"
lat = 42.05
lon = 9.05

[terrain]
margin = 500
"""


def test_replace_blocks_keeps_everything_else():
    wps = [{"name": "line start", "lat": 42.01, "lon": 9.01}, {"name": "line end", "lat": 42.2, "lon": 9.2}]
    changes = [{"surface": "TarmacSmooth", "lat": 42.1, "lon": 9.1, "note": "SS1 tarmac, 1.15 km"}]
    timing = {
        "start": [{"lat": 42.02, "lon": 9.02, "note": "SS1 start"}],
        "split": [{"lat": 42.05, "lon": 9.05, "note": "a"}, {"lat": 42.08, "lon": 9.08, "note": "b"}],
        "finish": [{"lat": 42.15, "lon": 9.15, "note": ""}],
    }
    assert length_line(STAGE).startswith("length_km = 12.5")
    route = route_block(["D 2"], length_line(STAGE), "GravelFine", "from 'SS1 loose'", wps, changes, ["from a test"])
    new = replace_blocks(
        STAGE, {"route": route, "source": source_block("f.kml", "SS1 X", "hint"), "timing": timing_block(timing, [])}
    )
    raw, old = tomllib.loads(new), tomllib.loads(STAGE)
    assert raw["route"]["roads"] == ["D 2"] and raw["route"]["length_km"] == 12.5
    assert raw["route"]["surface"] == "GravelFine"
    assert [w["name"] for w in raw["route"]["waypoints"]] == ["line start", "line end"]
    assert raw["route"]["surfaces"] == [
        {"surface": "TarmacSmooth", "lat": 42.1, "lon": 9.1, "note": "SS1 tarmac, 1.15 km"}
    ]
    assert raw["timing"]["start"]["note"] == "SS1 start" and len(raw["timing"]["splits"]) == 2
    assert raw["source"]["file"] == "f.kml"
    assert raw["terrain"] == old["terrain"] and raw["stage"] == old["stage"] and raw["location"] == old["location"]
    assert new.index("[source]") < new.index("[timing]") < new.index("[terrain]")  # missing tables go before [terrain]
    assert "# from a test" in new
    assert "# about the route" not in new and "# start and finish" not in new and "# a gravel bit" not in new
    assert "\n\n\n" not in new
    parse_stage(new)


def test_set_keys_keeps_comments():
    text = '[stage]\nname = "TODO"             # menu name\ntitle = ""\n\n[event]\ncode = ""\n'
    new = set_keys(text, "stage", {"name": "Maurines", "title": "SS1 Maurines"})
    assert new.startswith('[stage]\nname = "Maurines"             # menu name\ntitle = "SS1 Maurines"\n')
    assert new.endswith('[event]\ncode = ""\n')


def test_package_id():
    assert package_id("fr_la_fauge_ss1") == "FrLaFaugeSs1"
    assert package_id("lozere_maurines") == "LozereMaurines"
    assert package_id("__") == "Stage"


def _mark(name, timing=None, surface=None, s=0.0, off=1.0):
    return PlacedMark(Mark(name, 0.0, 0.0, timing, surface), s, off, 0.0, 0.0)


def test_check_marks():
    ok = [
        _mark("loose", surface="GravelFine", s=0),
        _mark("start", "start", s=140),
        _mark("split", "split", s=1700),
        _mark("split", "split", s=3600),
        _mark("finish", "finish", s=4540),
        _mark("stop", "stop", s=4670),
    ]
    assert check_marks(ok, 4740) == ([], [])
    # what the import can fix itself is a warning: one split (ignored), a short run-up (extended or moved)
    errors, warnings = check_marks([*ok[:2], ok[2], *ok[4:]], 4740)
    assert errors == [] and any("one split" in w for w in warnings)
    errors, warnings = check_marks([_mark("start", "start", s=50), _mark("finish", "finish", s=1000)], 1200)
    assert errors == [] and any("before the start" in w for w in warnings)
    errors, _ = check_marks([*ok, _mark("split", "split", s=4000)], 4740)
    assert any("3 split" in e for e in errors)
    errors, _ = check_marks([*ok, _mark("start2", "start", s=300)], 4740)
    assert any("2 start" in e for e in errors)
    errors, _ = check_marks([_mark("finish", "finish", s=500), _mark("start", "start", s=900)], 3000)
    assert any("out of order" in e for e in errors)
    errors, _ = check_marks([_mark("start", "start", s=100, off=45)], 3000)
    assert any("45 m from the route" in e for e in errors)
    _, warnings = check_marks(
        [_mark("tarmac", surface="TarmacSmooth", s=1000), _mark("loose", surface="GravelFine", s=1030)], 3000
    )
    assert any("only 30 m" in w for w in warnings)


def test_line_through_a_junction_twice_follows_the_loop():
    # a square loop A(0,0) B(0,1000) C(1000,1000) D(1000,0) back to A, then on to E(0,-1000): the line passes A twice
    s = [[0.0, 0.0], [0.0, 1000.0], [1000.0, 1000.0], [1000.0, 0.0], [0.0, 0.0], [0.0, -1000.0]]
    feats = [_way(_dense(a, b), highway="track") for a, b in zip(s, s[1:]) if (a, b) != (s[4], s[5])]
    feats.append(_way(_dense(s[4], s[5]), highway="track"))
    trace = np.array([p for a, b in zip(s, s[1:]) for p in _dense(a, b)[:-1]] + [s[-1]], float)
    plan = plan_route(feats, trace, "line")
    assert plan.off_road == [] and plan.trace_to_route_max_m < 5
    assert float(np.hypot(*np.diff(np.array(plan.path), axis=0).T).sum()) == pytest.approx(5000, abs=5)


def test_stretch_without_osm_road_follows_the_drawn_line():
    # road 0..1000 m east, nothing for 400 m, road again 1400..2400 m
    feats = [_way(_dense([0, 0], [1000, 0]), highway="track"), _way(_dense([1400, 0], [2400, 0]), highway="track")]
    trace = np.array([[x, 0.0] for x in range(0, 2401, 50)], float)
    plan = plan_route(feats, trace, "line")
    assert len(plan.off_road) == 1
    a, b = plan.off_road[0]
    assert 1000 < a < 1100 and 1300 < b < 1400
    graph = RoadGraph(feats, [])
    idx = plan_waypoints(graph, plan.path, plan.free)
    links = ["line" if plan.free[i] else "road" for i in idx]
    assert "line" in links and links[0] == "road" and links[-1] == "road"
    # the route step's router, given these waypoints and links, gives the same path
    assert graph.route([plan.path[i] for i in idx], links) == plan.path


def test_extend_path_along_the_road():
    feats = [_way(_dense([-500, 0], [1000, 0]), highway="track")]
    graph = RoadGraph(feats, [])
    path = [(float(x), 0.0) for x in range(0, 1001, 50)]
    path = [n for n in path if n in graph.adj]
    new, free, added = extend_path(graph, path, [False] * len(path), True, 120)
    assert 120 <= added < 250 and new[0][0] < 0 and new[len(new) - len(path) :] == path
    _, _, added = extend_path(graph, path, [False] * len(path), False, 50)
    assert added == 0  # the road ends at 1000 m


def _dense(a, b, step=50.0):
    n = max(1, int(np.hypot(b[0] - a[0], b[1] - a[1]) // step))
    return [[a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n] for k in range(n + 1)]


def test_ids_for_a_whole_file():
    assert slug("Lozère") == "lozere" and slug("SS1") == "ss1" and slug("Col de l'Écharasson") == "col_de_l_echarasson"
    assert country_at(3.1, 44.87) == "FR" and country_at(-3.5, 52.4) is None  # Lozère / Wales
