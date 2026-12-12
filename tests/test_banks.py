"""The ground beside the road: no see-through gaps in the mesh, banks smooth along the road, a clean verge (synthetic)."""

import numpy as np
import pytest

from acr_map_generator.export.banks import SMOOTH_NONE, BankGround, bank_rows
from acr_map_generator.export.terrain_mesh import BANK_OFFS, TILE, VERGE, ZONES_LIGHT, Frame, build_tiles, triangulate

HALF = 3.0
FRAME = Frame(0.0, 0.0)  # the stage frame is E, -N


class Ground:
    """A terrain model given as a function of E, N."""

    bounds, res = (-420.0, -180.0, 420.0, 340.0), 0.5

    def __init__(self, z):
        self.z = z

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(self.z(x, y), float)


def line():
    """A road that crosses the grid at a slant (E, N), and a tile edge at E 0."""
    e = np.arange(-300.0, 300.0, 2.0)
    return np.column_stack([e, 100.0 + 0.4 * e])


def off_road(e, n):
    """m left of the line() above."""
    return (n - 100.0 - 0.4 * e) / np.hypot(1, 0.4)


def cut(e, n):
    """Flat by the road, a 50 degree bank 2.5 m beyond its left edge."""
    return 50.0 + 1.2 * np.clip(off_road(e, n) - HALF - 2.5, 0.0, 4.0)


def build(ground, banks=None, **kw):
    cl = line()
    return build_tiles(ground, FRAME, cl * [1, -1], HALF, "asphalt", road_z=np.full(len(cl), 50.0),
                       verbose=False, zones=ZONES_LIGHT, banks=banks, **kw)  # fmt: skip


def open_edges(tiles):
    """The mesh's open edges, the tiles put together, that are not on its outer border: (k, 2, 3)."""
    pos, tri, o = [], [], 0
    for t in tiles:
        pos.append(t.positions)
        tri += [m + o for m in t.materials.values() if len(m)]
        o += len(t.positions)
    pos, tri = np.vstack(pos), np.vstack(tri)
    _, first, inv = np.unique(np.round(pos, 4), axis=0, return_index=True, return_inverse=True)
    pos, tri = pos[first], inv.ravel()[tri]
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    uniq, cnt = np.unique(ed, axis=0, return_counts=True)
    assert cnt.max() <= 2
    p = pos[uniq[cnt == 1]]
    lo, hi = pos.min(axis=0)[:2], pos.max(axis=0)[:2]
    border = ((p[:, :, :2] == lo).all(axis=1) | (p[:, :, :2] == hi).all(axis=1)).any(axis=1)
    return p[~border]


def test_triangles_leave_no_gap_and_use_every_point():
    # road rows 1 m apart, their points on one line and as close as 0.1 m: what qhull's joggle got wrong in a big tile
    across = np.array([-4.5, -4.0, -3.6, -3.4, -3.2, -3.0, -2.85, -2.73, 0.0, 2.73, 2.85, 3.0, 3.2, 3.4, 3.6, 4.0, 4.5])
    a = np.radians(np.linspace(0, 300, 6_000))
    r = 4000.0 + across[:, None]
    ring = np.column_stack([(r * np.cos(a)).ravel(), (r * np.sin(a)).ravel()])
    box = np.array([[-5000.0, -5000.0], [5000.0, -5000.0], [5000.0, 5000.0], [-5000.0, 5000.0]])
    pts = np.vstack([ring, box])
    tri = triangulate(pts)
    assert len(np.unique(tri)) == len(pts)
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1).astype(np.int64)
    assert (np.unique(ed[:, 0] * len(pts) + ed[:, 1], return_counts=True)[1] == 1).sum() == 4  # the box's sides
    p = pts[tri] * [1, -1]
    u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    area = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
    assert (area > 0).all() and area.sum() == pytest.approx(1e8)


