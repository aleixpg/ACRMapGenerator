"""[scenery]: trees and buildings found in a point cloud's grids, and the rules they are placed by (offline)."""

from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.core.stage import SceneryConfig
from acr_map_generator.export import scenery as ex
from acr_map_generator.process import scenery as sc

RES = 0.5


def _canvas(n=120):
    """A flat field (ground at 100 m) with one round tree (8 m, crown 3 m) and one flat-roofed building (6 m, 10 x 6
    m), as the grids a tile's points make: highest return, ground sum, counts."""
    yy, xx = np.mgrid[0:n, 0:n] * RES
    ground = np.full((n, n), 100.0, np.float32)
    top = ground.copy()
    cnt = np.zeros((5, n, n), np.uint16)
    cnt[0] = 10
    cnt[1] = 4
    r = np.hypot(xx - 15, yy - 15)
    crown = r < 3
    top[crown] = 100 + 8 - 1.5 * r[crown] ** 2 / 9  # dome: 8 m at the trunk
    cnt[3][crown] = 6
    bld = (np.abs(xx - 40) < 5) & (np.abs(yy - 40) < 3)
    top[bld] = 106.0
    cnt[4][bld] = 6
    cnt[1][bld] = 0
    gsum = ground * cnt[1]
    return top, gsum.astype(np.float32), cnt


def test_detect_tile_finds_the_tree_and_the_building():
    top, gsum, cnt = _canvas()
    found, masks = sc.detect_tile(top, gsum, cnt, RES)
    assert len(found["trees"]) == 1
    r, c, h, cr, kind, gz = found["trees"][0]
    assert abs(r * RES - 15) <= 1 and abs(c * RES - 15) <= 1
    assert 7 <= h <= 8.1 and 1.5 <= cr <= 4 and gz == pytest.approx(100, abs=0.2)
    assert len(found["buildings"]) == 1
    (rr, cc), bh, bg = found["buildings"][0]
    assert len(rr) * RES * RES == pytest.approx(60, rel=0.25)
    assert bh == pytest.approx(6, abs=0.3)


def test_building_without_its_class_found_by_its_flat_roof():
    top, gsum, cnt = _canvas()
    cnt[4] = 0  # a point cloud without building points (class 6)
    cnt[2][(top > 105.9) & (cnt[3] == 0)] = 1  # ... some low vegetation on the roof (a few points)
    found, _ = sc.detect_tile(top, gsum, cnt, RES)
    assert len(found["buildings"]) == 1


def test_rectangles_split_an_l_shaped_footprint():
    yy, xx = np.mgrid[0:40, 0:40] * RES
    m = ((xx < 20) & (yy < 4)) | ((xx < 4) & (yy < 20))
    pts = np.column_stack([xx[m], yy[m]]) + RES / 2
    rects = sc.rectangles(pts, RES)
    assert len(rects) >= 2
    assert sum(L * W for _, L, W, _ in rects) < 1.4 * m.sum() * RES * RES


def _road(n=401, hw=3.0):
    x = np.linspace(0, 400, n)
    cl = np.column_stack([x, np.zeros(n), np.zeros(n)])
    return cl, (np.full(n, hw), np.full(n, hw))


def test_edge_distance_both_sides():
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    d, along = edge(np.array([[100.0, 5.0], [200.0, -10.0], [50.0, 1.0]]), with_along=True)
    assert d == pytest.approx([2.0, 7.0, -2.0], abs=0.02)
    assert along == pytest.approx([100, 200, 50], abs=0.3)
    d2, along2, side = edge(np.array([[100.0, 5.0], [200.0, -10.0], [50.0, 1.0]]), with_along=True, with_side=True)
    assert side.tolist() == [1.0, -1.0, 1.0] and (d2 == d).all() and (along2 == along).all()  # the step's: +1 left
    assert ex.EdgeDistance(cl, 3.0)(np.array([[100.0, 5.0]])) == pytest.approx([2.0], abs=0.02)  # one width for both


@pytest.mark.parametrize("y", [3.4, 4.0, 5.0, 6.0, 9.0, -5.0])
def test_a_tree_never_closer_than_the_clearance(y):
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    need = 0.30 + ex.SAFETY
    fit = ex.fit_tree(edge, (100.0, y), 3.5, 4.1, 1.0, 0.3, need)
    if fit is None:
        return  # too close to be drawn smaller than MIN_SHRINK: left out
    s, yaw = fit
    ring = ex._box_ring(np.array([100.0, y]), 3.5 * s, 4.1 * s, yaw, 0.05)
    assert edge(ring).min() >= 0.30
    assert s >= ex.MIN_SHRINK


