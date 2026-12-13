"""Roundabouts on the route: found in the OSM roads, each with its splitter islands, as a suggestion to edit.

Rings: ways tagged junction=roundabout|circular (joined by shared nodes); and, for roads data without that tag (a
roads layer fetched before the roads step kept it), short cycles of the road graph through the route's nodes that are
round (radius R_MIN..R_MAX, little spread, compact). OSM draws a roundabout in its direction of travel; a ring found
by its shape takes the country's (anticlockwise where traffic keeps right).

Arms: the roads leaving the ring, followed outward; two that meet again within SPLIT_MAX_M of the ring are one arm
split round an island (no oneway tag needed). The carriageway on the right of someone driving in is the entry (left
where traffic keeps left).

Islands: per split arm, a triangle: its nose (away from the ring) and its two corners at the ring, entry side and
exit side, 0.5 m out from the ring's edge. The island's width along the arm is fitted to the gap between the two
carriageways (minus a lane each). Kerbed or painted from the LiDAR terrain: kerbed where the island stands
KERB_LIFT_M or more over its two lanes along KERB_SHARE of it (a kerb is 0.10-0.15 m; paint is flat); a kerbed
island's nose is where it starts to stand up, or where it is KERB_MIN_GAP_M wide, and the hatching before it is
painted (hatch_m). A painted island's nose is where it is NOSE_GAP_M wide.

The suggestion goes into the stage file ([roundabouts], core/stage.py RoundaboutsConfig) once, then is edited in the
app (the ring's centre and radius, each island's three points, its sides, its kind); export/roundabouts.py draws it.
OSM-derived (ODbL): measured from, never exported as is.
"""

from __future__ import annotations

import heapq
import json
import math
from collections import defaultdict

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

KEY = 2  # decimals of the node key (cm)
CYCLE_MAX_M = 330.0  # a ring's perimeter at most (R about 50 m)
R_MIN, R_MAX = 4.0, 50.0  # m: a ring's radius (its middle line)
ROUND_CV = 0.06  # radius spread / mean radius, at most
ROUND_COMPACT = 0.92  # 4 pi A / P^2, at least
SPLIT_MAX_M = 90.0  # m from the ring: two arms that meet within this are one split arm
NEAR_ROUTE_M = 60.0  # m: rings are looked for through the road nodes this near the route
APPROACH_M = 60.0  # m of the road beyond the split the island's axis is fitted along
APPROACH_TURN_DEG = 60.0  # ... up to where it has turned this much
AXIS_SMOOTH_M = 3.0  # m: the island axis smoothed
STEP = 0.25  # m between axis samples
OUTLINE_GAP_M = 0.5  # the island's corners this far out from the ring's outer edge
NOSE_GAP_M = 0.6  # a painted island's nose: where it is this wide
KERB_MIN_GAP_M = 1.8  # a kerbed island's nose at the latest where it is this wide
KERB_LIFT_M = 0.085  # kerbed: the island's upper quartile this much over its lanes
KERB_SHARE = 0.25  # ... raised over this share of its length
RAISED_M = 0.07  # a sample this high over its lanes stands up (where the kerb's nose is looked for)
RAISED_RUN_M = 1.0  # ... over at least this length
MIN_BASE_M = 1.0  # an island narrower than this at the ring is no island (the arm is an opening)
MAX_HATCH_M = 25.0  # m of hatching before a kerbed island's nose, at most
NOSE_TANGENT_M = 3.0  # the road's direction at an island's nose: over this far either side (export bends the island)
ARM_HALF_M = 4.0  # m either side of a plain arm's ring node: its opening in the ring's edge line
LEFT_HAND = {"GB", "IE", "MT", "CY", "JE", "GG", "IM"}  # countries where traffic keeps left (rings clockwise)


def ring_width(radius: float) -> float:
    """The ring's carriageway width (m) for its middle-line radius: wider rings for bigger roundabouts."""
    return 6.5 if radius < 12 else 7.5 if radius < 20 else 8.5 if radius < 30 else 9.5


def lane_widths(radius: float) -> tuple[float, float]:
    """(entry, exit) lane width (m) at the ring: the exit wider, as built."""
    return (3.8, 4.3) if radius < 20 else (4.0, 4.5)


def _cross(a, b) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


def _key(x, y):
    return (round(float(x), KEY), round(float(y), KEY))


