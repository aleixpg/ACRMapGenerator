"""Procedural roadside (export/roadside.py) and the verge profile it gives the terrain mesh, on synthetic terrain."""

import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.core.raster import Raster
from acr_map_generator.core.stage import RoadsideConfig
from acr_map_generator.export import roadside as rs
from acr_map_generator.export.gltf import write_glb_meshes
from acr_map_generator.export.terrain_mesh import (
    VERGE_MID,
    ZONES_LIGHT,
    Frame,
    VergeProfile,
    build_tiles,
    verge_height,
)

OX, OY, HW, Z0 = 500_000.0, 4_500_000.0, 3.0, 100.0


class Terrain:
    """A straight road running east along N = OY at height Z0: on its left (north) the ground rises 1:1 from the edge
    (a cut), on its right (south) it falls 1:1 (a fill); `cliff` makes the left cut a 70 degree face 1.5 m out."""

    def __init__(self, cliff: bool = False):
        self.cliff = cliff

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        d = n - OY
        left = np.maximum(0.0, d - HW)
        if self.cliff:
            left = np.where(d - HW > 1.5, 0.4 + (d - HW - 1.5) * np.tan(np.radians(70)), left * 0.4 / 1.5)
        right = -np.maximum(0.0, -d - HW)
        return Z0 + np.where(d >= 0, left, right) + 0 * e


def road(length: float = 400.0):
    x = np.arange(0.0, length + 1e-9, 2.0)
    cl = np.column_stack([OX + x, np.full(len(x), OY), np.full(len(x), Z0)])
    return cl, np.full(len(x), HW), np.zeros(len(x))


def test_clean_closes_gaps_and_drops_short_runs():
    m = np.zeros(40, bool)
    m[2:10] = True  # 16 m
    m[12:20] = True  # gap of 2 samples (4 m) before it
    m[30:32] = True  # 4 m alone
    out = rs.clean(m, 2.0, close_m=6.0, min_m=10.0)
    assert out[2:20].all() and not out[30:32].any()


def test_cut_gets_a_ditch_fill_a_guardrail():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t")
    assert (plan.ditch_depth["left"] > 0).mean() > 0.95 and not (plan.ditch_depth["right"] > 0).any()
    assert plan.guardrail["right"].mean() > 0.95 and not plan.guardrail["left"].any()
    k = plan.ditch_depth["left"] > 0
    d = plan.ditch_depth["left"][k]
    # the cut rises 3.5 m over 2-5 m out: a bigger ditch than the base 0.12 m (x 1.3), wandering by <= 12 %
    big = 0.12 * 1.3
    assert big * 0.87 <= d.min() and d.max() <= big * 1.13 and d.std() > 0.002
    om = plan.ditch_om["left"][k]
    reach = rs.DITCH_OM * np.sqrt(d / rs.DITCH_REF_DEPTH)  # deeper: the bottom further out (gentle sides)
    assert (np.abs(om - reach) <= rs.OM_VARIATION + 1e-9).all() and om.std() > 0.005  # the bottom wanders too
    assert (np.arctan(d / om) < np.radians(12)).all()  # a shallow trough: its mean side slope under 12 degrees
    assert set(plan.ditch_finish["left"][k]) == {"concrete"} and set(plan.ditch_finish["right"]) == {None}
    w = plan.ditch_w["left"][k]  # faded in and out at the ends of the run, whole in between
    assert w[0] < 0.5 and w[-1] < 0.5 and np.allclose(w[10:-10], 1.0)
    left, right = plan.verge_mid()
    assert (left.dz[k] <= -0.1).all() and np.allclose(left.w[k], w)
    assert np.allclose(right.dz, rs.SHOULDER_DZ) and np.allclose(right.w, 1.0)
    # the same stage gives the same result
    again = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t")
    assert np.array_equal(again.ditch_depth["left"], plan.ditch_depth["left"])