@pytest.mark.parametrize("with_banks", (False, True))
def test_the_mesh_is_closed_also_where_a_side_road_ends_by_a_tile_edge(with_banks):
    # a side road on one side of the tile edge at x 0: the grid is fine around it on both sides of the edge
    def side_road(x, y):
        out = np.full(np.shape(x), None, dtype=object)
        out[(np.asarray(x) > 2) & (np.asarray(x) < 8) & (np.abs(np.asarray(y) - 200) < 40)] = "asphalt"
        return out

    ground = Ground(cut)
    banks = bank_rows(ground, line(), (HALF, HALF)) if with_banks else None
    tiles = build(ground, banks, extra_road=side_road)
    assert len({t.ix for t in tiles}) > 1 and TILE > 300
    assert len(open_edges(tiles)) == 0


def test_rows_follow_a_bank_and_stay_out_of_flat_ground():
    left, right = bank_rows(Ground(cut), line(), (HALF, HALF))
    assert left.all() and not right.any()


def test_a_slanted_bank_has_no_steps_along_the_road():
    ground = Ground(cut)
    banks = bank_rows(ground, line(), (HALF, HALF))

    def error(tiles):
        """The largest difference between the mesh (triangle centres) and the bank, over its face."""
        out = []
        for t in tiles:
            for m in t.materials.values():
                c = t.positions[m].mean(axis=1)
                o = off_road(c[:, 0], -c[:, 1]) - HALF
                k = (o > VERGE + 0.5) & (o < BANK_OFFS[-1]) & (np.abs(c[:, 0]) < 250)
                out.append(np.abs(c[k, 2] - cut(c[k, 0], -c[k, 1])))
        return np.concatenate(out).max()

    assert error(build(ground, banks)) < 0.5 * error(build(ground))


def test_the_bank_is_averaged_along_the_road_only():
    rough = Ground(lambda e, n: cut(e, n) + 0.3 * np.sin(2 * np.pi * e / 1.5))
    cl = line()
    smooth = BankGround(rough, cl, (HALF, HALF))
    nrm = np.array([-0.4, 1.0]) / np.hypot(1, 0.4)
    p = np.column_stack([np.linspace(-200, 200, 1001), 100 + 0.4 * np.linspace(-200, 200, 1001)])
    for o in (2.0, 3.0, 4.5, 6.0):
        q = p + nrm * (HALF + o)
        noise = np.abs(smooth.sample(q[:, 0], q[:, 1]) - cut(q[:, 0], q[:, 1]))
        assert noise.max() < 0.06  # 0.3 m before; the bank's own shape across the road as it was
    q = p + nrm * (HALF + SMOOTH_NONE + 0.1)  # further out: as the terrain model has it
    assert np.array_equal(smooth.sample(q[:, 0], q[:, 1]), rough.sample(q[:, 0], q[:, 1]))


def test_road_frays_into_the_verge_only_where_a_side_road_crosses_it():
    def area(x, y):
        """The road area: ragged 0-0.9 m past the left edge; a side road at E 100-106 on that side."""
        e, o = np.asarray(x, float), off_road(np.asarray(x, float), -np.asarray(y, float)) - HALF
        out = np.full(np.shape(e), None, dtype=object)
        out[(o < 0.45 + 0.45 * np.sin(e * 3)) & (o > -2 * HALF)] = "asphalt"
        out[(e > 100) & (e < 106) & (o > 0) & (o < 20)] = "asphalt"
        return out

    far, mouth = 0, 0
    for t in build(Ground(cut), extra_road=area):
        c = t.positions[t.materials.get("road_asphalt", np.zeros((0, 3), int))].mean(axis=1)
        o = off_road(c[:, 0], -c[:, 1]) - HALF
        verge = (o > 0.01) & (o < VERGE) & (np.abs(c[:, 0]) < 290)
        by_mouth = (c[:, 0] > 97) & (c[:, 0] < 109)
        far, mouth = far + int((verge & ~by_mouth).sum()), mouth + int((verge & by_mouth).sum())
    assert far == 0 and mouth > 0