def test_a_building_loses_the_strip_facing_the_road():
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    b = {"x": 100.0, "y": 7.0, "length": 12.0, "width": 8.0, "angle": 0.0, "height": 6.0, "ground": 0.0}
    got = ex.fit_building(edge, b, 0.30 + ex.SAFETY)
    assert got is not None and got["width"] < 8.0
    ring = ex._box_ring(np.array([got["x"], got["y"]]), got["length"] / 2, got["width"] / 2, got["angle"], 0.05)
    assert edge(ring).min() >= 0.30
    on_road = {**b, "y": 3.0}
    assert ex.fit_building(edge, on_road, 0.35) is None


def test_a_long_building_split_into_equal_pieces_that_tile_it():
    a = 0.7
    b = {"x": 10.0, "y": 20.0, "length": 141.0, "width": 33.0, "angle": a, "height": 19.0, "ground": 5.0}
    assert ex.split_building({**b, "length": 30.0}) == [{**b, "length": 30.0}]
    got = ex.split_building(b)
    assert len(got) == 4 and all(p["length"] == pytest.approx(35.25) and p["width"] == 33.0 for p in got)
    assert all(np.hypot(p["length"], p["width"]) < 80 for p in got)
    u = np.array([np.cos(a), np.sin(a)])
    along = sorted(float((np.array([p["x"], p["y"]]) - [10.0, 20.0]) @ u) for p in got)
    assert along == pytest.approx([-52.875, -17.625, 17.625, 52.875])
    assert all(p["height"] == 19.0 and p["angle"] == a for p in got)


def _stage(**cfg):
    return SimpleNamespace(
        config=SimpleNamespace(scenery=SceneryConfig(enabled=True, **cfg), location=SimpleNamespace(country="ES"))
    )


def test_place_keeps_max_distance_and_clearance():
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    trees = [
        {"x": 100.0 + 10 * i, "y": y, "ground": 0.0, "height": 9.0, "crown_r": 3.0, "kind": "conifer"}
        for i, y in enumerate([3.2, 5.0, 8.0, 20.0, 28.0, 80.0, -12.0])
    ]
    blds = [
        {"x": 250.0, "y": 9.0, "length": 10.0, "width": 6.0, "angle": 0.1, "height": 6.0, "ground": 0.0},
        {"x": 300.0, "y": 90.0, "length": 10.0, "width": 6.0, "angle": 0.0, "height": 6.0, "ground": 0.0},
    ]
    out = ex.place(_stage(max_distance_m=30), trees, blds, edge, (0, 400))
    assert out["left_out"]["too far"] == 2  # the tree 80 m out, the building 90 m out
    for t in out["trees"]:
        _, _, hx, hy = ex.MESHES[t["mesh"]]
        ring = ex._box_ring(np.array([t["x"], t["y"]]), hx * t["scale"], hy * t["scale"], t["yaw"], 0.05)
        assert edge(ring).min() >= 0.30
        assert t["mesh"] in ex.PALETTES["mediterranean"]["conifer"]
    assert len(out["buildings"]) == 1
    wide = ex.place(_stage(max_distance_m=100), trees, blds, edge, (0, 400))
    assert len(wide["trees"]) > len(out["trees"]) and len(wide["buildings"]) == 2
    none = ex.place(_stage(max_distance_m=30, trees=False, buildings=False), trees, blds, edge, (0, 400))
    assert not none["trees"] and not none["buildings"]


def test_clearance_under_30_cm_is_refused():
    with pytest.raises(ValueError):
        SceneryConfig(clearance_m=0.29)
    assert SceneryConfig(clearance_m=0.3).clearance_m == 0.3


def test_every_palette_mesh_is_known():
    for kinds in ex.PALETTES.values():
        for names in kinds.values():
            assert names and set(names) <= set(ex.TREE_MESHES)


def test_merge_objects():
    a = {"sources": {"producer": "a"}, "corridor_m": None, "instances_total": 1, "instances_in_corridor": 1,
         "render": {"file": "render/objects.glb", "materials": None, "prototypes": 1, "triangles": 10},
         "templates": {"x": {}}, "instances": [{"id": "1"}], "runs": []}  # fmt: skip
    b = {**a, "sources": {"producer": "b"}, "templates": {"y": {}}, "instances": [{"id": "2"}], "corridor_m": 60}
    m = ex.merge(a, b)
    assert m["instances_total"] == 2 and set(m["templates"]) == {"x", "y"} and m["render"]["prototypes"] == 2
    assert ex.merge(None, b) is b and ex.merge(a, None) is a


