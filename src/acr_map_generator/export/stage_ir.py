"""Stage IR v2 export, the input format of acr-extrastages' ACR stage builder (acr-ref stage-build).

Spec: acr-extrastages docs/stage-ir.md (MIT/Apache). The builder reads (StageBuild.Ir.Load): id, name, length_m,
total_distance_m, centreline, gates (one per centreline point: distance, crossing, left, right), timing
(type, gate, distance), optional triggers, and collision {bounds, triangles, meshes[gltf_material, acr_asset_path]}.

Frame: the IR frame is right-handed, +Y up, metres, i.e. glTF's convention. Our stage frame maps to it as
x = X (east), y = Z (up), z = Y (south). The gate `right` point lies at cross(forward, +Y), as the spec requires.

Physics ground (collision.glb) is the same road-adaptive terrain mesh as the stage package, so it carries the
planar road deck, measured width and bridge fill. It is cropped to triangles whose centroid lies within CORRIDOR m
of the exported centreline, with one primitive per surface code. A section of the stage (from_m..to_m) can be
exported on its own. It gets a run-up and a run-out on the real road beyond the start and finish.
"""

from __future__ import annotations

import json
import shutil
from importlib.metadata import version
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.placement import TimingPlan, place_timing
from ..core.raster import load_terrain
from ..core.stage import Stage, ir_dir
from ..core.surfaces import SURFACES, code_materials, mesh_codes
from . import menu_images
from .gltf import write_glb
from .ground_bake import write_ground_bake
from .pacenotes import make_pacenotes
from .pacenotes import summary as pacenote_summary
from .terrain_mesh import ZONES_LIGHT, Frame, build_tiles
from .vista import build_vista

SCHEMA, VERSION = "acrxs/stage-ir", 2
CORRIDOR = 250.0  # m, as in the DR2 exporter
GATE_STEP = 10.0  # m between gates (DR2 gates are ~10-15 m apart)
MAX_GRADE = 0.20  # audit threshold for the longitudinal grade between gates
# Without [timing] start / stop: m of road kept before the start and after the finish (when the road exists).
# With them the whole route is kept (line start = road begins, line end = road ends).
RUN_UP, RUN_OUT = 80.0, 150.0
STOP_BOX_WHL = (4.0, 10.0)  # stop-zone trigger height and length (m); its width is the road's + 2 m
# Where the start goes. A start placemark is used as it is (a warning when the road there is not plain). Without
# one, the start is moved forward to the first point where START_PLAIN m either side of the line are straight,
# nearly level and wide enough. First in-game test: a start on a 20° bend on a 4.3 m wide road never triggered the
# countdown; later starts without these conditions worked, so since 2026-11-29 the rule only warns for a placemark.
START_PLAIN = 30.0  # m before and after the line that must be plain
START_MAX_SAG = 0.75  # m max off the straight chord across the plain stretch (60 m chord: radius > ~600 m)
START_MAX_GRADE = 0.05
START_MIN_WIDTH = 4.5  # m (5.0 until 2026-11-29: Maurines' only straight, level spot in its first km is 4.7 m)
START_SEARCH = 1000.0  # m searched forward from the requested start
PM = "/Game/Data/Gameplay/PhysicalMaterials/"
# Mesh material -> IR surface code -> ACR physical material. Codes and materials as in acr-extrastages
# config/surface-map.toml (the builder accepts only materials registered in DA_PhysMaterialsMappingCommon).
DEFAULT_SURFACES = mesh_codes()  # terrain-mesh material -> IR surface code (core/surfaces.py)
CODE_TO_PM = code_materials()  # IR surface code -> ACR physical material


def _source(area, what: str, kinds: tuple[str, ...]) -> str:
    """The IR "source" text, e.g. "acr-map-generator vista (<provider> at <res> m + ...)", from the manifest layers."""
    layers = manifest.load(area)["layers"]
    parts = []
    for k in kinds:
        layer = layers.get(k) or {}
        if "title" in layer:
            res = layer.get("resolution_m")
            parts.append(layer["title"] + (f" at {res:g} m" if res else ""))
    parts = list(dict.fromkeys(parts))
    return f"acr-map-generator {what}" + (f" ({' + '.join(parts)})" if parts else "")


def _to_ir(v: np.ndarray) -> np.ndarray:
    """Stage frame (X east, Y south, Z up) -> IR (x east, y up, z south)."""
    return v[..., [0, 2, 1]]


def _pacenote_edits(stage: Stage, frame) -> list[dict]:
    """The stage file's pacenote edits with their point in the plan frame (stage X, -Y)."""
    from pyproj import Transformer

    edits = stage.config.pacenotes.edits
    if not edits:
        return []
    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    out = []
    for e in edits:
        x, y = frame.to_stage(*t.transform(*e.at))
        out.append({**e.model_dump(exclude={"at"}), "xy": (float(x), -float(y))})
    return out


