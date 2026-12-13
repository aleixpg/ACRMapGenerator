"""Loose rocks at the foot of the rocky slopes ([rock_slopes] foot_rocks): what has come down from them.

Below the lower edges of the rock (process/rock_slopes.py RockGround.feet) the game's own stones and boulders lie where
the ground lets them: a little way out from the face, the bigger ones farther, more of them under the higher faces.
Most are stones under SOLID m, drawn and driven through like the scenery's (no collider); the rest are the rockfaces'
boulders (export/roadside.py ROCKS) with a box collider. Clear of the road, its verge and ditches, the side roads and
the buildings by their whole size, the boulders by SOLID_CLEAR m more. The same ones whatever else is built: each is
drawn from its place and the seed."""

from __future__ import annotations

import numpy as np

from .ir_objects import yaw_quats
from .roadside import ROCK_SINK, ROCK_TEMPLATE, ROCKS, rock_mesh
from .roadside import templates as roadside_templates
from .scenery import _unit, _unit_box, caps, decor_template, decor_templates, stones

SHARE = {"none": 0.0, "few": 0.1, "normal": 0.25, "many": 0.6}  # rocks per cell (0.5 m) of a face's foot TALL m high
TALL = 8.0  # m: as many again under a face twice as high, up to MOST times
MOST = 2.0
OUT = (0.4, 3.0)  # m out from the foot of the face
SIZE = (0.3, 2.0)  # m: a rock's plan size; few are big (POWER)
POWER = 1.6  # rocks at least s big: as s ^ -POWER
SIZE_SHARE = 0.25  # of the face's height at most
SOLID = 0.9  # m: from this size on a boulder with a collider
SOLID_CLEAR = 1.0  # m more clear of the road
REST = 38.0  # degrees: none comes to rest on steeper ground
REACH_M = 60.0  # m from the road's edge
STAND = 6.0  # m from the road's edge: nearer, none where a wall or a rockface stands along the road
SOLID_CAP = 800  # boulders at most, the nearest to the road
SALT = 7000  # of its random numbers (_unit)


def place(rock, ground, along: tuple[float, float], plan=None, cap: int = 5000) -> dict[str, np.ndarray]:
    """The rocks, an array each: x, y (working CRS), z (the ground), size (m, plan), u (a random number, for the mesh)
    and yaw. rock: the stage's RockGround; ground: the terrain the mesh draws; along: m along the line, from and to;
    plan: the roadside's, or None."""
    cfg, slopes = rock.cfg, rock.slopes
    feet = rock.feet()
    x, y, east, north, height, edge_m = feet.T

    def u(k: int) -> np.ndarray:
        return _unit(x, y, SALT + 16 * cfg.seed + k)

    keep = u(0) < SHARE[cfg.foot_rocks] * np.minimum(height / TALL, MOST)
    keep &= edge_m <= REACH_M
    x, y, east, north, height = (a[keep] for a in (x, y, east, north, height))
    size = np.minimum(SIZE[0] * (1.0 - u(1)) ** (-1 / POWER), np.minimum(SIZE[1], SIZE_SHARE * height))
    # the bigger, the farther it has rolled
    out = OUT[0] + (OUT[1] - OUT[0]) * u(2) * np.clip(0.4 + size / SOLID, 0, 1) + size / 2
    pick, yaw = u(3), u(4) * 2 * np.pi
    x, y = x + out * east, y + out * north
    if not len(x):
        return dict.fromkeys(("x", "y", "z", "size", "u", "yaw"), np.empty(0))
    edge_m, m, side = slopes.edge(np.column_stack([x, y]), with_along=True, with_side=True)
    ok = (m >= along[0]) & (m <= along[1]) & (size >= SIZE[0])
    ok &= slopes.free(x, y, edge_m, size / 2 + np.where(size >= SOLID, SOLID_CLEAR, 0.0))
    if plan is not None:
        i = np.clip(np.searchsorted(plan.s, m), 0, len(plan.s) - 1)
        for name, way in (("left", 1.0), ("right", -1.0)):
            stands = (plan.wall_height[name] > 0) | (plan.rockface[name] > 0)
            ok &= ~((side == way) & (edge_m < STAND) & stands[i])
    ok[ok] = ~rock(x[ok], y[ok])
    h = 0.5
    dx = ground.sample(x + h, y) - ground.sample(x - h, y)
    dy = ground.sample(x, y + h) - ground.sample(x, y - h)
    z = ground.sample(x, y)
    ok &= np.hypot(dx, dy) / (2 * h) < np.tan(np.radians(REST))  # NaN (no ground): no
    k = np.flatnonzero(ok & np.isfinite(z))
    k = k[np.argsort(edge_m[k], kind="stable")]  # the nearest to the road first
    solid = size[k] >= SOLID
    k = k[~solid | (np.cumsum(solid) <= SOLID_CAP)][:cap]
    return {"x": x[k], "y": y[k], "z": z[k], "size": size[k], "u": pick[k], "yaw": yaw[k]}


def build_objects(rock, ground, along, plan, origin: tuple[float, float], by_ref: bool, scattered: int = 0):
    """The IR `objects` block of the rocks (None without any) and their preview meshes, as export/roadside.py and
    export/scenery.py have theirs. scattered: how many stones the scenery has placed, under the same cap."""
    placed = place(rock, ground, along, plan, max(caps(by_ref)["stone"] - scattered, 0))
    small = stones()
    solid = placed["size"] >= SOLID
    quats = yaw_quats(placed["yaw"]).tolist()
    instances, paths, meshes, used = [], {}, {}, set()
    for i, (x, y, z, size, u, q, big) in enumerate(
        zip(*(placed[k].tolist() for k in ("x", "y", "z", "size", "u")), quats, solid.tolist())
    ):
        of = ROCKS if big else small
        if not of:
            continue
        name = list(of)[min(int(u * len(of)), len(of) - 1)]
        r = of[name]
        scale = size / max(r.ex, r.ey)
        if big:
            tpl = ROCK_TEMPLATE + name
            used.add(tpl)
            meshes[tpl] = (*rock_mesh(name), "rockface_rock")
        else:
            tpl = decor_template(name)
            paths[tpl] = (r.path, "stone", name, r.top - r.z0)
        z -= (r.z0 + ROCK_SINK * (r.top - r.z0)) * scale  # part of it in the ground, whatever its origin
        position = [round(x - origin[0], 3), round(z, 3), round(origin[1] - y, 3)]
        transform = {"position": position, "rotation": q, "scale": [round(scale, 4)] * 3, "matrix": None}
        instances.append(
            {"id": f"foot_rock_{i}", "template": tpl, "kind": "basic", "tag": None, "transform": transform}
        )
    if not instances:
        return None, {}
    for tpl, (_, _, _, top) in paths.items():
        pos, nrm, tri = _unit_box()
        meshes[tpl] = (pos * np.array([0.6, max(top, 0.1), 0.6], np.float32), nrm, tri, "decor")
    templates = {k: v for k, v in roadside_templates().items() if k in used} | decor_templates(paths)
    render = {
        "file": "render/objects.glb",
        "materials": None,
        "prototypes": len(meshes),
        "triangles": int(sum(len(m[2]) for m in meshes.values())),
    }
    obj = {
        "sources": {"producer": "acr-map-generator rocky slopes (loose rocks at their foot, not surveyed)"},
        "corridor_m": None,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "render": render,
        "templates": templates,
        "instances": instances,
    }
    print(f"  rocks at the foot of the rocky slopes: {len(instances)}, {int(solid.sum())} of them with a collider")
    return obj, meshes
