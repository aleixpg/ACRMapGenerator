"""Centre line: the OSM route guide, smoothed, with the stretches drawn by hand; its heights, width and crossfall
from the LiDAR terrain.

The guide is resampled every STEP metres and smoothed (GUIDE_SIGMA); hand-drawn stretches ([[centreline.manual]])
replace it between their ends. The road edges are measured from that line in the DTM.

The terrain search for the road bed is kept beside it as a suggestion (shown in the app), never applied by itself: at
every STEP metres a cross-section of the DTM is taken perpendicular to the guide (±HALF metres), each candidate centre
offset is scored by how much a road-wide window around it looks like a road bed (nearly level across, planar; the
point cloud's road strip and the canopy weigh in), and Viterbi picks the cheapest smooth sequence of offsets. Where the
terrain shows no clear road bed under the line (low confidence) the share of such samples is reported for review.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core import manifest
from ..core.raster import Raster, load_terrain, load_tiles
from ..core.stage import Stage
from .canopy import covered_along

STEP = 2.0  # m between cross-sections
HALF = 12.0  # m search half-width either side of the guide
D_OFF = 0.5  # m offset resolution
WINDOW = 4.0  # m road-bed window (narrower than the road so it fits inside)
GUIDE_SIGMA = 6.0  # m smoothing of the guide before taking normals
OUT_SIGMA = 3.0  # m smoothing of the final centreline
K_RMS = 5.0  # weight of window planarity residual (1/m) vs cross slope (m/m)
PRIOR = 0.15  # cost at |offset| = HALF, quadratic: keeps ambiguous spots near the guide
SMOOTH = 0.04  # transition cost per (m of offset change)^2 between consecutive sections
MAX_SHIFT = 1.5  # m max offset change between consecutive sections
LOW_CONF_SLOPE = 0.12  # best window cross slope above this = no clear road bed
# Bridges/culverts: the DTM is bare earth, so the road drops into the gap below every bridge.
MAX_GRADE = 0.25  # longitudinal grade no road here exceeds; steeper steps are structures
STRUCT_MERGE = 60.0  # m: steep steps closer than this belong to one structure
STRUCT_PAD = 2.0  # m added on both ends of a detected structure
# Road cross-section: planar deck = centre height + crossfall * lateral offset
ROAD_Z_SIGMA = 3.0  # m smoothing of the centre height along the road
CROSS_OFFS = (-2.0, -1.0, 1.0, 2.0)  # m to the left of travel (negative = right): DTM samples for the crossfall
MAX_CROSSFALL = 0.10  # camber/superelevation never exceeds this
CROSS_SIGMA = 8.0  # m smoothing of the crossfall along the road
# Road width: per side, the first lateral offset where the DTM leaves the road plane
EDGE_SEARCH = 8.0  # m searched on each side
EDGE_STEP = 0.25  # m lateral sampling
EDGE_DEV = 0.10  # m off the road deck = cut slope, ditch or drop-off
EDGE_INNER = 1.0  # m: edges are searched beyond this offset
HALF_MIN, HALF_MAX = 2.0, 4.5  # m per side (4-9 m road)
# Road under trees: few laser pulses reach the ground there, so the terrain model is interpolated and its flattest
# strip may be anywhere. Where the canopy model shows trees over the road, the search stays near the OSM guide.
COVERED_HALF = 4.0  # m: search half-width under trees
COVERED_PRIOR = 1.0  # cost at |offset| = COVERED_HALF under trees (vs PRIOR at HALF in the open)
# Road seen in the point cloud (open road only): a strip WINDOW wide whose ground intensity differs in the same
# direction from both sides (asphalt darker than grass on both sides, gravel lighter). A field edge differs from one
# side only and does not count. The bonus is the smaller of the two side contrasts, capped.
INT_SIDE = (1.5, 4.5)  # m beyond the window's edges: the sides
INT_MIN_SHARE = 0.5  # share of cells with ground points needed in the window and in each side
INT_CAP = 0.3  # relative contrast that earns the full bonus
# Hand-drawn stretches ([[centreline.manual]] in the stage file) replace the automatic line between their first and
# last point: a smooth curve (centripetal Catmull-Rom) through the points, resampled every STEP m.
MANUAL_ENDS = 25.0  # m: a stretch's first and last points must be this close to the line (they join it there)
K_INT = 0.3  # the full bonus, in cost units (a flat window costs ~0.05, PRIOR at HALF is 0.15)
HALF_DEFAULT = 2.75  # m per side when no edge is found on either side
WIDTH_WINDOW = 21.0  # m along the road for the low-percentile filter
WIDTH_PCT = 25  # percentile: a road is only as wide as its narrow spots (a median spills over them)
WIDTH_SIGMA = 4.0  # m smoothing after the percentile filter
# Tuned on SS8 against "road edge more than 20 cm off the DTM": fixed 6 m = 22% of samples, median
# filter = 27%, this = ~2%.


def _bridge_profile(s: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, list[dict]]:
    """Replace spans where the profile is steeper than MAX_GRADE by a straight line across."""
    grade = np.abs(np.diff(z) / np.maximum(np.diff(s), 1e-6))
    steep = np.where(grade > MAX_GRADE)[0]
    zf = z.copy()
    spans: list[dict] = []
    if len(steep) == 0:
        return zf, spans
    groups = np.split(steep, np.where(np.diff(s[steep]) > STRUCT_MERGE)[0] + 1)
    for g in groups:
        a = np.searchsorted(s, s[g[0]] - STRUCT_PAD, side="right") - 1
        b = np.searchsorted(s, s[g[-1] + 1] + STRUCT_PAD, side="left")
        a, b = max(a, 0), min(b, len(s) - 1)
        line = np.interp(s[a : b + 1], [s[a], s[b]], [z[a], z[b]])
        depth = float((line - z[a : b + 1]).max())
        zf[a : b + 1] = line
        spans.append({"from_m": round(float(s[a]), 1), "to_m": round(float(s[b]), 1), "depth_m": round(depth, 2)})
    return zf, spans


def _resample(xy: np.ndarray, step: float) -> np.ndarray:
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    t = np.linspace(0, s[-1], max(2, int(round(s[-1] / step)) + 1))
    return np.column_stack([np.interp(t, s, xy[:, 0]), np.interp(t, s, xy[:, 1])])


def _smooth(a: np.ndarray, sigma_samples: float) -> np.ndarray:
    """Gaussian smoothing along axis 0 with edge padding (endpoints stay put)."""
    if sigma_samples <= 0:
        return a
    r = int(np.ceil(3 * sigma_samples))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_samples) ** 2)
    k /= k.sum()
    pad = np.pad(a, [(r, r)] + [(0, 0)] * (a.ndim - 1), mode="edge")
    if a.ndim == 1:
        return np.convolve(pad, k, mode="valid")
    return np.column_stack([np.convolve(pad[:, j], k, mode="valid") for j in range(a.shape[1])])


def _normals(xy: np.ndarray) -> np.ndarray:
    d = np.gradient(xy, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    return np.column_stack([-d[:, 1], d[:, 0]])  # left of travel direction


def _window_costs(z: np.ndarray, offs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per cross-section and centre offset: (cost, |cross slope|) of a WINDOW-wide linear fit."""
    n, m = z.shape
    half_w = int(round(WINDOW / 2 / D_OFF))
    cost = np.full((n, m), np.inf)
    slope = np.full((n, m), np.inf)
    u = np.arange(-half_w, half_w + 1) * D_OFF
    uu = (u**2).sum()
    for j in range(half_w, m - half_w):
        w = z[:, j - half_w : j + half_w + 1]
        mean = w.mean(axis=1, keepdims=True)
        b = ((w - mean) * u).sum(axis=1) / uu  # least-squares slope across the window
        resid = w - mean - b[:, None] * u
        rms = np.sqrt((resid**2).mean(axis=1))
        slope[:, j] = np.abs(b)
        cost[:, j] = np.abs(b) + K_RMS * rms
    cost[~np.isfinite(cost)] = np.inf  # NaN windows (nodata) are never chosen
    cost += PRIOR * (offs / HALF) ** 2
    return cost, slope


