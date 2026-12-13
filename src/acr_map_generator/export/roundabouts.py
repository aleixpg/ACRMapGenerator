"""Roundabouts drawn ([roundabouts], core/stage.py RoundaboutsConfig): their painted marks, kerbs and raised islands.

Each roundabout as the stage file has it (found by process/roundabouts.py, edited in the app), in the manner of a
Spanish road (Norma 8.2-IC); every mark follows one pattern, so they look alike from one island to the next:

- **ring**: the inner edge line continuous, EDGE_INSET_M in from the central island; the outer edge line the same in
  from the outer edge, broken at each arm (an island's carriageways and its corners' fillets; the openings of the arms
  without one); a dashed lane line on rings RING_LANE_MIN_W m wide or wider. The ring is road all round (Ri..Ro).
- **central island**: raised KERB_H_M with the game's kerb round it (the builder draws it: stage.json `kerbs`),
  grass inside.
- **painted island**: its triangle with rounded corners (CORNER_R_M), outlined, hatched inside: bars HATCH_W_M wide
  every HATCH_STEP_M m measured along the island's axis, at HATCH_ANGLE_DEG to it, HATCH_INSET_M in from the outline.
  Road under it.
- **kerbed island**: its lines from the hatching's tip (hatch_m before the nose) to its corners at the ring, the
  hatching between them before the nose, and the island itself KERB_SETBACK_M behind the lines, its corners rounded,
  raised KERB_H_M with the game's kerb round it.
- **give-way**: at each entry, a broken line GIVEWAY_W_M wide (GIVEWAY_DASH) across the entry lane GIVEWAY_OUT_M out
  from the ring's edge, and the give-way triangle TRIANGLE[2] m before it, its apex towards the driver.
- the route's own painted lines (export/road_lines.py) are left out on the ring and over the islands; its centre line
  is solid SOLID_BEFORE_M m before each island (no overtaking into the roundabout).
- **arms**: the whole ring is road, and every arm, the ones the route does not take too, for ARM_STUB_M m out from the
  ring (its mouth flared, the carriageways round an island), so none ends at the ring's edge.
- **the stage's limit**: the builder's respawn walls go round the ring and its arms ZONE_MARGIN_M m out
  (stage_contour: stage.json `contour`), so a spin on the far side of a ring or a few metres into an arm is not off
  the stage; elsewhere they stay where the builder puts them, CONTOUR_PUSH_M m outside the road's edges.

The marks go into the terrain mesh as road_line triangles (export/terrain_mesh.py MeshMarks: their outlines are mesh
vertices); the islands' ground is raised there (material island, terrain for the central one), so the car meets the
kerb; the kerbs themselves are drawn by the builder with the game's kerb (stage.json `kerbs`, docs/stage-ir.md).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from matplotlib.path import Path as MPath
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

from ..process.roundabouts import arc_length as _length
from ..process.roundabouts import resample as _resample

LINE_W_M = 0.15  # the islands' and the ring's lines
EDGE_INSET_M = 0.15  # the ring's edge lines this far in from its edges
HATCH_W_M = 0.40
HATCH_STEP_M = 1.6
HATCH_ANGLE_DEG = 45.0
HATCH_INSET_M = 0.30  # the hatching this far in from the lines
GIVEWAY_W_M = 0.40
GIVEWAY_DASH = (0.8, 0.4)  # m painted, m not
GIVEWAY_OUT_M = 0.6  # the give-way line this far out from the ring's outer edge
TRIANGLE = (3.6, 1.2, 4.0)  # the give-way triangle: length, base, m before the line
RING_LANE_DASH = (3.0, 4.0)
RING_LANE_MIN_W = 8.5  # a lane line on rings this wide or wider
KERB_H_M = 0.13  # the islands stand this high (the game's kerb: 0.134 m)
KERB_SETBACK_M = 0.4  # a kerbed island this far behind its lines
CORNER_R_M = 1.0  # the islands' corners rounded
MIN_KERB_AREA_M2 = 2.0  # a kerbed island smaller than this is painted instead
CLEAR_M = 1.0  # the route's own lines left out this far round an island
SOLID_BEFORE_M = 40.0  # the route's centre line solid this far before an island
PIECE_M = 4.0  # a painted line as polygons this long (simple polygons on curves)
POINT_STEP_M = 0.2  # mesh vertices along the marks' outlines
EDGE_POINT_STEP_M = 0.5  # ... along the ring's edges and the islands' ground
VIEW_STEP_M = 0.4  # the app's map: the marks' outlines a point every this far at most
ARM_STUB_M = 25.0  # each arm road this far out from the ring's outer edge
ARM_ROAD_W_M = 7.0  # an arm's road beyond its mouth
ARM_FLARE_M = 6.0  # its mouth narrowing from the ring's opening to ARM_ROAD_W_M over this length
ZONE_MARGIN_M = 15.0  # the stage's limit this far round a ring and its arms
CONTOUR_PUSH_M = 20.0  # ... and elsewhere this far outside the road's edges (the builder's own: StageBuild ContourPush)
CONTOUR_RES_M = 1.0  # the limit traced on a grid this fine (coarser on a big stage: CONTOUR_MAX_CELLS)
CONTOUR_MAX_CELLS = 25_000_000
CONTOUR_STEP_M = 4.0  # its points about this far apart
RAISE_EDGE_M = 0.03  # a raised island's edge: vertices this far either side, so it stands up sharply
FILLET_R_M = 10.0  # an arm's edges (road and line) curve into the ring's outer edge this round (less where no room)
ARM_END_GAP_M = 0.5  # an arm's own lines stop this far before its road ends
ARM_MATCH_M = 3.5  # an arm's side is the route's edge when that runs this near it (80 %, 2-12 m out from the ring)
ARM_MATCH_DEG = 25.0  # ... and along it, this many degrees at most apart (80 % of it)
MOUTH_DEG = 8.0  # an opening the route crosses the ring this far beside is the route's (_route_mouth)
ARM_BLEND_M = 6.0  # an island arm's carriageway edge narrows to the road beyond over this length
ROUTE_BLEND_M = 12.0  # ... and on the route's arm, bends onto the route's own edge line over this length
BEND_MAX_DEG = 40.0  # an island's axis leaves its nose at most this far off its straight line (the road's direction)
BEYOND_TURN_DEG = 45.0  # ... and goes on round the same curve past the nose this far at most, then straight
SAMPLE_M = 0.25  # an arm's edges a point every this far
RING_ROW_M = 1.0  # the terrain mesh on a ring: concentric rows about this far apart ...
RING_ROW_STEP_M = 0.5  # ... a vertex every this far along them ...
RING_OWN_OUT_M = 0.7  # ... out to this far past its outer edge
RING_OWN_IN_M = 1.0  # ... and in to this far inside its central island's edge (a row half way)
ARM_GRID_M = 1.0  # ... and on an arm, a grid along it this fine
ARM_EDGE_CLEAR_M = 0.6  # no grid vertex this near an arm's outline (outside it): no slivers with its points
FINE_OUT_M = 15.0  # the terrain grid as fine as by the road this far round a ring's reach
BARRIER_CLEAR_M = 2.0  # a roadside piece (guardrail, wall) this near a roundabout's ground is left out
MATCH_BASE_M, MATCH_NOSE_M = 8.0, 12.0  # an island of the stage file and one found: the same when this near


@dataclass
class Design:
    """A stage's roundabouts drawn, in the working CRS (E, N)."""

    paint: list[np.ndarray] = field(default_factory=list)  # polygons painted (road_line)
    road: list[np.ndarray] = field(default_factory=list)  # polygons that are road (the islands' ground)
    rings: list[tuple[np.ndarray, float, float]] = field(default_factory=list)  # (centre, outer r, inner r)
    raised: list[tuple[np.ndarray, float, str]] = field(default_factory=list)  # (polygon, height m, mesh material)
    kerbs: list[np.ndarray] = field(default_factory=list)  # closed outlines with the game's kerb round them
    clear: list[np.ndarray] = field(default_factory=list)  # polygons where the route's own lines are left out
    noses: list[np.ndarray] = field(default_factory=list)  # the route's centre line solid before these
    arms: list[np.ndarray] = field(default_factory=list)  # the arms' road (also in road), the ones off the route too
    pending: list = field(default_factory=list)  # the route's edge lines round the mouths, cut in design()
    notes: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.rings)


# --- geometry ---


def _closed(p: np.ndarray) -> np.ndarray:
    return np.vstack([p, p[:1]])


def _area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _ccw(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    return p if _area(p) >= 0 else p[::-1].copy()


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / (np.linalg.norm(v) + 1e-12)


def _perp(v) -> np.ndarray:  # 90 degrees anticlockwise
    return np.array([-v[1], v[0]])


def _offset(line: np.ndarray, d) -> np.ndarray:
    """A polyline moved d m to its left (negative: right)."""
    t = np.gradient(line, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
    return line + np.column_stack([-t[:, 1], t[:, 0]]) * np.asarray(d, dtype=float).reshape(-1, 1)


def _offset_closed(poly: np.ndarray, d: float) -> np.ndarray:
    """A closed outline (anticlockwise) moved d m outward (negative: inward), per vertex (a fine outline)."""
    prev, nxt = np.roll(poly, 1, axis=0), np.roll(poly, -1, axis=0)
    t = nxt - prev
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
    return poly + np.column_stack([t[:, 1], -t[:, 0]]) * d


def arc(c, r: float, a0: float, a1: float, step: float = 0.25) -> np.ndarray:
    n = max(2, int(abs(a1 - a0) * r / step) + 1)
    a = np.linspace(a0, a1, n)
    return np.column_stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)])


def circle(c, r: float, step: float = 0.25) -> np.ndarray:
    return arc(c, r, -math.pi, math.pi, step)[:-1]


