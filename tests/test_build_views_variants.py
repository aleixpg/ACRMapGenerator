"""6 · Build with a variant picked (#530): its own Stage IR (variants/<name>/stage.json) in ir_view and the 3D view,
with the full stage's terrain and credits."""

import json
from types import SimpleNamespace

from acr_map_generator.builds import map_views, scene3d


def _gate(d, y=0.0):
    return {"distance": d, "crossing": [d, y, 0.0], "left": [d, y, -3.0], "right": [d, y, 3.0]}


def _ir(name, n=11, step=10.0, heights=None, **more):
    """A Stage IR of n gates step metres apart in UTM 35N, start at the first, finish at the last."""
    heights = heights or [0.0] * n
    gates = [_gate(i * step, heights[i]) for i in range(n)]

    def line(g):
        return {"left": g["left"], "right": g["right"]}

    return {
        "name": name,
        "length_m": (n - 1) * step,
        "total_distance_m": (n - 1) * step,
        "coordinates": {"origin": {"crs": "EPSG:32635", "easting": 500000.0, "northing": 6400000.0}},
        "centreline": [g["crossing"] for g in gates],
        "gates": gates,
        "timing": [
            {"type": "start", "distance": 0.0, "distance_from_start": 0.0, **line(gates[0])},
            {"type": "finish", "distance": (n - 1) * step, "distance_from_start": (n - 1) * step, **line(gates[-1])},
        ],
        **more,
    }


def _stage(tmp_path, monkeypatch, drives=("short",)):
    """The full stage's Stage IR with these variants built beside it; ir_view / ir_scene read it."""
    folder = tmp_path / "x_t"
    folder.mkdir()
    full = _ir(
        "Full",
        n=21,
        collision={"triangles": 2_000_000, "bounds": {"min": [0, 0, -5], "max": [200, 5, 5]}},
        ground_bake={"tiles": {"high": 3, "low": 4}},
        respawn={"median_gate_spacing_m": 10.0},
        validation={"max_grade": 0.05, "steep_gate_steps": [], "start_line": {"grade": 0.01, "width_m": 6.0}},
        variants=[{"name": d, "file": f"variants/{d}/stage.json"} for d in drives],
    )
    (folder / "stage.json").write_text(json.dumps(full), encoding="utf-8")
    (folder / "CREDITS.md").write_text("credits", encoding="utf-8")
    # short: 100 m, a 4 m step up between its 5th and 6th gates (40 %: steep)
    short = _ir(
        "Full (Short)",
        heights=[0, 0, 0, 0, 0, 4, 4, 4, 4, 4, 4],
        variant={"name": "short", "label": "Short", "reverse": False},
        validation={"start_line": {"grade": 0.03, "width_m": 3.5}},
    )
    for d in drives:
        if d == "short":
            (folder / "variants" / d).mkdir(parents=True)
            (folder / "variants" / d / "stage.json").write_text(json.dumps(short), encoding="utf-8")
    st = SimpleNamespace(
        stage_id="x_t",
        area=SimpleNamespace(data_dir=tmp_path / "build"),
        config=SimpleNamespace(planting=SimpleNamespace(trees=[])),
    )
    monkeypatch.setattr(map_views, "load_stage", lambda sid: st)
    monkeypatch.setattr(scene3d, "load_stage", lambda sid: st)
    monkeypatch.setattr(map_views.view_cache, "ir_paths", lambda s: [folder / "stage.json"])
    return folder


def test_a_variants_stage_ir_is_its_own_with_the_full_stages_terrain_and_credits(tmp_path, monkeypatch):
    _stage(tmp_path, monkeypatch)
    v = map_views.ir_view("x_t", None, "short")
    assert v["drive"] == "short" and v["drive_built"] and not v["drive_reverse"]
    s = v["summary"]
    assert (s["name"], s["length_m"], s["gates"]) == ("Full (Short)", 100.0, 11)
    assert s["start_line"] == {"grade": 0.03, "width_m": 3.5}  # its own start line, as the build measured it
    assert v["start_m"] == 0.0  # where the page counts its distances from
    # the level is the full stage's: its terrain, gate spacing and credits
    assert s["collision_triangles"] == 2_000_000 and s["ground_tiles"] == {"high": 3, "low": 4}
    assert s["gate_spacing_m"] == 10.0 and v["credits"]
    assert v["variant"] == "x_t" and v["path"].endswith("stage.json") and "variants" in v["path"]
    # its steep steps from its own gates: none in its stage.json
    assert s["steep_steps"] == 1 and s["max_grade"] == 0.4
    assert [round(x["from"]) for x in v["steep"]] == [30]


def test_the_full_stage_is_as_before(tmp_path, monkeypatch):
    _stage(tmp_path, monkeypatch)
    v = map_views.ir_view("x_t")
    assert "drive" not in v and v["summary"]["name"] == "Full" and v["summary"]["length_m"] == 200.0
    assert v["summary"]["start_line"] == {"grade": 0.01, "width_m": 6.0}