def _strip_mean(v: np.ndarray, a: int, b: int) -> tuple[np.ndarray, np.ndarray]:
    """Per cross-section and column j: mean and share of valid cells of v[:, j + a : j + b + 1] (NaN = no data)."""
    n, m = v.shape
    ok = np.isfinite(v)
    cs = np.concatenate([np.zeros((n, 1)), np.cumsum(np.where(ok, v, 0.0), axis=1)], axis=1)
    cn = np.concatenate([np.zeros((n, 1)), np.cumsum(ok, axis=1)], axis=1)
    j = np.arange(m)
    lo, hi = np.clip(j + a, 0, m), np.clip(j + b + 1, 0, m)
    width = b - a + 1
    total, count = cs[:, hi] - cs[:, lo], cn[:, hi] - cn[:, lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(count > 0, total / count, np.nan)
    return mean, count / width


def _intensity_bonus(inten: np.ndarray) -> np.ndarray:
    """Per cross-section and offset: 0..1, how clearly a road-wide strip there stands out from both sides."""
    hw = int(round(WINDOW / 2 / D_OFF))
    s0, s1 = (int(round(x / D_OFF)) for x in INT_SIDE)
    win, wok = _strip_mean(inten, -hw, hw)
    left, lok = _strip_mean(inten, hw + s0, hw + s1)
    right, rok = _strip_mean(inten, -hw - s1, -hw - s0)
    with np.errstate(invalid="ignore", divide="ignore"):
        dark = np.minimum(left - win, right - win) / win  # road darker than both sides
        light = np.minimum(win - left, win - right) / np.minimum(left, right)  # road lighter than both
    c = np.fmax(dark, light)
    ok = (wok >= INT_MIN_SHARE) & (lok >= INT_MIN_SHARE) & (rok >= INT_MIN_SHARE) & np.isfinite(c)
    return np.where(ok, np.clip(c / INT_CAP, 0, 1), 0.0)


def _catmull_rom(pts: np.ndarray, per_seg: int = 24) -> np.ndarray:
    """A smooth curve through the points (centripetal Catmull-Rom), densely sampled."""
    pts = np.asarray(pts, dtype=float)
    keep = np.r_[True, np.hypot(*np.diff(pts, axis=0).T) > 1e-6]
    pts = pts[keep]
    if len(pts) < 3:
        return pts
    p = np.vstack([2 * pts[0] - pts[1], pts, 2 * pts[-1] - pts[-2]])
    out = [pts[0]]
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        t0 = 0.0
        t1 = t0 + np.linalg.norm(p1 - p0) ** 0.5 + 1e-9
        t2 = t1 + np.linalg.norm(p2 - p1) ** 0.5 + 1e-9
        t3 = t2 + np.linalg.norm(p3 - p2) ** 0.5 + 1e-9
        for t in np.linspace(t1, t2, per_seg + 1)[1:]:
            a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
            a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
            a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
            b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
            b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
            out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
    return np.array(out)


def _manual(stage: Stage, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The line with the hand-drawn stretches spliced in: (xy, source index of each sample in the input, hand-drawn
    mask)."""
    stretches = stage.config.centreline.manual
    if not stretches:
        return xy, np.arange(len(xy)), np.zeros(len(xy), dtype=bool)
    from pyproj import Transformer

    fwd = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    pieces = []
    along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    for k, m in enumerate(stretches):
        pts = np.array([fwd.transform(lon, lat) for lon, lat in m.points])
        d0, d1 = np.hypot(*(xy - pts[0]).T), np.hypot(*(xy - pts[-1]).T)
        a, b = int(d0.argmin()), int(d1.argmin())
        if min(d0[a], d1[b]) > MANUAL_ENDS:
            print(f"  hand-drawn stretch {k + 1}: its ends are not on the line ({d0[a]:.0f} / {d1[b]:.0f} m), ignored")
            continue
        if a > b:
            pts, a, b = pts[::-1], b, a
        # a moved end of the line (the app's first or last vertex, off the line now, near its end): the line ends there
        if along[a] <= MANUAL_ENDS and np.hypot(*(xy[a] - pts[0])) > 1.0:
            a = 0
        if along[-1] - along[b] <= MANUAL_ENDS and np.hypot(*(xy[b] - pts[-1])) > 1.0:
            b = len(xy) - 1
        if a == b:
            continue
        pieces.append((a, b, _resample(_catmull_rom(pts), STEP)))
    pieces.sort(key=lambda q: q[0])
    out, src, man, cur = [], [], [], 0
    for a, b, curve in pieces:
        if a < cur - 1:
            print("  hand-drawn stretches overlap: the later one is ignored")
            continue
        if a == cur - 1:  # it starts where the one before ends (the app's two edits either side of one vertex)
            curve, a = curve[1:], cur
            if not len(curve):
                continue
        out.append(xy[cur:a])
        src.append(np.arange(cur, a))
        man.append(np.zeros(a - cur, dtype=bool))
        out.append(curve)
        src.append(np.round(np.linspace(a, b, len(curve))).astype(int))
        man.append(np.ones(len(curve), dtype=bool))
        cur = b + 1
    out.append(xy[cur:])
    src.append(np.arange(cur, len(xy)))
    man.append(np.zeros(len(xy) - cur, dtype=bool))
    return np.vstack(out), np.concatenate(src), np.concatenate(man)


def _viterbi(cost: np.ndarray, offs: np.ndarray) -> np.ndarray:
    n, m = cost.shape
    dj = offs[None, :] - offs[:, None]
    trans = SMOOTH * dj**2
    trans[np.abs(dj) > MAX_SHIFT + 1e-9] = np.inf
    acc = cost[0].copy()
    back = np.zeros((n, m), dtype=np.int32)
    for i in range(1, n):
        tot = acc[:, None] + trans  # from (rows) -> to (cols)
        back[i] = tot.argmin(axis=0)
        acc = tot[back[i], np.arange(m)] + cost[i]
    path = np.empty(n, dtype=np.int32)
    path[-1] = int(acc.argmin())
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return path


def _crossfall(dtm: Raster, xy: np.ndarray, structures: list[dict], s: np.ndarray) -> np.ndarray:
    """Robust crossfall (rise per metre to the left) from DTM samples inside the road, clamped and smoothed."""
    left = _normals(xy)  # left of travel in (E, N)
    offs = np.array(CROSS_OFFS)
    z = dtm.sample(xy[:, 0:1] + left[:, 0:1] * offs, xy[:, 1:2] + left[:, 1:2] * offs)
    z0 = dtm.sample(xy[:, 0], xy[:, 1])[:, None]
    cf = np.nansum((z - z0) * offs, axis=1) / (offs**2).sum()
    for st in structures:  # DTM under a bridge says nothing about the deck
        cf[(s >= st["from_m"]) & (s <= st["to_m"])] = np.nan
    bad = ~np.isfinite(cf)
    if bad.all():
        return np.zeros(len(cf))
    cf[bad] = np.interp(s[bad], s[~bad], cf[~bad])
    return _smooth(np.clip(cf, -MAX_CROSSFALL, MAX_CROSSFALL), CROSS_SIGMA / STEP)


def _road_edges(dtm: Raster, xy: np.ndarray, structures: list[dict], s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Left/right distance (m) from xy to the road edges, measured from the DTM, filtered along the road.

    The road deck (centre height + crossfall, as used for the mesh) is extended sideways. Walking
    outward, the edge is the first offset where the DTM departs from the deck by more than EDGE_DEV on
    two consecutive samples. A side without an edge (open ground) takes the other side's width.
    """
    from scipy.ndimage import percentile_filter

    left = _normals(xy)
    offs = np.arange(-EDGE_SEARCH, EDGE_SEARCH + 1e-9, EDGE_STEP)
    z = dtm.sample(xy[:, 0:1] + left[:, 0:1] * offs, xy[:, 1:2] + left[:, 1:2] * offs)
    z0 = dtm.sample(xy[:, 0], xy[:, 1])
    cf = _crossfall(dtm, xy, structures, s)
    dev = np.abs(z - (z0[:, None] + cf[:, None] * offs))
    off_road = dev > EDGE_DEV
    off_road = off_road & np.roll(off_road, -1, axis=1) | np.isnan(dev)  # two in a row (or no data)

    def first_edge(cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        hit = off_road[:, cols]
        found = hit.any(axis=1)
        k = hit.argmax(axis=1)
        return np.where(found, np.abs(offs[cols][k]) - EDGE_STEP / 2, np.nan), found

    wl, fl = first_edge(np.where(offs > EDGE_INNER)[0])
    wr, fr = first_edge(np.where(offs < -EDGE_INNER)[0][::-1])
    wl = np.where(fl, wl, np.where(fr, wr, HALF_DEFAULT))  # open side mirrors the other side
    wr = np.where(fr, wr, np.where(fl, wl, HALF_DEFAULT))
    for st in structures:  # the DTM under a bridge says nothing about the deck width
        k = (s >= st["from_m"]) & (s <= st["to_m"])
        wl[k] = wr[k] = np.nan
    out = []
    for w in (wl, wr):
        bad = ~np.isfinite(w)
        if bad.all():
            w = np.full_like(w, HALF_DEFAULT)
        elif bad.any():
            w[bad] = np.interp(s[bad], s[~bad], w[~bad])
        w = percentile_filter(w, WIDTH_PCT, size=int(WIDTH_WINDOW / STEP) | 1, mode="nearest")
        out.append(_smooth(np.clip(w, HALF_MIN, HALF_MAX), WIDTH_SIGMA / STEP))
    return out[0], out[1]


def extract_centreline(stage: Stage) -> Path:
    area = stage.area
    guide_path = manifest.layer_path(area, "route")
    dtm_path = manifest.layer_path(area, "terrain")
    if guide_path is None or dtm_path is None:
        raise FileNotFoundError(f"needs terrain + route; run: build {stage.name}")
    guide = np.array(json.loads(guide_path.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])
    dtm = load_terrain(area)  # base DTM + fine corridor tiles when fetched

    base = _smooth(_resample(guide[:, :2], STEP), GUIDE_SIGMA / STEP)
    nrm = _normals(base)
    offs = np.arange(-HALF, HALF + 1e-9, D_OFF)
    px = base[:, 0:1] + nrm[:, 0:1] * offs[None, :]
    py = base[:, 1:2] + nrm[:, 1:2] * offs[None, :]
    z = dtm.sample(px, py)

    cost, slope = _window_costs(z, offs)
    covered = covered_along(stage.area, base, nrm, STEP)
    seen = np.zeros(len(base), dtype=bool)
    intensity = load_tiles(stage.area, "pointcloud")
    if intensity is not None:
        bonus = _intensity_bonus(intensity.sample(px, py))
        bonus[covered] = 0.0
        cost -= K_INT * bonus
        seen = bonus.max(axis=1) >= 0.5  # a clear strip somewhere across
    if covered.any():
        far = np.abs(offs) > COVERED_HALF + 1e-9
        covered &= np.isfinite(cost[:, ~far]).any(axis=1)  # keep a choice in every cross-section
        cost[np.ix_(covered, far)] = np.inf
        cost[covered] += COVERED_PRIOR * (offs / COVERED_HALF) ** 2
    # The line is the OSM route (smoothed) and the hand-drawn stretches. The LiDAR search above is kept as a
    # suggestion only (a second feature in the file, shown in the app), never applied by itself.
    path = _viterbi(cost, offs)
    off = offs[path]  # how far the LiDAR suggestion is from the OSM line
    j0 = int(np.abs(offs).argmin())
    low = slope[:, j0] > LOW_CONF_SLOPE  # no clear road bed under the line itself
    if intensity is not None:
        seen = bonus[:, j0] >= 0.5  # the point cloud shows a road strip under the line itself
    suggestion = _smooth(base + nrm * off[:, None], OUT_SIGMA / STEP)

    xy = base.copy()
    # hand-drawn stretches replace the OSM line there; the per-sample diagnostics follow
    xy, src, manual = _manual(stage, xy)
    off, low, covered, seen = off[src].copy(), low[src].copy(), covered[src].copy(), seen[src].copy()
    low[manual] = covered[manual] = False

    # Road width: both edges measured from the line (the line is not moved)
    s0 = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    _, pre_structures = _bridge_profile(s0, dtm.sample(xy[:, 0], xy[:, 1]))
    wl, wr = _road_edges(dtm, xy, pre_structures, s0)
    half_width = (wl + wr) / 2
    print(
        f"  road width median {np.median(half_width) * 2:.1f} m (p5 {np.percentile(half_width, 5) * 2:.1f}, "
        f"p95 {np.percentile(half_width, 95) * 2:.1f}); the LiDAR suggestion is {np.abs(off).mean():.2f} m from the line on average"
    )

    zc = dtm.sample(xy[:, 0], xy[:, 1])
    if np.isnan(zc).any():
        raise RuntimeError("centreline leaves the DTM coverage; enlarge the stage margin")

    seg = np.hypot(*np.diff(xy, axis=0).T)
    s_along = np.r_[0, np.cumsum(seg)]
    z_dtm = zc
    zc, structures = _bridge_profile(s_along, z_dtm)
    zc = _smooth(zc, ROAD_Z_SIGMA / STEP)
    crossfall = _crossfall(dtm, xy, structures, s_along)
    for st in structures:
        print(f"  structure {st['from_m']:.0f}-{st['to_m']:.0f} m: bridged {st['depth_m']:.1f} m dip")
    length = float(seg.sum())
    length_3d = float(np.sqrt(seg**2 + np.diff(zc) ** 2).sum())
    stats = {
        "length_m": round(length, 1),
        "length_3d_m": round(length_3d, 1),
        "samples": len(xy),
        "offset_mean_abs_m": round(float(np.abs(off).mean()), 2),
        "offset_p95_abs_m": round(float(np.percentile(np.abs(off), 95)), 2),
        "low_confidence_pct": round(float(low.mean() * 100), 1),
        "under_trees_pct": round(float(covered.mean() * 100), 1),
        "road_seen_pct": round(float(seen.mean() * 100), 1),
        "manual_pct": round(float(manual.mean() * 100), 1),
        "elevation_m": [round(float(zc.min()), 1), round(float(zc.max()), 1)],
        "start_elevation_m": round(float(zc[0]), 1),
        "finish_elevation_m": round(float(zc[-1]), 1),
        "structures": structures,  # bridged spans (bare-earth DTM dips under bridges/culverts)
        "width_m": {
            "median": round(float(np.median(half_width) * 2), 2),
            "p5": round(float(np.percentile(half_width, 5) * 2), 2),
            "p95": round(float(np.percentile(half_width, 95) * 2), 2),
        },
    }
    print(
        f"  {length / 1000:.3f} km ({length_3d / 1000:.3f} km 3D), "
        f"offset from guide mean {stats['offset_mean_abs_m']} m / p95 {stats['offset_p95_abs_m']} m, "
        f"low confidence {stats['low_confidence_pct']}%"
    )
    print(f"  elevation {zc[0]:.0f} m -> {zc[-1]:.0f} m (range {zc.min():.0f}..{zc.max():.0f} m)")
    print(
        f"  crossfall |median| {np.median(np.abs(crossfall)) * 100:.1f}%, p95 {np.percentile(np.abs(crossfall), 95) * 100:.1f}%"
    )

    out = area.kind_dir("centreline") / "centreline.geojson"
    coords = np.column_stack([xy, zc]).round(3)
    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": area.crs}},
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "role": "lidar_centreline",
                    **stats,
                    # per-vertex diagnostics, same order as the coordinates
                    "offset_m": off.round(2).tolist(),  # where the LiDAR suggestion is, left of the line
                    "z_correction_m": (zc - z_dtm).round(3).tolist(),  # road height minus DTM (bridge fill + smoothing)
                    # road surface rise per metre towards the LEFT of the driving direction:
                    # z(offset_left) = z_centre + crossfall * offset_left
                    "crossfall": crossfall.round(4).tolist(),
                    "low_confidence": low.astype(int).tolist(),
                    "under_trees": covered.astype(int).tolist(),  # canopy over the road: search kept near OSM
                    "road_seen": seen.astype(int).tolist(),  # the point cloud shows a road strip under the line
                    "manual": manual.astype(int).tolist(),  # drawn by hand ([[centreline.manual]])
                    "half_width_m": half_width.round(2).tolist(),  # road half width (centred, symmetric)
                },
                "geometry": {"type": "LineString", "coordinates": coords.tolist()},
            },
            {
                "type": "Feature",
                "properties": {"role": "lidar_suggestion"},  # the road bed the terrain search finds: advice only
                "geometry": {"type": "LineString", "coordinates": suggestion.round(3).tolist()},
            },
        ],
    }
    out.write_text(json.dumps(fc), encoding="utf-8")
    manifest.record_derived(area, "centreline", out, inputs=["terrain", "route"], osm_derived=False, stats=stats)
    return out