class Graph:
    """The OSM road lines as a graph of nodes (keyed to the cm) and edges, each edge knowing its way."""

    def __init__(self, features: list[dict]):
        self.adj: dict = defaultdict(set)
        self.edge_way: dict = {}
        self.ways: dict = {}
        self.xy: dict = {}
        for n, f in enumerate(features):
            if f["geometry"]["type"] != "LineString" or "highway" not in f["properties"]:
                continue
            p = f["properties"]
            wid = p.get("osm_id", f"w{n}")
            ks = []
            for c in f["geometry"]["coordinates"]:
                k = _key(*c[:2])
                self.xy[k] = np.array(c[:2], dtype=float)
                ks.append(k)
            self.ways[wid] = (p, ks)
            for a, b in zip(ks, ks[1:]):
                if a != b:
                    self.adj[a].add(b)
                    self.adj[b].add(a)
                    self.edge_way[(a, b)] = self.edge_way[(b, a)] = wid

    def length(self, a, b) -> float:
        return float(np.hypot(*(self.xy[a] - self.xy[b])))

    def shortest(self, a, b, banned, limit):
        """Shortest path a -> b not using the edge `banned`, at most `limit` m (Dijkstra): (nodes, m) or (None, None)."""
        dist, prev, h = {a: 0.0}, {}, [(0.0, a)]
        while h:
            d, u = heapq.heappop(h)
            if u == b:
                path = [b]
                while path[-1] != a:
                    path.append(prev[path[-1]])
                return path[::-1], d
            if d > dist.get(u, 1e18) or d > limit:
                continue
            for v in self.adj[u]:
                if {u, v} == set(banned):
                    continue
                nd = d + self.length(u, v)
                if nd < dist.get(v, 1e18) and nd <= limit:
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(h, (nd, v))
        return None, None


def roundness(pts) -> dict:
    """centre, radius (mean, of the outline densified every metre), cv (spread / radius), compact (4 pi A / P^2),
    perimeter of a closed outline."""
    p = np.asarray(pts, dtype=float)
    if len(p) > 1 and np.allclose(p[0], p[-1]):
        p = p[:-1]
    q = np.vstack([p, p[:1]])
    seg = np.hypot(*np.diff(q, axis=0).T)
    per = float(seg.sum())
    s = np.r_[0, np.cumsum(seg)]
    t = np.linspace(0, per, max(24, int(per)), endpoint=False)
    d = np.column_stack([np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])])
    x, y = p[:, 0], p[:, 1]
    area = 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))
    c = d.mean(axis=0)
    r = np.hypot(*(d - c).T)
    return {
        "centre": c,
        "radius": float(r.mean()),
        "cv": float(r.std() / max(r.mean(), 1e-6)),
        "compact": float(4 * math.pi * area / max(per, 1e-9) ** 2),
        "perimeter": per,
    }


def _order_ring(g: Graph, nodeset):
    """The ring's nodes in order (a cycle through nodeset), or None when they do not close."""
    start = next(iter(nodeset))
    out, prev = [start], None
    while True:
        nxt = [v for v in g.adj[out[-1]] if v in nodeset and v != prev and (len(out) < 2 or v != out[-2])]
        if not nxt:
            return None
        if start in nxt and len(out) > 2:
            return out
        nxt = [v for v in nxt if v not in out]
        if not nxt:
            return None
        prev = out[-1]
        out.append(nxt[0])
        if len(out) > len(nodeset) + 1:
            return None


def tagged_rings(g: Graph) -> list[dict]:
    """Rings of ways tagged junction=roundabout|circular, with their direction of travel (the ways' node order)."""
    parent: dict = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            a = parent[a]
        return a

    rb = [(wid, ks) for wid, (p, ks) in g.ways.items() if p.get("junction") in ("roundabout", "circular")]
    for _, ks in rb:
        for k in ks[1:]:
            parent[find(k)] = find(ks[0])
    comp = defaultdict(list)
    for wid, ks in rb:
        comp[find(ks[0])].append((wid, ks))
    rings = []
    for ws in comp.values():
        nodes = _order_ring(g, {k for _, ks in ws for k in ks})
        if nodes is None:
            continue
        c = np.mean([g.xy[k] for k in nodes], axis=0)
        turn = 0.0
        for _, ks in ws:
            p = np.array([g.xy[k] for k in ks])
            a = np.unwrap(np.arctan2(p[:, 1] - c[1], p[:, 0] - c[0]))
            turn += a[-1] - a[0]
        rings.append({"nodes": nodes, "source": "tag", "anticlockwise": bool(turn > 0)})
    return rings