def _rock_at(stage):
    """Bare rock the scenery step found, where the terrain on it drives (and is drawn) as rock: (E, N) -> bool
    (process.scenery.rock_lookup), or None: [scenery] off, its ground cover off, or no rock files (a scenery step
    from before them, or none run)."""
    cfg = stage.config.scenery
    if not (cfg.enabled and cfg.ground_cover):
        return None
    from ..process.scenery import rock_lookup

    return rock_lookup(stage)


def _rock_split(materials: dict, positions: np.ndarray, to_proj, at) -> dict:
    """A terrain tile's materials with the plain terrain's triangles whose centroid is on bare rock moved to
    "ground_rock" (the road, verge and ditches stay as they are). positions: the tile's (n, 3) stage frame; to_proj:
    stage (X, Y) -> working CRS (E, N); at: (E, N) -> bool, process.scenery.rock_lookup's answer."""
    tri = materials.get("terrain")
    if tri is None or len(tri) == 0:
        return materials
    cen = positions[tri].mean(axis=1)
    on = np.asarray(at(*to_proj(cen[:, 0], cen[:, 1])), dtype=bool)
    if not on.any():
        return materials
    out = dict(materials)
    out["terrain"] = tri[~on]
    rock = tri[on]
    out["ground_rock"] = np.vstack([out["ground_rock"], rock]) if "ground_rock" in out else rock
    return out


def export_variant(stage: Stage, variant) -> Path:
    """Export one [[export.stage_ir.variants]] entry."""
    irc = stage.config.export.stage_ir
    a, b = variant.from_m, variant.to_m
    if variant.fit_host:
        a, b = longest_fitting_section(stage)
        print(f"  {variant.name}: longest section fitting Hafren's safe region {a:.0f}-{b:.0f} m")
    return export_stage_ir(stage, a, b, irc.variant_id(variant))


def export_all(stage: Stage) -> list[Path]:
    irc = stage.config.export.stage_ir
    if irc is None:
        raise ValueError(f"{stage.name}: no [export.stage_ir] section")
    return [export_variant(stage, v) for v in irc.variants]


