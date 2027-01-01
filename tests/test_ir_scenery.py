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


def test_a_tree_is_a_conifer_as_the_ir_draws_it(tmp_path):
    from acr_map_generator.export.scenery import PALETTES, tree_template

    conifer, birch = (tree_template(PALETTES["boreal"][k][0]) for k in ("conifer", "broadleaf"))
    low = {"height": 5.0, "crown_r": 1.5, "kind": "broadleaf"}  # the build's kind, before the export's
    d = _scenery(tmp_path, [{"x": E0 + x, "y": N0, **low} for x in (10.0, 20.0, 30.0)], [])
    ir = _ir(
        (conifer, (10.0, 0.0, 0.0)),
        (birch, (20.0, 0.0, 0.0)),
        ("acrmg_tree_unknown", (30.0, 0.0, 0.0)),
    )
    assert [t[5] for t in ir_scenery(ir, d)["trees"]] == [True, False, False]


def _yaw(a):
    return [0.0, math.sin(a / 2), 0.0, math.cos(a / 2)]  # export.ir_objects.yaw_quat: a turn about y


def test_buildings_as_the_ir_places_them(tmp_path):
    from acr_map_generator.export.game_assets import HOUSES
    from acr_map_generator.export.scenery import house_template

    a = math.radians(30)
    name, (_, ex, ey, _z0, top, *_r) = next(iter(HOUSES.items()))
    ir = _ir()
    ir["objects"]["instances"] = [
        # a box cut back from the road: its size is its scale (length, height, width)
        {
            "template": "acrmg_building",
            "transform": {"position": [5.0, 900.0, -3.0], "rotation": _yaw(a), "scale": [12.0, 7.5, 6.0]},
        },  # fmt: skip
        # a game house: its mesh's extents times its scale
        {
            "template": house_template(name),
            "transform": {"position": [40.0, 901.0, 2.0], "rotation": _yaw(0.0), "scale": [1.1, 1.0, 0.9]},
        },  # fmt: skip
        {
            "template": "acrmg_tree_x",
            "transform": {"position": [0.0, 0.0, 0.0], "rotation": _yaw(0), "scale": [1, 1, 1]},
        },
    ]
    got = ir_scenery(ir, tmp_path)  # no scenery files: the buildings come from the IR alone
    assert got["trees"] == []
    assert got["buildings"][0] == [5.0, 900.0, -3.0, 12.0, 6.0, round(a, 5), 7.5]
    assert got["buildings"][1] == [40.0, 901.0, 2.0, round(ex * 1.1, 2), round(ey * 0.9, 2), 0.0, round(top, 2)]


def test_nothing_without_the_builds_scenery(tmp_path):
    assert ir_scenery(_ir(("acrmg_tree_x", (1.0, 2.0, 3.0))), tmp_path) == {
        "trees": [],
        "buildings": [],
        "models": {"meshes": [], "at": []},
    }


def test_a_stage_without_objects_has_no_scenery(tmp_path):
    d = _scenery(tmp_path, [{"x": E0, "y": N0, "height": 12.0, "crown_r": 3.0, "kind": "conifer"}], [])
    assert ir_scenery({**_ir(), "objects": None}, d) == {
        "trees": [],
        "buildings": [],
        "models": {"meshes": [], "at": []},
    }


def test_the_games_models_where_the_ir_places_them(tmp_path):
    from acr_map_generator.export.game_assets import HOUSES
    from acr_map_generator.export.scenery import TREE_MESHES, house_template

    house = next(iter(HOUSES))
    tree = next(iter(TREE_MESHES))
    d = _scenery(tmp_path, [{"x": E0 + 10.0, "y": N0 + 20.0, "height": 12.0, "crown_r": 3.0, "kind": "conifer"}], [])

    def drawn(mesh, x=0.0):
        return {"acr_render": {"mesh": mesh, "transform": {"position": [x, 0.0, 0.0]}}}

    ir = _ir()
    ir["objects"]["templates"] = {
        "acrmg_tree_a": drawn(TREE_MESHES[tree].path),
        "acrmg_decor_a": drawn(TREE_MESHES[tree].path),
        house_template(house): drawn(HOUSES[house].path, 0.5),
        "acrmg_grass_a": drawn("/Game/Foliage/GroundCover/SM_Grass"),
        "acrmg_building": {},
    }
    quarter = {"rotation": _yaw(math.pi / 2), "scale": [2.0, 1.5, 1.0]}
    ir["objects"]["instances"] = [
        {"template": "acrmg_building", "transform": {"position": [9.0, 0.0, 9.0], **quarter}},
        {"template": house_template(house), "transform": {"position": [5.0, 1.0, -3.0], **quarter}},
        {"template": "acrmg_tree_a", "transform": {"position": [10.0, 2.0, -20.0]}},
        {"template": "acrmg_decor_a", "transform": {"position": [90.0, 3.0, -20.0]}},
        {"template": "acrmg_grass_a", "transform": {"position": [1.0, 0.0, 1.0]}},
    ]
    got = ir_scenery(ir, d)["models"]
    assert got["meshes"] == [HOUSES[house].path, TREE_MESHES[tree].path]
    # the mesh's own offset is scaled and turned with it: 0.5 m along x is 1 m to the north (-z)
    assert got["at"] == [
        [0, 5.0, 1.0, -4.0, 1.571, 2.0, 1.5, 1.0, -1, 1],
        [1, 10.0, 2.0, -20.0, 0.0, 1, 1, 1, 0, -1],
        [1, 90.0, 3.0, -20.0, 0.0, 1, 1, 1, -1, -1],
    ]


def test_the_grass_and_stones_go_to_the_view_in_a_file_of_numbers(tmp_path):
    import numpy as np

    from acr_map_generator.builds.scene3d import ir_cover
    from acr_map_generator.export import pebbles
    from acr_map_generator.export.game_assets import STONES
    from acr_map_generator.export.scenery import GROUND_COVER

    def drawn(mesh, **more):
        return {
            "acr_render": {"mesh": mesh, "transform": {"position": [0, 0, 0], "rotation": None, "scale": None}} | more
        }

    grass, stone = next(iter(GROUND_COVER.values())).path, next(iter(STONES.values())).path
    loose = sorted(pebbles.materials())[0]
    templates = {
        "grass": drawn(grass),
        "stone": drawn(stone, material=loose),
        "house": drawn("/Game/SM_House"),
        "plain": {},
    }

    def at(template, x, scale=None):
        return {"template": template, "transform": {"position": [x, 1, 2], "rotation": [0, 0, 0, 1], "scale": scale}}

    instances = [at("grass", 5), at("house", 6), at("stone", 7, [2, 3, 4]), at("plain", 8)]
    file = tmp_path / "viewer" / "cover.f32"
    got = ir_cover({"objects": {"templates": templates, "instances": instances}}, file)
    whole = [0, 0, 0, 0, 0, 0, 1, 1, 1, 1]
    assert got == {
        "file": "cover.f32",
        "meshes": [
            {"mesh": grass, "materials": [None], "at": whole},
            {"mesh": stone, "materials": [loose], "at": whole},
        ],
    }
    assert np.fromfile(file, "<f4").reshape(-1, 11).tolist() == [
        [0, 5, 1, 2, 0, 0, 0, 1, 1, 1, 1],
        [1, 7, 1, 2, 0, 0, 0, 1, 2, 3, 4],
    ]
    assert ir_cover({"objects": None}, file) is None
