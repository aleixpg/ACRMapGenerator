"""Procedural roadside: ditches, guardrails and retaining walls placed by rules on the terrain beside the road.

Plausible, not surveyed. No open data maps ditches or guardrails (docs/data-sources.md), so the rules read the LiDAR
terrain model across the road at every centreline sample (2 m), on each side, from the road edge outward:

- **ditch** (cuneta) on the cut side: the ground 2-5 m beyond the edge stands CUT_RISE m or more above the edge. The
  verge becomes a shallow rounded trough (export/terrain_mesh.py VergeProfile: cosine curves from the edge down to the
  bottom and up to the terrain), faded in and out over DITCH_TAPER m at the ends of a run (a deeper ditch already in
  the terrain stays). Its size follows the real terrain: about ditch_depth_m deep, more where the cut beside it rises
  higher or the road is steeper (more water to carry: DITCH_SIZE_*), wandering a little, its bottom further out the
  deeper it is (DITCH_OM). A placed run can set its own depth. The ditch is lined (ditch_finish, or the run's own
  finish: concrete or gravel): its verge triangles get their own ground material (verge_look), which the builder
  draws with that texture. Physics stays the verge's.
- **guardrail** where the ground falls guardrail_drop_m or more within DROP_REACH m of the edge, and over bridges
  (both sides). The verge there becomes a level shoulder (fading out over SHOULDER_TAPER m beyond the run), and a
  W-beam on posts stands GUARD_OFFSET m beyond the edge. At both ends the beam slopes down into the ground over
  GUARD_RAMP m (a sloped end, abatimiento).
- **retaining wall** at the foot of a cut steeper than wall_min_slope_deg right next to the road, its face at the
  verge's outer edge (behind the ditch), as high as the slope behind it rises (WALL_*). Its top is one even line
  along the run (wall_top): at least WALL_TOP_MIN above the road, also where the wall stands lower than the road.

Runs are cleaned along the road (short gaps closed, short pieces dropped) and nothing is placed where a side road
leaves. Guardrails and walls go into the Stage IR as `objects` in the builder's object format (templates + instances,
box colliders, render prototypes in render/objects.glb), the same path DR2 objects take; ditches only change the
ground. The guardrail template names the game's own guardrail mesh and material (acr_render), which the builder draws
instead of the home-made mesh when it can read the game. Small variations (the ditches' depth and width) come from a
generator seeded by the stage, so a rebuild gives the same result.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter, uniform_filter1d
from scipy.spatial import cKDTree

from .terrain_mesh import VERGE, VERGE_MID, VergeProfile

STEP = 2.0  # m between the samples the rules read (the centreline's spacing)
OFFSETS = np.arange(0.5, 8.01, 0.5)  # m beyond the road edge where the terrain is read
CUT_RISE = 0.5  # m: ground this far above the edge, 2-5 m out (median), is a cut: ditch side
CUT_BAND = (2.0, 5.0)
DROP_REACH = 6.0  # m beyond the edge where a drop counts
DROP_BAND = (1.0, DROP_REACH)
WALL_FOOT = VERGE  # m beyond the edge: the wall's face (the verge's outer row)
WALL_SLOPE_RUN = 1.5  # m beyond the foot over which the cut's slope is measured
WALL_MIN_RISE = 1.2  # m the cut must rise over that run as well
WALL_BACK = 1.0  # m behind the face where the wall's top meets the slope
WALL_TOP_EXTRA = 0.3  # m the wall stands above the slope there
WALL_HEIGHT = (0.8, 3.0)  # m, clipped
WALL_SINK = 0.3  # m the wall reaches below its foot (no gap on uneven ground)
WALL_THICK = 0.6  # m
WALL_SEG = 2.0  # m per wall piece
WALL_TOP_SMOOTH = 12.0  # m along the road over which a wall's top line is evened out
WALL_TOP_MIN = 0.6  # m: a wall's top at least this far above the road's edge (one whose foot is lower too)
WALL_SHOW = 0.3  # m: ... and at least this far above the ground at its face
GUARD_OFFSET = VERGE_MID  # m beyond the edge: the guardrail's post line (on the level shoulder)
SHOULDER_DZ = -0.03  # m: the shoulder under a guardrail, relative to the edge
GUARD_SEG = 4.0  # m per guardrail piece (post spacing); shorter in bends (MAX_SAG)
FINE = 0.5  # m between the points a run's pieces are cut from
MAX_SAG = 0.04  # m a straight piece may stray from the curved line it follows
WALL_FOOT_SMOOTH = 9  # points (FINE apart) of running median on a wall's foot height
GUARD_BRIDGE_EXTEND = 6.0  # m of guardrail beyond each end of a bridge
GUARD_END_EXTEND = 4.0  # m a guardrail run is lengthened at each end (its approach)
JUNCTION_GAP = 8.0  # m: nothing within this of a side road (measured from its points beyond the road edge)
DEPTH_VARIATION = 0.12  # ditch depth +-12 %, wandering over ~20 m and ~7 m
OM_VARIATION = 0.08  # m the ditch bottom wanders around its offset (steeper or gentler sides)
DITCH_OM = 0.75  # m beyond the edge: the bottom of a ditch DITCH_REF_DEPTH deep (gentle sides: about 15 degrees)
DITCH_REF_DEPTH = 0.12  # m; a deeper ditch has its bottom further out (by the square root of the depth ratio) ...
DITCH_OM_RANGE = (0.5, 1.0)  # m ... within this, leaving the outer side at least 0.5 m to climb to the terrain
# (m the ground 2-5 m beyond the edge stands above it, size factor): a higher cut sheds more water into the ditch
DITCH_SIZE_CUT = ((0.5, 1.5, 3.5), (0.8, 1.0, 1.3))
DITCH_SIZE_GRADE = ((0.02, 0.10), (1.0, 1.15))  # (road grade, factor): water runs faster down a steep road
DITCH_SIZE_SMOOTH = 20.0  # m along the road over which the size is evened out
DITCH_FINISHES = ("concrete", "gravel")  # linings; the terrain mesh material of a lined ditch is ditch_<finish>
NOISE_KNOTS = ((20.0, 0.6), (7.0, 0.4))  # (m between random knots, weight): the wandering
DITCH_TAPER = 6.0  # m over which a ditch fades in and out at the ends of its run
SHOULDER_TAPER = 6.0  # m beyond a guardrail run over which its level shoulder fades out
GUARD_RAMP = 8.0  # m of sloped end at each end of a guardrail run (at most a third of the run)
GUARD_RAMP_DROP = 0.8  # m the beam's base sinks over the ramp: its top (0.75 m) ends in the ground
# (close gaps shorter than, drop runs shorter than) in metres along the road
CLEAN = {"ditch": (6.0, 10.0), "guardrail": (12.0, 16.0), "wall": (6.0, 8.0)}
SIDES = {"left": 1.0, "right": -1.0}


def _half_widths(hw) -> dict[str, np.ndarray]:
    """Each side's half width per sample (m from the line to that side's edge): hw is (left, right), as the road's
    edges are measured or drawn on each side on its own (process/centreline.stage_edges), or one array for both."""
    if isinstance(hw, tuple):
        return {"left": np.asarray(hw[0], dtype=float), "right": np.asarray(hw[1], dtype=float)}
    a = np.asarray(hw, dtype=float)
    return {"left": a, "right": a}


GUARD_TEMPLATE, WALL_TEMPLATE = "acrmg_guardrail", "acrmg_retaining_wall"
# The game's own guardrail (builder: acr_render): a 4 m piece, posts at 2 and 4 m, the W-beam (0.43-0.73 m high) on the
# +z side in its frame. Turned half round about y and moved 4 m along: posts at 0 and 2 m on the post line (z = 0) and
# the beam towards the road (-z), as our own mesh; consecutive pieces share no post.
GUARD_GAME = {
    "mesh": "/Game/Props/Guardrails/MetalGuardrailA/SM_MetalGuardrailASimpleCenter",
    "material": "/Game/Props/Guardrails/MetalGuardrailA/MI_MetalGuardrailA",
    "transform": {"position": [4.0, 0.0, -0.25], "rotation": [0.0, 1.0, 0.0, 0.0], "scale": None, "matrix": None},
}
GUARD_WALL, WALL_WALL = "PM_WallMetalGuardrail", "PM_WallRock"  # ACR wall materials (registered)


@dataclass
class Plan:
    """What goes where along the road, per side ("left" / "right"), at the centreline samples."""

    s: np.ndarray  # m along the centreline
    ditch_depth: dict[str, np.ndarray]  # m below the edge, 0 = no ditch
    ditch_om: dict[str, np.ndarray]  # m beyond the edge: the ditch bottom
    ditch_w: dict[str, np.ndarray]  # 0..1: the ditch faded in and out at the ends of a run
    guardrail: dict[str, np.ndarray]  # bool
    wall_height: dict[str, np.ndarray]  # m above the foot, 0 = no wall
    excluded: dict[str, np.ndarray]  # bool: side road mouths
    runs: list[dict] = field(default_factory=list)  # {kind, side, from_m, to_m}, a ditch's {finish} too
    ditch_finish: dict[str, np.ndarray] = field(default_factory=dict)  # lining per sample (object), None = no ditch

    def verge_look(self) -> tuple[np.ndarray, np.ndarray]:
        """(left, right) terrain mesh material per sample for terrain_mesh's verge: ditch_<finish> along a lined ditch,
        None elsewhere (the plain verge)."""
        out = []
        for side in ("left", "right"):
            f = self.ditch_finish.get(side, np.full(len(self.s), None, dtype=object))
            out.append(np.array([None if x is None else f"ditch_{x}" for x in f], dtype=object))
        return out[0], out[1]

    def verge_mid(self) -> tuple[VergeProfile, VergeProfile]:
        """(left, right) verge profile per sample for terrain_mesh: the ditches (rounded, wandering, faded at the ends
        of a run), the level shoulder under guardrails (fading out beyond them), nothing elsewhere."""
        out = []
        n_fade = int(round(SHOULDER_TAPER / STEP))
        for side in ("left", "right"):
            dz, om, w = np.full(len(self.s), np.nan), np.full(len(self.s), VERGE_MID), np.zeros(len(self.s))
            d = self.ditch_depth[side] > 0
            dz[d], om[d], w[d] = -self.ditch_depth[side][d], self.ditch_om[side][d], self.ditch_w[side][d]
            g = self.guardrail[side]
            free = ~d & ~g & ~self.excluded[side]
            for a, b in _runs(g):
                for k in range(1, n_fade + 1):  # beyond each end, while nothing else is there
                    for i in (a - k, b + k):
                        if 0 <= i < len(g) and free[i] and 1 - k / (n_fade + 1) > w[i]:
                            dz[i], om[i], w[i] = SHOULDER_DZ, VERGE_MID, 1 - k / (n_fade + 1)
            dz[g], om[g], w[g] = SHOULDER_DZ, VERGE_MID, 1.0
            out.append(VergeProfile(dz, om, w))
        return out[0], out[1]

    def summary(self) -> dict:
        tot: dict[str, float] = {}
        for r in self.runs:
            tot[r["kind"]] = tot.get(r["kind"], 0.0) + r["to_m"] - r["from_m"]
        return {k: round(v, 1) for k, v in sorted(tot.items())}


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Index runs [a, b] (inclusive) of True."""
    m = np.r_[False, mask, False].astype(np.int8)
    d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0] - 1))


