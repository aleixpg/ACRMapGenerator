"""The terrain mesh is closed: no see-through gaps between its triangles, nor along its tiles' edges (synthetic)."""

import numpy as np
import pytest
from scipy.spatial import cKDTree

from acr_map_generator.export.terrain_mesh import (
    TILE,
    ZONES_LIGHT,
    ZONES_LONG,
    Frame,
    build_tiles,
    least_triangles,
    plain_cells,
    triangulate,
    triangulate_grid,
)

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


def build(ground, **kw):
    cl = line()
    return build_tiles(ground, FRAME, cl * [1, -1], HALF, "asphalt", road_z=np.full(len(cl), 50.0),
                       verbose=False, zones=ZONES_LIGHT, **kw)  # fmt: skip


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


def test_the_mesh_is_closed_also_where_a_side_road_ends_by_a_tile_edge():
    # a side road on one side of the tile edge at x 0: the grid is fine around it on both sides of the edge
    def side_road(x, y):
        out = np.full(np.shape(x), None, dtype=object)
        out[(np.asarray(x) > 2) & (np.asarray(x) < 8) & (np.abs(np.asarray(y) - 200) < 40)] = "asphalt"
        return out

    tiles = build(Ground(cut), extra_road=side_road)
    assert len({t.ix for t in tiles}) > 1 and TILE > 300
    assert len(open_edges(tiles)) == 0


def _straight(x0, y0, x1, y1):
    n = int(np.hypot(x1 - x0, y1 - y0) / 2)
    return np.column_stack([np.linspace(x0, x1, n), np.linspace(y0, y1, n)])


def _hairpin():
    """Over the tile edge at x 0 and back, the bend (8 m radius) just past it."""
    a = np.linspace(-np.pi / 2, np.pi / 2, 14)
    bend = np.column_stack([1 + 8 * np.cos(a), -100 + 8 * np.sin(a)])
    return np.vstack([_straight(-150, -108, 0, -108), bend, _straight(0, -92, -150, -92)])


# roads in the stage frame (X east, Y south); tiles meet at x 0 and at y 0
CROSSINGS = {
    "at a slant": _straight(-200, -150, 200, -80),
    "nearly along the edge": _straight(-4, -200, 4, -40),
    "on the edge": _straight(0, -200, 0, -40),
    "beside the edge": _straight(3.2, -200, 3.2, -40),
    "over the tiles' corner": _straight(-100, -60, 100, 60),
    "a hairpin over it twice": _hairpin(),
}


@pytest.mark.parametrize("name", CROSSINGS)
def test_the_road_runs_on_over_a_tile_edge_as_anywhere_else(name):
    """Its edges, verge and height have no notch or step there."""
    cl = CROSSINGS[name]
    tiles = build_tiles(Ground(lambda e, n: 49.0 + 0 * e), FRAME, cl, HALF, "asphalt", road_z=np.full(len(cl), 50.0),
                        verbose=False, zones=ZONES_LIGHT)  # fmt: skip
    assert len({(t.ix, t.iy) for t in tiles if len(t.materials["verge"])}) > 1
    assert len(open_edges(tiles)) == 0
    u, v = cl[:-1], np.diff(cl, axis=0)

    def from_line(p):
        k = np.clip(((p[:, None] - u) * v).sum(axis=2) / (v**2).sum(axis=1), 0, 1)
        return np.hypot(*(p[:, None] - u - k[..., None] * v).transpose(2, 0, 1)).min(axis=1)

    def from_ends(p):
        return np.hypot(*(p[:, None] - cl[[0, -1]]).transpose(2, 0, 1)).min(axis=1)

    for names, off in ((["road_asphalt"], HALF), (["road_asphalt", "verge"], HALF + 1.5)):
        tri = np.vstack([t.positions[t.materials[m]] for t in tiles for m in names if len(t.materials.get(m, []))])
        tri = tri[from_ends(tri[:, :, :2].mean(axis=1)) > 8]
        assert names[1:] or tri[:, :, 2] == pytest.approx(50.0)
        # the outline: the sides only one of these triangles has
        q = np.round(tri[:, :, :2], 4)
        side = np.vstack([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 0]]])
        key = [tuple(sorted(map(tuple, e))) for e in side.tolist()]
        _, first, n = np.unique(key, axis=0, return_index=True, return_counts=True)
        mid = side[first[n == 1]].mean(axis=1)
        mid = mid[from_ends(mid) > 10]  # not where the triangles above were cut off
        assert len(mid) > 100 and np.abs(from_line(mid) - off).max() < 0.1