def export_stage_ir(
    stage: Stage, from_m: float | None = None, to_m: float | None = None, ir_id: str | None = None
) -> Path:
    area, info, loc = stage.area, stage.config.stage, stage.config.location
    irc = stage.config.export.stage_ir
    if irc is None:
        raise ValueError(f"{stage.name}: no [export.stage_ir] section")
    pkg = stage.config.export.package
    surfaces = {**DEFAULT_SURFACES, **irc.surfaces}

    cl_path = manifest.layer_path(area, "centreline")
    if cl_path is None:
        raise FileNotFoundError(f"needs a centreline; run: build {stage.name}")
    feat = json.loads(cl_path.read_text(encoding="utf-8"))["features"][0]
    props = feat["properties"]
    cl = np.array(feat["geometry"]["coordinates"])  # projected E, N, Z (road deck height)
    n = len(cl)
    from ..process.centreline import stage_edges

    hl, hr = stage_edges(stage, feat, (pkg.road_width if pkg else 6.0) / 2)  # as measured, or drawn by hand
    hw = (hl + hr) / 2  # the road's width / 2, for the start's checks
    cf = np.array(props.get("crossfall", np.zeros(n)))
    zcorr = np.array(props.get("z_correction_m", np.zeros(n)))
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))]

    full = from_m is None and to_m is None
    # [timing] applies to the whole stage; sections (from_m / to_m, fit_host) use the defaults
    plan = place_timing(stage, cl[:, :2], s) if full else TimingPlan(None, [], None, None)
    requested = plan.start if plan.start is not None else (0.0 if from_m is None else float(from_m))
    if plan.finish is not None:
        finish = plan.finish
    elif full:
        finish = float(s[-1]) - RUN_OUT if s[-1] - RUN_OUT > requested + RUN_OUT else float(s[-1])
    else:
        finish = float(s[-1]) if to_m is None else float(to_m)
    if not 0 <= requested < finish <= s[-1]:
        raise ValueError(f"section {requested:.0f}..{finish:.0f} m outside the stage (0..{s[-1]:.0f} m)")
    start, note = place_start(s, cl, hw, requested, given=plan.start is not None)
    if note:
        print(f"  {note}")
    s0 = 0.0 if plan.start is not None else max(0.0, start - RUN_UP)
    s1 = float(s[-1]) if plan.stop is not None else min(float(s[-1]), finish + RUN_OUT)

    ir_id = ir_id or (irc.id if full else f"{irc.id}_{int(requested)}_{int(finish)}")
    name = info.name + ("" if full else f" ({start / 1000:.1f}-{finish / 1000:.1f} km)")

    # Gate distances: a regular step, plus the timing points exactly. ACR has three sectors: two splits.
    splits = [start + (finish - start) * k / 3 for k in (1, 2)]
    if plan.splits:
        if start < plan.splits[0] and plan.splits[1] < finish:
            splits = plan.splits
        else:
            print("  WARNING: [timing] splits are not between the (moved) start and the finish; using 1/3 and 2/3")
    keys = [start, *splits, finish]
    d = np.arange(s0, s1, GATE_STEP)
    d = d[np.min(np.abs(d[:, None] - np.array(keys)[None, :]), axis=1) > GATE_STEP / 3]
    d = np.unique(np.r_[d, keys, s1])

    # Frame: integer origin at the bbox centre of the exported part, absolute elevation
    sec = (s >= s0) & (s <= s1)
    ox = float(np.round((cl[sec, 0].min() + cl[sec, 0].max()) / 2))
    oy = float(np.round((cl[sec, 1].min() + cl[sec, 1].max()) / 2))
    frame = Frame(ox, oy)
    X, Y = frame.to_stage(cl[:, 0], cl[:, 1])
    st = np.column_stack([X, Y, cl[:, 2]])  # stage frame, all vertices

    def at(dist: np.ndarray, a: np.ndarray) -> np.ndarray:
        return np.interp(dist, s, a)

    c3 = np.column_stack([at(d, st[:, 0]), at(d, st[:, 1]), at(d, st[:, 2])])
    fwd = np.gradient(c3[:, :2], axis=0)
    fwd /= np.linalg.norm(fwd, axis=1, keepdims=True)
    left2 = np.column_stack([fwd[:, 1], -fwd[:, 0]])  # left of travel in the stage frame (Y south)
    a, b, k = at(d, hl), at(d, hr), at(d, cf)
    lp = np.column_stack([c3[:, :2] + left2 * a[:, None], c3[:, 2] + k * a])
    rp = np.column_stack([c3[:, :2] - left2 * b[:, None], c3[:, 2] - k * b])
    crossing, left, right = _to_ir(c3), _to_ir(lp), _to_ir(rp)
    f3 = _to_ir(np.column_stack([fwd, np.zeros(len(fwd))]))
    # handedness check required by the spec: right = cross(forward, +Y)
    rc = np.cross(f3, [0.0, 1.0, 0.0])
    rdir = right - crossing
    rdir /= np.linalg.norm(rdir, axis=1, keepdims=True)
    if np.median((rc * rdir).sum(axis=1)) < 0.99:
        raise AssertionError("gate right side does not match cross(forward, +Y)")

    gd = d - s0  # gate distances from the first gate

    # Pacenotes from the full-resolution centreline (plan = east, north)
    pacenotes = make_pacenotes(
        np.column_stack([st[:, 0], -st[:, 1]]), s, start, finish, s0, edits=_pacenote_edits(stage, frame)
    )
    print(f"  pacenotes: {pacenote_summary(pacenotes)}")

    # Grade audit on the exported road (IR y = up): flag anything steeper than MAX_GRADE over 10 m
    zz = crossing[:, 1]
    gr = np.abs(np.diff(zz)) / np.maximum(np.diff(d), 1e-6)
    steep = [{"distance": round(float(gd[i]), 1), "grade": round(float(gr[i]), 3)} for i in np.where(gr > MAX_GRADE)[0]]
    if steep:
        print(f"  WARNING: {len(steep)} gate steps steeper than {MAX_GRADE:.0%}: {steep[:5]}")
    i0 = int(np.argmin(np.abs(d - start)))
    start_check = {
        "grade": round(
            float(
                abs(zz[min(i0 + 3, len(zz) - 1)] - zz[max(i0 - 3, 0)])
                / max(d[min(i0 + 3, len(d) - 1)] - d[max(i0 - 3, 0)], 1e-6)
            ),
            4,
        ),
        "width_m": round(float(2 * at(start, hw)), 2),
    }
    gates = [
        {
            "id": i,
            "distance": round(float(gd[i]), 3),
            "crossing": crossing[i].round(3).tolist(),
            "left": left[i].round(3).tolist(),
            "right": right[i].round(3).tolist(),
            "width": round(float(np.linalg.norm(right[i] - left[i])), 3),
        }
        for i in range(len(d))
    ]

    def gate_at(dist: float) -> int:
        return int(np.argmin(np.abs(d - dist)))

    timing = []
    for typ, dist in (("start", start), ("time", splits[0]), ("time", splits[1]), ("finish", finish)):
        g = gate_at(dist)
        timing.append(
            {
                "type": typ,
                "split_id": len(timing),
                "gate": g,
                "distance": round(float(gd[g]), 3),
                "distance_from_start": round(float(d[g] - start), 3),
                "position": crossing[g].round(3).tolist(),
                "forward": f3[g].round(5).tolist(),
                "left": left[g].round(3).tolist(),
                "right": right[g].round(3).tolist(),
            }
        )

    # Stop zone: the builder places ACR's EndSequenceTrigger (and the post-race camera) here
    triggers = []
    if plan.stop is not None:
        p_stop = _to_ir(np.array([at(plan.stop, st[:, 0]), at(plan.stop, st[:, 1]), at(plan.stop, st[:, 2])]))
        triggers.append(
            {
                "type": "VehicleBox",
                "name": "EndSequenceTriggerBox",
                "position": p_stop.round(3).tolist(),
                "forward": f3[gate_at(plan.stop)].round(5).tolist(),
                "size_whl": [round(float(2 * at(plan.stop, hw)) + 2.0, 2), *STOP_BOX_WHL],
                "distance": round(plan.stop - s0, 3),
                "distance_from_finish": round(plan.stop - finish, 3),
            }
        )

    # Physics ground: the terrain mesh, cropped to the corridor around the exported centreline
    dtm = load_terrain(area)
    rock_at = _rock_at(stage)  # bare rock the scenery step found (None: none): drawn as rock, rockfaces on it
    # Procedural roadside ([roadside]): ditches shape the verge in the mesh; guardrails, parapets, walls and rockfaces
    # become objects
    rs_plan = None
    if stage.config.roadside.enabled:
        from ..process.junctions import side_road_lines
        from .roadside import plan_roadside, runs_in_metres

        placed = None  # by the rules, unless the stage file lists where they go (the app's Terrain step)
        if stage.config.roadside.runs is not None:
            placed, skipped = runs_in_metres(stage, cl, s)
            print(f"  roadside: {len(placed)} runs placed in the stage file")
            for note in skipped:
                print(f"  WARNING: roadside run left out, its end is off the road now: {note}")
        rs_plan = plan_roadside(
            dtm,
            cl,
            (hl, hr),
            cf,
            stage.config.roadside,
            props.get("structures", []),
            side_road_lines(stage),
            seed=stage.name,
            runs=placed,
            rock_at=rock_at,
        )
        print(f"  roadside (m): {rs_plan.summary() or 'nothing placed'}")
    runs = stage.surface_runs(s0, s1, cl[:, :2], s)
    timed = [
        {**r, "from_m": max(r["from_m"], start), "to_m": min(r["to_m"], finish)}
        for r in runs
        if r["to_m"] > start and r["from_m"] < finish
    ]
    menu_surface = stage.menu_surface(timed)  # ACR menu category and mix over the timed length
    surface = stage.surface_at(s, cl[:, :2], s)  # per centreline vertex (mixed stages)
    from ..process.surface import SurfaceLabels

    labels = SurfaceLabels(area)  # road found as an area (side roads, junction corners): road in the mesh too
    extra = (lambda x, y: labels.name_at(*frame.to_proj(x, y))) if labels.ok else None
    # Roundabouts ([roundabouts]): the ring and its islands, their marks; the route's own lines left out there
    from . import roundabouts as rb_mod

    rb_items, rb_from = rb_mod.items_projected(stage)
    rl_cfg = stage.config.road_lines
    rb_route = rb_mod.Route(cl[:, :2], hl, hr, rl_cfg.width_m, rl_cfg.edge_inset_m, rl_cfg.centre_min_width_m)
    rb = rb_mod.design(rb_items, rb_route if rl_cfg.enabled else None)
    if not stage.config.road_lines.enabled:
        rb.paint = []  # no painted lines on this stage: the rings and islands unpainted
    rb_clear, rb_solid = rb_mod.route_lines(rb, cl) if rb else (None, None)
    rb_zone = rb_mod.Zone(rb) if rb else None  # kept clear of trees, ground cover and barriers
    if extra is not None and rb_zone is not None:  # round a roundabout the design is the road
        extra = rb_zone.without_labels(extra, frame)
    if rb or rb_from != "stage file":
        kinds = [i.get("kind", "painted") for it in rb_items for i in it.get("islands") or []]
        print(
            f"  roundabouts ({rb_from}): {len(rb.rings)}, islands {kinds.count('kerb')} kerbed, "
            f"{kinds.count('painted')} painted" + "".join(f"; {n}" for n in sorted(set(rb.notes)))
        )
    # Painted lines on the tarmac ([road_lines]): edge lines, a centre line where the road is wide enough
    paint = None
    if stage.config.road_lines.enabled:
        from ..process.junctions import side_road_lines
        from .road_lines import plan_lines
        from .road_lines import summary as lines_summary

        paint = plan_lines(cl, (hl, hr), surface, stage.config.road_lines, side_road_lines(stage), rb_clear, rb_solid)
        print(f"  road lines: {lines_summary(paint, cl)}")
    marks = None
    if rb:
        ring_surface = surface[int(np.argmin(np.hypot(*(cl[:, :2] - rb.rings[0][0]).T)))]
        marks = rb_mod.mesh_marks(rb, frame, str(ring_surface))
    tiles = build_tiles(
        dtm,
        frame,
        st[:, :2],
        (hl, hr),
        surface,
        zcorr,
        road_z=cl[:, 2],
        crossfall=cf,
        verbose=False,
        zones=ZONES_LIGHT,
        extra_road=extra,
        verge_mid=rs_plan.verge_mid() if rs_plan is not None else None,
        verge_look=rs_plan.verge_look() if rs_plan is not None else None,
        edge_strip=rs_plan.edge_strip_widths() if rs_plan is not None else None,
        road_lines=paint,
        marks=marks,
    )
    tree = cKDTree(c3[:, :2])
    # the kerbs of the roundabouts in the exported part (within CORRIDOR of its gates), drawn by the builder
    heights = rb_mod.MeshHeight(tiles)
    kerbs = rb_mod.kerbs_ir(rb, frame, heights, _to_ir, keep=lambda xy: tree.query(xy)[0] <= CORRIDOR) if rb else None
    # the stage's limit (the builder's respawn walls) round the rings and their arms, or None: the builder's own
    contour = rb_mod.stage_contour(rb, frame, c3, lp, rp, heights, _to_ir) if rb else None
    if contour is not None:
        print(f"  stage limit: round {contour['rings']} roundabout(s), {len(contour['points'])} points")
    verts, prims, offset = [], {}, 0
    rock_n, rock_m2 = 0, 0.0
    for t in tiles:
        keep_v = np.zeros(len(t.positions), dtype=bool)
        sel = {}
        materials = t.materials if rock_at is None else _rock_split(t.materials, t.positions, frame.to_proj, rock_at)
        for mat, tri in materials.items():
            if len(tri) == 0:
                continue
            cen = t.positions[tri].mean(axis=1)
            dist, _ = tree.query(cen[:, :2], distance_upper_bound=CORRIDOR + GATE_STEP)
            tri = tri[dist <= CORRIDOR]
            sel[mat] = tri
            keep_v[tri.ravel()] = True
        if not keep_v.any():
            continue
        remap = np.full(len(t.positions), -1, dtype=np.int64)
        remap[keep_v] = np.arange(keep_v.sum()) + offset
        verts.append(t.positions[keep_v])
        offset += int(keep_v.sum())
        for mat, tri in sel.items():
            code = surfaces.get(mat)
            if code is None:
                raise KeyError(f"no surface code for mesh material {mat!r}")
            prims.setdefault(code, []).append(remap[tri])
        if "ground_rock" in sel and len(sel["ground_rock"]):
            p = t.positions[sel["ground_rock"]]
            rock_n += len(p)
            rock_m2 += float(0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum())
    if rock_at is not None:
        print(f"  rock ground: {rock_n:,} terrain triangles on bare rock, {rock_m2 / 1e4:.2f} ha")
    pos = _to_ir(np.vstack(verts))
    prims = {code: np.vstack(v) for code, v in prims.items()}
    prims = {code: v for code, v in prims.items() if len(v)}  # e.g. a gravel stretch outside this section
    tri_total = sum(len(v) for v in prims.values())
    unknown = sorted(set(prims) - set(CODE_TO_PM))
    if unknown:
        raise KeyError(f"surface codes without an ACR material: {unknown}")

    out = ir_dir(stage, ir_id)  # <location>/<stage>/stage_ir/<IR id>/
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    write_glb(out / "collision.glb", pos, None, None, prims, mesh_name="collision")

    # Distant scenery ring (optional: needs the terrain_vista layer)
    render = []
    if manifest.layer_path(area, "terrain_vista") is not None:
        vpts, vtri = build_vista(area, frame, st[:, :2])
        (out / "render").mkdir()
        vpos = _to_ir(vpts)
        write_glb(out / "render" / "vista.glb", vpos, None, None, {"vista": vtri}, mesh_name="vista")
        vd, _ = tree.query(vpts[:, :2])
        render.append(
            {
                "file": "render/vista.glb",
                "kind": "vista",
                "materials": None,
                "source": _source(area, "vista", ("terrain_vista", "terrain")),
                "nodes": 1,
                "corridor_m": None,
                "triangles": int(len(vtri)),
                "winding_matches_normals": None,
                "bounds": {"min": vpos.min(axis=0).round(3).tolist(), "max": vpos.max(axis=0).round(3).tolist()},
                "nearest_vertex_to_route_m": round(float(vd.min()), 2),
            }
        )
        print(f"  vista: {len(vtri):,} triangles, {np.ptp(vpts[:, 0]) / 1000:.1f} x {np.ptp(vpts[:, 1]) / 1000:.1f} km")

    # Roadside objects (guardrails, parapets, walls, rockfaces): the builder's object format, prototypes in render/objects.glb
    objects = None
    if rs_plan is not None:
        from .gltf import write_glb_meshes
        from .roadside import build_objects, write_preview

        objects, proto, lines = build_objects(rs_plan, dtm, cl, (hl, hr), cf, (ox, oy), s0, s1)
        if rb_zone is not None:  # no guardrail or wall on a roundabout's ring or arms
            objects, gone = rb_mod.keep_off_roadside(objects, rb_zone, (ox, oy))
            if gone:
                print(f"  roadside: {gone} pieces left out on the roundabouts")
        if objects is not None:
            (out / "render").mkdir(exist_ok=True)
            write_glb_meshes(out / "render" / "objects.glb", proto)  # template space is already y-up
            print(
                f"  roadside objects: {objects['instances_total']} pieces ({', '.join(sorted(objects['templates']))})"
            )
        write_preview(out / "roadside.geojson", area.crs, rs_plan, lines, cl, (hl, hr))

    # Trees and buildings found in the point cloud ([scenery]): game tree meshes, building boxes (render/objects.glb)
    if stage.config.scenery.enabled:
        from .gltf import write_glb_meshes
        from .scenery import build_objects as scenery_objects
        from .scenery import merge

        sc_obj, sc_proto, sc_placed = scenery_objects(stage, dtm, cl, (hl, hr), (ox, oy), s0, s1, zone=rb_zone)
        if sc_placed is None:
            print(
                "  WARNING: [scenery] is on but nothing was found (build the scenery step: it needs a LiDAR point cloud)"
            )
        else:
            print(f"  scenery: {len(sc_placed['trees'])} trees, {len(sc_placed['buildings'])} building pieces "
                  f"(left out: {sc_placed['left_out']})")  # fmt: skip
        if sc_obj is not None:
            objects = merge(objects, sc_obj)
            proto = {**(proto if rs_plan is not None and proto else {}), **sc_proto}
            (out / "render").mkdir(exist_ok=True)
            write_glb_meshes(out / "render" / "objects.glb", proto)

    # Ground colour from aerial imagery (optional: needs the imagery layer)
    ge, gn = frame.to_proj(c3[:, 0], c3[:, 1])
    ground_bake = write_ground_bake(area, out, ox, oy, np.column_stack([ge, gn]))

    # Self-checks (same intent as the DR2 exporter's validation block)
    up = []
    for v in prims.values():
        a, b, c = pos[v[:, 0]], pos[v[:, 1]], pos[v[:, 2]]
        up.append(np.cross(b - a, c - a)[:, 1] > 0)
    ccw = float(np.concatenate(up).mean())

    lon, lat = Transformer.from_crs(area.crs, "EPSG:4326", always_xy=True).transform(
        at(start, cl[:, 0]), at(start, cl[:, 1])
    )
    meshes = [
        {
            "mesh": "collision",
            "gltf_material": code,
            "dr2_surface": None,
            "acr_physical_material": CODE_TO_PM[code],
            "acr_asset_path": PM + CODE_TO_PM[code],
            "triangles": int(len(v)),
        }
        for code, v in prims.items()
    ]
    structures = [x for x in props.get("structures", []) if x["to_m"] >= s0 and x["from_m"] <= s1]
    ir = {
        "schema": SCHEMA,
        "version": VERSION,
        "id": ir_id,
        "name": name,
        "location": {
            "id": loc.id,
            "country": loc.country,
            "name": loc.name,  # as written: the menu shows the country by its flag (was "<name>, <country>")
            "surface": menu_surface["category"],  # extension: ACR menu category (Gravel / Tarmac / Snow)
            "archive": None,
            "route_index": None,
        },
        "length_m": round(finish - start, 3),
        "total_distance_m": round(s1 - s0, 3),
        "track_type": "point_to_point",
        "direction": "forwards",
        "coordinates": {
            "frame": f"{area.crs} metres, offset by origin, absolute elevation",
            "origin": {"crs": area.crs, "easting": ox, "northing": oy},
            "axes": "x = east, y = up, z = south (right-handed, +Y up, glTF convention)",
            "start_geo": {"lat": round(lat, 7), "lon": round(lon, 7)},
        },
        "centreline": crossing.round(3).tolist(),
        "gates": gates,
        "timing": timing,
        "pacenotes": pacenotes,
        "triggers": triggers,
        "respawn": {
            "method": "gates",
            "notes": "use gate crossing / left / right; gates every ~10 m",
            "median_gate_spacing_m": GATE_STEP,
            "resetlines": None,
        },
        "collision": {
            "file": "collision.glb",
            "source": _source(area, "terrain mesh", ("terrain", "terrain_fine")),
            "corridor_m": CORRIDOR,
            "triangles": tri_total,
            "bounds": {"min": pos.min(axis=0).round(3).tolist(), "max": pos.max(axis=0).round(3).tolist()},
            "meshes": meshes,
            "flags": None,
        },
        "surfaces": [
            {
                "code": m["gltf_material"],
                "acr_physical_material": m["acr_physical_material"],
                "triangles": m["triangles"],
                "dr2": None,
            }
            for m in meshes
        ],
        "objects": objects,  # roadside ([roadside]: guardrails, walls) and scenery ([scenery]: trees, buildings), or None
        # extension: the roundabouts' kerbs ([roundabouts], export/roundabouts.py), drawn by the builder, or None
        "kerbs": kerbs,
        # extension: the stage's limit (respawn walls) when it goes round roundabouts, else None (the builder's own)
        "contour": contour,
        "render": render,
        "ground_bake": ground_bake,  # render/ground_bake/manifest.json summary (aerial imagery), or None
        "links": [x.model_dump() for x in stage.config.links],  # extension: reference pages about the real stage
        # extension: menu images copied to menu/ and where each came from ("local" ones are never released)
        "menu": menu_images.copy_to(stage, out),
        "structures": structures,  # extension: bridged spans on the road (stage metres), no deck/rail objects yet
        # extension: road surface per stretch, distances on the gates[].distance scale, codes as in collision.meshes
        "surface_mix": menu_surface["mix_pct"],  # extension: % of the timed length per ACR category
        "surface_segments": [
            {
                "from": round(r["from_m"] - s0, 1),
                "to": round(r["to_m"] - s0, 1),
                "surface": r["surface"],  # ACR physical material name (PM_Surface<surface>)
                "code": surfaces[SURFACES[r["surface"]].mesh_material],
                "from_start_m": round(max(r["from_m"], start) - start, 1),
                "to_start_m": round(min(r["to_m"], finish) - start, 1),
            }
            for r in runs
        ],
        "validation": {
            "ground_height_at_gates": {
                "checked": len(d),
                "missing": 0,
                "max_abs_dy_m": 0.0,
                "mean_abs_dy_m": 0.0,
                "note": "gates and road deck come from the same profile",
            },
            "collision_ccw_from_above": round(ccw, 4),
            "max_grade": round(float(gr.max()), 4),
            "steep_gate_steps": steep,
            "start_line": start_check,
        },
        "sources": {
            "producer": f"acr-map-generator {version('acr-map-generator')}",
            "stage": stage.name,
            "attribution": manifest.attributions(area),
            "credit": manifest.TOOL_CREDIT,
            "url": manifest.TOOL_URL,
            "section_m": [start, finish],
            "requested_start_m": requested,
        },
    }
    (out / "stage.json").write_text(json.dumps(ir, ensure_ascii=False), encoding="utf-8")

    yspan = float(pos[:, 1].max() - pos[:, 1].min())
    ext = _rotated_extent(np.vstack([crossing, left, right])[:, [0, 2]])
    print(
        f"  {ir_id}: {(finish - start) / 1000:.2f} km, {len(d)} gates, {tri_total:,} collision triangles "
        f"({', '.join(f'{c} {len(v):,}' for c, v in prims.items())}), ccw {ccw:.3f}"
    )
    print(
        f"  max grade between gates {gr.max():.1%}; start line grade {start_check['grade']:.1%}, width {start_check['width_m']} m"
    )
    print(f"  route extent (best rotation) {ext[0]:.0f} x {ext[1]:.0f} m, collision Y span {yspan:.0f} m")
    manifest.record_derived(
        area,
        f"stage_ir:{ir_id}",
        out / "stage.json",
        inputs=["terrain", "centreline"],
        osm_derived=False,
        stats={
            "length_m": round(finish - start, 1),
            "gates": len(d),
            "triangles": tri_total,
            "extent_m": [round(ext[0]), round(ext[1])],
            "y_span_m": round(yspan),
        },
    )
    return out