def geometric_rings(g: Graph, near) -> list[dict]:
    """Round short cycles of the graph through the nodes near the route (near: node key -> bool)."""
    seen, rings = set(), []
    for a in list(g.adj):
        if not near(a):
            continue
        for b in g.adj[a]:
            if (b, a) in seen:
                continue
            seen.add((a, b))
            path, _ = g.shortest(b, a, (a, b), CYCLE_MAX_M)
            if path is None:
                continue
            st = roundness([g.xy[k] for k in path])
            if not (R_MIN <= st["radius"] <= R_MAX and st["cv"] <= ROUND_CV and st["compact"] >= ROUND_COMPACT):
                continue
            fs = frozenset(path)
            if any(len(fs & r["_set"]) > 0.6 * len(fs) for r in rings):
                continue
            rings.append({"nodes": path, "source": "geometry", "anticlockwise": None, "_set": fs})
    for r in rings:
        r.pop("_set")
    return rings


def _follow(g: Graph, ring_set, start, first, limit=SPLIT_MAX_M + 40) -> list:
    """The nodes walking out from ring node `start` through `first`, straight on at forks, up to `limit` m."""
    path = [start, first]
    d = g.length(start, first)
    while d < limit:
        u, prev = path[-1], path[-2]
        nxt = [v for v in g.adj[u] if v != prev and v not in ring_set and v not in path]
        if not nxt:
            break
        h = g.xy[u] - g.xy[prev]
        h /= np.linalg.norm(h) + 1e-9

        def ahead(v, u=u, h=h):
            w = g.xy[v] - g.xy[u]
            return float(np.dot(h, w / (np.linalg.norm(w) + 1e-9)))

        v = max(nxt, key=ahead)
        d += g.length(u, v)
        path.append(v)
    return path


def arms(g: Graph, nodes: list, centre: np.ndarray, radius: float, right_hand: bool = True) -> list[dict]:
    """The roads leaving a ring: split arms (entry and exit carriageways, ring -> merge, and the road beyond the merge)
    and plain arms (the ring node and the road), by their bearing."""
    rs = set(nodes)
    c = centre
    legs = []
    for k in nodes:
        for v in g.adj[k]:
            if v not in rs:
                legs.append({"ring_node": k, "path": _follow(g, rs, k, v)})
    used, out = set(), []
    for i, a in enumerate(legs):
        if i in used:
            continue
        best = None
        for j, b in enumerate(legs):
            if j <= i or j in used or a["ring_node"] == b["ring_node"]:
                continue
            bs = set(b["path"][1:])
            common = [n for n in a["path"][1:] if n in bs]
            if not common:
                continue
            m = common[0]
            dm = float(np.hypot(*(g.xy[m] - c))) - radius
            if dm <= SPLIT_MAX_M and (best is None or dm < best[1]):
                best = (j, dm, m)
        if best is None:
            out.append({"kind": "single", "ring_node": a["ring_node"], "path": [g.xy[n] for n in a["path"]]})
            used.add(i)
            continue
        j, dm, m = best
        b = legs[j]
        used |= {i, j}
        ca = a["path"][: a["path"].index(m) + 1]
        cb = b["path"][: b["path"].index(m) + 1]
        M = g.xy[m]
        to_c = c - M

        def side(ch, to_c=to_c, M=M):
            return _cross(to_c, np.mean([g.xy[n] for n in ch], axis=0) - M)

        # driving in (towards the centre), the entry is on the right where traffic keeps right
        entry, exit_ = (ca, cb) if (side(ca) < side(cb)) == right_hand else (cb, ca)
        both = set(entry) | set(exit_)
        on = [v for v in g.adj[m] if v not in both]
        beyond = _follow(g, rs | both, m, on[0], APPROACH_M) if on else [m]
        out.append(
            {
                "kind": "split",
                "entry": [g.xy[n] for n in entry],
                "exit": [g.xy[n] for n in exit_],
                "beyond": [g.xy[n] for n in beyond],
                "merge_dist": dm,
            }
        )
    for arm in out:
        p = (arm["entry"][0] + arm["exit"][0]) / 2 if arm["kind"] == "split" else g.xy[arm["ring_node"]]
        arm["bearing"] = math.atan2(p[1] - c[1], p[0] - c[0])
    return sorted(out, key=lambda a: a["bearing"])