def test_the_grids_plain_squares_fit_the_triangles_round_them():
    # a 1 m grid, every 4th point of it further out, and points of no grid in the middle
    x, y = np.meshgrid(np.arange(-64, 65), np.arange(-64, 65))
    keep = (np.hypot(x, y) < 30) & (np.hypot(x, y) > 6) | (x % 4 == 0) & (y % 4 == 0)
    a = np.linspace(0, 2 * np.pi, 40)[:-1]
    free = np.vstack([r * np.column_stack([np.cos(a), np.sin(a)]) for r in (2.3, 5.45)])
    other = np.zeros(keep.shape, bool)
    other[np.floor(free[:, 1]).astype(int) + 64, np.floor(free[:, 0]).astype(int) + 64] = True
    cells = np.vstack(
        [np.column_stack([j - 64, i - 64, np.full(len(i), sp)]) for i, j, sp in plain_cells(keep, other, (1, 4))]
    )
    assert {1, 4} == set(cells[:, 2]) and len(cells) > 1000
    xy = np.vstack([np.column_stack([x[keep], y[keep]]), free]).astype(float)
    tri, whole = triangulate_grid(xy, keep.sum(), cells), triangulate(xy)
    assert len(tri) == len(whole) and len(np.unique(tri)) == len(xy)
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    n = np.unique(ed, axis=0, return_counts=True)[1]
    assert n.max() == 2 and (n == 1).sum() == 4 * 32
    p = xy[tri] * [1, -1]
    u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    area = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
    assert (area > 0).all() and area.sum() == pytest.approx(128**2)


def same_mesh(a, b):
    return len(a) == len(b) and all(
        np.array_equal(s.positions, t.positions)
        and np.array_equal(s.normals, t.normals)
        and s.materials.keys() == t.materials.keys()
        and all(np.array_equal(s.materials[m], t.materials[m]) for m in s.materials)
        for s, t in zip(a, b)
    )


def hollow(e, n):
    """cut(), without a height in a square away from the road."""
    return np.where((np.abs(e - 100) < 20) & (np.abs(n - 280) < 20), np.nan, cut(e, n))


@pytest.mark.parametrize("z", [cut, hollow])
@pytest.mark.parametrize("side_road", [None, lambda x, y: np.where(np.abs(x - 40) < 2.5, "asphalt", None)])
def test_the_coarser_mesh_is_the_one_its_zones_give(z, side_road):
    """Taken from the finer one's points, or built with its own zones: the same mesh. Not taken: the finer one's."""
    kw = dict(extra_road=side_road)
    light = build(Ground(z), **kw)
    long = build_tiles(Ground(z), FRAME, line() * [1, -1], HALF, "asphalt", road_z=np.full(len(line()), 50.0),
                       verbose=False, zones=ZONES_LONG, **kw)  # fmt: skip
    assert not same_mesh(light, long)
    assert same_mesh(build(Ground(z), coarser=ZONES_LONG, too_many=lambda points, holes: True, **kw), long)
    assert same_mesh(build(Ground(z), coarser=ZONES_LONG, too_many=lambda points, holes: False, **kw), light)


@pytest.mark.parametrize("reach", [60.0, 90.0, 140.0, 250.0])
def test_the_points_tell_at_least_how_many_triangles_there_are(reach):
    """Never more than the mesh has near the line, and most of them."""
    road, told = cKDTree((line() * [1, -1])[60:-60:5]), []
    tiles = build(Ground(cut), coarser=ZONES_LONG,
                  too_many=lambda points, holes: told.append(least_triangles(points, holes, road, reach)))  # fmt: skip
    centres = np.vstack([t.positions[m].mean(axis=1) for t in tiles for m in t.materials.values() if len(m)])
    n = int((road.query(centres[:, :2])[0] <= reach).sum())
    assert 0.5 * n < told[0] <= n


def test_a_hole_near_the_line_leaves_the_points_nothing_to_tell():
    grid = np.stack(np.meshgrid(np.arange(-200.0, 201.0, 4), np.arange(-200.0, 201.0, 4)), axis=-1).reshape(-1, 2)
    line, hole = cKDTree([[0.0, 0.0]]), np.array([[0.0, 110.0]])
    assert least_triangles(grid, np.zeros((0, 2)), line, 100.0) > 0
    assert least_triangles(grid, hole, line, 100.0) == 0
    assert least_triangles(grid, hole + [0, 60], line, 100.0) > 0  # too far to matter
