"""Roundabouts: found from the OSM roads (process/roundabouts.py), kept in the stage file ([roundabouts], core/stage.py)
and drawn (export/roundabouts.py: marks, raised islands, kerbs)."""

import math

import numpy as np
import pytest

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.stage import StageError
from acr_map_generator.export import roundabouts as rb
from acr_map_generator.process import roundabouts as P

# a ring 15 m round its middle line in ETRS89 / UTM 31N (Tarragona), traffic anticlockwise, a split arm to the south
# (its carriageways meeting 40 m out) and a plain arm to the east
CRS = "EPSG:25831"
C = np.array([343000.0, 4558000.0])
R = 15.0


def _ring_pt(deg: float) -> list[float]:
    a = math.radians(deg)
    return (C + R * np.array([math.cos(a), math.sin(a)])).tolist()


def _way(coords, **tags) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": {"highway": "secondary", **tags},
    }


MERGE = (C + [0.0, -60.0]).tolist()
SOUTH = (C + [0.0, -300.0]).tolist()
EAST = (C + [300.0, 0.0]).tolist()
FEATURES = [
    _way([_ring_pt(a) for a in range(-110, 250, 10)] + [_ring_pt(-110)], junction="roundabout", oneway="yes"),
    _way([MERGE, _ring_pt(-70)], oneway="yes"),  # the carriageway in
    _way([_ring_pt(-110), MERGE], oneway="yes"),  # the carriageway out
    _way([SOUTH, MERGE]),
    _way([_ring_pt(0), EAST]),
]
GUIDE = np.array([SOUTH, MERGE, _ring_pt(-70), _ring_pt(-40), _ring_pt(0), EAST])


@pytest.fixture(scope="module")
def found():
    return P.suggest(P.detect(FEATURES, GUIDE))


def test_detect_finds_the_tagged_ring_and_its_arms():
    rings = P.detect(FEATURES, GUIDE)
    assert len(rings) == 1
    r = rings[0]
    assert r["source"] == "tag" and r["anticlockwise"]
    assert r["radius"] == pytest.approx(R, abs=0.5)
    assert np.hypot(*(r["centre"] - C)) < 0.5
    assert sorted(a["kind"] for a in r["arms"]) == ["single", "split"]
    assert r["passage"] is not None and r["passage"]["turn_deg"] > 0  # round anticlockwise


def test_suggest_an_island_on_the_split_arm_and_an_opening_on_the_other(found):
    (s,) = found
    assert s["radius_m"] == pytest.approx(R + s["width_m"] / 2, abs=0.2) and not s["clockwise"]
    (isl,) = s["islands"]
    assert isl["kind"] == "painted"  # no terrain to measure a kerb's room on
    nose, entry, exit_ = (np.asarray(isl[k]) for k in ("nose", "entry", "exit"))
    assert nose[1] < entry[1] and nose[1] < exit_[1]  # the nose out on the arm, the corners at the ring
    assert entry[0] > exit_[0]  # the entry corner anticlockwise of the arm (traffic keeps right)
    ((lo, hi),) = s["openings"]
    assert lo < 90 < hi  # the east arm's mouth, compass bearings


def test_design_paints_the_ring_and_the_island(found):
    d = rb.design(found)
    assert d and len(d.rings) == 1
    c, Ro, Ri = d.rings[0]
    assert Ro - Ri == pytest.approx(found[0]["width_m"])
    assert len(d.paint) > 50 and len(d.kerbs) == 1  # a painted island: only the central island's kerb
    assert [m for _, _, m in d.raised] == ["terrain"]
    assert len(d.noses) == 1


def test_a_kerbed_island_is_raised_with_its_kerb(found):
    items = [dict(found[0], islands=[dict(found[0]["islands"][0], kind="kerb", hatch_m=6.0)])]
    d = rb.design(items)
    assert sorted(m for _, _, m in d.raised) == ["island", "terrain"]
    assert len(d.kerbs) == 2
    island = next(p for p, _, m in d.raised if m == "island")
    isl = {k: np.asarray(v) for k, v in items[0]["islands"][0].items() if k in ("nose", "entry", "exit")}
    u = (isl["entry"] + isl["exit"]) / 2 - isl["nose"]
    u /= np.linalg.norm(u)
    assert np.min((island - isl["nose"]) @ u) > -0.05  # behind its nose (the hatching before it)