def start_check(s: np.ndarray, cl: np.ndarray, hw: np.ndarray, at: float) -> dict:
    """How plain the road is START_PLAIN m either side of `at`: sag off the chord (m), grade, narrowest width (m),
    and whether each passes."""
    a, b = max(0.0, at - START_PLAIN), min(float(s[-1]), at + START_PLAIN)
    k = (s >= a) & (s <= b)
    pa = np.array([np.interp(a, s, cl[:, 0]), np.interp(a, s, cl[:, 1])])
    pb = np.array([np.interp(b, s, cl[:, 0]), np.interp(b, s, cl[:, 1])])
    u = (pb - pa) / np.linalg.norm(pb - pa)
    sag = float(np.abs((cl[k, 0] - pa[0]) * u[1] - (cl[k, 1] - pa[1]) * u[0]).max())
    grade = float(abs(np.interp(b, s, cl[:, 2]) - np.interp(a, s, cl[:, 2])) / (b - a))
    width = float(2 * hw[k].min())
    return {
        "sag_m": sag,
        "grade": grade,
        "width_m": width,
        "straight": sag <= START_MAX_SAG,
        "level": grade < START_MAX_GRADE,
        "wide": width >= START_MIN_WIDTH,
    }


def place_start(s: np.ndarray, cl: np.ndarray, hw: np.ndarray, requested: float, given: bool) -> tuple[float, str]:
    """The start (m along the centreline) and a note: a start placemark stays where it is (warned about when the road
    there is not straight, level and wide); without one the first plain spot is taken, else the requested point."""
    if given:
        c = start_check(s, cl, hw, max(requested, RUN_UP))
        bad = [w for w, ok in (("straight", c["straight"]), ("level", c["level"]), ("wide", c["wide"])) if not ok]
        return requested, (f"WARNING: the start at {requested:.0f} m is not {', '.join(bad)}" if bad else "")
    try:
        start = _plain_start(s, cl, hw, requested)
    except ValueError:
        return (
            requested,
            f"WARNING: no straight, level, wide spot within {START_SEARCH:.0f} m; start at {requested:.0f} m",
        )
    note = f"start moved {requested:.0f} -> {start:.0f} m (straight, level, wide run-up)" if start != requested else ""
    return start, note