def test_a_variant_not_built_yet_says_so(tmp_path, monkeypatch):
    _stage(tmp_path, monkeypatch, drives=("short", "later"))  # "later" listed, its file not written
    assert map_views.ir_view("x_t", None, "later")["drive_built"] is False
    assert map_views.ir_view("x_t", None, "nope")["drive_built"] is False  # not even listed: added since the build
    assert scene3d.ir_scene("x_t", None, "later") == {"stage_id": "x_t", "exists": False, "drive": "later"}


def test_the_3d_scene_is_kept_until_what_it_is_made_from_changes(tmp_path, monkeypatch):
    folder = _stage(tmp_path, monkeypatch)
    monkeypatch.setattr(scene3d, "_ground_texture", lambda *a: None)
    monkeypatch.setattr(scene3d, "_native_ground", lambda sid, st, head, ir_dir: head)
    by_hand, reads = [], []
    monkeypatch.setattr(scene3d, "planted", lambda st: list(by_hand))
    read = scene3d._read_scene
    monkeypatch.setattr(scene3d, "_read_scene", lambda *a: reads.append(1) or read(*a))

    def ask(drive=None):
        """The scene, and whether it was read from the Stage IR for it."""
        n = len(reads)
        return scene3d.ir_scene("x_t", None, drive), len(reads) > n

    full, fresh = ask()
    assert fresh and full["length_m"] == 200.0 and full["level_gates"] is None and full["drive"] is None
    assert ask() == (full, False)
    short, fresh = ask("short")  # beside the full stage's, not in its place
    assert fresh and short["length_m"] == 100.0 and len(short["level_gates"]) == 21 and short["steep"] == [40.0]
    assert ask("short") == (short, False) and ask() == (full, False)

    v = folder / "variants" / "short" / "stage.json"
    v.write_text(json.dumps(json.loads(v.read_text(encoding="utf-8")) | {"name": "New"}), encoding="utf-8")
    assert ask("short")[0]["name"] == "New" and not ask()[1]  # the variant's alone
    trees = tmp_path / "build" / "scenery" / "trees.json"
    trees.parent.mkdir()
    trees.write_text('{"trees": []}', encoding="utf-8")
    assert ask()[1] and not ask()[1]
    by_hand.append({"x": 1.0, "y": 2.0, "height": 5.0, "crown_r": 1.0, "kind": "conifer", "planted": True})
    assert ask()[1] and not ask()[1]
    monkeypatch.setattr(scene3d, "SCENE_CODE", ("builds/scene3d.py",))
    assert ask()[1] and not ask()[1]
    kept = tmp_path / "build" / "viewer" / "x_t_scene.json"
    for broken in ("", "[]", "{}", '{"code": 1'):
        kept.write_text(broken, encoding="utf-8")
        assert ask() == (full, True)

    def full_disk(path, text):
        raise OSError("no space left")

    kept.unlink()
    with monkeypatch.context() as m:
        m.setattr("acr_map_generator.core.files.write_atomic", full_disk)
        assert ask() == (full, True)  # not kept, but shown
    assert ask() == (full, True) and ask() == (full, False)

    def no_room(ir, file):
        raise OSError("no space left")

    kept.unlink()
    with monkeypatch.context() as m:
        m.setattr(scene3d, "ir_cover", no_room)
        assert ask() == ask() == (full, True)  # without its grass, and not kept so
    assert ask() == (full, True) and ask() == (full, False)
    v.unlink()
    assert ask("short")[0] == {"stage_id": "x_t", "exists": False, "drive": "short"}


def test_a_variants_bridges_are_the_full_stages_on_its_road():
    full = {"structures": [{"from_m": 50.0, "to_m": 70.0, "depth_m": 4.0}, {"from_m": 300.0, "to_m": 320.0}]}
    fwd = {"variant": {"road_m": [40.0, 140.0], "reverse": False}, "total_distance_m": 100.0}
    assert map_views.drive_structures(full, fwd) == [{"from_m": 10.0, "to_m": 30.0, "depth_m": 4.0}]
    # driven the other way: from the far end, its ends swapped; a span past its end is cut there
    back = {"variant": {"road_m": [65.0, 0.0], "reverse": True}, "total_distance_m": 65.0}
    assert map_views.drive_structures(full, back) == [{"from_m": 0.0, "to_m": 15.0, "depth_m": 4.0}]
    assert map_views.drive_structures(full, {"total_distance_m": 10.0}) == []


def test_the_steep_steps_of_a_variants_gates():
    gates = [_gate(0), _gate(10), _gate(20, 3), _gate(30, 3)]
    steep, most = map_views.drive_steep(gates)
    assert steep == [{"distance": 10.0, "grade": 0.3}] and most == 0.3
    assert map_views.drive_steep(gates[:1]) == ([], None)
