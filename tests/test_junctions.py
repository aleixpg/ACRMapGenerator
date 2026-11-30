"""Junctions: the side roads that leave the route, cut at the tape (synthetic roads, no downloads)."""

import numpy as np

from acr_map_generator.process.junctions import find_side_roads


def way(coords, **tags):
    return {"properties": {"highway": "unclassified", **tags}, "geometry": {"coordinates": coords}}


ROUTE = [[0.0, 0.0], [50.0, 0.0], [100.0, 0.0], [150.0, 0.0], [200.0, 0.0]]


def test_side_roads_are_found_cut_and_told_apart():
    features = [
        way(ROUTE, ref="D1"),
        way([[100.0, 0.0], [100.0, 100.0]], name="Chemin"),  # crossroads, left: cut at 40 m
        way([[100.0, 0.0], [100.0, -30.0]], surface="gravel"),  # crossroads, right: ends at 30 m
        way([[50.0, 0.0], [50.0, 20.0], [40.0, 30.0]]),  # left, forks at 20 m
        way([[50.0, 20.0], [60.0, 30.0]]),
        way([[150.0, 0.0], [150.0, 50.0]], highway="path"),  # a footpath: found, off
    ]
    side = find_side_roads(features, np.array(ROUTE))
    by = {(r["m"], r["side"]): r for r in side}
    assert len(side) == 4
    assert [r["junction"] for r in side] == [0, 1, 1, 2]  # route order; the crossroads is one junction

    left = by[(100.0, "left")]
    assert left["length_m"] == 40.0 and left["stop"] == "length" and left["name"] == "Chemin"
    assert np.allclose(left["coords"][-1], [100.0, 40.0])
    assert round(left["angle_deg"]) == 90

    right = by[(100.0, "right")]
    assert right["length_m"] == 30.0 and right["stop"] == "end" and right["surface"] == "gravel"
    assert round(right["angle_deg"]) == -90

    fork = by[(50.0, "left")]
    assert fork["stop"] == "junction" and fork["length_m"] == 20.0

    path = by[(150.0, "left")]
    assert path["highway"] == "path" and not path["enabled"]
    assert all(r["enabled"] for r in side if r["highway"] != "path")


def test_a_road_back_onto_the_route_is_not_a_side_road_twice():
    # a loop beside the route that leaves at 50 m and comes back at 150 m: two side roads, each stopped short
    features = [way(ROUTE), way([[50.0, 0.0], [50.0, 10.0], [150.0, 10.0], [150.0, 0.0]])]
    side = find_side_roads(features, np.array(ROUTE))
    assert len(side) == 2
    assert all(r["length_m"] <= 40.0 for r in side)