class LowCut(Terrain):
    """The left cut rises only 0.7 m within 5 m of the edge (then levels off)."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        d = n - OY
        return np.where(d >= 0, Z0 + np.minimum(np.maximum(0.0, d - HW), 0.7), super().sample(e, n))


def test_ditch_size_follows_the_terrain():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    low = rs.plan_roadside(LowCut(), cl, hw, cf, cfg, seed="t")
    high = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t")
    k = (low.ditch_depth["left"] > 0) & (high.ditch_depth["left"] > 0)
    assert k.sum() > 100
    assert (low.ditch_depth["left"][k] < high.ditch_depth["left"][k]).all()  # a lower cut, a smaller ditch
    assert (low.ditch_om["left"][k] <= high.ditch_om["left"][k] + 1e-9).mean() > 0.9  # ... and narrower
    # a steep road: more water, a bigger ditch
    steep = cl.copy()
    steep[:, 2] += 0.08 * (steep[:, 0] - OX)

    class Tilted(Terrain):
        def sample(self, e, n):
            return super().sample(e, n) + 0.08 * (np.asarray(e, float) - OX)

    up = rs.plan_roadside(Tilted(), steep, hw, cf, cfg, seed="t")
    k = (up.ditch_depth["left"] > 0) & (high.ditch_depth["left"] > 0)
    assert (up.ditch_depth["left"][k] > high.ditch_depth["left"][k] * 1.05).mean() > 0.9


def test_a_placed_ditch_keeps_its_own_depth_and_lining():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True, ditch_finish="gravel")
    runs = [
        {"kind": "ditch", "side": "left", "from_m": 20.0, "to_m": 150.0, "depth_m": 0.3, "finish": "concrete"},
        {"kind": "ditch", "side": "left", "from_m": 200.0, "to_m": 380.0},  # sized by the terrain, the stage's lining
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=runs)
    a, b = (plan.s >= 20) & (plan.s <= 150), (plan.s >= 200) & (plan.s <= 380)
    assert np.allclose(plan.ditch_depth["left"][a], 0.3)
    assert (plan.ditch_om["left"][a] > rs.DITCH_OM).all()  # deeper: wider
    assert set(plan.ditch_finish["left"][a]) == {"concrete"} and set(plan.ditch_finish["left"][b]) == {"gravel"}
    assert not np.isclose(plan.ditch_depth["left"][b], 0.3).any()
    left, right = plan.verge_look()
    assert set(left[a]) == {"ditch_concrete"} and set(left[b]) == {"ditch_gravel"}
    assert set(left[~(a | b)]) == {None} and set(right) == {None}
    assert {r.get("finish") for r in plan.runs if r["kind"] == "ditch"} == {"concrete", "gravel"}


def test_kinds_can_be_turned_off():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True, ditches=False, guardrails=False, walls=False)
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg).runs == []


def test_steep_cut_gets_a_wall():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, RoadsideConfig(enabled=True))
    h = plan.wall_height["left"]
    assert (h > 0).mean() > 0.95 and rs.WALL_HEIGHT[0] <= h[h > 0].min() and h.max() <= rs.WALL_HEIGHT[1]
    gentle = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    assert not (gentle.wall_height["left"] > 0).any()  # a 45 degree cut is under the 50 degree default


def test_side_road_leaves_a_gap():
    cl, hw, cf = road()
    side = np.array([[OX + 200.0, OY], [OX + 200.0, OY - 60.0]])  # leaves to the right at 200 m
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), side_roads=[side])
    g = plan.guardrail["right"]
    assert not g[(plan.s > 195) & (plan.s < 205)].any()
    assert g[plan.s < 180].all() and g[plan.s > 220].all()
    assert (plan.ditch_depth["left"][(plan.s > 195) & (plan.s < 205)] > 0).all()  # the other side is unaffected


def test_bridge_has_guardrails_on_both_sides():
    cl, hw, cf = road()
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=[{"from_m": 100.0, "to_m": 130.0}]
    )
    on = (plan.s >= 100 - rs.GUARD_BRIDGE_EXTEND) & (plan.s <= 130 + rs.GUARD_BRIDGE_EXTEND)
    assert plan.guardrail["left"][on].all() and not plan.guardrail["left"][plan.s < 80].any()
    assert not (plan.ditch_depth["left"][(plan.s >= 100) & (plan.s <= 130)] > 0).any()


class HalfFill(Terrain):
    """The fill on the right only for the first 200 m, level ground beyond."""

    def sample(self, e, n):
        z = super().sample(e, n)
        return np.where((np.asarray(e) > OX + 200) & (np.asarray(n) < OY), Z0, z)


def test_guardrail_shoulder_fades_out_beyond_the_run():
    cl, hw, cf = road()
    plan = rs.plan_roadside(HalfFill(), cl, hw, cf, RoadsideConfig(enabled=True))
    right = plan.verge_mid()[1]
    g = plan.guardrail["right"]
    end = plan.s[g].max()
    beyond = (plan.s > end) & (right.w > 0)
    assert 190 < end < 215 and beyond.any() and plan.s[beyond].max() <= end + rs.SHOULDER_TAPER
    assert (np.diff(right.w[beyond]) < 0).all() and np.allclose(right.dz[beyond], rs.SHOULDER_DZ)
    assert (right.w[plan.s > end + rs.SHOULDER_TAPER] == 0).all()


def _qrot(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


@pytest.mark.parametrize("cliff", [False, True])
def test_objects_face_the_road_and_stay_off_it(cliff):
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(cliff), cl, hw, cf, RoadsideConfig(enabled=True))
    obj, meshes, lines = rs.build_objects(plan, Terrain(cliff), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert set(obj["templates"]) == set(meshes) and obj["instances_total"] == len(obj["instances"])
    for inst in obj["instances"]:
        t = inst["transform"]
        shape = obj["templates"][inst["template"]]["bodies"][0]["shapes"][0]
        sc = np.array(t["scale"] or [1.0, 1.0, 1.0])
        centre = np.array(t["position"]) + _qrot(t["rotation"], np.array(shape["transform"]["position"]) * sc)
        z_axis = _qrot(t["rotation"], np.array([0.0, 0.0, 1.0]))
        y_axis = _qrot(t["rotation"], np.array([0.0, 1.0, 0.0]))
        assert y_axis[1] > 0.99  # upright
        # IR z is south: the road is at z = 0; +z of the piece points away from it
        assert np.sign(z_axis[2]) == np.sign(centre[2]) != 0
        face = abs(centre[2]) - shape["dimensions"]["length"] * sc[2] / 2
        assert face > HW + 0.25
    kinds = {(r["kind"], r["side"]) for r in obj["runs"]}
    assert ("guardrail", "right") in kinds and (("wall", "left") in kinds) == cliff


def test_guardrail_ends_slope_into_the_ground():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    g = [i for i in obj["instances"] if i["template"] == rs.GUARD_TEMPLATE]
    x = np.array([i["transform"]["position"][0] for i in g])
    y = np.array([i["transform"]["position"][1] for i in g])  # IR y: up
    level = Z0 + rs.SHOULDER_DZ
    lo, hi = x.min(), x.max()
    mid = (x > lo + rs.GUARD_RAMP + 1) & (x < hi - rs.GUARD_RAMP - 1)
    assert np.allclose(y[mid], level, atol=1e-3)
    # each end: the outermost piece starts (or ends) GUARD_RAMP_DROP down; the ramp's pieces descend towards it
    for end in (lo, hi):
        near = np.abs(x - end) < rs.GUARD_RAMP + 0.5
        assert y[near].min() < level - 0.3 and y[near].max() <= level + 1e-3
    run = obj["runs"][[r["kind"] for r in obj["runs"]].index("guardrail")]
    assert run["from_m"] < 1 and run["to_m"] > 399
    tpl = obj["templates"][rs.GUARD_TEMPLATE]
    assert tpl["acr_render"]["mesh"].endswith("SM_MetalGuardrailASimpleCenter")
    assert tpl["acr_render"]["transform"]["rotation"] == [0.0, 1.0, 0.0, 0.0]  # half round about y: no mirror


def test_pieces_follow_a_bend():
    a = np.linspace(0, np.pi, 200)
    xy = np.column_stack([10 * np.cos(a), 10 * np.sin(a)])  # radius 10 m, points ~0.16 m apart
    p = rs.pieces(xy, 4.0)
    assert p[0][0] == 0 and p[-1][1] == len(xy) - 1
    for i, j in p:
        c = xy[j] - xy[i]
        mid = xy[i + 1 : j] - xy[i]
        if len(mid):
            assert (np.abs(mid[:, 0] * c[1] - mid[:, 1] * c[0]) / np.hypot(*c)).max() <= rs.MAX_SAG + 1e-9
    assert max(np.hypot(*(xy[j] - xy[i])) for i, j in p) < 2.0  # sag 4 cm at R 10 m: pieces under 1.8 m


def test_quaternion_matches_axes():
    x = np.array([0.6, 0.0, 0.8])
    y = np.array([0.0, 1.0, 0.0])
    z = np.cross(x, y)
    q = rs._quat(np.column_stack([x, y, z]))
    for axis, want in ((np.eye(3)[0], x), (np.eye(3)[1], y), (np.eye(3)[2], z)):
        assert np.allclose(_qrot(q, axis), want, atol=1e-9)


def test_verge_height_profiles():
    ze, zt = 100.0, 101.5  # the terrain 1.5 m above the edge at the verge's outer row
    straight = ze + VERGE_MID / 1.5 * (zt - ze)
    assert verge_height(VERGE_MID, ze, zt, np.nan) == pytest.approx(straight)
    assert verge_height(VERGE_MID, ze, zt, -0.35) == pytest.approx(ze - 0.35)  # ditch bottom
    assert verge_height(VERGE_MID, ze, 98.0, -0.35) == pytest.approx(ze + VERGE_MID / 1.5 * -2.0)  # deeper real ground
    assert verge_height(VERGE_MID, ze, 98.0, -0.03) == pytest.approx(ze - 0.03)  # shoulder: exactly
    assert verge_height(0.3, ze, zt, -0.03) == pytest.approx(ze - 0.015)  # shoulder: straight lines
    # the ditch leaves the edge gently (cosine): a quarter of the depth a third of the way to the bottom, not a third
    assert verge_height(VERGE_MID / 3, ze, zt, -0.35) == pytest.approx(ze - 0.35 * 0.25)
    assert verge_height(VERGE_MID / 2, ze, zt, -0.35) == pytest.approx(ze - 0.175)
    assert verge_height(1.5, ze, zt, -0.35) == pytest.approx(zt)
    # the bottom where the profile puts it
    assert verge_height(0.8, ze, zt, -0.35, om=0.8) == pytest.approx(ze - 0.35)
    assert verge_height(0.8, ze, zt, -0.35, om=0.8) < verge_height(0.8, ze, zt, -0.35)
    # w fades the profile into the straight line edge -> terrain
    line = ze + VERGE_MID / 1.5 * (zt - ze)
    assert verge_height(VERGE_MID, ze, zt, -0.35, w=0.0) == pytest.approx(line)
    assert verge_height(VERGE_MID, ze, zt, -0.35, w=0.5) == pytest.approx((line + ze - 0.35) / 2)


@pytest.fixture(scope="module")
def dtm(tmp_path_factory) -> Raster:
    path = tmp_path_factory.mktemp("dtm") / "dtm.tif"
    w, h, res = 600, 200, 0.5
    cols, rows = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
    e, n = OX - 50 + cols * res, OY + 50 - rows * res
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=w,
        height=h,
        count=1,
        dtype="float32",
        crs="EPSG:25831",
        transform=from_origin(OX - 50, OY + 50, res, res),
    ) as dst:
        dst.write(Terrain().sample(e, n).astype("float32"), 1)
    return Raster(path)


def test_mesh_has_the_ditch_and_the_shoulder(dtm):
    frame = Frame(OX, OY)
    x = np.arange(0.0, 200.0, 2.0)
    centre = np.column_stack([x, np.zeros(len(x))])  # stage frame: X east, Y south
    n = len(x)
    one, om = np.ones(n), np.full(n, VERGE_MID)
    left, right = VergeProfile(np.full(n, -0.35), om, one), VergeProfile(np.full(n, rs.SHOULDER_DZ), om, one)
    tiles = build_tiles(
        dtm,
        frame,
        centre,
        HW,
        "TarmacSmooth",
        road_z=np.full(n, Z0),
        crossfall=np.zeros(n),
        verbose=False,
        zones=ZONES_LIGHT,
        verge_mid=(left, right),
        verge_look=(np.full(n, "ditch_concrete", dtype=object), np.full(n, None, dtype=object)),
    )
    p = np.vstack([t.positions for t in tiles])

    # the lined ditch's verge has its own material, on the left only; the right verge stays verge
    def centroids(name):
        c = np.vstack([t.positions[t.materials[name]].mean(axis=1) for t in tiles if name in t.materials])
        return c[(c[:, 0] > 20) & (c[:, 0] < 180)]  # away from the line's ends

    lined, verge = centroids("ditch_concrete"), centroids("verge")
    assert len(lined) > 200 and (lined[:, 1] < -HW).all() and (lined[:, 1] > -HW - 1.5).all()
    assert (verge[:, 1] > HW).all()
    mid = (p[:, 0] > 20) & (p[:, 0] < 180)
    ditch = p[mid & np.isclose(p[:, 1], -(HW + VERGE_MID), atol=0.05)]  # left = north = -Y
    shoulder = p[mid & np.isclose(p[:, 1], HW + VERGE_MID, atol=0.05)]
    assert len(ditch) > 100 and np.allclose(ditch[:, 2], Z0 - 0.35, atol=0.02)
    inner = p[mid & np.isclose(p[:, 1], -(HW + VERGE_MID / 3), atol=0.05)]  # the gentle start of the ditch
    assert len(inner) > 100 and np.allclose(inner[:, 2], Z0 - 0.35 * 0.25, atol=0.02)
    assert len(shoulder) > 100 and np.allclose(shoulder[:, 2], Z0 + rs.SHOULDER_DZ, atol=0.02)
    plain = build_tiles(
        dtm,
        frame,
        centre,
        HW,
        "TarmacSmooth",
        road_z=np.full(n, Z0),
        crossfall=np.zeros(n),
        verbose=False,
        zones=ZONES_LIGHT,
    )
    q = np.vstack([t.positions for t in plain])
    assert not np.isclose(q[:, 1], -(HW + VERGE_MID), atol=0.05)[(q[:, 0] > 20) & (q[:, 0] < 180)].any()


def test_glb_meshes_round_trip(tmp_path):
    g = rs.guardrail_mesh()
    w = rs.wall_mesh()
    write_glb_meshes(tmp_path / "o.glb", {"a": (*g, "metal"), "b": (*w, "stone")})
    b = (tmp_path / "o.glb").read_bytes()
    n = int.from_bytes(b[12:16], "little")
    js = json.loads(b[20 : 20 + n])
    assert [m["name"] for m in js["meshes"]] == ["a", "b"] and len(js["nodes"]) == 2
    assert [m["name"] for m in js["materials"]] == ["metal", "stone"]
    # closed, outward wall: every face's normal points away from the box centre
    pos, nrm, tri = w
    c = pos.mean(axis=0)
    cen = pos[tri].mean(axis=1)
    assert ((cen - c) * nrm[tri[:, 0]]).sum(axis=1).min() > 0
    a, b2, c2 = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    assert ((np.cross(b2 - a, c2 - a) * nrm[tri[:, 0]]).sum(axis=1) > 0).all()  # counter-clockwise from outside


def test_placed_runs_put_them_where_they_say():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    rules = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, seed="t")
    # the rules' own runs given back: the same places, the same shapes
    again = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, seed="t", runs=rules.runs)
    for side in rs.SIDES:
        assert np.array_equal(again.guardrail[side], rules.guardrail[side])
        assert np.array_equal(again.ditch_depth[side] > 0, rules.ditch_depth[side] > 0)
        assert np.allclose(again.wall_height[side], rules.wall_height[side])
    # edited: a guardrail added on the cut side, the fill side's shortened, no ditch; a wall where the ground is gentle
    edited = [
        {"kind": "guardrail", "side": "left", "from_m": 300.0, "to_m": 100.0},  # either way round
        {"kind": "guardrail", "side": "right", "from_m": 0.0, "to_m": 50.0},
        {"kind": "wall", "side": "left", "from_m": 20.0, "to_m": 60.0},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=edited)
    g = plan.guardrail["left"]
    assert g[(plan.s >= 100) & (plan.s <= 300)].all() and not g[(plan.s < 99) | (plan.s > 301)].any()
    assert plan.guardrail["right"][plan.s <= 50].all() and not plan.guardrail["right"][plan.s > 51].any()
    assert not (plan.ditch_depth["left"] > 0).any() and not (plan.ditch_depth["right"] > 0).any()
    h = plan.wall_height["left"]
    assert (h[(plan.s >= 20) & (plan.s <= 60)] >= rs.WALL_HEIGHT[0]).all() and not (h[plan.s > 61] > 0).any()
    # a kind turned off is not built, wherever it is placed
    off = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True, guardrails=False), runs=edited)
    assert not off.guardrail["left"].any() and (off.wall_height["left"] > 0).any()
    # nothing placed: nothing built (not the rules)
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=[]).runs == []


def test_each_side_from_its_own_edge():
    """The road's edges are measured on each side on its own: a line 0.5 m north of the road's middle has the left
    edge 2.5 m away and the right one 3.5 m; the guardrail goes beyond the right edge where it is, not the mean."""
    cl, _, cf = road()
    cl[:, 1] += 0.5
    hw = (np.full(len(cl), HW - 0.5), np.full(len(cl), HW + 0.5))
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    assert {(r["kind"], r["side"]) for r in plan.runs} == {("ditch", "left"), ("guardrail", "right")}
    _, _, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    (guard,) = [r for r in lines if r["kind"] == "guardrail"]
    n = np.array(guard["line"])[:, 1]
    assert np.allclose(n, OY - HW - rs.GUARD_OFFSET, atol=0.05)  # the real right edge (OY - 3) and its offset


class Bumpy(Terrain):
    """Terrain with the ground beside the road bumpy along it: +-0.5 m every 6 m."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        return super().sample(e, n) + np.where(np.abs(n - OY) > HW, 0.5 * np.sin(2 * np.pi * (e - OX) / 6.0), 0.0)