def _line_x(p1, d1, p2, d2):
    """Where the lines p1 + t d1 and p2 + u d2 cross (None when parallel)."""
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        return None
    t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
    return p1 + t * d1


def inset_convex(poly: np.ndarray, d: float) -> np.ndarray | None:
    """A convex polygon with every side moved d m inward (negative: outward); None when it closes up."""
    p = _ccw(poly)
    n = len(p)
    lines = []
    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        t = _unit(b - a)
        lines.append((a + _perp(t) * d, t))
    out = []
    for i in range(n):
        q = _line_x(*lines[i - 1], *lines[i])
        if q is None:
            return None
        out.append(q)
    out = np.array(out)
    return out if _area(out) > 1e-6 and np.sign(_area(out)) == np.sign(_area(p)) else None


def clip_halfplane(poly: np.ndarray, p0, n) -> np.ndarray | None:
    """The part of a polygon where (x - p0) . n >= 0 (Sutherland-Hodgman), or None."""
    out = []
    m = len(poly)
    for i in range(m):
        a, b = poly[i], poly[(i + 1) % m]
        da, db = float(np.dot(a - p0, n)), float(np.dot(b - p0, n))
        if da >= 0:
            out.append(a)
        if (da >= 0) != (db >= 0):
            out.append(a + (b - a) * (da / (da - db)))
    return np.array(out) if len(out) >= 3 else None


def rounded(poly: np.ndarray, r: float, step: float = 0.1) -> np.ndarray:
    """A polygon with its corners rounded (radius up to r, smaller where its sides are short)."""
    p = _ccw(poly)
    n = len(p)
    out = []
    for i in range(n):
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        u1, u2 = _unit(a - b), _unit(c - b)
        cosang = float(np.clip(np.dot(u1, u2), -1, 1))
        ang = math.acos(cosang)
        if ang > math.pi - 1e-3 or ang < 1e-3:
            out.append(b)
            continue
        t = r / math.tan(ang / 2)
        tmax = 0.45 * min(np.linalg.norm(a - b), np.linalg.norm(c - b))
        rr = r
        if t > tmax:
            t = tmax
            rr = t * math.tan(ang / 2)
        p1, p2 = b + u1 * t, b + u2 * t
        centre = b + _unit(u1 + u2) * (rr / math.sin(ang / 2))
        a0 = math.atan2(*(p1 - centre)[::-1])
        a1 = math.atan2(*(p2 - centre)[::-1])
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        out.extend(arc(centre, rr, a0, a0 + da, step))
    return np.array(out)


def stroke(line: np.ndarray, width: float) -> list[np.ndarray]:
    """A painted line along a polyline: polygons, each at most PIECE_M long (simple on curves)."""
    line = _resample(line, 0.1)
    if len(line) < 2:
        return []
    s = _length(line)
    out = []
    for a in np.arange(0, s[-1], PIECE_M):
        k = (s >= a - 0.02) & (s <= a + PIECE_M + 0.02)
        seg = line[k]
        if len(seg) < 2:
            continue
        left, right = _offset(seg, width / 2), _offset(seg, -width / 2)
        out.append(np.vstack([left, right[::-1]]))
    return out


def dashes(line: np.ndarray, dash: float, gap: float, phase: float = 0.0) -> list[np.ndarray]:
    """The painted pieces of a broken line along a polyline (dash m painted, gap m not, from `phase`)."""
    line = _resample(line, 0.05)
    s = _length(line)
    out = []
    for a in np.arange(phase, s[-1], dash + gap):
        k = (s >= a) & (s <= min(a + dash, s[-1]))
        if k.sum() >= 2:
            out.append(line[k])
    return out


def clip_line(line: np.ndarray, poly: np.ndarray) -> list[np.ndarray]:
    """The runs of a (finely sampled) polyline inside a polygon."""
    inside = MPath(_closed(poly)).contains_points(line)
    idx = np.where(inside)[0]
    if not len(idx):
        return []
    return [line[r] for r in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1) if len(r) >= 2]


def hatch(zone: np.ndarray, origin, axis, angle_deg: float) -> list[np.ndarray]:
    """Hatching bars over a zone: every HATCH_STEP_M m along `axis` from `origin`, at angle_deg to it."""
    u = _unit(axis)
    a = math.radians(angle_deg)
    d = np.array([u[0] * math.cos(a) - u[1] * math.sin(a), u[0] * math.sin(a) + u[1] * math.cos(a)])
    reach = float(np.max(np.hypot(*(zone - origin).T))) + 1.0
    tl = np.arange(-reach * 1.5, reach * 1.5, 0.05)
    out = []
    for k in np.arange(-reach * 1.5, reach * 1.5, HATCH_STEP_M):
        bar = origin + u * k + np.outer(tl, d)
        for seg in clip_line(bar, zone):
            if _length(seg)[-1] >= 0.3:
                out += stroke(seg, HATCH_W_M)
    return out


def _gaps_mask(th: np.ndarray, gaps: list[tuple[float, float]]) -> np.ndarray:
    """Angles th (radians) within any of the intervals (lo, hi), lo <= hi, wrapping round."""
    m = np.zeros(len(th), dtype=bool)
    for lo, hi in gaps:
        for k in (-2 * math.pi, 0.0, 2 * math.pi):
            m |= (th >= lo + k) & (th <= hi + k)
    return m


def _span(a0: float, a1: float) -> tuple[float, float]:
    """The shorter interval between two angles, as (lo, hi) with lo <= hi."""
    d = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
    return (a0, a0 + d) if d >= 0 else (a0 + d, a0)


def _angle(p, c) -> float:
    return math.atan2(p[1] - c[1], p[0] - c[0])


def _compass_to_angle(b: float) -> float:
    """Compass bearing (degrees clockwise from north) -> math angle (radians anticlockwise from east)."""
    return math.radians(90.0 - b)


# --- one roundabout ---


def _give_way(d: Design, c, Ro: float, a_from: float, a_to: float) -> None:
    """The give-way line across an entry lane between two angles round the ring, and its triangle."""
    r = Ro + GIVEWAY_OUT_M
    lo, hi = min(a_from, a_to), max(a_from, a_to)
    pad = 0.15 / r
    if hi - lo <= 2 * pad:
        return
    line = arc(c, r, lo + pad, hi - pad, 0.05)
    for q in dashes(line, *GIVEWAY_DASH):
        d.paint += stroke(q, GIVEWAY_W_M)
    am = (lo + hi) / 2
    rm = np.array([math.cos(am), math.sin(am)])
    length, base, back = TRIANGLE
    bc = c + rm * (r + back)
    d.paint.append(np.array([bc + rm * length, bc + _perp(rm) * base / 2, bc - _perp(rm) * base / 2]))


def _tangents(p: np.ndarray) -> np.ndarray:
    t = np.gradient(p, axis=0)
    return t / (np.linalg.norm(t, axis=1, keepdims=True) + 1e-12)


def _left(t: np.ndarray) -> np.ndarray:  # per row, 90 degrees anticlockwise
    return np.column_stack([-t[:, 1], t[:, 0]])


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


class _Bend:
    """An island bent along its road: the straight island (its axis from its base's middle B to its nose N) moved
    sideways so its axis is the arc from B to N that bulges `h` m to the left of B -> N (negative: right); past the nose
    the arc goes on round (BEYOND_TURN_DEG at most), then straight; behind B (into the ring) nothing moves."""

    def __init__(self, B, N, h: float):
        self.B = np.asarray(B, dtype=float)
        v = np.asarray(N, dtype=float) - self.B
        self.L = float(np.linalg.norm(v))
        self.u = v / (self.L + 1e-12)
        self.ok = abs(h) >= 0.05 and self.L >= 1.0
        if not self.ok:
            return
        h = float(np.clip(h, -0.45 * self.L, 0.45 * self.L))
        rho = (self.L**2 / 4 + h * h) / (2 * abs(h))
        self.K = (self.B + self.u * self.L / 2) + _perp(self.u) * (h - math.copysign(rho, h))
        self.rho, self.s = rho, -math.copysign(1.0, h)  # anticlockwise (+1) round K from B to N, or clockwise
        self.thB = _angle(self.B, self.K)
        self.La = rho * 2 * math.asin(min(1.0, self.L / (2 * rho)))  # the arc's length
        self.Lmax = self.La + rho * math.radians(BEYOND_TURN_DEG)

    def axis(self, a: np.ndarray) -> np.ndarray:
        """The bent axis at straight distances a from B (a < 0: the straight line on behind B)."""
        a = np.asarray(a, dtype=float)
        if not self.ok:
            return self.B + np.outer(a, self.u)
        sig = np.clip(a, 0.0, None) * self.La / self.L
        th = self.thB + self.s * np.minimum(sig, self.Lmax) / self.rho
        p = self.K + self.rho * np.column_stack([np.cos(th), np.sin(th)])
        tan = self.s * np.column_stack([-np.sin(th), np.cos(th)])
        p += tan * np.clip(sig - self.Lmax, 0.0, None)[:, None]
        return np.where((a < 0)[:, None], self.B + np.outer(a, self.u), p)

    def __call__(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=float)
        if not self.ok or not len(pts):
            return pts
        a = (pts - self.B) @ self.u
        return pts + self.axis(a) - (self.B + np.outer(a, self.u))


def bend_from_tangent(B, N, tangent) -> float:
    """The bend (_Bend's h) of an island whose road runs along `tangent` (outward) at its nose: the arc from B to N
    leaving N that way (BEND_MAX_DEG at most off the straight line)."""
    v = np.asarray(N, dtype=float) - np.asarray(B, dtype=float)
    L = float(np.linalg.norm(v))
    t = np.asarray(tangent, dtype=float)
    if L < 1.0 or not np.isfinite(t).all() or np.linalg.norm(t) < 1e-9:
        return 0.0
    phi = math.atan2(v[0] * t[1] - v[1] * t[0], float(np.dot(v, t)))  # anticlockwise from B -> N to the road
    phi = float(np.clip(phi, -math.radians(BEND_MAX_DEG), math.radians(BEND_MAX_DEG)))
    return -L / 2 * math.tan(phi / 2)


