"""Road-adaptive terrain mesh, tiled, in the stage frame.

Vertices:
- Road band (|d| <= road half width + verge): rows parallel to the centreline every RIBBON_STEP m,
  at lateral offsets scaled by the local road half width, so road edges are real mesh edges.
- Elsewhere: points of a global integer grid whose spacing grows with distance from the road
  (ZONES). Since the grid is global and the spacing rule depends only on position, two tiles
  produce identical vertices on their shared edge, so the mesh is crack-free across tiles.
- Grid points lying on a tile edge are kept even inside the road band, so the edge is closed there too.

Triangles: 2D Delaunay per tile (joggled so every point is used). Material per triangle by centroid
distance to the centreline: road_<surface> / verge / terrain. The road surface can vary along the stage.
Beyond the route's band, road found as an area (side roads, junction corners, widenings: extra_road) is road too,
and the fine grid spacing reaches around it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.spatial import Delaunay, cKDTree

from ..core.raster import Raster

TILE = 1024.0  # m; multiple of every grid spacing so tile edges fall on grid lines
# (max distance from road, grid spacing m). Spacings must divide TILE and the coarsest one.
ZONES = ((40.0, 1), (200.0, 4), (float("inf"), 16))
# Lighter variant for Stage IR: the ACR builder turns the collision ground into the visible mesh as well,
# with a 3 M triangle budget per stage. SS8 full: 3.15 M -> about 2.4 M.
ZONES_LIGHT = ((15.0, 1), (60.0, 2), (200.0, 4), (float("inf"), 16))
RIBBON_STEP = 1.0  # m between cross rows in the road band
VERGE = 1.5  # m of verge on each side of the road
VERGE_MID = 0.6  # m beyond the road edge: the verge's middle point (ditch bottom, shoulder) unless a profile says
# a verge profile dz at or below this (m) is a ditch bottom (ditches are 0.05 m or deeper), above it a shoulder
# (SHOULDER_DZ -0.03 under guardrails)
DITCH_BELOW = -0.04
# rows across a profiled verge, beyond the road edge: fractions of the middle point's offset om, then of the rest
# (om .. VERGE); the outer row at VERGE is the terrain
VERGE_INNER = (1 / 3, 2 / 3, 1.0)
VERGE_OUTER = (1 / 3, 2 / 3)
ROAD_Z_SIGMA = 2.0  # m smoothing of road-band heights along the road
# The road deck's height at a point blends the planes of the centreline samples up to DECK_BLEND m further from it than
# the nearest one (weights falling off over DECK_SIGMA m). On a straight or a gentle bend that is the nearest sample's
# plane (symmetric along the road: a steady grade stays exact); on the inside of a hairpin, where many samples round the
# bend are almost as near, it is their mean, so the inner side is one smooth surface instead of steps where the nearest
# sample jumps from one to the next.
DECK_BLEND = 2.0
DECK_SIGMA = 0.7
EDGE_CLEAR = 0.5  # m: ribbon points closer than this to a tile edge are dropped


class VergeProfile(NamedTuple):
    """One side's verge per centreline vertex (export/roadside.py): dz the middle point's height relative to the road
    edge (NaN = none: the plain edge -> terrain blend; <= DITCH_BELOW a ditch bottom, else a shoulder), om its
    offset beyond the edge (m), w how much of the profile applies (0..1, tapering it in at the ends of a run)."""

    dz: np.ndarray
    om: np.ndarray
    w: np.ndarray


def _ease(t):
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(t, 0.0, 1.0))


def verge_height(o, ze, zt, dz, om=VERGE_MID, w=1.0):
    """Height across the verge, o m beyond the road edge (0..VERGE), from the road edge height ze to the terrain zt.

    dz is the verge's middle point (om m out) relative to the edge: NaN = none (a straight line edge -> terrain);
    <= DITCH_BELOW a ditch bottom (never above that straight line, so a deeper real ditch stays), reached on cosine
    curves from the edge and up to the terrain, so the ditch leaves the road gently and its bottom is rounded; else a
    shoulder at exactly that height (straight lines). w blends the profile over the straight line (0 = none).
    """
    o, ze, zt, dz, om, w = np.broadcast_arrays(*(np.asarray(a, dtype=np.float64) for a in (o, ze, zt, dz, om, w)))
    line = ze + (o / VERGE) * (zt - ze)
    straight = ze + (om / VERGE) * (zt - ze)
    ditch = dz <= DITCH_BELOW
    zm = np.where(np.isnan(dz), straight, np.where(ditch, np.minimum(ze + dz, straight), ze + dz))
    ti, to = o / om, (o - om) / (VERGE - om)
    inner = ze + (zm - ze) * np.where(ditch, _ease(ti), np.clip(ti, 0.0, 1.0))
    outer = zm + (zt - zm) * np.where(ditch, _ease(to), np.clip(to, 0.0, 1.0))
    prof = np.where(o < om, inner, outer)
    w = np.where(np.isnan(dz), 0.0, np.clip(w, 0.0, 1.0))
    return line + w * (prof - line)


def verge_offsets(om) -> np.ndarray:
    """(n, k) offsets beyond the road edge of a profiled verge's rows, outermost (VERGE) first, edge excluded."""
    om = np.asarray(om, dtype=np.float64)[:, None]
    inner = om * np.array(VERGE_INNER)
    outer = om + (VERGE - om) * np.array(VERGE_OUTER)
    return np.hstack([np.full_like(om, VERGE), outer[:, ::-1], inner[:, ::-1]])