def clean(mask: np.ndarray, step: float, close_m: float, min_m: float) -> np.ndarray:
    """Close gaps shorter than close_m between runs, then drop runs shorter than min_m."""
    out = mask.copy()
    runs = _runs(out)
    for (_, b0), (a1, _) in zip(runs, runs[1:]):
        if (a1 - b0 - 1) * step < close_m:
            out[b0 + 1 : a1] = True
    for a, b in _runs(out):
        if (b - a + 1) * step < min_m:
            out[a : b + 1] = False
    return out


def _extend(mask: np.ndarray, n: int, stop: np.ndarray) -> np.ndarray:
    """Lengthen each run by n samples at both ends, not into stop."""
    out = mask.copy()
    for a, b in _runs(mask):
        for i in range(a - 1, max(a - n, 0) - 1, -1):
            if stop[i]:
                break
            out[i] = True
        for i in range(b + 1, min(b + n, len(mask) - 1) + 1):
            if stop[i]:
                break
            out[i] = True
    return out


def _band(lo: float, hi: float) -> np.ndarray:
    return (OFFSETS >= lo - 1e-9) & (OFFSETS <= hi + 1e-9)


def _at(o: float) -> int:
    return int(np.argmin(np.abs(OFFSETS - o)))


def _left(xy: np.ndarray) -> np.ndarray:
    """Unit left normals of a line in (E, N)."""
    d = np.gradient(xy, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    return np.column_stack([-d[:, 1], d[:, 0]])


def _seed(name: str) -> int:
    return zlib.crc32(name.encode("utf-8"))


def _wander(rng, s: np.ndarray) -> np.ndarray:
    """Smooth random values in about -1..1 along s: NOISE_KNOTS octaves of random knots, linearly interpolated."""
    out = np.zeros(len(s))
    for spacing, weight in NOISE_KNOTS:
        knots = np.arange(0, s[-1] + spacing, spacing)
        out += weight * np.interp(s, knots, rng.uniform(-1.0, 1.0, len(knots)))
    return out


def _taper(mask: np.ndarray, n: int) -> np.ndarray:
    """0..1 per sample: 1 inside the runs of mask, rising over n samples from each end (cosine), 0 outside."""
    w = np.zeros(len(mask))
    for a, b in _runs(mask):
        k = np.arange(b - a + 1)
        edge = np.minimum(k, b - a - k) + 1  # samples from the nearer end, 1-based
        w[a : b + 1] = 0.5 - 0.5 * np.cos(np.pi * np.clip(edge / (n + 1), 0.0, 1.0))
    return w


def plan_roadside(
    dtm,
    cl: np.ndarray,  # (n, 3) E, N, deck height
    hw,  # (left, right) m from the line to each side's edge per sample (or one array for both)
    crossfall: np.ndarray,  # rise per m towards the left
    cfg,  # core.stage.RoadsideConfig
    structures: list[dict] = (),
    side_roads: list[np.ndarray] = (),  # side road lines (E, N)
    seed: str = "",
    runs: list[dict] | None = None,  # placed runs {kind, side, from_m, to_m}: where they go instead of the rules
    # (a ditch's depth_m and finish, when set: its own depth and lining)
) -> Plan:
    """Where the ditches, guardrails and walls go along the road and how they are shaped. By the rules, or where
    `runs` puts them (placed once by the rules and edited since: core.stage.RoadsideRun); either way the ditches'
    size (unless a run sets its depth), the walls' height and the guardrails' shoulder come from the terrain there,
    and only the kinds turned on in cfg are placed."""
    n = len(cl)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))]
    hws = _half_widths(hw)

    def given(kind: str, side: str, key: str | None = None):
        """Where the runs of a kind lie on a side (bool per sample); with key, also that key's value per sample
        (object, None where a run leaves it unset; a later run wins where runs overlap)."""
        m, v = np.zeros(n, dtype=bool), np.full(n, None, dtype=object)
        for r in runs or ():
            if r["kind"] == kind and r["side"] == side:
                a, b = sorted((r["from_m"], r["to_m"]))
                k = (s >= a - 1e-6) & (s <= b + 1e-6)
                m |= k
                if key is not None:
                    v[k] = r.get(key)
        return m if key is None else (m, v)

    # the road's grade, evened out along the road: a ditch beside a steep road carries more water
    win = max(3, int(round(DITCH_SIZE_SMOOTH / STEP)) | 1)
    grade = uniform_filter1d(np.abs(np.gradient(cl[:, 2], s)) if n > 1 else np.zeros(n), win, mode="nearest")

    left = _left(cl[:, :2])
    bridge = np.zeros(n, dtype=bool)
    for st in structures:
        bridge |= (s >= st["from_m"]) & (s <= st["to_m"])
    bridge_guard = np.zeros(n, dtype=bool)
    for st in structures:
        bridge_guard |= (s >= st["from_m"] - GUARD_BRIDGE_EXTEND) & (s <= st["to_m"] + GUARD_BRIDGE_EXTEND)

    # side road mouths: their points beyond the road's edge (not the part on the road itself)
    mouth_tree = None
    if len(side_roads):
        pts = []
        for line in side_roads:
            ls = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
            t = np.arange(0, ls[-1] + 1e-9, 1.0)
            pts.append(np.column_stack([np.interp(t, ls, line[:, 0]), np.interp(t, ls, line[:, 1])]))
        pts = np.vstack(pts)
        d_cl, j_cl = cKDTree(cl[:, :2]).query(pts)
        pts = pts[d_cl > np.maximum(hws["left"], hws["right"])[j_cl] + 1.0]
        if len(pts):
            mouth_tree = cKDTree(pts)

    rng = np.random.default_rng(_seed(seed))
    min_slope = np.tan(np.radians(cfg.wall_min_slope_deg))
    ditch, ditch_om, ditch_w, ditch_fin, guard, wall, excluded = {}, {}, {}, {}, {}, {}, {}
    for side, sg in SIDES.items():
        h = hws[side]
        edge = cl[:, :2] + left * (sg * h)[:, None]
        z_edge = cl[:, 2] + crossfall * sg * h
        p = edge[:, None, :] + (sg * left)[:, None, :] * OFFSETS[None, :, None]
        zs = dtm.sample(p[..., 0].ravel(), p[..., 1].ravel()).reshape(n, len(OFFSETS))
        rise = zs - z_edge[:, None]  # (n, offsets): terrain above the road edge
        valid = ~np.isnan(rise).any(axis=1)
        rise = np.where(np.isnan(rise), 0.0, rise)

        ex = np.zeros(n, dtype=bool)
        if mouth_tree is not None:
            probe = edge + (sg * left) * 2.0
            ex = mouth_tree.query(probe, distance_upper_bound=JUNCTION_GAP)[0] < JUNCTION_GAP
        excluded[side] = ex
        stop = ex | ~valid

        g = np.zeros(n, dtype=bool)
        if cfg.guardrails and runs is not None:
            g = given("guardrail", side)
        elif cfg.guardrails:
            drop = rise[:, _band(*DROP_BAND)].min(axis=1) <= -cfg.guardrail_drop_m
            g = clean(drop & ~stop & ~bridge, STEP, *CLEAN["guardrail"]) | bridge_guard
            g = _extend(g, int(round(GUARD_END_EXTEND / STEP)), stop) & ~ex
            g = clean(g, STEP, 0.0, CLEAN["guardrail"][1])
        guard[side] = g

        d, om, dw = np.zeros(n), np.full(n, VERGE_MID), np.zeros(n)
        fin = np.full(n, None, dtype=object)
        depth_var, om_var = _wander(rng, s), _wander(rng, s)  # drawn for every side, so turning ditches off on one
        if cfg.ditches:  # side does not change the other's
            cut_rise = np.median(rise[:, _band(*CUT_BAND)], axis=1)
            want, fin = np.full(n, None, dtype=object), np.full(n, None, dtype=object)
            if runs is not None:
                k, want = given("ditch", side, "depth_m")
                fin = given("ditch", side, "finish")[1]
                k &= ~g  # the guardrail's level shoulder wins
            else:
                k = clean((cut_rise >= CUT_RISE) & ~stop & ~bridge & ~g, STEP, *CLEAN["ditch"])
            size = np.interp(cut_rise, *DITCH_SIZE_CUT) * np.interp(grade, *DITCH_SIZE_GRADE)
            size = uniform_filter1d(median_filter(size, size=win, mode="nearest"), win, mode="nearest")
            auto = cfg.ditch_depth_m * size * (1.0 + DEPTH_VARIATION * depth_var)
            own = np.array([np.nan if x is None else float(x) for x in want])
            d = np.where(k, np.where(np.isnan(own), auto, own), 0.0)
            reach = DITCH_OM * np.sqrt(np.maximum(d, 1e-6) / DITCH_REF_DEPTH) + OM_VARIATION * om_var
            om = np.where(k, np.clip(reach, *DITCH_OM_RANGE), VERGE_MID)
            dw = _taper(k, int(round(DITCH_TAPER / STEP)))
            fin = np.where(k, np.where(fin == None, cfg.ditch_finish, fin), None)  # noqa: E711 (object array)
        ditch[side], ditch_om[side], ditch_w[side], ditch_fin[side] = d, om, dw, fin

        h = np.zeros(n)
        if cfg.walls:
            foot = rise[:, _at(WALL_FOOT)]
            up = rise[:, _at(WALL_FOOT + WALL_SLOPE_RUN)] - foot
            steep = (up / WALL_SLOPE_RUN >= min_slope) & (up >= WALL_MIN_RISE)
            k = given("wall", side) if runs is not None else clean(steep & ~stop & ~bridge & ~g, STEP, *CLEAN["wall"])
            top = rise[:, _at(WALL_FOOT + WALL_BACK)] - foot + WALL_TOP_EXTRA
            hh = np.clip(top, *WALL_HEIGHT)
            for a, b in _runs(k):  # one height trend per run: a running median over ~10 m
                seg = hh[a : b + 1]
                hh[a : b + 1] = [np.median(seg[max(0, i - 2) : i + 3]) for i in range(len(seg))]
            h = np.where(k, hh, 0.0)
        wall[side] = h

    plan = Plan(s, ditch, ditch_om, ditch_w, guard, wall, excluded, ditch_finish=ditch_fin)
    for side in SIDES:
        for kind, mask in (("ditch", ditch[side] > 0), ("guardrail", guard[side]), ("wall", wall[side] > 0)):
            for a, b in _runs(mask):
                r = {"kind": kind, "side": side, "from_m": float(s[a]), "to_m": float(s[b])}
                if kind == "ditch":
                    r["finish"] = ditch_fin[side][a]
                plan.runs.append(r)
    plan.runs.sort(key=lambda r: (r["from_m"], r["side"], r["kind"]))
    return plan