@dataclass
class Route:
    """The route's built road (projected E, N per centreline vertex, half widths left / right) and its painted lines
    as export/road_lines.py lays them (width, inset from the edge, the road's width from which it has a centre line):
    the arms the route takes are its road, their lines its lines."""

    xy: np.ndarray
    hl: np.ndarray
    hr: np.ndarray
    line_w: float = 0.12
    inset: float = 0.15
    centre_min_w: float = 5.0

    def __post_init__(self):
        self.xy = np.asarray(self.xy, dtype=float)[:, :2]
        n = len(self.xy)
        self.hl = np.broadcast_to(np.asarray(self.hl, dtype=float), (n,)).copy()
        self.hr = np.broadcast_to(np.asarray(self.hr, dtype=float), (n,)).copy()
        self.tan = _tangents(self.xy)
        nl = _left(self.tan)
        off = self.inset + self.line_w / 2
        self.edge = {1: self.xy + nl * self.hl[:, None], -1: self.xy - nl * self.hr[:, None]}
        self.line = {1: self.xy + nl * (self.hl - off)[:, None], -1: self.xy - nl * (self.hr - off)[:, None]}
        self.mid = self.xy + nl * ((self.hl - self.hr) / 2)[:, None]
        self.tree = {k: cKDTree(v) for k, v in self.edge.items()}
        self.fine = {k: _dense(v, step=0.25)[0] for k, v in self.line.items()}  # its lines every 0.25 m
        self.line_tree = {k: cKDTree(v) for k, v in self.fine.items()}