def test_lonlat_round_trip_and_the_stage_file(found):
    items = rb.items_lonlat(found, CRS)
    assert set(items[0]) == {"centre", "radius_m", "width_m", "clockwise", "islands", "openings"}
    back = rb._project_back(items, CRS)
    assert np.hypot(*(back[0]["centre"] - C)) < 0.05
    assert np.hypot(*(back[0]["islands"][0]["nose"] - found[0]["islands"][0]["nose"])) < 0.05
    text = stage_mod.set_roundabouts("", items)
    assert "[[roundabouts.items]]" in text
    read = stage_mod.read_roundabouts(text)
    assert read["enabled"] and read["items"][0]["radius_m"] == items[0]["radius_m"]
    assert read["items"][0]["islands"][0]["entry"] == tuple(items[0]["islands"][0]["entry"])
    off = stage_mod.set_roundabouts(text, read["items"], enabled=False)
    assert stage_mod.read_roundabouts(off)["enabled"] is False
    assert stage_mod.read_roundabouts(stage_mod.set_roundabouts(off, None))["items"] is None  # back to found at build
    with pytest.raises(StageError):
        stage_mod.set_roundabouts("", [dict(items[0], radius_m=8.0, width_m=7.5)])  # no central island left


def test_items_lonlat_keeps_a_small_ring_valid():
    small = [{"centre": C, "radius_m": 6.0, "width_m": 6.5, "clockwise": False, "islands": [], "openings": []}]
    (it,) = rb.items_lonlat(small, CRS)
    assert it["radius_m"] - it["width_m"] >= 1.0
    stage_mod.set_roundabouts("", [it])  # accepted


class _Frame:
    """The stage frame (X = E - ox, Y = -(N - oy))."""

    ox, oy = C[0] - 500.0, C[1] + 500.0

    def to_proj(self, x, y):
        return np.asarray(x) + self.ox, self.oy - np.asarray(y)

    def to_stage(self, e, n):
        return np.asarray(e) - self.ox, self.oy - np.asarray(n)