# ---- objects (Stage IR) -------------------------------------------------------------------------------------------


def _box(x0, x1, y0, y1, z0, z1, bottom: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Axis-aligned box as flat-shaded triangles, outward normals, counter-clockwise from outside."""
    faces = [  # (normal, four corners counter-clockwise seen from outside)
        ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]),
        ((-1, 0, 0), [(x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (x0, y0, z0)]),
        ((0, 1, 0), [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)]),
        ((0, 0, 1), [(x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (x0, y0, z1)]),
        ((0, 0, -1), [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)]),
    ]
    if bottom:
        faces.append(((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]))
    return _quads(faces)


def _quads(faces) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos, nrm, tri = [], [], []
    for n, q in faces:
        b = len(pos)
        pos += q
        nrm += [n] * 4
        tri += [(b, b + 1, b + 2), (b, b + 2, b + 3)]
    pos, nrm, tri = np.array(pos, float), np.array(nrm, float), np.array(tri, np.int64)
    # make every triangle wind counter-clockwise around its stated normal
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    flip = (np.cross(b - a, c - a) * nrm[tri[:, 0]]).sum(axis=1) < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    return pos, nrm, tri


def _merge(*parts) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos, nrm, tri, off = [], [], [], 0
    for p, n, t in parts:
        pos.append(p)
        nrm.append(n)
        tri.append(t + off)
        off += len(p)
    return np.vstack(pos), np.vstack(nrm), np.vstack(tri)


# W-beam cross-section (y up, z across; the road at -z): bottom edge to top edge, 0.31 m tall, top 0.75 m
W_PROFILE = np.array([(0.44, -0.12), (0.50, -0.20), (0.565, -0.14), (0.625, -0.14), (0.69, -0.20), (0.75, -0.12)])
POST = (0.05, -0.40, 0.70)  # half width, bottom, top (m)


def guardrail_mesh(length: float = GUARD_SEG) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One guardrail piece in template space: x along the rail 0..length, y up from the ground, the road at -z.
    A W-beam (both faces) on a spacer and a post at each end."""
    faces = []
    for (y0, z0), (y1, z1) in zip(W_PROFILE, W_PROFILE[1:]):
        dy, dz = y1 - y0, z1 - z0
        n = np.array([0.0, dz, -dy]) / np.hypot(dy, dz)  # in (x, y, z): faces the road (-z) side
        if n[2] > 0:
            n = -n
        front = [(0, y0, z0), (length, y0, z0), (length, y1, z1), (0, y1, z1)]
        faces.append((tuple(n), front))
        faces.append((tuple(-n), front[::-1]))
    beam = _quads(faces)
    w, yb, yt = POST
    parts = [beam]
    for x in (0.0, length):
        parts.append(_box(x - w, x + w, yb, yt, -w, w))
        parts.append(_box(x - w, x + w, 0.50, 0.69, -0.12, -w))  # spacer
    return _merge(*parts)


def wall_mesh(length: float = WALL_SEG) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One wall piece in template space: x along the wall 0..length, y 0..1 (scaled to the height), the face to the
    road at z = 0, the wall behind it (+z)."""
    return _box(0.0, length, 0.0, 1.0, 0.0, WALL_THICK)


def templates() -> dict:
    """Object templates in the builder's format (docs/stage-ir.md "objects"): one static body, one box collider."""

    def tpl(name, dims, centre, shape_class, wall, game=None):
        return {
            **({"acr_render": game} if game else {}),
            "source": "acr-map-generator roadside",
            "renderables": [name],
            "inactive_subentities": 0,
            "constraints": 0,
            "bodies": [
                {
                    "sub_entity": name,
                    "static": True,
                    "renderable": name,
                    "shapes": [
                        {
                            "id": f"{name}_col",
                            "kind": "box",
                            "dimensions": {"width": dims[0], "height": dims[1], "length": dims[2], "shell": 0.0},
                            "transform": {
                                "position": list(centre),
                                "rotation": [0, 0, 0, 1],
                                "scale": None,
                                "matrix": None,
                            },
                            "shape_class": shape_class,
                            "dr2_material": None,
                            "acr_wall": wall,
                            "breaks_on_impulse": None,
                            "mesh_file": None,
                        }
                    ],
                }
            ],
        }

    return {
        # collider: the whole rail height from the ground, thick enough not to tunnel through
        GUARD_TEMPLATE: tpl(
            GUARD_TEMPLATE, (GUARD_SEG, 0.8, 0.32), (GUARD_SEG / 2, 0.35, -0.11), "sArmco", GUARD_WALL, GUARD_GAME
        ),
        WALL_TEMPLATE: tpl(
            WALL_TEMPLATE, (WALL_SEG, 1.0, WALL_THICK), (WALL_SEG / 2, 0.5, WALL_THICK / 2), "sConcrete", WALL_WALL
        ),
    }


def wall_top(foot_rel: np.ndarray, height: np.ndarray, step: float) -> np.ndarray:
    """A wall's top along its run, in m above the road's edge: one even line (the planned top, foot + height, smoothed
    over WALL_TOP_SMOOTH m) that never comes lower than WALL_TOP_MIN above the road nor WALL_SHOW above the ground at
    the face. foot_rel: the ground at the face above the road's edge; height: the planned height above the foot
    (Plan.wall_height); step: m between the samples."""
    w = max(3, int(round(WALL_TOP_SMOOTH / step)) | 1)
    want = uniform_filter1d(median_filter(foot_rel + height, size=w, mode="nearest"), w, mode="nearest")
    need = np.maximum(foot_rel + WALL_SHOW, WALL_TOP_MIN)
    # a running mean of a running max over the same window is smooth and never below the values themselves
    floor = uniform_filter1d(maximum_filter1d(need, w, mode="nearest"), w, mode="nearest")
    return np.maximum(want, floor)


def _running_median(v: np.ndarray, n: int) -> np.ndarray:
    h = n // 2
    return np.array([np.median(v[max(0, i - h) : i + h + 1]) for i in range(len(v))])


def pieces(xy: np.ndarray, seg: float) -> list[tuple[int, int]]:
    """Split a line (points FINE m apart) into straight pieces (index pairs) at most seg m long, each short enough
    that the line strays at most MAX_SAG m from it: shorter pieces in tight bends, so a guardrail on the outside of
    a hairpin does not cut its chords into the road."""
    out, i, n = [], 0, len(xy)
    while i < n - 1:
        best = i + 1
        for j in range(i + 2, n):
            c = xy[j] - xy[i]
            length = float(np.hypot(*c))
            if length > seg + 1e-6:
                break
            mid = xy[i + 1 : j] - xy[i]
            sag = np.abs(mid[:, 0] * c[1] - mid[:, 1] * c[0]) / max(length, 1e-9)
            if sag.max() > MAX_SAG:
                break
            best = j
        out.append((i, best))
        i = best
    return out


def _quat(m: np.ndarray) -> list[float]:
    """Unit quaternion [x, y, z, w] of a rotation matrix whose columns are the rotated axes."""
    t = np.trace(m)
    if t > 0:
        k = 0.5 / np.sqrt(t + 1.0)
        q = [(m[2, 1] - m[1, 2]) * k, (m[0, 2] - m[2, 0]) * k, (m[1, 0] - m[0, 1]) * k, 0.25 / k]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        k = 2.0 * np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        q = [0.25 * k, (m[0, 1] + m[1, 0]) / k, (m[0, 2] + m[2, 0]) / k, (m[2, 1] - m[1, 2]) / k]
    elif m[1, 1] > m[2, 2]:
        k = 2.0 * np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        q = [(m[0, 1] + m[1, 0]) / k, 0.25 * k, (m[1, 2] + m[2, 1]) / k, (m[0, 2] - m[2, 0]) / k]
    else:
        k = 2.0 * np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        q = [(m[0, 2] + m[2, 0]) / k, (m[1, 2] + m[2, 1]) / k, 0.25 * k, (m[1, 0] - m[0, 1]) / k]
    q = np.array(q)
    return (q / np.linalg.norm(q)).tolist()


def piece_transform(a: np.ndarray, b: np.ndarray, away: np.ndarray, template_len: float, height: float = 1.0) -> dict:
    """Transform of one piece from a to b (IR frame: x east, y up, z south), template x along the piece, y up, +z
    away from the road (the plan direction `away`); scaled to the piece's length (and height)."""
    x = b - a
    length = float(np.linalg.norm(x))
    x = x / length
    up = np.array([0.0, 1.0, 0.0])
    y = up - x * (up @ x)
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    if z @ away < 0:  # +z = cross(x, up) points right of the piece: run it the other way (e.g. on the left side)
        return piece_transform(b, a, away, template_len, height)
    rot = np.column_stack([x, y, z])
    scale = [round(length / template_len, 5), round(height, 4), 1.0]
    return {
        "position": np.round(a, 3).tolist(),
        "rotation": np.round(_quat(rot), 6).tolist(),
        "scale": None if scale == [1.0, 1.0, 1.0] else scale,
        "matrix": None,
    }


def build_objects(
    plan: Plan,
    dtm,
    cl: np.ndarray,  # (n, 3) E, N, deck height (the plan's samples)
    hw,  # (left, right) half widths per sample, as plan_roadside's
    crossfall: np.ndarray,
    origin: tuple[float, float],  # IR origin (easting, northing)
    s0: float,
    s1: float,
) -> tuple[dict | None, dict, list[dict]]:
    """The IR `objects` block for the exported part s0..s1 (None when nothing is placed there), the render prototypes
    (template -> (positions, normals, triangles, material)) and the runs as lines (E, N) for a preview file."""
    s = plan.s
    left = _left(cl[:, :2])
    hws = _half_widths(hw)
    ox, oy = origin
    instances, lines = [], []
    used: set[str] = set()

    def at(t, arr):
        return np.interp(t, s, arr)

    def point(t: np.ndarray, sg: float, o: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Plan points o m beyond the edge, the edge height there, and the outward plan direction."""
        lx, ly = at(t, left[:, 0]), at(t, left[:, 1])
        nl = np.hypot(lx, ly)
        lx, ly = lx / nl, ly / nl
        h = at(t, hws["left" if sg > 0 else "right"])
        e = at(t, cl[:, 0]) + sg * lx * (h + o)
        n = at(t, cl[:, 1]) + sg * ly * (h + o)
        z_edge = at(t, cl[:, 2]) + at(t, crossfall) * sg * h
        return np.column_stack([e, n]), z_edge, np.column_stack([sg * lx, sg * ly])

    def ir(en: np.ndarray, z: np.ndarray) -> np.ndarray:
        return np.column_stack([en[:, 0] - ox, z, oy - en[:, 1]])

    for r in plan.runs:
        if r["kind"] == "ditch":
            continue
        a, b = max(r["from_m"], s0), min(r["to_m"], s1)
        if b - a < 1.0:
            continue
        sg = SIDES[r["side"]]
        guard = r["kind"] == "guardrail"
        seg = GUARD_SEG if guard else WALL_SEG
        tpl = GUARD_TEMPLATE if guard else WALL_TEMPLATE
        used.add(tpl)
        ramp = min(GUARD_RAMP, (b - a) / 3) if guard else 0.0
        cuts = [a, a + ramp, b - ramp, b] if ramp > 0 else [a, b]  # pieces break where the sloped ends begin
        run_line, i = [], 0
        for u0, u1 in zip(cuts, cuts[1:]):
            t = np.linspace(u0, u1, max(2, int(np.ceil((u1 - u0) / FINE)) + 1))
            if guard:
                en, z_edge, away = point(t, sg, GUARD_OFFSET)
                sink = np.clip((a + ramp - t) / ramp, 0, 1) + np.clip((t - (b - ramp)) / ramp, 0, 1) if ramp else 0.0
                z = z_edge + SHOULDER_DZ - GUARD_RAMP_DROP * sink
                hh = np.full(len(t), 1.0)
            else:
                en, z_edge, away = point(t, sg, WALL_FOOT)
                foot = dtm.sample(en[:, 0], en[:, 1])
                foot = _running_median(np.where(np.isnan(foot), z_edge, foot), WALL_FOOT_SMOOTH)
                z = z_edge + wall_top(foot - z_edge, at(t, plan.wall_height[r["side"]]), FINE)  # the even top
            p = ir(en, z)
            away3 = np.column_stack([away[:, 0], np.zeros(len(away)), -away[:, 1]])  # plan (E, N) -> IR (x, -, z)
            for ia, ib in pieces(en, seg):
                if guard:
                    tf = piece_transform(
                        p[ia], p[ib], away3[ia : ib + 1].mean(axis=0), seg, round(float(hh[ia : ib + 1].max()), 3)
                    )
                else:  # hung from the top line, reaching WALL_SINK below the ground at its face
                    x = (p[ib] - p[ia]) / np.linalg.norm(p[ib] - p[ia])
                    up = np.array([0.0, 1.0, 0.0]) - x * x[1]
                    up /= np.linalg.norm(up)
                    tall = round(float(((z - foot + WALL_SINK)[ia : ib + 1]).max() / up[1]), 3)
                    tf = piece_transform(
                        p[ia] - tall * up, p[ib] - tall * up, away3[ia : ib + 1].mean(axis=0), seg, tall
                    )
                instances.append(
                    {
                        "id": f"{r['kind']}_{r['side']}_{int(a)}_{i}",
                        "template": tpl,
                        "kind": "basic",
                        "tag": None,
                        "transform": tf,
                    }
                )
                i += 1
            run_line += en.tolist() if not run_line else en[1:].tolist()
        lines.append({**r, "from_m": a, "to_m": b, "line": run_line})

    meshes = {}
    if GUARD_TEMPLATE in used:
        meshes[GUARD_TEMPLATE] = (*guardrail_mesh(), "guardrail_metal")
    if WALL_TEMPLATE in used:
        meshes[WALL_TEMPLATE] = (*wall_mesh(), "retaining_wall_stone")
    if not instances:
        return None, {}, lines
    tpls = {k: v for k, v in templates().items() if k in used}
    obj = {
        "sources": {"producer": "acr-map-generator roadside (procedural: rules on the terrain model, not surveyed)"},
        "corridor_m": None,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "render": {
            "file": "render/objects.glb",
            "materials": None,
            "prototypes": len(meshes),
            "triangles": int(sum(len(m[2]) for m in meshes.values())),
        },
        "templates": tpls,
        "instances": instances,
        "runs": [
            {k: (round(v - s0, 1) if k in ("from_m", "to_m") else v) for k, v in r.items() if k != "line"}
            for r in lines
        ],
    }
    return obj, meshes, lines


def write_preview(path: Path, crs: str, plan: Plan, lines: list[dict], cl: np.ndarray, hw) -> None:
    """GeoJSON of what was placed (working CRS): guardrail / wall lines and ditch lines at their bottom, for a GIS
    or the app."""
    feats = [
        {
            "type": "Feature",
            "properties": {k: v for k, v in r.items() if k != "line"},
            "geometry": {"type": "LineString", "coordinates": np.round(r["line"], 2).tolist()},
        }
        for r in lines
    ]
    left = _left(cl[:, :2])
    hws = _half_widths(hw)
    for r in plan.runs:
        if r["kind"] != "ditch":
            continue
        k = (plan.s >= r["from_m"]) & (plan.s <= r["to_m"])
        sg = SIDES[r["side"]]
        xy = cl[k, :2] + left[k] * (sg * (hws[r["side"]][k] + VERGE_MID))[:, None]
        if len(xy) > 1:
            feats.append(
                {
                    "type": "Feature",
                    "properties": {**r, "depth_m": round(float(plan.ditch_depth[r["side"]][k].mean()), 2)},
                    "geometry": {"type": "LineString", "coordinates": np.round(xy, 2).tolist()},
                }
            )
    path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": crs}}, "features": feats}
        ),
        encoding="utf-8",
    )


# ---- placed runs: generated once by the rules, edited in the app (core.stage.RoadsideRun) --------------------------


def centreline_inputs(stage) -> dict | None:
    """The built centre line the roadside goes along (the IR export's): cl (E, N, deck height), hw (left, right):
    m to each side's edge as the export takes them (measured, or drawn by hand), crossfall, metres along it and its
    structures (bridges). None before the stage's centre line is built."""
    from ..core import manifest
    from ..process.centreline import stage_edges

    path = manifest.layer_path(stage.area, "centreline")
    if path is None or not path.exists():
        return None
    feat = json.loads(path.read_text(encoding="utf-8"))["features"][0]
    props = feat["properties"]
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    return {
        "cl": cl,
        "hw": stage_edges(stage, feat),
        "cf": np.array(props.get("crossfall", np.zeros(n)), dtype=float),
        "s": np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))],
        "structures": props.get("structures", []),
    }