def _plain_start(s: np.ndarray, cl: np.ndarray, hw: np.ndarray, requested: float) -> float:
    """First start >= requested (and >= RUN_UP, so a run-up exists) with START_PLAIN m of plain road either side."""
    for st in np.arange(max(requested, RUN_UP), min(requested + START_SEARCH, s[-1] - START_PLAIN), 5.0):
        c = start_check(s, cl, hw, float(st))
        if c["straight"] and c["level"] and c["wide"]:
            return float(st)
    raise ValueError(f"no plain start within {START_SEARCH:.0f} m after {requested:.0f} m")


def _rotated_extent(xz: np.ndarray) -> tuple[float, float]:
    """Smallest-area rotated bounding box (1° steps) of 2D points, as (w, h) with w >= h."""
    best = (np.inf, 0.0, 0.0)
    c = xz - xz.mean(axis=0)
    for deg in range(180):
        r = np.radians(deg)
        rot = c @ np.array([[np.cos(r), -np.sin(r)], [np.sin(r), np.cos(r)]])
        w, h = np.ptp(rot[:, 0]), np.ptp(rot[:, 1])
        if w * h < best[0]:
            best = (w * h, max(w, h), min(w, h))
    return best[1], best[2]


# Hafren South's safe XZ region in acr-ref (StageBuild.SafeMin/Max) minus its 30 m minimum slack on each side
HOST_FIT = (802 - -1950 - 60, 2048 - -964 - 60)