def passage(centre, radius, guide: np.ndarray) -> dict | None:
    """Where the route (guide: its points in order) runs round the ring: the first run of its points on the ring's
    circle; None when it does not. turn_deg: + anticlockwise."""
    d = np.hypot(*(guide - centre).T)
    idx = np.where(np.abs(d - radius) < max(2.5, 0.15 * radius))[0]
    if not len(idx):
        return None
    run = np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)[0]
    i0, i1 = int(run[0]), int(run[-1])
    ang = np.unwrap(np.arctan2(guide[i0 : i1 + 1, 1] - centre[1], guide[i0 : i1 + 1, 0] - centre[0]))
    return {"i_in": i0, "i_out": i1, "turn_deg": math.degrees(ang[-1] - ang[0])}


def detect(features: list[dict], guide: np.ndarray, right_hand: bool = True) -> list[dict]:
    """The roundabouts the route goes through or past (within its ring), in the route's order: centre, radius (the
    ring's middle line, m), anticlockwise (its direction of travel), source ("tag" / "geometry"), route_m (where the
    route meets it), passage (or None) and arms (see arms())."""
    g = Graph(features)
    gx = np.asarray(guide, dtype=float)[:, :2]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(gx, axis=0).T))]
    tree = cKDTree(gx)

    def near(k) -> bool:
        return tree.query(g.xy[k])[0] < NEAR_ROUTE_M

    rings = tagged_rings(g)
    taken = set().union(*(set(r["nodes"]) for r in rings)) if rings else set()
    rings += [r for r in geometric_rings(g, near) if not (set(r["nodes"]) & taken)]
    out = []
    for r in rings:
        st = roundness([g.xy[k] for k in r["nodes"]])
        if not (R_MIN <= st["radius"] <= R_MAX):
            continue
        c, R = st["centre"], st["radius"]
        pas = passage(c, R, gx)
        if pas is None:
            d, i = tree.query(c)
            if d > R + 3:
                continue  # beside the route, not on it
            pas = None
            route_m = float(s[i])
        else:
            route_m = float(s[pas["i_in"]])
        anticlockwise = r["anticlockwise"] if r["anticlockwise"] is not None else right_hand
        out.append(
            {
                "centre": c,
                "radius": R,
                "anticlockwise": bool(anticlockwise),
                "source": r["source"],
                "route_m": route_m,
                "passage": pas,
                "arms": arms(g, r["nodes"], c, R, right_hand=anticlockwise),
            }
        )
    return sorted(out, key=lambda r: r["route_m"])


# --- the islands: measured along each split arm ---


def arc_length(p) -> np.ndarray:
    """The distance along a polyline at each of its points (0 at the first)."""
    return np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def resample(p, step: float) -> np.ndarray:
    """A polyline's points evenly spaced, at most step apart, its ends kept (one point when it has no length)."""
    p = np.asarray(p, dtype=float)
    s = arc_length(p)
    if s[-1] <= 1e-9:
        return p[:1]
    t = np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / step)) + 1))
    return np.column_stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])])