def test_a_game_house_fits_inside_its_footprint():
    rng = np.random.default_rng(1)
    for L, W, H in [(15.0, 10.0, 9.0), (8.0, 4.0, 5.0), (30.0, 12.0, 10.0), (6.0, 6.0, 4.0)]:
        h = ex.pick_house("mediterranean", L, W, H, rng)
        assert h is not None
        _, mx, my, *_ = ex.HOUSES[h["name"]]
        a, b = (my, mx) if h["across"] else (mx, my)
        assert a * h["sx"] <= L + 1e-6 and b * h["sy"] <= W + 1e-6  # never wider than the footprint: clearance holds
        assert ex.HOUSE_SCALE[0] <= h["sh"] <= ex.HOUSE_SCALE[1]
    assert ex.pick_house("mediterranean", 120.0, 3.0, 5.0, rng) is None  # nothing like it: a box


def test_ground_cover_masks():
    top, gsum, cnt = _canvas()
    yy, xx = np.mgrid[0:120, 0:120] * RES
    field = (xx > 5) & (xx < 30) & (yy > 45) & (yy < 55)  # grass: low vegetation points at ground level
    cnt[2][field] = 2
    bush = np.hypot(xx - 50, yy - 15) < 1.5  # a bush 1.5 m high
    top[bush] = 101.5
    cnt[3][bush] = 3
    # a bare rock wall: ground rising 1.5 m per 0.5 m cell (72 degrees) over 6 x 4 m
    rock = (xx > 50) & (xx < 56) & (yy > 50) & (yy < 54)
    gz = np.where(rock, 100 + (xx - 50) * 3, 100.0).astype(np.float32)
    top[rock] = gz[rock]
    gsum = (gz * cnt[1]).astype(np.float32)
    _, m = sc.detect_tile(top, gsum, cnt, RES)
    assert m["grass"][field].mean() > 0.8 and not m["grass"][bush].any()
    assert m["shrub"][bush].mean() > 0.5
    assert m["rock"][rock].mean() > 0.4 and not m["rock"][field].any()
    assert m["open"].any() and not (m["open"] & m["grass"]).any()  # the verge's open ground: grass sampled once


def test_ground_cover_placed_clear_of_the_road():
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    rng = np.random.default_rng(2)
    pts = [[float(x), float(y), 0.0, 0.2] for x, y in zip(rng.uniform(10, 390, 4000), rng.uniform(-20, 20, 4000))]
    shrubs = [[100.0, 3.6, 0.0, 1.5], [120.0, 8.0, 0.0, 2.0]]
    out = ex.place_cover(_stage(max_distance_m=30), {"grass": pts, "shrub": shrubs, "stone": []}, edge, (0, 400))
    assert out["grass"] and len(out["grass"]) <= ex.MAX_GRASS
    for g in out["grass"]:
        _, hx, hy, _, _ = ex.GROUND_COVER[g["mesh"]]
        ring = ex._box_ring(np.array([g["x"], g["y"]]), hx * g["scale"], hy * g["scale"], g["yaw"], 0.05)
        assert edge(ring).min() >= 0.30 - 0.03  # sampled at 0.5 m for the check, 0.05 here
        assert edge(np.array([[g["x"], g["y"]]]))[0] <= 12.0
    assert all(g["mesh"] in dict(ex.GRASS_MIX["mediterranean"]) for g in out["grass"])
    off = ex.place_cover(_stage(max_distance_m=30, ground_cover=False), {"grass": pts}, edge, (0, 400))
    assert not off["grass"]
    # grass_density: fewer of the same samples, the dense all that fit
    n = {d: len(ex.place_cover(_stage(max_distance_m=30, grass_density=d), {"grass": pts}, edge, (0, 400))["grass"])
         for d in ("sparse", "normal", "dense")}  # fmt: skip
    assert n["sparse"] < n["normal"] < n["dense"] and n["normal"] == len(out["grass"])
    assert 0.3 < n["normal"] / n["dense"] < 0.6


def test_mod_bytes_estimate():
    n = {"trees": {"AleppoPine01": 10}, "houses": {}, "ground_cover": {"WildGrass01": 100}}
    est = ex.mod_bytes(n)
    assert est["trees"] == 10 * 5164 * ex.BYTES_PER_TRIANGLE and est["houses"] == 0
    assert (
        est["ground_cover"] == 100 * 110 * ex.BYTES_PER_TRIANGLE and est["total"] == est["trees"] + est["ground_cover"]
    )
    assert 0.8e6 < est["trees"] / 10 < 1.4e6  # about 1.1 MB a pine in the visuals, as the builder reports
    inst = [{"template": ex.tree_template("AleppoPine01")}] * 10 + [
        {"template": ex.decor_template("WildGrass01")}
    ] * 100
    assert ex.mod_bytes_of(inst + [{"template": "acrmg_guardrail"}]) == est
    assert ex.mod_bytes_of([{"template": "acrmg_guardrail"}]) is None
    assert all(n in ex.MESH_TRIS for n in ex.TREE_MESHES)  # every tree's size is known
    # placed by reference: a component's matrix per instance, whatever the mesh
    ref = ex.mod_bytes(n, by_ref=True)
    assert ref == {"trees": 10 * ex.BYTES_PER_INSTANCE, "houses": 0, "ground_cover": 100 * ex.BYTES_PER_INSTANCE,
                   "total": 110 * ex.BYTES_PER_INSTANCE}  # fmt: skip
    assert ex.mod_bytes_of(inst, by_ref=True) == ref