def longest_fitting_section(
    stage: Stage, box: tuple[float, float] = HOST_FIT, step: float = 50.0
) -> tuple[float, float]:
    """Longest start..finish (m) whose gates incl. run-up/run-out fit box (w, h) at some rotation."""
    feat = json.loads(manifest.layer_path(stage.area, "centreline").read_text(encoding="utf-8"))["features"][0]
    cl = np.array(feat["geometry"]["coordinates"])[:, :2]
    from ..process.centreline import stage_edges

    pad = float(np.max(np.maximum(*stage_edges(stage, feat))))
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl, axis=0).T))]
    W, H = box[0] - 2 * pad, box[1] - 2 * pad
    rots = [np.array([[np.cos(r), -np.sin(r)], [np.sin(r), np.cos(r)]]) for r in np.radians(np.arange(180))]

    def fits(a: float, b: float) -> bool:
        k = (s >= max(0.0, a - RUN_UP)) & (s <= min(s[-1], b + RUN_OUT))
        p = cl[k] - cl[k].mean(axis=0)
        for R in rots:
            q = p @ R
            w, h = np.ptp(q[:, 0]), np.ptp(q[:, 1])
            if (w <= W and h <= H) or (w <= H and h <= W):
                return True
        return False

    marks = np.arange(0.0, s[-1] + 1e-9, step)
    best, j = (0.0, 0.0), 0
    for i, a in enumerate(marks):
        j = max(j, i)
        while j + 1 < len(marks) and fits(a, marks[j + 1]):
            j += 1
        if marks[j] - a > best[1] - best[0]:
            best = (float(a), float(marks[j]))
    return best