def _left_normals(p) -> np.ndarray:
    d = np.gradient(p, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-12
    return np.column_stack([-d[:, 1], d[:, 0]])


def _until_turn(p, deg=APPROACH_TURN_DEG):
    """The polyline from its start until its heading has turned `deg` from the start's (the stage's road goes on)."""
    if len(p) < 9:
        return p
    d = np.diff(p, axis=0)
    h = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    k = np.where(np.abs(h - h[: min(8, len(h))].mean()) > math.radians(deg))[0]
    return p[: max(k[0], 8) + 1] if len(k) else p


def island_of(arm: dict, centre, radius: float, terrain=None, right_hand: bool = True) -> dict | None:
    """A split arm's island: {nose, entry, exit (projected points), kind ("kerb" / "painted"), hatch_m, lift_m,
    tangent (the road's direction at the nose, outward: export/roundabouts.py bends the island along it)}, or
    None where the carriageways are too close at the ring for one."""
    c = np.asarray(centre, dtype=float)
    W = ring_width(radius)
    Ro = radius + W / 2
    we, wx = lane_widths(radius)
    E = resample(np.array(arm["entry"])[::-1], 0.5)  # merge -> ring
    X = resample(np.array(arm["exit"])[::-1], 0.5)
    if len(E) < 3 or len(X) < 3:
        return None
    tt = np.linspace(0, 1, 120)

    def even(p):
        s = arc_length(p)
        return np.column_stack([np.interp(tt * s[-1], s, p[:, 0]), np.interp(tt * s[-1], s, p[:, 1])])

    Es, Xs = even(E), even(X)
    mid = (Es + Xs) / 2
    B = np.asarray(arm.get("beyond") or [], dtype=float)
    if len(B) < 2:
        B = np.array([mid[0] - (mid[3] - mid[0]) * 10, mid[0]])
    B = resample(B, STEP)
    B = _until_turn(B[arc_length(B) <= APPROACH_M])
    sM = float(arc_length(B)[-1])
    A = resample(np.vstack([B[::-1], mid[1:]]), STEP)
    t = A[-1] - A[-5]
    t /= np.linalg.norm(t) + 1e-12
    A = np.vstack([A, A[-1] + np.outer(np.arange(1, int(12 / STEP)) * STEP, t)])  # on into the ring
    A = gaussian_filter1d(A, AXIS_SMOOTH_M / STEP, axis=0, mode="nearest")
    s = arc_length(A)
    n = _left_normals(A)
    d = np.hypot(*(A - c).T)
    if not (d < Ro + OUTLINE_GAP_M).any():
        return None
    iend = int(np.argmax(d < Ro + OUTLINE_GAP_M))
    iM = int(np.searchsorted(s, sM))
    if iend <= iM + 4:
        return None
    # the island's width g(s): a cubic without a constant term fitted to the measured gap minus a lane each side,
    # growing only
    sj = np.array([s[int(np.argmin(np.hypot(*(A - m).T)))] for m in mid])
    gj = np.hypot(*(Es - Xs).T) - (we + wx) / 2
    span = max(s[iend] - sM, 1.0)
    u = (sj - sM) / span
    ok = (u > 0) & (u <= 1.05)
    if ok.sum() < 4:
        return None
    U = np.column_stack([u[ok], u[ok] ** 2, u[ok] ** 3])
    coef, *_ = np.linalg.lstsq(U, gj[ok], rcond=None)
    uu = np.clip((s - sM) / span, 0, 1)
    g = np.where(s > sM, coef[0] * uu + coef[1] * uu**2 + coef[2] * uu**3, 0.0)
    g = np.maximum.accumulate(np.maximum(g, 0.0))
    if g[iend] < MIN_BASE_M:
        return None
    # the entry carriageway's side of the axis (+1: its left)
    k = len(mid) // 2
    side = 1.0 if float(np.dot(n[int(np.argmin(np.hypot(*(A - mid[k]).T)))], Es[k] - mid[k])) >= 0 else -1.0
    le = np.full(len(A), we)
    lx = np.full(len(A), wx)
    # kerbed or painted (the LiDAR terrain), and where a kerb's nose is
    kind, s_nose, lift = "painted", None, None
    if terrain is not None:
        dz = np.full(len(A), np.nan)
        f = np.linspace(-0.35, 0.35, 7)
        for i in range(iM, iend, 2):
            if g[i] < 0.9:
                continue
            q = A[i] + np.outer(f * g[i], n[i])
            lanes = np.array([A[i] + n[i] * side * (g[i] / 2 + le[i] / 2), A[i] - n[i] * side * (g[i] / 2 + lx[i] / 2)])
            h, hl = terrain(q[:, 0], q[:, 1]), terrain(lanes[:, 0], lanes[:, 1])
            if np.isnan(h).all() or np.isnan(hl).all():
                continue
            dz[i] = np.nanmedian(h) - np.nanmean(hl)
        seg = dz[iM:iend]
        valid = ~np.isnan(seg)
        if valid.any():
            raised = np.nan_to_num(seg, nan=0.0) > RAISED_M
            share = float(raised[valid].mean())
            lift = float(np.nanpercentile(seg, 75))
            run = max(1, int(RAISED_RUN_M / (2 * STEP)))
            starts = [j for j in np.where(raised)[0] if raised[j : j + 2 * run : 2].all()]
            if share >= KERB_SHARE and lift >= KERB_LIFT_M and starts:
                kind = "kerb"
                s_nose = float(s[iM + starts[0]])
    if kind == "kerb":
        wide = np.where((g >= KERB_MIN_GAP_M) & (np.arange(len(A)) < iend))[0]
        if len(wide):
            s_nose = min(s_nose, float(s[wide[0]])) if s_nose is not None else float(s[wide[0]])
        if s_nose is None or s_nose > s[iend] - 2:
            kind, s_nose = "painted", None
    if kind == "painted":
        tip = np.where(g >= NOSE_GAP_M)[0]
        s_nose = float(s[tip[0]]) if len(tip) else sM
    i_nose = int(np.clip(np.searchsorted(s, s_nose), 0, iend - 1))
    entry = A[iend] + n[iend] * side * g[iend] / 2
    exit_ = A[iend] - n[iend] * side * g[iend] / 2
    hatch = min(MAX_HATCH_M, max(0.0, s_nose - sM)) if kind == "kerb" else 0.0
    k = max(1, int(NOSE_TANGENT_M / STEP))  # the road's direction at the nose, outward (A runs towards the ring)
    tangent = A[max(i_nose - k, 0)] - A[min(i_nose + k, len(A) - 1)]
    return {
        "nose": A[i_nose],
        "entry": entry,
        "exit": exit_,
        "kind": kind,
        "hatch_m": round(float(hatch), 1),
        "lift_m": None if lift is None else round(lift, 3),
        "tangent": tangent / (np.linalg.norm(tangent) + 1e-12),
    }


def _bearing_deg(p, c) -> float:
    """Compass bearing (degrees clockwise from north) of p seen from c, projected coordinates."""
    return math.degrees(math.atan2(p[0] - c[0], p[1] - c[1])) % 360.0


def suggest(rings: list[dict], terrain=None) -> list[dict]:
    """The stage-file suggestion for detected rings (projected): per ring its centre, radius_m (its outer edge), width_m,
    clockwise, islands ({nose, entry, exit, kind, hatch_m}) and openings (the plain arms: [from, to] compass bearings,
    clockwise) where its edge line is broken."""
    out = []
    for r in rings:
        c, R = np.asarray(r["centre"], dtype=float), float(r["radius"])
        W = ring_width(R)
        Ro = R + W / 2
        right_hand = r["anticlockwise"]
        islands, openings = [], []
        for a in r["arms"]:
            isl = island_of(a, c, R, terrain, right_hand) if a["kind"] == "split" else None
            if isl is not None:
                islands.append(isl)
                continue
            half = math.degrees(ARM_HALF_M / Ro)
            if a["kind"] == "split":  # too close for an island: one opening over both carriageways
                b0, b1 = _bearing_deg(a["entry"][0], c), _bearing_deg(a["exit"][0], c)
                lo, hi = (b0, b1) if (b1 - b0) % 360 < 180 else (b1, b0)
                if (hi - lo) % 360 <= 2 * half:
                    openings.append([round((lo - half) % 360, 1), round((hi + half) % 360, 1)])
                    continue
                bearings = [b0, b1]  # far apart on the ring (e.g. a slip road): an opening each
            else:
                bearings = [_bearing_deg(a["path"][0], c)]
            openings += [[round((b - half) % 360, 1), round((b + half) % 360, 1)] for b in bearings]
        out.append(
            {
                "centre": c,
                "radius_m": round(Ro, 1),
                "width_m": W,
                "clockwise": not r["anticlockwise"],
                "islands": islands,
                "openings": openings,
                "route_m": r["route_m"],
                "turn_deg": None if r["passage"] is None else round(r["passage"]["turn_deg"]),
            }
        )
    return out


def detect_stage(stage) -> list[dict]:
    """The suggestion for a stage (suggest(), projected), from its OSM roads, its route and its LiDAR terrain. Needs the
    roads and route layers (Fetch); without the terrain every island is painted."""
    from ..core import manifest

    area = stage.area
    roads = manifest.layer_path(area, "roads")
    route = manifest.layer_path(area, "route")
    if roads is None or route is None:
        raise FileNotFoundError(f"needs the roads and the route first; run: build {stage.name}")
    features = json.loads(roads.read_text(encoding="utf-8"))["features"]
    guide = np.array(json.loads(route.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])
    right_hand = stage.config.location.country not in LEFT_HAND
    rings = detect(features, guide[:, :2], right_hand=right_hand)
    terrain = None
    if rings:
        try:
            from ..core.raster import load_terrain

            dtm = load_terrain(area)
            terrain = dtm.sample
        except FileNotFoundError:
            terrain = None
    return suggest(rings, terrain)