def test_mesh_marks(found):
    d = rb.design(found)
    f = _Frame()
    m = rb.mesh_marks(d, f, "TarmacSmooth")
    assert len(m.points) > 1000 and m.surface == "TarmacSmooth"

    def st(p):
        x, y = f.to_stage(*np.asarray(p, dtype=float).T)
        return np.column_stack([np.atleast_1d(x), np.atleast_1d(y)])

    _, Ro, Ri = d.rings[0]
    on_ring = C + [0.0, (Ro + Ri) / 2]
    centre_island = C + [0.0, Ri / 2]
    far = C + [300.0, 300.0]
    assert m.road(st([on_ring, centre_island, far])).tolist() == [True, False, False]
    dz, mat = m.lift(st([centre_island, on_ring]))
    assert dz.tolist() == [rb.KERB_H_M, 0.0] and mat[0] == "terrain"
    paint = d.paint[len(d.paint) // 2]
    assert m.painted(st([paint.mean(axis=0) if len(paint) == 4 else paint[0], far])).tolist()[1] is False


def test_route_lines_left_out_on_the_ring_solid_before_the_island(found):
    d = rb.design(found)
    cl = np.vstack([np.column_stack([np.full(60, C[0]), np.linspace(C[1] - 120, C[1] - R - 6, 60)]), [_ring_pt(-40)]])
    clear, solid = rb.route_lines(d, cl)
    assert clear[-1] and not clear[0]
    nose = np.asarray(found[0]["islands"][0]["nose"])
    near = np.hypot(*(cl[:, :2] - nose).T) < rb.SOLID_BEFORE_M - 1
    assert solid[near & ~clear].all() and not solid[0]


def test_stage_view_for_the_app(found, monkeypatch):
    class _Stage:
        class config:  # noqa: N801 - as the Stage model has it
            roundabouts = stage_mod.RoundaboutsConfig()

            class location:  # noqa: N801
                country = "ES"

        class area:  # noqa: N801
            crs = CRS

    v = rb.stage_view(_Stage, found=lambda: found)
    assert v["source"] == "found" and v["enabled"] and not v["left_hand"] and v["error"] is None
    assert len(v["items"]) == 1 and v["info"][0]["route_m"] >= 0
    assert v["design"]["paint"] and len(v["design"]["kerbs"]) == 1
    lat, lon = v["design"]["kerbs"][0][0]
    assert 41 < lat < 42 and 0 < lon < 2  # [lat, lon] for the map

    _Stage.config.roundabouts = stage_mod.RoundaboutsConfig(items=v["items"])
    v2 = rb.stage_view(_Stage, found=lambda: found)  # only for its islands' roads (their bend)
    assert v2["source"] == "stage file" and v2["items"] == v["items"] and v2["info"] == [None]
    assert v2["design"] == v["design"]  # bent as the found island is

    items = [{**r, "islands": [{**i, "bend_m": 0.0} for i in r["islands"]]} for r in v["items"]]
    _Stage.config.roundabouts = stage_mod.RoundaboutsConfig(items=items)
    v3 = rb.stage_view(_Stage, found=lambda: pytest.fail("not looked for: every island has its own bend"))
    assert v3["items"][0]["islands"][0]["bend_m"] == 0.0


def test_every_arm_is_road_a_few_metres_out(found):
    d = rb.design(found)
    assert len(d.arms) == 2  # the plain arm; the split one (its carriageways round its island, the road beyond)
    assert all(any(a is r for r in d.road) for a in d.arms)
    f = _Frame()
    m = rb.mesh_marks(d, f, "TarmacSmooth")
    _, Ro, _ = d.rings[0]
    east = [C + [Ro + k, 0.0] for k in (2.0, 10.0, rb.ARM_STUB_M - 1)]  # the east arm, off the route's way round
    south = np.asarray(found[0]["islands"][0]["nose"]) + [0.0, -5.0]  # beyond the island's nose
    x, y = f.to_stage(*np.array(east + [south, C + [Ro + rb.ARM_STUB_M + 5, 0.0]]).T)
    assert m.road(np.column_stack([x, y])).tolist() == [True, True, True, True, False]


def test_the_stage_limit_goes_round_the_ring_and_its_arms(found):
    from matplotlib.path import Path as MPath

    d = rb.design(found)
    f = _Frame()
    _, Ro, _ = d.rings[0]
    # the route: up from the south, round the east side of the ring, out east; the road 7 m wide
    path = np.vstack([np.column_stack([np.full(30, C[0]), np.linspace(C[1] - 300, C[1] - Ro, 30)])])
    a = np.linspace(-math.pi / 2, 0, 12)
    path = np.vstack(
        [
            path,
            C + R * np.column_stack([np.cos(a), np.sin(a)]),
            np.column_stack([np.linspace(C[0] + Ro, C[0] + 300, 30), np.full(30, C[1])]),
        ]
    )
    x, y = f.to_stage(path[:, 0], path[:, 1])
    cen = np.column_stack([x, y, np.full(len(x), 10.0)])
    fwd = np.gradient(cen[:, :2], axis=0)
    fwd /= np.linalg.norm(fwd, axis=1, keepdims=True)
    side = np.column_stack([fwd[:, 1], -fwd[:, 0]]) * 3.5
    left, right = cen[:, :2] + side, cen[:, :2] - side

    out = rb.stage_contour(d, f, cen, left, right, rb.MeshHeight([]), lambda v: v[..., [0, 2, 1]])
    assert out is not None and out["closed"] and out["rings"] == 1
    pts = np.array(out["points"])
    assert np.allclose(pts[:, 1], 10.0)  # no mesh here: the road's height
    limit = MPath(pts[:, [0, 2]])

    def stage(p):
        x, y = f.to_stage(*np.atleast_2d(p).T)
        return np.column_stack([x, y])

    far_side = C + [-(Ro + 5), 0.0]  # across the ring from the route: off the builder's own limit, on this one
    arm = np.asarray(found[0]["islands"][0]["nose"]) + [0.0, -20.0]
    away = C + [-(Ro + rb.ZONE_MARGIN_M + 15), 0.0]
    inside = limit.contains_points(stage(np.array([far_side, arm, away, path[5]])))
    assert inside.tolist() == [True, True, False, True]
    own = MPath(np.vstack([left + (left - cen[:, :2]) / 3.5 * 20, (right + (right - cen[:, :2]) / 3.5 * 20)[::-1]]))
    assert not own.contains_point(stage(far_side)[0])
    assert np.sign(rb._area(pts[:, [0, 2]])) == np.sign(rb._area(own.vertices))  # the builder's way round
    assert rb.stage_contour(rb.design([]), f, cen, left, right, rb.MeshHeight([]), lambda v: v) is None