@dataclass
class Frame:
    """Stage frame: X = E - ox, Y = -(N - oy), Z = H. ox, oy are integers so grids align."""

    ox: float
    oy: float

    def to_stage(self, e: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return e - self.ox, -(n - self.oy)

    def to_proj(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return x + self.ox, self.oy - y


@dataclass
class Tile:
    ix: int
    iy: int
    positions: np.ndarray  # (n, 3) stage frame
    normals: np.ndarray  # (n, 3) stage frame
    materials: dict[str, np.ndarray]  # name -> (m, 3) triangle indices


def nearest_vertex(s: np.ndarray, t: np.ndarray) -> np.ndarray:
    """For distances t along a line whose vertices are at s (increasing): the index of the nearest vertex (the one
    before on a tie). A value per vertex (surface, verge profile, verge look) is taken there: halfway between two
    vertices it changes, not at the first vertex past it."""
    k = np.clip(np.searchsorted(s, t), 1, len(s) - 1)
    return np.where(t - s[k - 1] <= s[k] - t, k - 1, k)


def _spacing(d: np.ndarray, zones=ZONES) -> np.ndarray:
    sp = np.full(d.shape, zones[-1][1], dtype=np.int64)
    for dmax, s in reversed(zones[:-1]):
        sp[d < dmax] = s
    return sp


def _smooth_rows(z: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing along axis 0 (along the road) with edge padding, NaN-safe."""
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    zz = np.where(np.isnan(z), 0.0, z)
    w = (~np.isnan(z)).astype(float)
    pad = lambda a: np.pad(a, [(r, r), (0, 0)], mode="edge")  # noqa: E731
    num = np.column_stack([np.convolve(pad(zz)[:, j], k, "valid") for j in range(z.shape[1])])
    den = np.column_stack([np.convolve(pad(w)[:, j], k, "valid") for j in range(z.shape[1])])
    return np.where(den > 0, num / np.maximum(den, 1e-9), np.nan)


def build_tiles(
    dtm: Raster,
    frame: Frame,
    centre_xy: np.ndarray,
    half_width: np.ndarray | float,
    surface: str | np.ndarray,  # one surface name, or one per centreline vertex (mixed stages)
    z_corr: np.ndarray | None = None,
    road_z: np.ndarray | None = None,
    crossfall: np.ndarray | None = None,
    verbose: bool = True,
    zones=ZONES,
    extra_road=None,
    verge_mid: tuple[VergeProfile, VergeProfile] | None = None,
    verge_look: tuple[np.ndarray, np.ndarray] | None = None,
) -> list[Tile]:
    """centre_xy: centreline in the stage frame (X, Y). half_width: road half width per centreline
    vertex (or one value), or (left, right): m from the line to each edge, left and right of travel. Per-centreline-
    vertex road profile:

    road_z: road centre height; crossfall: rise per metre towards the left of travel. Together they
    define a planar road deck; vertices within the road width get exactly that height, which keeps
    the surface flat where the DTM edge is cut slope or drop-off. Without them the DTM is used.
    z_corr: road height minus DTM at the centre (bridge fill), added to verge vertices at the same
    distance along the road so verges follow bridges too.
    extra_road: (x, y) in the stage frame -> the road surface name there, or None (not road): road beyond the
    route's band (process/surface.py). Its triangles get road_<name>; the grid is as fine around it as by the route.
    verge_mid: (left, right) VergeProfile per centreline vertex (see verge_height): ditches and shoulders
    (export/roadside.py), drawn with VERGE_INNER / VERGE_OUTER rows across the verge. None: the verge is a straight
    blend as before.
    verge_look: (left, right) per centreline vertex: the verge's own material there (e.g. ditch_concrete along a lined
    ditch: export/roadside.py Plan.verge_look) or None (verge).
    """
    # Dense centreline for distances
    seg = np.hypot(*np.diff(centre_xy, axis=0).T)
    s = np.r_[0, np.cumsum(seg)]
    t = np.arange(0, s[-1], 0.5)
    cl = np.column_stack([np.interp(t, s, centre_xy[:, 0]), np.interp(t, s, centre_xy[:, 1])])
    tree = cKDTree(cl)
    if isinstance(half_width, tuple):
        hl, hr = (np.broadcast_to(np.asarray(h, dtype=np.float64), (len(s),)) for h in half_width)
    else:
        hl = hr = np.broadcast_to(np.asarray(half_width, dtype=np.float64), (len(s),))
    hl_d, hr_d = np.interp(t, s, hl), np.interp(t, s, hr)  # per dense centreline sample
    band_max = float(np.maximum(hl_d, hr_d).max() + VERGE)
    surf = np.broadcast_to(np.asarray(surface, dtype=object), (len(s),))
    surf_d = surf[nearest_vertex(s, t)]  # per dense sample
    zc = np.zeros(len(s)) if z_corr is None else np.asarray(z_corr, dtype=np.float64)
    cl_corr = np.interp(t, s, zc)
    cd = np.gradient(cl, axis=0)
    cd /= np.linalg.norm(cd, axis=1, keepdims=True)
    cl_left = np.column_stack([cd[:, 1], -cd[:, 0]])  # left of travel in the stage frame (Y south)
    deck = road_z is not None
    mid_d = None  # verge profile per dense centreline sample (left, right), nearest vertex
    if verge_mid is not None:
        k_d = nearest_vertex(s, t)
        mid_d = tuple(VergeProfile(*(np.asarray(a, dtype=float)[k_d] for a in v)) for v in verge_mid)
    look_d = None  # the verge's own material per dense centreline sample (left, right), nearest vertex
    if verge_look is not None:
        k_d = nearest_vertex(s, t)
        look_d = tuple(np.asarray(v, dtype=object)[k_d] for v in verge_look)
    if deck:
        cl_rz = np.interp(t, s, np.asarray(road_z, dtype=np.float64))
        cl_cf = np.interp(t, s, np.zeros(len(s)) if crossfall is None else np.asarray(crossfall, dtype=np.float64))

    def deck_height(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """Road deck height at points p (n, 2) whose nearest dense centreline index is j: the planes of the samples
        about as near as j blended (DECK_BLEND)."""
        if len(p) == 0:
            return np.zeros(0)
        d0 = np.hypot(*(p - cl[j]).T)
        near = tree.query_ball_point(p, d0 + DECK_BLEND)
        cnt = np.fromiter((len(x) for x in near), dtype=np.int64, count=len(near))
        k = np.fromiter((i for x in near for i in x), dtype=np.int64, count=int(cnt.sum()))
        q = np.repeat(np.arange(len(p)), cnt)
        rel = p[q] - cl[k]
        w = np.exp(-(((np.hypot(*rel.T) - d0[q]) / DECK_SIGMA) ** 2))
        z = cl_rz[k] + cl_cf[k] * (rel * cl_left[k]).sum(axis=1)
        num, den = np.bincount(q, w * z, len(p)), np.bincount(q, w, len(p))
        own = cl_rz[j] + cl_cf[j] * ((p - cl[j]) * cl_left[j]).sum(axis=1)  # (a point with no sample in reach)
        return np.where(den > 0, num / np.maximum(den, 1e-12), own)

    def half_at(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """The road's half width on the side of points p (n, 2) whose nearest dense centreline index is j."""
        return np.where(((p - cl[j]) * cl_left[j]).sum(axis=1) >= 0, hl_d[j], hr_d[j])

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        e, n = frame.to_proj(x, y)
        return dtm.sample(e, n)

    # Mesh extent: DTM bounds shrunk by 1 m, snapped inward to the coarsest grid
    h, w = dtm.z.shape
    e0, e1 = dtm.x0 + dtm.res, dtm.x0 + w * dtm.dx - dtm.res
    n1, n0 = dtm.y0 - dtm.res, dtm.y0 + h * dtm.dy + dtm.res
    (x_lo, x_hi), (y_hi, y_lo) = frame.to_stage(np.array([e0, e1]), np.array([n0, n1]))
    g = zones[-1][1]
    margin = int(zones[-2][0])  # m of context around a tile for the distance field
    x_lo, y_lo = np.ceil(x_lo / g) * g, np.ceil(y_lo / g) * g
    x_hi, y_hi = np.floor(x_hi / g) * g, np.floor(y_hi / g) * g

    # Road ribbon (global), then filtered where rows from both sides of a hairpin overlap
    st = np.arange(0, s[-1] + 1e-9, RIBBON_STEP)
    rxy = np.column_stack([np.interp(st, s, centre_xy[:, 0]), np.interp(st, s, centre_xy[:, 1])])
    d = np.gradient(rxy, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    nrm = np.column_stack([-d[:, 1], d[:, 0]])
    # nrm is the right of travel in the stage frame (Y south): negative offsets are on the left
    hl_st, hr_st = np.interp(st, s, hl)[:, None], np.interp(st, s, hr)[:, None]
    road_unit = np.array([-1.0, -0.5, 0.0, 0.5, 1.0])
    if verge_mid is None:
        unit = np.r_[-1.0, road_unit, 1.0]
        verge = np.broadcast_to(np.array([-VERGE, 0, 0, 0, 0, 0, VERGE]), (len(st), 7))
        n_side = 1
    else:  # rows across each verge (a ditch's curves, a shoulder), at the profile's own middle offset
        k_row = nearest_vertex(s, st)
        side_offs = [verge_offsets(np.asarray(v.om, dtype=float)[k_row]) for v in verge_mid]  # (rows, k) each
        n_side = side_offs[0].shape[1]
        unit = np.r_[-np.ones(n_side), road_unit, np.ones(n_side)]
        verge = np.hstack([-side_offs[0], np.zeros((len(st), 5)), side_offs[1][:, ::-1]])
    # (n_rows, cols): offsets across the road from each side's own edge: left verge, left edge, ..., right verge
    offs = np.where(unit < 0, hl_st, hr_st) * unit + verge
    road_col = np.r_[np.zeros(n_side, bool), np.ones(5, bool), np.zeros(n_side, bool)]
    px = rxy[:, 0:1] + nrm[:, 0:1] * offs
    py = rxy[:, 1:2] + nrm[:, 1:2] * offs
    pz = _smooth_rows(height(px, py) + np.interp(st, s, zc)[:, None], ROAD_Z_SIGMA / RIBBON_STEP)
    rib = np.column_stack([px.ravel(), py.ravel(), pz.ravel()])
    dist_rib, j_rib = tree.query(rib[:, :2])
    if deck:  # road rows (not verges) sit exactly on the planar deck
        on_road = np.tile(road_col, len(rxy))
        rib[on_road, 2] = deck_height(rib[on_road, :2], j_rib[on_road])
    if verge_mid is not None:  # verge rows from the edge (deck) and the outer verge row (terrain)
        nc = len(unit)
        z2 = rib[:, 2].reshape(len(rxy), nc)
        for v, cols, c_edge, c_out in (
            (verge_mid[0], range(1, n_side), n_side, 0),
            (verge_mid[1], range(nc - n_side, nc - 1), nc - n_side - 1, nc - 1),
        ):
            dz, om, w = (np.asarray(a, dtype=float)[k_row] for a in v)
            for c in cols:
                z2[:, c] = verge_height(np.abs(verge[:, c]), z2[:, c_edge], z2[:, c_out], dz, om, w)
        rib[:, 2] = z2.ravel()
    ok = (np.abs(dist_rib - np.abs(offs.ravel())) < 0.25) & ~np.isnan(rib[:, 2])
    ok &= (rib[:, 0] > x_lo) & (rib[:, 0] < x_hi) & (rib[:, 1] > y_lo) & (rib[:, 1] < y_hi)
    rib = rib[ok]
    fx, fy = rib[:, 0] / TILE, rib[:, 1] / TILE
    edge_d = np.minimum(np.abs(fx - np.round(fx)), np.abs(fy - np.round(fy))) * TILE
    rib = rib[edge_d > EDGE_CLEAR]
    rib_tile = np.floor(rib[:, :2] / TILE).astype(np.int64)

    # Centreline raster for distance fields (1 m cells, global integer grid)
    cl_cells = np.unique(np.round(cl).astype(np.int64), axis=0)

    tiles: list[Tile] = []
    for iy in range(int(np.floor(y_lo / TILE)), int(np.ceil(y_hi / TILE))):
        for ix in range(int(np.floor(x_lo / TILE)), int(np.ceil(x_hi / TILE))):
            tx0, ty0 = max(ix * TILE, x_lo), max(iy * TILE, y_lo)
            tx1, ty1 = min((ix + 1) * TILE, x_hi), min((iy + 1) * TILE, y_hi)
            if tx1 <= tx0 or ty1 <= ty0:
                continue
            # distance field over the tile + margin
            ox, oy = int(tx0) - margin, int(ty0) - margin
            W, H = int(tx1 - tx0) + 2 * margin + 1, int(ty1 - ty0) + 2 * margin + 1
            mask = np.ones((H, W), dtype=bool)
            c = cl_cells - [ox, oy]
            inside = (c[:, 0] >= 0) & (c[:, 0] < W) & (c[:, 1] >= 0) & (c[:, 1] < H)
            if inside.any():
                mask[c[inside, 1], c[inside, 0]] = False
                dist = distance_transform_edt(mask)
            else:
                dist = np.full((H, W), np.inf)

            gx, gy = np.meshgrid(np.arange(int(tx0), int(tx1) + 1), np.arange(int(ty0), int(ty1) + 1))
            dd = dist[gy - oy, gx - ox]
            near_i = np.zeros(dd.shape, dtype=np.int64)
            near = dd < band_max + 2.0  # the raster distance is ±0.7 m; use exact distances near the band
            if near.any():
                dd[near], near_i[near] = tree.query(np.column_stack([gx[near], gy[near]]).astype(np.float64))
            if extra_road is not None:  # the grid as fine around road areas as along the route
                ex = extra_road(gx.astype(np.float64), gy.astype(np.float64))
                ex_mask = np.zeros((H, W), dtype=bool)
                ex_mask[gy - oy, gx - ox] = ex != None  # noqa: E711 (object array)
                d_ex = distance_transform_edt(~ex_mask) if ex_mask.any() else np.full((H, W), np.inf)
                sp = _spacing(np.minimum(dd, d_ex[gy - oy, gx - ox]), zones)
            else:
                sp = _spacing(dd, zones)
            on_edge = (gx % TILE == 0) | (gy % TILE == 0) | (gx == x_lo) | (gx == x_hi) | (gy == y_lo) | (gy == y_hi)
            band_here = np.zeros(dd.shape)
            if near.any():
                band_here[near] = (
                    half_at(np.column_stack([gx[near], gy[near]]).astype(np.float64), near_i[near]) + VERGE
                )
            keep = (gx % sp == 0) & (gy % sp == 0) & ((dd > band_here + 0.5) | on_edge)
            # tile corners always present so the hull is the full rectangle
            keep[[0, 0, -1, -1], [0, -1, 0, -1]] = True
            gpts = np.column_stack([gx[keep], gy[keep]]).astype(np.float64)
            gz = height(gpts[:, 0], gpts[:, 1])
            in_band = dd[keep] <= band_here[keep] + 0.5  # tile-edge points inside the road band get the bridge fill too
            gz[in_band] += cl_corr[near_i[keep][in_band]]
            if deck:  # ... and those on the road get the deck height; on the verge, blend deck edge -> terrain
                dk, jk = dd[keep], near_i[keep]
                hk = half_at(gpts, jk)
                on_road = dk <= hk
                gz[on_road] = deck_height(gpts[on_road], jk[on_road])
                vg = (dk > hk) & (dk < hk + VERGE)
                if vg.any():
                    p, j = gpts[vg], jk[vg]
                    side = np.sign(((p - cl[j]) * cl_left[j]).sum(axis=1))
                    edge_pt = cl[j] + cl_left[j] * (side * hk[vg])[:, None]
                    if mid_d is None:
                        w_t = (dk[vg] - hk[vg]) / VERGE
                        gz[vg] = (1 - w_t) * deck_height(edge_pt, j) + w_t * gz[vg]
                    else:  # the same verge profile as the ribbon's (ditch or shoulder)
                        dz, om, w = (np.where(side > 0, a[j], b[j]) for a, b in zip(mid_d[0], mid_d[1]))
                        gz[vg] = verge_height(dk[vg] - hk[vg], deck_height(edge_pt, j), gz[vg], dz, om, w)

            r = rib[(rib_tile[:, 0] == ix) & (rib_tile[:, 1] == iy)]
            pts = np.vstack([np.column_stack([gpts, gz]), r])
            pts = pts[~np.isnan(pts[:, 2])]

            tri = Delaunay(pts[:, :2], qhull_options="QJ Qbb").simplices
            # counter-clockwise in (E, N) = (X, -Y), i.e. upward-facing
            a, b, cc = pts[tri[:, 0], :2], pts[tri[:, 1], :2], pts[tri[:, 2], :2]
            cross = (b[:, 0] - a[:, 0]) * (-(cc[:, 1] - a[:, 1])) - (-(b[:, 1] - a[:, 1])) * (cc[:, 0] - a[:, 0])
            tri[cross < 0] = tri[cross < 0][:, [0, 2, 1]]
            tri = tri[np.abs(cross) > 1e-9]

            cen = pts[tri].mean(axis=1)
            dc, jc = tree.query(cen[:, :2])
            hc = half_at(cen[:, :2], jc)
            on_road = dc < hc
            mats = {}
            for name in np.unique(surf_d[jc[on_road]]) if on_road.any() else []:
                mats[f"road_{name}"] = tri[on_road & (surf_d[jc] == name)]
            off = ~on_road
            if extra_road is not None and off.any():  # road areas beyond the band: side roads, corners, widenings
                ex = np.full(len(tri), None, dtype=object)
                ex[off] = extra_road(cen[off, 0], cen[off, 1])
                for name in {n for n in ex[off] if n is not None}:
                    k = off & (ex == name)
                    mats[f"road_{name}"] = (
                        np.vstack([mats[f"road_{name}"], tri[k]]) if f"road_{name}" in mats else tri[k]
                    )
                off &= ex == None  # noqa: E711
            vg = off & (dc < hc + VERGE)
            if look_d is not None and vg.any():  # a lined ditch's verge: its own material
                on_left = ((cen[:, :2] - cl[jc]) * cl_left[jc]).sum(axis=1) >= 0
                lk = np.where(on_left, look_d[0][jc], look_d[1][jc])
                for name in sorted({x for x in lk[vg] if x is not None}):
                    mats[name] = tri[vg & (lk == name)]
                vg &= lk == None  # noqa: E711 (object array)
            mats["verge"] = tri[vg]
            mats["terrain"] = tri[off & (dc >= hc + VERGE)]
            tiles.append(Tile(ix, iy, pts, _face_normal_sums(pts, tri), mats))
            if verbose:
                n_road = sum(len(v) for k, v in mats.items() if k.startswith("road_"))
                print(f"  tile {ix:+d},{iy:+d}: {len(pts):,} verts, {len(tri):,} tris, road {n_road:,}")
    _merge_edge_normals(tiles)
    return tiles


def _merge_edge_normals(tiles: list[Tile]) -> None:
    """Sum face-normal contributions of vertices shared by several tiles, then normalise.

    Each tile only sees its own triangles, so edge vertices would get one-sided normals and show a
    shading seam. Shared vertices have identical positions, so they are matched by position.
    """
    acc: dict[tuple[float, float], np.ndarray] = {}
    edges = []
    for t in tiles:
        p = t.positions
        fx, fy = p[:, 0] / TILE, p[:, 1] / TILE
        on = (np.abs(fx - np.round(fx)) < 1e-9) | (np.abs(fy - np.round(fy)) < 1e-9)
        idx = np.where(on)[0]
        keys = [(round(float(x), 3), round(float(y), 3)) for x, y in p[idx, :2]]
        for k, i in zip(keys, idx):
            acc[k] = acc.get(k, 0) + t.normals[i]
        edges.append((idx, keys))
    for t, (idx, keys) in zip(tiles, edges):
        for k, i in zip(keys, idx):
            t.normals[i] = acc[k]
        n = t.normals
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def _face_normal_sums(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Area-weighted (unnormalised) vertex normal sums in the stage frame, pointing up (+Z)."""
    # work in right-handed (E, N, U) = (X, -Y, Z), then map back
    q = np.column_stack([p[:, 0], -p[:, 1], p[:, 2]])
    fn = np.cross(q[tri[:, 1]] - q[tri[:, 0]], q[tri[:, 2]] - q[tri[:, 0]])
    vn = np.zeros_like(q)
    for k in range(3):
        np.add.at(vn, tri[:, k], fn)
    vn[:, 1] *= -1  # back to stage frame (Y south)
    return vn
