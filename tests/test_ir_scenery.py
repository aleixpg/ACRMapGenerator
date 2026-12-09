"""The 3D view's trees and buildings (builds.ir_scenery): only those the Stage IR places, in IR coordinates."""

import json
import math

from acr_map_generator.builds import ir_scenery

E0, N0 = 700000.0, 6400000.0


def _ir(*instances):
    return {
        "coordinates": {"origin": {"crs": "EPSG:2154", "easting": E0, "northing": N0}},
        "objects": {"instances": [{"template": t, "transform": {"position": list(p)}} for t, p in instances]},
    }


def _scenery(tmp_path, trees, buildings):
    (tmp_path / "trees.json").write_text(json.dumps({"trees": trees}), encoding="utf-8")
    (tmp_path / "buildings.json").write_text(json.dumps({"buildings": buildings}), encoding="utf-8")
    return tmp_path


def test_only_the_trees_the_ir_places(tmp_path):
    d = _scenery(
        tmp_path,
        [
            {"x": E0 + 10.3, "y": N0 + 20.0, "height": 12.0, "crown_r": 3.0, "kind": "conifer"},
            {"x": E0 + 50.0, "y": N0 + 50.0, "height": 9.0, "crown_r": 4.0, "kind": "broadleaf"},  # left out
        ],
        [],
    )
    # IR: x east, z south (z = -(northing - origin)); y the ground
    got = ir_scenery(_ir(("acrmg_tree_spruce02", (10.3, 871.5, -20.0))), d)
    assert got["trees"] == [[10.3, 871.5, -20.0, 12.0, 3.0, True]]


def test_a_building_with_a_piece_in_it_is_one_box(tmp_path):
    a = math.radians(30)
    long_one = {"x": E0, "y": N0, "length": 60.0, "width": 10.0, "angle": a, "height": 8.0, "ground": 900.0}
    gone = {"x": E0 + 500, "y": N0, "length": 10.0, "width": 10.0, "angle": 0.0, "height": 5.0, "ground": 910.0}
    d = _scenery(tmp_path, [], [long_one, gone])
    # the long one placed as two pieces, 15 m either side of its centre along its length
    pieces = [(s * 15 * math.cos(a), 900.0, -s * 15 * math.sin(a)) for s in (-1, 1)]
    got = ir_scenery(_ir(*[("acrmg_house_x", p) for p in pieces], ("acrmg_tree_x", (500.0, 0, 0))), d)
    assert got["buildings"] == [[0.0, 900.0, 0.0, 60.0, 10.0, round(a, 5), 8.0]]


def test_nothing_without_the_builds_scenery(tmp_path):
    assert ir_scenery(_ir(), tmp_path) == {"trees": [], "buildings": []}