def _wall_tops(obj, side):
    """Each wall piece's top edge, its two ends (IR x, y), in order along the road."""
    tops = []
    for inst in obj["instances"]:
        if not inst["id"].startswith(f"wall_{side}_"):
            continue
        t = inst["transform"]
        sx, sy, _ = t["scale"]
        p = np.array(t["position"])
        ends = [p + _qrot(t["rotation"], np.array([x, sy, 0.0])) for x in (0.0, sx * rs.WALL_SEG)]
        tops.append(sorted((e[0], e[1]) for e in ends))
    return sorted(tops)


def test_wall_top_is_even_and_above_the_road():
    cl, hw, cf = road()
    runs = [{"kind": "wall", "side": side, "from_m": 100.0, "to_m": 200.0} for side in ("left", "right")]
    plan = rs.plan_roadside(Bumpy(), cl, hw, cf, RoadsideConfig(enabled=True), runs=runs)
    obj, _, _ = rs.build_objects(plan, Bumpy(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    for side in ("left", "right"):
        tops = _wall_tops(obj, side)
        assert len(tops) > 40
        for (_, (xb, yb)), ((xa, ya), _) in zip(tops, tops[1:]):  # one piece's top ends where the next one's starts
            assert abs(xb - xa) < 0.01 and abs(yb - ya) < 0.01
        y = np.array([e[1] for t in tops for e in t])
        assert (y >= Z0 + rs.WALL_TOP_MIN - 0.005).all()  # never below 60 cm over the road
        # even: the ground at the face goes up and down 1 m every 6 m, the top hardly
        mid = y[len(y) // 4 : -len(y) // 4]
        assert mid.max() - mid.min() < 0.2
    # the right side's ground falls away from the road (a fill): the wall stands below it, its top 60 cm over it
    right = np.array([e[1] for t in _wall_tops(obj, "right") for e in t])
    assert np.allclose(right, Z0 + rs.WALL_TOP_MIN, atol=0.01)