def _metres(stage, cl: np.ndarray, s: np.ndarray) -> list[tuple[float, float, float]]:
    """Per stage-file run: (from_m, to_m) along cl and the further end's distance from it."""
    from pyproj import Transformer

    from ..core.placement import project

    runs = stage.config.roadside.runs or []
    if not runs:
        return []
    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    ends = np.array([p for r in runs for p in (r.start, r.end)], dtype=float)
    x, y = t.transform(ends[:, 0], ends[:, 1])
    m, d = project(np.column_stack([x, y]), cl[:, :2], s)
    return [
        (float(min(m[2 * i], m[2 * i + 1])), float(max(m[2 * i], m[2 * i + 1])), float(max(d[2 * i], d[2 * i + 1])))
        for i in range(len(runs))
    ]


def runs_in_metres(stage, cl: np.ndarray, s: np.ndarray) -> tuple[list[dict], list[str]]:
    """The stage file's placed runs as {kind, side, from_m, to_m, depth_m, finish} along cl, and a note for each one left out (an end
    further than MAX_OFF_M from the road: the line moved a lot since they were placed)."""
    from ..core.placement import MAX_OFF_M

    out, skipped = [], []
    for r, (a, b, far) in zip(stage.config.roadside.runs or [], _metres(stage, cl, s)):
        if far > MAX_OFF_M:
            skipped.append(f"{r.kind} on the {r.side} ({far:.0f} m from the road)")
        else:
            out.append(
                {"kind": r.kind, "side": r.side, "from_m": a, "to_m": b, "depth_m": r.depth_m, "finish": r.finish}
            )
    return out, skipped