def _route_run(route: Route, c, Ro: float, P: np.ndarray):
    """The route's edge that an arm's side P (outward) is, or None: (side of the route +1 left / -1 right, its vertex
    indices from inside the ring outward)."""
    r = np.hypot(*(P - c).T)
    m = (r >= Ro + 2.0) & (r <= Ro + 12.0)
    if m.sum() < 3:
        return None
    best = None
    tp = _tangents(P)[m]
    for s in (1, -1):
        dist, idx = route.tree[s].query(P[m])
        tr = route.tan[np.clip(idx, 0, len(route.tan) - 1)]
        along = np.abs((tp * tr).sum(axis=1)) >= math.cos(math.radians(ARM_MATCH_DEG))
        far = float(np.percentile(dist, 80))
        if far < ARM_MATCH_M and along.mean() >= 0.8 and (best is None or far < best[0]):
            best = (far, s, int(idx[len(idx) // 2]))
    if best is None:
        return None
    _, s, j = best
    E = route.edge[s]
    dc = np.hypot(*(E - c).T)
    n = len(E)
    step = 1 if j + 1 < n and dc[min(j + 1, n - 1)] >= dc[j] else -1  # outward along the route
    out, walked = j, 0.0  # out to the arm's end (not on along a route that stays near the ring)
    while 0 <= out + step < n and dc[out + step] <= Ro + ARM_STUB_M + 5.0 and walked < ARM_STUB_M + 5.0:
        walked += float(np.hypot(*(E[out + step] - E[out])))
        out += step
    inn, inside, walked = j, 0.0, 0.0  # in to the ring and 6 m into it (not round it, nor back out)
    while 0 <= inn - step < n and inside < 6.0 and walked < Ro + ARM_STUB_M:
        seg = float(np.hypot(*(E[inn - step] - E[inn])))
        inn -= step
        walked += seg
        if dc[inn] < Ro:
            inside += seg
    idx = np.arange(inn, out + step, step)
    return (s, idx) if len(idx) >= 2 else None


def _dense(P: np.ndarray, f: np.ndarray | None = None, step: float = SAMPLE_M):
    """A polyline every `step` m, with a value carried along it (f per vertex, interpolated)."""
    s = _length(P)
    if s[-1] <= 0:
        return P, f
    t = np.r_[np.arange(0.0, s[-1], step), s[-1]]
    Q = np.column_stack([np.interp(t, s, P[:, 0]), np.interp(t, s, P[:, 1])])
    return Q, (None if f is None else np.interp(t, s, f))


def _fillet(c, Ro: float, P: np.ndarray, side: int, delta: float, room: float = math.pi) -> dict:
    """An arm's side (its road edge P, dense, outward from inside the ring; side +1: the arm's left edge, -1 its right)
    curved into the ring's outer edge with a radius of FILLET_R_M (less where there is no room): the road's edge
    (`road`), its painted line `delta` m in from it (`line`), where they meet the ring (`ring`: radians round its
    centre) and where the straight part starts on P (`k`). room: radians round the ring from where P leaves it that the
    curve may take (the next arm's half way)."""
    n = side * _left(_tangents(P))  # away from the arm's road
    out = np.where(np.hypot(*(P - c).T) >= Ro)[0]
    a_out = _angle(P[out[0]], c) if len(out) else None
    for r in (FILLET_R_M, FILLET_R_M * 0.7, FILLET_R_M / 2, FILLET_R_M / 3):
        Q = P + n * r
        dq = np.hypot(*(Q - c).T)
        hit = np.where((dq[1:] >= Ro + r) & (dq[:-1] < Ro + r))[0]
        if len(hit):
            k = int(hit[0])
            f = (Ro + r - dq[k]) / max(dq[k + 1] - dq[k], 1e-9)
            q = Q[k] + (Q[k + 1] - Q[k]) * f
            T2 = P[k] + (P[k + 1] - P[k]) * f
            w = _unit(q - c)
            if a_out is not None and abs((_angle(c + w, c) - a_out + math.pi) % (2 * math.pi) - math.pi) > room:
                continue  # it would run into the next arm's
            a1 = _angle(c + w * Ro, q)
            da = (_angle(T2, q) - a1 + math.pi) % (2 * math.pi) - math.pi
            Pl = P - n * delta
            return {
                "road": np.vstack([arc(q, r, a1, a1 + da, 0.2), P[k + 1 :]]),
                "line": np.vstack([arc(q, r + delta, a1, a1 + da, 0.1), Pl[k + 1 :]]),
                "ring": _angle(c + w, c),
                "k": k + 1,
                "arc": max(2, int(abs(da) * (r + delta) / 0.1) + 1),
            }
    k = int(out[0]) if len(out) else 0  # no room for a curve: from where it leaves the ring
    return {"road": P[k:], "line": (P - n * delta)[k:], "ring": _angle(P[k], c), "k": k, "arc": 0}


def _arm(d: Design, c, Ro: float, left: np.ndarray, right: np.ndarray, centre: np.ndarray | None, route,
         a_side=None, own_to=None, rooms=(math.pi, math.pi)) -> tuple[tuple[float, float], dict]:  # fmt: skip
    """One arm: its road edges left and right (dense, outward from inside the ring, the arm's own), curved into the
    ring's edge, its road (d.arms, d.road) and lines: the edge lines along them, a solid centre line along `centre`.
    A side the route's own edge runs along is the route's (its road, and its line as road_lines.py paints it, up to where
    the route's own lines start again: d.pending). own_to: (a per point of the sides, where an own side's line ends
    when the arm is the route's, blended into the route's nearest line). Returns the arm's opening in the ring's outer
    line (lo, hi radians) and its own sides' edge lines ({+1 left, -1 right: polyline}; design_one paints them)."""
    delta = EDGE_INSET_M + LINE_W_M / 2
    sides, routed = [], False
    raw = []
    for P, run in ((left, None), (right, None)):
        run = _route_run(route, c, Ro, P) if route is not None else None
        if run is None:
            raw.append((P, None))
        else:
            s, idx = run
            R, fi = _dense(route.edge[s][idx], idx.astype(float))
            raw.append((R, (s, fi)))
    # both sides end as far from the centre as the shorter one (no pointed end: a route that ends there, or runs on
    # farther than the arm's own side)
    cut = min(float(np.hypot(*(P[-1] - c))) for P, _ in raw)
    for k, (P, rt) in enumerate(raw):
        r = np.hypot(*(P - c).T)
        far = np.where((r > cut + 0.01) & (np.arange(len(P)) > np.argmin(r)))[0]
        if len(far) and far[0] >= 2:
            raw[k] = (P[: far[0]], None if rt is None else (rt[0], rt[1][: far[0]]))
    for (P, rt), side, room in zip(raw, (1, -1), rooms):
        if rt is None:
            sides.append((P, side, None, _fillet(c, Ro, P, side, delta, room)))
        else:
            routed = True
            sides.append((P, side, rt, _fillet(c, Ro, P, side, route.inset + route.line_w / 2, room)))
    (_, _, _, fl), (_, _, _, fr) = sides
    lo, hi = _span(fl["ring"], fr["ring"])
    inner = arc(c, Ro - 1.0, *((fr["ring"], fr["ring"] + (fl["ring"] - fr["ring"]) % (2 * math.pi))))
    _add_arm(d, np.vstack([fl["road"], fr["road"][::-1], inner]))
    reach = 0.0
    own = {}
    for _, side, rt, f in sides:
        if rt is not None:  # the route's: its line up to where the route's own lines start again
            s, fi = rt
            fidx = np.r_[np.full(f["arc"], np.nan), fi[f["k"] :]][: len(f["line"])]
            d.pending.append((f["line"], fidx))
            reach = max(reach, float(np.hypot(*(f["line"][min(f["arc"], len(f["line"]) - 1)] - c))))
            continue
        line = f["line"]
        if routed and own_to is not None and a_side is not None:  # an island's other carriageway: into the route's
            a = np.r_[np.full(f["arc"], -1e9), a_side[f["k"] :]][: len(line)]
            line = _blend_into(line[a <= own_to], route, ROUTE_BLEND_M)
        else:
            line = line[: max(2, len(line) - int(ARM_END_GAP_M / SAMPLE_M))]
        own[side] = line
    if centre is not None and len(centre) >= 2:
        d.paint += stroke(centre, LINE_W_M)
    if reach > 0:  # the route's own lines left out from the ring to where its sides curve into it
        span = arc(c, reach + 1.0, lo - 0.15, hi + 0.15, 0.5)
        d.clear.append(np.vstack([span, arc(c, max(Ro - 1.0, 0.5), hi + 0.15, lo - 0.15, 0.5)]))
    return (lo, hi), own


def _crossing(p: np.ndarray, q: np.ndarray):
    """Where two polylines first cross (along p): (index on p, index on q, point), or None."""
    if len(p) < 2 or len(q) < 2:
        return None
    a0, a1 = p[:-1, None, :], p[1:, None, :]
    b0, b1 = q[None, :-1, :], q[None, 1:, :]
    r, s = a1 - a0, b1 - b0
    den = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    w = b0 - a0
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (w[..., 0] * s[..., 1] - w[..., 1] * s[..., 0]) / den
        u = (w[..., 0] * r[..., 1] - w[..., 1] * r[..., 0]) / den
    hit = (np.abs(den) > 1e-12) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
    if not hit.any():
        return None
    i, j = np.argwhere(hit)[0]
    return int(i), int(j), p[i] + (p[i + 1] - p[i]) * t[i, j]


def _gores(own: list[dict]) -> None:
    """Two arms so near that their edge lines cross: both lines start where they meet (a point between the arms, as
    where two roads part), not on the ring."""
    for i, a in enumerate(own):
        for j, b in enumerate(own):
            if j <= i:
                continue
            for sa in list(a):
                for sb in list(b):
                    x = _crossing(a[sa], b[sb])
                    if x is not None:
                        ia, ib, pt = x
                        a[sa] = np.vstack([pt, a[sa][ia + 1 :]])
                        b[sb] = np.vstack([pt, b[sb][ib + 1 :]])


def _blend_into(line: np.ndarray, route: Route, over: float) -> np.ndarray:
    """A line whose last `over` m bend smoothly onto the nearest of the route's painted edge lines."""
    if len(line) < 2:
        return line
    best = None
    for s in (1, -1):
        dist, _ = route.line_tree[s].query(line[-1])
        if best is None or dist < best[0]:
            best = (dist, s)
    s = _length(line)
    w = _smoothstep((s - (s[-1] - over)) / max(over, 1e-6))
    _, j = route.line_tree[best[1]].query(line)
    return line + (route.fine[best[1]][j] - line) * w[:, None]


def _rooms(c, Ro: float, arms: list[dict]) -> list[tuple[float, float]]:
    """Per arm, how far round the ring (radians) each side's curve may go: half way to the nearest other side
    (left sides anticlockwise, right sides clockwise)."""

    def leaves(P):
        out = np.where(np.hypot(*(P - c).T) >= Ro)[0]
        return _angle(P[out[0] if len(out) else -1], c)

    at = [(leaves(a["left"]), leaves(a["right"])) for a in arms]
    out = []
    for i, (al, ar) in enumerate(at):
        others = [x for j, pair in enumerate(at) if j != i for x in pair]
        ccw = [(x - al) % (2 * math.pi) for x in others]
        cw = [(ar - x) % (2 * math.pi) for x in others]
        out.append((min(ccw, default=2 * math.pi) / 2, min(cw, default=2 * math.pi) / 2))
    return out


def _add_arm(d: Design, poly) -> None:
    if poly is not None and len(poly) >= 3:
        d.arms.append(np.asarray(poly, dtype=float))
        d.road.append(d.arms[-1])


def _route_mouth(route: Route, c, Ro: float, a0: float, a1: float):
    """The route's road where it crosses the ring's edge within an opening (a0 to a1 anticlockwise, MOUTH_DEG more each
    way), out ARM_STUB_M m: its edges (left, right looking outward, from inside the ring), or None."""
    r = np.hypot(*(route.xy - c).T)
    m = math.radians(MOUTH_DEG)
    for i in np.where((r[:-1] - Ro) * (r[1:] - Ro) <= 0)[0]:
        if r[i] == r[i + 1]:
            continue
        p = route.xy[i] + (route.xy[i + 1] - route.xy[i]) * (Ro - r[i]) / (r[i + 1] - r[i])
        th = math.atan2(p[1] - c[1], p[0] - c[0])
        if (th - (a0 - m)) % (2 * math.pi) > (a1 - a0) + 2 * m:
            continue
        step = 1 if r[i + 1] > r[i] else -1
        j = i if step == 1 else i + 1  # the vertex inside the ring
        out = j + step
        while 0 <= out + step < len(r) and r[out] <= Ro + ARM_STUB_M + 2.0:
            out += step
        idx = np.arange(j, out + step, step)
        sides = []
        for s in (step, -step):  # the route's left is the arm's left where the route runs outward
            E = route.edge[s][idx]
            back = _unit(E[0] - E[1])
            sides.append(_dense(np.vstack([E[0] + back * 0.6 * Ro, E]))[0])
        return sides
    return None


def _plain_arm(c, Ro: float, a0: float, a1: float, route) -> dict:
    """An arm without an island: a road ARM_ROAD_W_M wide along the line from the centre through its opening's middle,
    out ARM_STUB_M m from the ring, a solid centre line from the ring out; the route's own road where the route goes
    through the opening (curving away from that line, maybe)."""
    mouth = _route_mouth(route, c, Ro, a0, a1) if route is not None else None
    if mouth is not None:
        return {"left": mouth[0], "right": mouth[1], "centre": None}
    a = (a0 + a1) / 2
    r = np.array([math.cos(a), math.sin(a)])
    p = _perp(r)
    rho = np.arange(0.4 * Ro, Ro + ARM_STUB_M + 1e-9, SAMPLE_M)
    axis = c + np.outer(rho, r)
    hw = ARM_ROAD_W_M / 2
    keep = (rho >= Ro) & (rho <= Ro + ARM_STUB_M - ARM_END_GAP_M)
    centre = axis[keep]
    if route is not None and _route_run(route, c, Ro, axis + p * hw) is not None:
        centre = None  # the route's: its own centre line
    return {"left": axis + p * hw, "right": axis - p * hw, "centre": centre}


def _island_arm(c, Ro: float, bend: _Bend, bl: float, br: float, lanes_lr, a_tip: float, route) -> dict:
    """An arm split by an island: its carriageways round the island (each edge a lane and 0.5 m out from the island's
    side, from its corner at the ring to its tip a_tip m out along its axis), then the road beyond it, ARM_ROAD_W_M wide,
    out to ARM_STUB_M m from the ring; all bent as the island is; a solid centre line on from the tip."""
    L = bend.L
    a_end = max(ARM_STUB_M, L + 8.0, a_tip + 8.0)
    a = np.arange(-0.6 * Ro, a_end + 1e-9, SAMPLE_M)
    hw = ARM_ROAD_W_M / 2

    def profile(b0: float, lane: float) -> np.ndarray:
        along = np.clip(a / max(a_tip, 1e-6), 0.0, 1.0)
        e = max(b0, 0.0) * (1.0 - along) + lane + 0.5
        past = _smoothstep((a - a_tip) / ARM_BLEND_M)
        e = np.where(a > a_tip, (lane + 0.5) * (1 - past) + hw * past, e)
        return gaussian_filter1d(e, 2.0 / SAMPLE_M, mode="nearest")

    axis = bend.B + np.outer(a, bend.u)
    pl = _perp(bend.u)
    left = bend(axis + np.outer(profile(bl, lanes_lr[0]), pl))
    right = bend(axis - np.outer(profile(br, lanes_lr[1]), pl))
    k = (a >= a_tip + 0.5) & (a <= a_end - ARM_END_GAP_M)
    centre = bend(axis[k])
    on_route = route is not None and any(_route_run(route, c, Ro, P) is not None for P in (left, right))
    return {"left": left, "right": right, "centre": None if on_route else centre, "a_side": a,
            "own_to": a_tip + CLEAR_M + 1.0}  # fmt: skip


def _warp(t: Design, bend: _Bend) -> None:
    """Every outline of t bent (made fine first, so its sides bend too)."""
    if not bend.ok:
        return

    def fine(p):
        p = np.asarray(p, dtype=float)
        return _resample(_closed(p), 0.25)[:-1] if len(p) >= 3 else p

    t.paint = [bend(fine(p)) for p in t.paint]
    t.road = [bend(fine(p)) for p in t.road]
    t.clear = [bend(fine(p)) for p in t.clear]
    t.kerbs = [bend(fine(p)) for p in t.kerbs]
    t.raised = [(bend(fine(p)), h, m) for p, h, m in t.raised]
    t.noses = [bend(np.atleast_2d(p))[0] for p in t.noses]


def _island(d: Design, isl: dict, c, Ro: float, lanes: tuple[float, float], clockwise: bool, route) -> dict:
    """One splitter island into d, bent along its road (bend_m; or from the road's direction at its nose, `tangent`);
    returns its arm (_island_arm) for design_one to draw."""
    N, E, X = (np.asarray(isl[k], dtype=float) for k in ("nose", "entry", "exit"))
    kind, hatch_m = isl.get("kind", "painted"), float(isl.get("hatch_m", 0.0))
    B = (E + X) / 2
    u = _unit(N - B)  # the island's axis, outward
    sign = -1.0 if clockwise else 1.0
    h = isl.get("bend_m")
    if h is None:
        h = bend_from_tangent(B, N, isl["tangent"]) if isl.get("tangent") is not None else 0.0
    bend = _Bend(B, N, float(h))
    t = Design()  # the island drawn straight, then bent
    if kind == "kerb":
        T = N + u * hatch_m
        tri = _ccw(np.array([T, E, X]))
        kerb = inset_convex(tri, KERB_SETBACK_M + LINE_W_M / 2)
        if kerb is not None:
            kerb = clip_halfplane(kerb, N, -u)
        if kerb is None or abs(_area(kerb)) < MIN_KERB_AREA_M2:
            d.notes.append("a kerbed island too small for its kerb: painted instead")
            kind = "painted"
    tip = float(np.dot(N - B, u))
    if kind == "kerb":
        tip += hatch_m
        t.paint += stroke(np.array([T, E]), LINE_W_M) + stroke(np.array([T, X]), LINE_W_M)
        kerb = rounded(kerb, CORNER_R_M)
        t.raised.append((kerb, KERB_H_M, "island"))
        t.kerbs.append(kerb)
        if hatch_m >= 1.0:
            zone = inset_convex(tri, LINE_W_M / 2 + HATCH_INSET_M)
            zone = clip_halfplane(zone, N + u * KERB_SETBACK_M, u) if zone is not None else None
            if zone is not None:
                t.paint += hatch(zone, N, u, sign * HATCH_ANGLE_DEG)
        t.road.append(tri)
        t.noses.append(T)
        outer = tri
    else:
        tri = _ccw(np.array([N, E, X]))
        line_c = inset_convex(tri, LINE_W_M / 2)
        if line_c is None:
            d.notes.append("an island too thin to draw")
            outer = None
        else:
            outline = rounded(line_c, CORNER_R_M)
            t.paint += stroke(_closed(outline), LINE_W_M)
            zone = inset_convex(tri, LINE_W_M + HATCH_INSET_M)
            if zone is not None:
                t.paint += hatch(rounded(zone, CORNER_R_M * 0.6), B, u, sign * HATCH_ANGLE_DEG)
            t.road.append(tri)
            t.noses.append(N)
            outer = tri
    if outer is not None:
        grown = inset_convex(outer, -CLEAR_M)
        if grown is not None:
            t.clear.append(grown)
    _warp(t, bend)
    d.paint += t.paint
    d.road += t.road
    d.clear += t.clear
    d.kerbs += t.kerbs
    d.raised += t.raised
    d.noses += t.noses
    # its arm: the entry corner's side of the axis and its lane, the exit's
    pl = _perp(u)
    bE, bX = float(np.dot(E - B, pl)), float(np.dot(X - B, pl))
    if bE >= bX:
        sides = (bE, -bX, (lanes[0], lanes[1]))
    else:
        sides = (bX, -bE, (lanes[1], lanes[0]))
    arm = _island_arm(c, Ro, bend, sides[0], sides[1], sides[2], tip, route)
    # give-way across the entry lane, from the island's entry corner away from its exit corner
    aE, aX = _angle(E, c), _angle(X, c)
    dd = (aX - aE + math.pi) % (2 * math.pi) - math.pi  # from the entry corner round to the exit corner
    if dd >= 0:  # the exit corner anticlockwise of the entry one: the entry lane clockwise of it
        _give_way(d, c, Ro, aE - lanes[0] / Ro, aE)
    else:
        _give_way(d, c, Ro, aE, aE + lanes[0] / Ro)
    return arm


def design_one(rb: dict, d: Design, route: Route | None = None) -> None:
    """One roundabout (projected: centre (E, N), radius_m, width_m, clockwise, islands with nose / entry / exit as (E,
    N), openings in compass bearings) into d; route: the route's road, whose arms are drawn as it is."""
    from ..process.roundabouts import lane_widths

    c = np.asarray(rb["centre"], dtype=float)
    Ro, W = float(rb["radius_m"]), float(rb["width_m"])
    Ri = Ro - W
    clockwise = bool(rb.get("clockwise", False))
    d.rings.append((c, Ro, Ri))
    lanes = lane_widths(Ro - W / 2)
    arms = [_island(d, isl, c, Ro, lanes, clockwise, route) for isl in rb.get("islands") or []]
    for b0, b1 in rb.get("openings") or []:
        a0, a1 = _compass_to_angle(b1), _compass_to_angle(b0)  # anticlockwise from a0 to a1
        a1 = a0 + (a1 - a0) % (2 * math.pi)
        arms.append(_plain_arm(c, Ro, a0, a1, route))
        mid = (a0 + a1) / 2
        # the entry half: anticlockwise of the arm's middle where traffic goes round anticlockwise
        _give_way(d, c, Ro, *((mid, a1) if not clockwise else (a0, mid)))
    # the arms, each side's curve into the ring at most half way to the next arm's side
    built = [_arm(d, c, Ro, a["left"], a["right"], a["centre"], route, a.get("a_side"), a.get("own_to"), rooms)
             for a, rooms in zip(arms, _rooms(c, Ro, arms))]  # fmt: skip
    gaps = [g for g, _ in built]
    _gores([own for _, own in built])
    for _, own in built:
        for line in own.values():
            if len(line) >= 2:
                d.paint += stroke(line, LINE_W_M)
    # the ring's edge lines: the inner one whole, the outer one broken at the arms (where their sides curve in); a lane
    # line on wide rings
    ri = Ri + EDGE_INSET_M + LINE_W_M / 2
    d.paint += stroke(_closed(circle(c, ri, 0.1)), LINE_W_M)
    ro = Ro - EDGE_INSET_M - LINE_W_M / 2
    th = np.linspace(-math.pi, math.pi, max(720, int(2 * math.pi * ro / 0.1)), endpoint=False)
    keep = np.where(~_gaps_mask(th, gaps))[0]
    if len(keep):
        runs = np.split(keep, np.where(np.diff(keep) > 1)[0] + 1)
        if len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == len(th) - 1:
            runs = [np.r_[runs[-1], runs[0]]] + runs[1:-1]
        pts = np.column_stack([c[0] + ro * np.cos(th), c[1] + ro * np.sin(th)])
        for r in runs:
            line = pts[r] if len(r) < len(th) else _closed(pts)
            if len(line) >= 2:
                d.paint += stroke(line, LINE_W_M)
    if W >= RING_LANE_MIN_W:
        for q in dashes(_closed(circle(c, Ri + W / 2, 0.1)), *RING_LANE_DASH):
            d.paint += stroke(q, LINE_W_M)
    # the central island: raised, the kerb round it, grass
    centre_island = circle(c, Ri, 0.25)
    d.raised.append((centre_island, KERB_H_M, "terrain"))
    d.kerbs.append(centre_island)


def design(items: list[dict], route: Route | None = None) -> Design:
    """The roundabouts (projected, see design_one) drawn; route: the route's road (Route), whose arms are drawn as it
    is and whose own lines are left out on the rings and round their mouths (route_lines)."""
    d = Design()
    for rb in items:
        design_one(rb, d, route)
    if route is not None and d.pending:  # the route's edge lines round each mouth, up to where its own start again
        cleared = _route_clear(d, route.xy)
        for line, fidx in d.pending:
            idx = np.round(np.nan_to_num(fidx, nan=-1)).astype(int)
            back = (idx >= 0) & ~cleared[np.clip(idx, 0, len(cleared) - 1)]
            stop = int(np.argmax(back)) if back.any() else len(line)
            if stop >= 2:
                d.paint += stroke(line[: stop + 1], route.line_w)
    d.pending = []
    return d


# --- the stage's roundabouts ---


def _project(items, crs) -> list[dict]:
    """Stage-file roundabouts (Roundabout models, lon / lat) in the working CRS, as design() takes them."""
    from pyproj import Transformer

    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)

    def p(ll):
        return np.array(fwd.transform(ll[0], ll[1]))

    return [
        {
            "centre": p(it.centre),
            "radius_m": it.radius_m,
            "width_m": it.width_m,
            "clockwise": it.clockwise,
            "islands": [
                {
                    "nose": p(i.nose),
                    "entry": p(i.entry),
                    "exit": p(i.exit),
                    "kind": i.kind,
                    "hatch_m": i.hatch_m,
                    "bend_m": i.bend_m,
                }
                for i in it.islands
            ],
            "openings": [list(o) for o in it.openings],
        }
        for it in items
    ]


def items_lonlat(items: list[dict], crs) -> list[dict]:
    """Projected roundabouts (as design() takes them, e.g. process.roundabouts.suggest's) as the stage file has them:
    points [lon, lat], only the stage file's keys, within its limits (a ring at least 1 m of central island)."""
    from pyproj import Transformer

    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def ll(q):
        lon, lat = inv.transform(float(q[0]), float(q[1]))
        return [round(lon, 7), round(lat, 7)]

    out = []
    for it in items:
        Ro = min(max(float(it["radius_m"]), 4.0), 80.0)
        out.append(
            {
                "centre": ll(it["centre"]),
                "radius_m": round(Ro, 2),
                "width_m": round(min(max(float(it["width_m"]), 4.0), Ro - 1.0, 20.0), 2),
                "clockwise": bool(it.get("clockwise", False)),
                "islands": [
                    {
                        "nose": ll(i["nose"]),
                        "entry": ll(i["entry"]),
                        "exit": ll(i["exit"]),
                        "kind": i.get("kind", "painted"),
                        "hatch_m": round(min(max(float(i.get("hatch_m", 0.0)), 0.0), 40.0), 1),
                        **(
                            {}
                            if i.get("bend_m") is None
                            else {"bend_m": round(min(max(float(i["bend_m"]), -20.0), 20.0), 2)}
                        ),
                    }
                    for i in it.get("islands") or []
                ],
                "openings": [[round(float(a) % 360, 1), round(float(b) % 360, 1)] for a, b in it.get("openings") or []],
            }
        )
    return out


def with_tangents(items: list[dict], found: list[dict]) -> list[dict]:
    """The road's direction at each island's nose (`tangent`, for its bend) from the islands found (process/
    roundabouts.py), for the islands without a bend_m of their own: the found island whose base and nose are nearest
    (MATCH_BASE_M, MATCH_NOSE_M)."""
    ref = [
        ((np.asarray(i["entry"], float) + np.asarray(i["exit"], float)) / 2, np.asarray(i["nose"], float), i["tangent"])
        for r in found or []
        for i in r.get("islands") or []
        if i.get("tangent") is not None
    ]
    if not ref:
        return items
    for r in items:
        for i in r.get("islands") or []:
            if i.get("bend_m") is not None or i.get("tangent") is not None:
                continue
            B = (np.asarray(i["entry"], float) + np.asarray(i["exit"], float)) / 2
            N = np.asarray(i["nose"], float)
            db = [float(np.hypot(*(B - b))) + float(np.hypot(*(N - n))) / 2 for b, n, _ in ref]
            j = int(np.argmin(db))
            if np.hypot(*(B - ref[j][0])) <= MATCH_BASE_M and np.hypot(*(N - ref[j][1])) <= MATCH_NOSE_M:
                i["tangent"] = np.asarray(ref[j][2], float)
    return items


def items_projected(stage) -> tuple[list[dict], str]:
    """The stage's roundabouts in its working CRS, and where they come from: the stage file's items, or found now
    (process/roundabouts.py) when it has none; [] when [roundabouts] is off."""
    cfg = stage.config.roundabouts
    if not cfg.enabled:
        return [], "off"
    if cfg.items is None:
        from ..process.roundabouts import detect_stage

        try:
            found = detect_stage(stage)
        except FileNotFoundError as e:
            return [], f"not found: {e}"
        return found, "found at build (OSM roads)"
    items = _project(cfg.items, stage.area.crs)
    if any(i.get("bend_m") is None for r in items for i in r["islands"]):  # their roads' direction, found
        from ..process.roundabouts import detect_stage

        try:
            items = with_tangents(items, detect_stage(stage))
        except (FileNotFoundError, ValueError, KeyError):
            pass
    return items, "stage file"


def stage_view(stage, found=None) -> dict:
    """The app's view of a stage's roundabouts: `enabled`; `source` ("stage file", or "found" when it has none: the
    build finds them, as here); `items` as the stage file has them (items_lonlat); `info` per item ({route_m, turn_deg}
    for found ones, else None); `design` (view(): the marks and kerbs drawn); `error` when they cannot be found yet;
    `left_hand`: traffic keeps left there (new rings clockwise).
    found: a callable giving process.roundabouts.detect_stage(stage) (the app keeps its result)."""
    from pyproj import Transformer

    cfg = stage.config.roundabouts
    crs = stage.area.crs
    from ..process.roundabouts import LEFT_HAND

    out = {"enabled": cfg.enabled, "source": "stage file", "items": [], "info": [], "design": None, "error": None}
    out["left_hand"] = stage.config.location.country in LEFT_HAND  # a new ring goes round clockwise
    if cfg.items is not None:
        proj = _project(cfg.items, crs)
        out["info"] = [None] * len(proj)
    else:
        out["source"] = "found"
        try:
            if found is None:
                from ..process.roundabouts import detect_stage

                proj = detect_stage(stage)
            else:
                proj = found()
        except FileNotFoundError as e:
            out["error"] = str(e)
            return out
        out["info"] = [{"route_m": round(float(r["route_m"])), "turn_deg": r.get("turn_deg")} for r in proj]
    out["items"] = items_lonlat(proj, crs)
    back = _project_back(out["items"], crs)
    try:  # the islands bent along their roads, as the build does
        bare = any(i.get("bend_m") is None for r in back for i in r["islands"])
        if out["source"] == "found":
            back = with_tangents(back, proj)
        elif bare and found is not None:
            back = with_tangents(back, found())
    except (FileNotFoundError, ValueError, KeyError):
        pass
    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    out["design"] = view(design(back), inv.transform)
    return out


def _project_back(items: list[dict], crs) -> list[dict]:
    """items_lonlat's items projected again (what the build draws from the stage file)."""
    from ..core.stage import RoundaboutsConfig

    return _project(RoundaboutsConfig(items=items).items, crs)


class _PolySet:
    """Point-in-polygon over many polygons (projected): a few points against each polygon's box, many through a k-d
    tree of them."""

    FEW = 256  # points asked about at most for the boxes (the scenery's many small calls)

    def __init__(self, polys: list[np.ndarray]):
        self.polys = [np.asarray(p, dtype=float) for p in polys if len(p) >= 3]
        self.paths = [MPath(_closed(p)) for p in self.polys]
        self.c = [p.mean(axis=0) for p in self.polys]
        self.r = [float(np.max(np.hypot(*(p - c).T))) for p, c in zip(self.polys, self.c)]
        self.lo = np.array([p.min(axis=0) for p in self.polys]).reshape(-1, 2)
        self.hi = np.array([p.max(axis=0) for p in self.polys]).reshape(-1, 2)

    def contains(self, xy: np.ndarray) -> np.ndarray:
        out = np.zeros(len(xy), dtype=bool)
        if not self.polys or not len(xy):
            return out
        if len(xy) <= self.FEW:
            box = ((xy[:, None, :] >= self.lo) & (xy[:, None, :] <= self.hi)).all(axis=2)  # (points, polygons)
            for j in np.where(box.any(axis=0))[0]:
                idx = np.where(box[:, j] & ~out)[0]
                if len(idx):
                    out[idx[self.paths[j].contains_points(xy[idx])]] = True
            return out
        tree = cKDTree(xy)
        for path, c, r in zip(self.paths, self.c, self.r):
            idx = tree.query_ball_point(c, r + 1e-6)
            if idx:
                idx = np.asarray(idx)
                out[idx[path.contains_points(xy[idx])]] = True
        return out


def mesh_marks(d: Design, frame, surface: str):
    """The design as the terrain mesh takes it (export/terrain_mesh.py MeshMarks), in the stage frame."""
    from .terrain_mesh import MeshMarks

    paint, road = _PolySet(d.paint), _PolySet(d.road)
    raised = [(_PolySet([p]), h, m) for p, h, m in d.raised]

    def proj(xy):
        e, n = frame.to_proj(xy[:, 0], xy[:, 1])
        return np.column_stack([e, n])

    # only points near a roundabout are looked at: as far from its centre as what it draws (arms, islands, hatching)
    drawn = d.paint + d.road + [q for q, _, _ in d.raised]
    reach = []
    for c, Ro, _ in d.rings:
        c = np.asarray(c, dtype=float)
        mine = [q for q in drawn if np.hypot(*(q.mean(axis=0) - c)) < Ro + 150.0]
        far = max([Ro] + [float(np.hypot(*(q - c).T).max()) for q in mine])
        reach.append((c, far + 1.0))

    def near(p):
        m = np.zeros(len(p), dtype=bool)
        for c, r in reach:
            m |= np.abs(p - c).max(axis=1) < r  # a square round it: cheaper than the distance, as good a filter
        return m

    def painted(xy):
        p = proj(np.asarray(xy, dtype=float))
        out = np.zeros(len(p), dtype=bool)
        k = near(p)
        out[k] = paint.contains(p[k])
        return out

    def is_road(xy):
        p = proj(np.asarray(xy, dtype=float))
        out = np.zeros(len(p), dtype=bool)
        k = np.where(near(p))[0]
        q = p[k]
        hit = road.contains(q)
        for c, Ro, Ri in d.rings:
            r = np.hypot(*(q - c).T)
            hit |= (r >= Ri) & (r <= Ro + 0.2)
        out[k] = hit
        return out

    def lift(xy):
        p = proj(np.asarray(xy, dtype=float))
        dz = np.zeros(len(p))
        mat = np.full(len(p), None, dtype=object)
        k = np.where(near(p))[0]
        q = p[k]
        for ps, h, m in raised:
            hit = ps.contains(q)
            dz[k[hit]] = h
            mat[k[hit]] = m
        return dz, mat

    pts = []
    for poly in d.paint:
        pts.append(_resample(_closed(poly), POINT_STEP_M))
    for poly in d.road:
        pts.append(_resample(_closed(poly), EDGE_POINT_STEP_M))
    for poly, _, _ in d.raised:
        ring = _resample(_closed(_ccw(poly)), 0.25)[:-1]
        pts += [_offset_closed(ring, RAISE_EDGE_M), _offset_closed(ring, -RAISE_EDGE_M)]
    for c, Ro, _ in d.rings:
        pts.append(circle(c, Ro, EDGE_POINT_STEP_M))
    p = np.vstack(pts) if pts else np.zeros((0, 2))
    x, y = frame.to_stage(p[:, 0], p[:, 1])
    # their own even vertices: each ring in concentric rows (none of the grid's or the road ribbon's points there, so
    # no slivers between them), each arm on a grid along it (the road's ribbon kept where the route runs)
    fill, fill_any = [], []
    arm_polys = _PolySet(d.arms)
    for c, Ro, Ri in d.rings:
        c = np.asarray(c, dtype=float)
        n = max(2, int(math.ceil((Ro - Ri) / RING_ROW_M)))
        for r in list(np.linspace(Ri, Ro, n + 1)[1:-1]) + [Ro + RING_OWN_OUT_M - 0.2, Ri - RING_OWN_IN_M / 2]:
            fill.append(circle(c, r, RING_ROW_STEP_M))
            fill_any.append(np.ones(len(fill[-1]), dtype=bool))
    for poly in d.arms:
        c = min(
            (np.asarray(cc, dtype=float) for cc, _, _ in d.rings), key=lambda cc: np.hypot(*(poly.mean(axis=0) - cc))
        )
        u = _unit(poly.mean(axis=0) - c)
        v = _perp(u)
        a, b = (poly - c) @ u, (poly - c) @ v
        A, Bq = np.meshgrid(
            np.arange(np.floor(a.min()), a.max(), ARM_GRID_M), np.arange(np.floor(b.min()), b.max(), ARM_GRID_M)
        )
        g = c + np.outer(A.ravel(), u) + np.outer(Bq.ravel(), v)
        ok = MPath(_closed(poly)).contains_points(g) & ~ring_owned(g, d, 0)
        fill.append(g[ok])
        fill_any.append(np.zeros(int(ok.sum()), dtype=bool))
    fp = np.vstack(fill) if fill else np.zeros((0, 2))
    fx, fy = frame.to_stage(fp[:, 0], fp[:, 1])

    outline = [_resample(_closed(p), 0.25) for p in d.arms]
    outline_tree = cKDTree(np.vstack(outline)) if outline else None

    def owns(xy):
        q = proj(np.asarray(xy, dtype=float))
        out = np.zeros(len(q), dtype=np.int8)
        k = np.where(near(q))[0]
        if len(k):
            o = arm_polys.contains(q[k])
            if outline_tree is not None:  # nor just outside: a grid point there makes slivers with the outline's
                o |= outline_tree.query(q[k], distance_upper_bound=ARM_EDGE_CLEAR_M)[0] < ARM_EDGE_CLEAR_M
            o = o.astype(np.int8)
            o[ring_owned(q[k], d, RING_OWN_OUT_M, RING_OWN_IN_M)] = 2
            out[k] = o
        return out

    # the grid as fine as by the road round each ring and its arms (their outlines' points are dense)
    cs = [np.column_stack(frame.to_stage(np.array([c[0]]), np.array([c[1]])))[0] for c, _ in reach]
    fine_r = [r + FINE_OUT_M for _, r in reach]

    fine = [(c[0] - r, c[0] + r, c[1] - r, c[1] + r) for c, r in zip(cs, fine_r)]

    return MeshMarks(np.column_stack([x, y]), painted, is_road, lift, surface, np.column_stack([fx, fy]),
                     np.concatenate(fill_any) if fill_any else np.zeros(0, dtype=bool), owns, fine)  # fmt: skip


def ring_owned(q: np.ndarray, d: Design, out_m: float, in_m: float = 0.2) -> np.ndarray:
    """Points (projected) on a ring's carriageway (in_m m inside its central island's edge to out_m m past its outer
    edge)."""
    m = np.zeros(len(q), dtype=bool)
    for c, Ro, Ri in d.rings:
        r = np.hypot(*(q - np.asarray(c, dtype=float)).T)
        m |= (r >= Ri - in_m) & (r <= Ro + out_m)
    return m


class Zone:
    """The roundabouts' ground (projected): each ring's disk to its outer edge (its central island too) and its arms'
    road (their islands on it): no tree, bush, grass clump, stone or barrier stands there (export/scenery.py,
    keep_off_roadside)."""

    def __init__(self, d: Design):
        self.rings = [(np.asarray(c, dtype=float), Ro) for c, Ro, _ in d.rings]
        self.polys = _PolySet(d.arms)
        edge = [_resample(_closed(p), 0.5) for p in d.arms]
        self.tree = cKDTree(np.vstack(edge)) if edge else None
        # each ring's reach (m from its centre: its disk and its arms), for a cheap bound on the distance
        self.c = np.array([c for c, _ in self.rings]).reshape(-1, 2)
        self.reach = np.array([Ro for _, Ro in self.rings], dtype=float)
        for p in d.arms:
            r = np.hypot(*(p[:, None, :] - self.c[None]).T).T  # (points, rings)
            k = int(np.argmin(r.mean(axis=0)))
            self.reach[k] = max(self.reach[k], float(r[:, k].max()))

    def distance(self, xy: np.ndarray, below: np.ndarray | float | None = None) -> np.ndarray:
        """m from points to the zone (negative or 0: in it). below: only where it is less than that is it exact
        (elsewhere a bound no less than below: the scenery takes the least of it and the road's edge)."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if not len(self.c):
            return np.full(len(xy), np.inf)
        out = (np.hypot(*(xy[:, None, :] - self.c[None]).T).T - self.reach).min(axis=1)  # the bound
        k = np.arange(len(xy)) if below is None else np.where(out < below)[0]
        if not len(k):
            return out
        q = xy[k]
        z = np.full(len(q), np.inf)
        for c, Ro in self.rings:
            z = np.minimum(z, np.hypot(*(q - c).T) - Ro)
        if self.tree is not None:
            near = np.where(z > 0)[0]
            if len(near):
                dist, _ = self.tree.query(q[near], distance_upper_bound=200.0)
                dist[self.polys.contains(q[near])] = 0.0
                z[near] = np.minimum(z[near], dist)
        out[k] = z
        return out

    def near(self, xy: np.ndarray) -> np.ndarray:
        """Points (projected) within a ring's reach (its arms' ends from its centre)."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if not len(self.c):
            return np.zeros(len(xy), dtype=bool)
        return (np.hypot(*(xy[:, None, :] - self.c[None]).T).T < self.reach).any(axis=1)

    def without_labels(self, extra, frame):
        """The surface step's road found as an area (extra: stage frame x, y -> surface name or None) left out within
        each ring's reach: the design draws the road there (the ring, its arms), and the patches the aerial imagery
        finds round a roundabout (verges, gores, corners) would be road on the grass beside it."""
        zone = self

        def f(x, y):
            out = np.array(extra(x, y), dtype=object)
            e, n = frame.to_proj(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
            out[zone.near(np.column_stack([np.ravel(e), np.ravel(n)])).reshape(out.shape)] = None
            return out

        return f

    def edge(self, edge):
        """A road-edge distance (process/scenery.py EdgeDistance) that counts the zone as road too."""
        zone = self

        class _Edge:
            def __call__(self, pts, with_along=False, with_side=False):
                res = edge(pts, with_along=with_along, with_side=with_side)
                d = res[0] if isinstance(res, tuple) else res
                d = np.minimum(d, zone.distance(pts, below=d))
                return (d,) + res[1:] if isinstance(res, tuple) else d

        return _Edge()


def keep_off_roadside(objects: dict | None, zone: Zone, origin: tuple[float, float]) -> tuple[dict | None, int]:
    """The roadside's objects (export/roadside.py: guardrails, walls ...) without the pieces standing in the zone or
    within BARRIER_CLEAR_M of it; and how many went."""
    if objects is None or not objects.get("instances"):
        return objects, 0
    ox, oy = origin
    pos = np.array(
        [[i["transform"]["position"][0] + ox, oy - i["transform"]["position"][2]] for i in objects["instances"]]
    )
    keep = zone.distance(pos) > BARRIER_CLEAR_M
    gone = int((~keep).sum())
    if gone:
        objects = {**objects, "instances": [i for i, k in zip(objects["instances"], keep) if k]}
        objects["instances_total"] = objects["instances_in_corridor"] = len(objects["instances"])
    return objects, gone


def _route_clear(d: Design, xy: np.ndarray) -> np.ndarray:
    """Per route vertex: its own lines left out there (on a ring, over an island, round an arm's mouth)."""
    clear = _PolySet(d.clear).contains(xy) if d.clear else np.zeros(len(xy), dtype=bool)
    for c, Ro, _ in d.rings:
        clear |= np.hypot(*(xy - c).T) < Ro + 0.3
    return clear


def route_lines(d: Design, cl: np.ndarray):
    """For export/road_lines.py: per centreline vertex (cl: E, N, ...) whether the route's own lines are left out
    there (on the ring, over an island) and whether its centre line is solid (SOLID_BEFORE_M m before an island)."""
    xy = np.asarray(cl, dtype=float)[:, :2]
    clear = _route_clear(d, xy)
    solid = np.zeros(len(xy), dtype=bool)
    for n in d.noses:
        solid |= np.hypot(*(xy - n).T) < SOLID_BEFORE_M
    return clear, solid & ~clear


class MeshHeight:
    """The terrain mesh's height (stage frame Z) at points (stage frame X, Y): the triangle each is in, else the nearest
    vertex; NaN without a mesh. Each tile's k-d tree of its triangles is made the first time a point falls in it, and
    kept for the next call (the kerbs and the stage's limit ask the same tiles)."""

    K = 16  # candidate triangles a point (the nearest centroids)

    def __init__(self, tiles):
        self.tiles = list(tiles)
        self._idx: dict[int, tuple] = {}
        self._all = None

    def _tile(self, n: int):
        if n not in self._idx:
            t = self.tiles[n]
            tri = np.vstack([v for v in t.materials.values() if len(v)])
            self._idx[n] = (tri, cKDTree(t.positions[tri, :2].mean(axis=1)))
        return self._idx[n]

    def __call__(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=float)[:, :2]
        z = np.full(len(pts), np.nan)
        for n, t in enumerate(self.tiles):
            P = t.positions
            lo, hi = P[:, :2].min(axis=0), P[:, :2].max(axis=0)
            k = np.where(np.isnan(z) & np.all((pts >= lo) & (pts <= hi), axis=1))[0]
            if not len(k):
                continue
            tri, tree = self._tile(n)
            _, cand = tree.query(pts[k], k=min(self.K, len(tri)))
            cand = cand.reshape(len(k), -1)
            a, b, c = (P[tri[cand, i]] for i in range(3))  # (points, candidates, 3)
            q = pts[k][:, None, :]
            v0, v1, v2 = b[..., :2] - a[..., :2], c[..., :2] - a[..., :2], q - a[..., :2]
            det = v0[..., 0] * v1[..., 1] - v1[..., 0] * v0[..., 1]
            ok = np.abs(det) > 1e-12
            det = np.where(ok, det, 1.0)
            w1 = (v2[..., 0] * v1[..., 1] - v1[..., 0] * v2[..., 1]) / det
            w2 = (v0[..., 0] * v2[..., 1] - v2[..., 0] * v0[..., 1]) / det
            ok &= (w1 >= -1e-6) & (w2 >= -1e-6) & (w1 + w2 <= 1 + 1e-6)
            hit = ok.any(axis=1)
            f = np.argmax(ok, axis=1)[hit]
            r = np.arange(len(k))[hit]
            az = a[r, f, 2]
            z[k[hit]] = az + w1[r, f] * (b[r, f, 2] - az) + w2[r, f] * (c[r, f, 2] - az)
        miss = np.isnan(z)
        if miss.any() and self.tiles:
            if self._all is None:
                allp = np.vstack([t.positions for t in self.tiles])
                self._all = (allp[:, 2], cKDTree(allp[:, :2]))
            _, j = self._all[1].query(pts[miss])
            z[miss] = self._all[0][j]
        return z


def kerbs_ir(d: Design, frame, heights: MeshHeight, to_ir, keep=None) -> dict | None:
    """stage.json `kerbs` (a fork extension of the builder: docs/stage-ir.md): each kerb as a closed line of points
    (IR frame: x east, y up, z south) along its road face, at the ground's height just outside it (the road). keep:
    stage-frame (n, 2) -> bool, the kerbs kept (all their points)."""
    rings, outs = [], []
    for poly in d.kerbs:
        ring = _resample(_closed(_ccw(poly)), 0.5)[:-1]
        X, Y = frame.to_stage(ring[:, 0], ring[:, 1])
        xy = np.column_stack([X, Y])
        if keep is not None and not np.all(keep(xy)):
            continue
        out = _offset_closed(ring, 0.05)  # the road just outside the island
        ox, oy = frame.to_stage(out[:, 0], out[:, 1])
        rings.append(xy)
        outs.append(np.column_stack([ox, oy]))
    if not rings:
        return None
    z = np.split(heights(np.vstack(outs)), np.cumsum([len(r) for r in rings])[:-1])
    lines = [{"points": np.round(to_ir(np.column_stack([r, h])), 3).tolist(), "closed": True} for r, h in zip(rings, z)]
    return {
        "lines": lines,
        "height_m": KERB_H_M,
        "note": "the islands' kerbs: drawn by the builder with the game's kerb along each line (its road face on it, "
        "the island on the side the line turns to); the island's ground inside is raised height_m in collision.glb",
    }


def _thin(p: np.ndarray, step: float) -> np.ndarray:
    """p without the points closer than step to the one kept before (the last always kept): lighter for the map."""
    if len(p) <= 4:
        return p
    keep, last = [0], p[0]
    for i in range(1, len(p) - 1):
        if np.hypot(*(p[i] - last)) >= step:
            keep.append(i)
            last = p[i]
    keep.append(len(p) - 1)
    return p[keep]


def _raster(mask: np.ndarray, x0: float, y0: float, res: float, poly: np.ndarray) -> None:
    """mask (rows y, columns x; cell (i, j) centred on x0 + (j + .5) res, y0 + (i + .5) res) |= inside poly."""
    lo = np.floor((poly.min(axis=0) - [x0, y0]) / res).astype(int)
    hi = np.ceil((poly.max(axis=0) - [x0, y0]) / res).astype(int) + 1
    lo = np.maximum(lo, 0)
    hi = np.minimum(hi, [mask.shape[1], mask.shape[0]])
    if (hi <= lo).any():
        return
    jj, ii = np.meshgrid(np.arange(lo[0], hi[0]), np.arange(lo[1], hi[1]))
    q = np.column_stack([x0 + (jj.ravel() + 0.5) * res, y0 + (ii.ravel() + 0.5) * res])
    inside = MPath(_closed(poly)).contains_points(q).reshape(jj.shape)
    mask[lo[1] : hi[1], lo[0] : hi[0]] |= inside


def stage_contour(
    d: Design, frame, centre: np.ndarray, left: np.ndarray, right: np.ndarray, heights: MeshHeight, to_ir
) -> dict | None:
    """The stage's limit for the builder (stage.json `contour`, its respawn walls): the builder's own (each gate's left
    and right edges CONTOUR_PUSH_M m out, from the first gate along the left edges and back along the right ones)
    joined with every ring and its arms ZONE_MARGIN_M m round them, traced on a grid, at the mesh's height (heights).
    centre (X, Y, Z), left and right (each gate's road edges): stage frame; frame puts the rings there. None when no
    ring comes near the road: the builder lays its own."""
    from contourpy import contour_generator
    from scipy.ndimage import distance_transform_edt

    if not d or len(centre) < 2:
        return None
    C, Lf, Rt = (np.asarray(a, dtype=float)[:, :2] for a in (centre, left, right))

    def push(e):
        v = e - C
        n = np.linalg.norm(v, axis=1, keepdims=True)
        return np.where(n > 0.01, e + v / np.maximum(n, 1e-9) * CONTOUR_PUSH_M, e)

    Lp, Rp = push(Lf), push(Rt)

    def stage_xy(p):
        x, y = frame.to_stage(p[:, 0], p[:, 1])
        return np.column_stack([x, y])

    near = cKDTree(C)
    shapes = []  # (ring centre, radius reached, [polygons]) in the stage frame
    for c, Ro, _ in d.rings:
        cs = stage_xy(np.asarray(c, dtype=float)[None])[0]
        if near.query(cs)[0] > Ro + ARM_STUB_M + ZONE_MARGIN_M + CONTOUR_PUSH_M:
            continue
        polys = [stage_xy(circle(c, Ro, 0.5))]
        polys += [stage_xy(a) for a in d.arms if np.hypot(*(a.mean(axis=0) - c)) < Ro + 3 * ARM_STUB_M]
        reach = max(float(np.max(np.hypot(*(q - cs).T))) for q in polys)
        shapes.append((cs, reach, polys))
    if not shapes:
        return None
    allp = np.vstack([Lp, Rp, C] + [q for _, _, ps in shapes for q in ps])
    pad = ZONE_MARGIN_M + 5.0
    x0, y0 = allp.min(axis=0) - pad
    x1, y1 = allp.max(axis=0) + pad
    res = max(CONTOUR_RES_M, math.sqrt((x1 - x0) * (y1 - y0) / CONTOUR_MAX_CELLS))
    mask = np.zeros((int((y1 - y0) / res) + 1, int((x1 - x0) / res) + 1), dtype=bool)
    for i in range(len(C) - 1):  # the builder's corridor: triangles, so a sharp bend's crossed edges still fill
        for E in (Lp, Rp):
            _raster(mask, x0, y0, res, np.array([C[i], C[i + 1], E[i + 1]]))
            _raster(mask, x0, y0, res, np.array([C[i], E[i + 1], E[i]]))
    for cs, reach, polys in shapes:  # each ring and its arms, ZONE_MARGIN_M round them
        r = reach + ZONE_MARGIN_M + 2 * res
        j0, i0 = max(int((cs[0] - r - x0) / res), 0), max(int((cs[1] - r - y0) / res), 0)
        j1, i1 = (
            min(int((cs[0] + r - x0) / res) + 1, mask.shape[1]),
            min(int((cs[1] + r - y0) / res) + 1, mask.shape[0]),
        )
        win = np.zeros((i1 - i0, j1 - j0), dtype=bool)
        for q in polys:
            _raster(win, x0 + j0 * res, y0 + i0 * res, res, q)
        mask[i0:i1, j0:j1] |= distance_transform_edt(~win) * res <= ZONE_MARGIN_M
    lines = contour_generator(z=np.pad(mask, 1).astype(np.float32)).lines(0.5)
    if not lines:
        return None
    ring = max(lines, key=len)  # the outer outline (holes are shorter)
    xy = np.column_stack([x0 + (ring[:, 0] - 0.5) * res, y0 + (ring[:, 1] - 0.5) * res])
    if np.hypot(*(xy[0] - xy[-1])) < 1e-6:
        xy = xy[:-1]
    xy = _thin(xy, CONTOUR_STEP_M)
    own = np.vstack([Lp, Rp[::-1]])  # as the builder runs round its own: the same way, from the first gate's left
    if np.sign(_area(xy)) != np.sign(_area(own)):
        xy = xy[::-1]
    xy = np.roll(xy, -int(np.argmin(np.hypot(*(xy - Lp[0]).T))), axis=0)
    z = heights(xy)
    if np.isnan(z).any():  # off the mesh (it should not be): the road's height at the nearest gate
        z = np.where(np.isnan(z), np.asarray(centre, dtype=float)[near.query(xy)[1], 2], z)
    pts = to_ir(np.column_stack([xy, z]))
    return {
        "points": np.round(pts, 2).tolist(),
        "closed": True,
        "rings": len(shapes),
        "note": f"the builder's own limit ({CONTOUR_PUSH_M:g} m outside the road's edges) with {len(shapes)} "
        f"roundabout(s) and their arms {ZONE_MARGIN_M:g} m round them (export/roundabouts.py)",
    }


def view(d: Design, to_lonlat) -> dict:
    """The design for the app's map: painted polygons, kerbs and the arms' road as [[lat, lon], ...] (to_lonlat: E, N
    -> lon, lat)."""

    def ll(p):
        p = _thin(np.asarray(p, dtype=float), VIEW_STEP_M)
        lon, lat = to_lonlat(p[:, 0], p[:, 1])
        return np.round(np.column_stack([lat, lon]), 7).tolist()

    return {
        "paint": [ll(p) for p in d.paint],
        "kerbs": [ll(_closed(p)) for p in d.kerbs],
        "road": [ll(p) for p in d.arms],
        "notes": sorted(set(d.notes)),
    }