def test_by_reference_read_from_the_builder_config(tmp_path):
    f = tmp_path / "visuals.toml"
    text = [
        "[textured]",
        'road = "C:\\x"  # not strict TOML',
        "[objects]",
        "decor = true",
        "game_mesh_by_reference = true  # on",
        "[vista]",
        "game_mesh_by_reference = false",
    ]
    f.write_text("\n".join(text), encoding="utf-8")
    assert ex.by_reference(f)
    f.write_text("[objects]\ngame_mesh_by_reference = false\n", encoding="utf-8")
    assert not ex.by_reference(f)
    f.write_text("[other]\ngame_mesh_by_reference = true\n", encoding="utf-8")  # only [objects]' counts
    assert not ex.by_reference(f) and not ex.by_reference(tmp_path / "missing.toml")
    assert ex.by_reference(ex.BUILDER_VISUALS)  # the builder's default: on


def test_caps_by_reference():
    copied, ref = ex.caps(False), ex.caps(True)
    assert copied == {"trees": ex.MAX_TREES, "grass": ex.MAX_GRASS, "shrub": ex.MAX_SHRUBS, "stone": ex.MAX_STONES}
    assert all(ref[k] > copied[k] for k in copied)
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    rng = np.random.default_rng(3)
    pts = [[float(x), float(y), 0.0, 0.2] for x, y in zip(rng.uniform(10, 390, 30000), rng.uniform(-20, 20, 30000))]
    st = _stage(max_distance_m=30, grass_density="dense")
    few = ex.place_cover(st, {"grass": pts}, edge, (0, 400))
    many = ex.place_cover(st, {"grass": pts}, edge, (0, 400), by_ref=True)
    assert len(few["grass"]) == ex.MAX_GRASS and few["left_out"]["over the limit"] > 0
    assert len(many["grass"]) > ex.MAX_GRASS and many["left_out"]["over the limit"] == 0


@pytest.mark.parametrize("classes", [(2, 3, 4, 5, 6), ()])
def test_the_last_builds_check_is_information(tmp_path, monkeypatch, classes):
    import json

    info = SimpleNamespace(id="pc", title="PC", density=20.0, classes=classes)

    def select(kind, area):
        if kind == "pointcloud":
            return SimpleNamespace(info=info)
        raise LookupError(kind)

    monkeypatch.setattr(sc, "registry", SimpleNamespace(select=select))
    idx = tmp_path / "index.json"
    monkeypatch.setattr(sc, "_scenery_index", lambda stage: idx)
    stage = SimpleNamespace(area=None)
    idx.write_text(json.dumps({"check": {"points": 5000, "trees": False, "buildings": True,
                                         "notes": ["no vegetation points here: no trees"]}}))  # fmt: skip
    out = sc.data_support(stage)
    assert out["ok"] and any(n.startswith("last build: no vegetation") for n in out["notes"])
    assert out["trees"] is bool(classes)  # stated classes: the box stays on; unstated: the points decide
    idx.write_text(json.dumps({"check": {"points": 0, "trees": False, "buildings": False, "notes": []}}))
    assert sc.data_support(stage)["trees"] and sc.data_support(stage)["ok"]  # nothing read: no lock either way


def test_key_points_are_ground_and_overlap_is_not_off_the_ground():
    """The ICGC's class 8 (model key points) is ground; 12 (overlap) and its own 75-77 are counted neither as ground
    nor as off it, so they do not thin the vegetation's share of what is off the ground."""
    acc = sc._Acc(0, 0, 1.0)
    cls = np.array([2, 8, 8, 5, 5, 12, 12, 12, 75, 1], np.uint8)
    z = np.array([100, 101, 101, 112, 110, 111, 100, 105, 108, 103], float)
    x, y = np.full(len(cls), 0.5), np.full(len(cls), sc.TILE - 0.5)  # all in the first cell
    acc.add(x, y, z, cls)
    every, ground, low, trees, bld = (int(acc.cnt[j, 0, 0]) for j in range(5))
    assert (every, ground, trees) == (6, 3, 2)  # 2, 8, 8, 5, 5, 1
    assert acc.gsum[0, 0] / ground == pytest.approx((100 + 101 + 101) / 3)
    assert acc.top[0, 0] == 112  # the surface: every return