def _lonlat(stage, cl: np.ndarray, s: np.ndarray, m: np.ndarray) -> np.ndarray:
    from pyproj import Transformer

    inv = Transformer.from_crs(stage.area.crs, "EPSG:4326", always_xy=True)
    lon, lat = inv.transform(np.interp(m, s, cl[:, 0]), np.interp(m, s, cl[:, 1]))
    return np.column_stack([lon, lat])


def generate_runs(stage) -> list[dict]:
    """The runs the rules place for the stage now (the kinds turned on in its [roadside]), as stage-file runs
    {kind, side, start: [lon, lat], end: [lon, lat]}: the ends on the centre line."""
    from ..core.raster import load_terrain
    from ..process.junctions import side_road_lines

    c = centreline_inputs(stage)
    if c is None:
        raise ValueError(f"{stage.name}: no centre line yet: Fetch the stage first (Route)")
    cfg = stage.config.roadside.model_copy(update={"runs": None})
    plan = plan_roadside(
        load_terrain(stage.area), c["cl"], c["hw"], c["cf"], cfg, c["structures"], side_road_lines(stage), stage.name
    )
    if not plan.runs:
        return []
    ends = _lonlat(stage, c["cl"], c["s"], np.array([m for r in plan.runs for m in (r["from_m"], r["to_m"])]))
    return [
        {"kind": r["kind"], "side": r["side"], "start": ends[2 * i].tolist(), "end": ends[2 * i + 1].tolist()}
        for i, r in enumerate(plan.runs)
    ]


def roadside_view(stage) -> dict:
    """The stage's roadside for the app's map: the built centre line (lat, lon, m, left_m / right_m to each side's
    edge), and the placed runs
    along it (their index in the stage file, from_m / to_m, length) or None while the build would place them by the
    rules (not generated yet)."""
    c = centreline_inputs(stage)
    rs = stage.config.roadside
    out: dict = {
        "built": c is not None,
        "kinds": {"ditch": rs.ditches, "guardrail": rs.guardrails, "wall": rs.walls},
        "offsets": {"ditch": VERGE_MID, "guardrail": GUARD_OFFSET, "wall": WALL_FOOT},
        "ditch": {
            "depth_m": rs.ditch_depth_m,
            "finish": rs.ditch_finish,
        },  # a ditch's depth (about) and lining unless set
        "runs": None,
    }
    if c is None:
        return out
    ll = _lonlat(stage, c["cl"], c["s"], c["s"])
    out["line"] = {
        "lat": np.round(ll[:, 1], 7).tolist(),
        "lon": np.round(ll[:, 0], 7).tolist(),
        "m": np.round(c["s"], 1).tolist(),
        "left_m": np.round(c["hw"][0], 2).tolist(),  # to each side's edge
        "right_m": np.round(c["hw"][1], 2).tolist(),
    }
    if rs.runs is not None:
        from ..core.placement import MAX_OFF_M

        out["runs"] = [  # the stage file's order: an edit names a run by its index
            {"i": i, **r.model_dump(), "from_m": round(a, 1), "to_m": round(b, 1), "off_road": far > MAX_OFF_M}
            for i, (r, (a, b, far)) in enumerate(zip(rs.runs, _metres(stage, c["cl"], c["s"])))
        ]
    return out
