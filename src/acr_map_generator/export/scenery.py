"""Trees and buildings found in the point cloud (process/scenery.py) as Stage IR objects ([scenery]).

- **Trees** are drawn with the game's own tree meshes (the builder's `acr_render` with the mesh's own materials, at
  LOD TREE_LOD), at most MAX_TREES (the builder copying them) or CAPS_BY_REFERENCE's (placing them by reference), the
  nearest the road, one template per mesh: the one of the tree's kind (PALETTES) whose height and crown are nearest to
  the tree found, scaled (uniformly) to its height, turned at random about the vertical; a trunk collider
  (PM_WallWoodTreeTrunks).
- **Buildings** are boxes (the oriented rectangles of their footprint, as high as found), from below the ground to the
  roof: one unit template scaled per piece; a concrete collider. Drawn as the roadside walls are (render/objects.glb).
  One of at least two storeys (FACADE_MIN_H m high) and at most FACADE_MAX_DEPTH m deep, a block of flats rather than
  a shed, is drawn with façades instead (export/facades.py: windows, balconies and a ground floor, in one of
  FACADE_COLOURS plasters picked by its place, every piece of a split building alike).

What is placed: whatever reaches within [scenery] max_distance_m of the road's edge, and nothing whose plan footprint
comes closer than [scenery] clearance_m (at least SCENERY_CLEARANCE_M = 0.30 m) to it: a tree's footprint is its
mesh's bounding box (plan, symmetric about the trunk) at its scale and turn; a tree too close is turned (another of
YAWS), then made smaller (down to MIN_SHRINK of its size), else left out; a building piece too close loses the strip
facing the road, else is left out (a side under BLD_MIN_SIDE m); one with a side over BLD_MAX_SIDE m (a factory
shed, a warehouse) is placed as equal boxes side by side, none longer (the builder takes a longer object for a
misplaced one). The road's edge: the built centre line and its widths (as the roadside), measured as the scenery step
does (process/scenery.py EdgeDistance).
"""

from __future__ import annotations

import json
import re
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

from ..core import paths
from ..core.stage import SCENERY_CLEARANCE_M, Stage
from ..process.scenery import SHRUB_MIN_H, EdgeDistance, town_lookup
from .facades import FACADE_COLOURS, facade_field, facade_template
from .game_assets import HOUSE_STYLES, HOUSES, MORE_PALETTES, MORE_TREES
from .roadside import _quat

TREE_LOD = 0  # LOD1 has the same triangles with fading "Transition" materials and impostor cards, which fade or turn
# wrongly in the builder's one mesh for the whole stage
SAFETY = 0.05  # m on top of the clearance (the edge measured every EDGE_STEP m, the box sampled every BOX_STEP m)
BOX_STEP = 0.25
YAWS = 8  # turns tried for a tree too close to the road
MIN_SHRINK = 0.6  # a tree made smaller than this (of its height) to clear the road is left out instead
MIN_TREE_H = 2.0  # m
BLD_MIN_SIDE = 2.0  # m
BLD_MAX_SIDE = 40.0  # m: longer sides are split (the builder's checks allow 80 m in plan, diagonal)
BLD_SINK = 0.3  # m a building reaches below the lowest ground under it
# A box gets façades when it is FACADE_MIN_H m high (two storeys) or more, its footprint's shorter side (depth) within
# FACADE_DEPTH m (wider: a shed, a warehouse; narrower: a wall, a tank's frame), its height at most FACADE_SLENDER times
# its depth (taller: a tower, a silo), and where the land cover says a town (process/scenery.town_lookup) at most
# FACADE_MAX_H_TOWN m high; where no land cover map says either, at most FACADE_MAX_H m (six storeys)
FACADE_MIN_H = 5.0  # m
FACADE_DEPTH = (6.0, 25.0)  # m
FACADE_SLENDER = 2.5
FACADE_MAX_H = 19.0  # m
FACADE_MAX_H_TOWN = 30.0  # m
TREE_SINK = 0.1  # m
SCALE_RANGE = (0.5, 1.8)  # of a mesh's own size
TRUNK = (0.22, 3.0)  # m: collider radius and height at scale 1
# trees at most (the nearest the road kept) when the builder copies them: each adds 0.1-1.4 MB to the visuals export
# (one mesh, no culling; 2 GB package limit) and its draw cost. Placed by reference: CAPS_BY_REFERENCE
MAX_TREES = 800

TREES_DIR = "/Game/Foliage/Trees"
# the game's tree meshes: species folder, height, half the plan extent along the mesh's x and y (m; LOD0 bounds,
# acr-ref mesh bounds; symmetric about the trunk, so true whichever way the builder turns the mesh's frame)
MESHES = {
    "AleppoPine01": ("AleppoPine", 10.1, 3.5, 4.1),
    "AleppoPine02": ("AleppoPine", 15.9, 5.2, 5.6),
    "AleppoPine03": ("AleppoPine", 7.3, 3.0, 3.0),
    "AleppoPine04": ("AleppoPine", 14.1, 4.9, 5.3),
    "AleppoPine05": ("AleppoPine", 9.0, 6.3, 6.0),
    "AleppoPine06": ("AleppoPine", 8.8, 6.5, 6.5),
    "AleppoPine07": ("AleppoPine", 3.3, 1.5, 1.6),
    "AleppoPine08": ("AleppoPine", 2.9, 1.0, 0.9),
    "AleppoPine09": ("AleppoPine", 6.6, 4.0, 2.7),
    "AleppoPine10": ("AleppoPine", 4.4, 2.6, 2.9),
    "AleppoPine11": ("AleppoPine", 13.2, 3.1, 3.3),
    "AleppoPine14": ("AleppoPine", 10.4, 3.1, 2.9),
    "AleppoPine15": ("AleppoPine", 13.2, 3.5, 3.7),
    "Boxthorn01": ("Boxthorn", 3.5, 2.0, 1.9),
    "Boxthorn02": ("Boxthorn", 5.4, 2.8, 2.5),
    "Boxthorn03": ("Boxthorn", 4.2, 4.2, 4.3),
    "Cypress01": ("Cypress", 4.8, 0.8, 0.8),
    "Cypress02": ("Cypress", 7.7, 0.8, 0.8),
    "Cypress03": ("Cypress", 5.3, 2.0, 2.0),
    "Cypress04": ("Cypress", 6.1, 2.3, 2.5),
    "Fig01": ("Fig", 8.9, 5.1, 4.6),
    "Fig02": ("Fig", 8.5, 4.6, 4.6),
    "Olivetree01": ("Olivetree", 12.4, 7.9, 8.2),
    "Olivetree02": ("Olivetree", 12.2, 7.5, 9.3),
    "Olivetree03": ("Olivetree", 9.7, 5.4, 4.8),
    "Smoketree01": ("Smoketree", 7.3, 3.5, 3.3),
    "Smoketree04": ("Smoketree", 7.3, 3.4, 3.3),
    "Smoketree06": ("Smoketree", 10.3, 4.2, 4.3),
}
_PINES = [k for k in MESHES if k.startswith("AleppoPine")]
_BROAD = ["Smoketree01", "Smoketree04", "Smoketree06", "Fig01", "Fig02"]
_SHRUBBY = ["Boxthorn01", "Boxthorn02", "Boxthorn03"]
# tree kind (process/scenery.py: the land cover's, or its shape's) -> the meshes it is drawn with. The game has
# Mediterranean trees only (Foliage/Trees): the other palettes are mixes of them, conifers and slender trees first.
PALETTES = {
    "mediterranean": {
        "conifer": _PINES,
        "broadleaf": _BROAD + _SHRUBBY,
        "olive": ["Olivetree01", "Olivetree02", "Olivetree03"],
        "orchard": ["Fig01", "Fig02", "Olivetree03"],
        "garden": ["Cypress01", "Cypress02", "Cypress03", "Cypress04", "Fig01", "Smoketree01"],
    },
    "temperate": {
        "conifer": _PINES + ["Cypress03", "Cypress04"],
        "broadleaf": _BROAD,
        "olive": _BROAD,
        "orchard": ["Fig01", "Fig02"],
        "garden": _BROAD + ["Cypress03"],
    },
    "boreal": {
        "conifer": ["AleppoPine11", "AleppoPine14", "AleppoPine15", "Cypress02", "Cypress04"],
        "broadleaf": ["Smoketree01", "Smoketree04", "Smoketree06"],
        "olive": ["Smoketree01", "Smoketree04"],
        "orchard": ["Smoketree01", "Smoketree04"],
        "garden": ["Smoketree06", "Cypress04"],
    },
}
PALETTES.update(MORE_PALETTES)  # the game's own temperate and northern trees (game_assets.MORE_TREES)
# every tree mesh: name -> (package, height, half extent x, half extent y)
TREE_MESHES = {n: (f"{TREES_DIR}/{f}/SM_{n}", h, hx, hy) for n, (f, h, hx, hy) in MESHES.items()}
TREE_MESHES.update({n: v[:4] for n, v in MORE_TREES.items()})
# LOD0 triangles of MESHES (acr-ref mesh-uv): with MORE_TREES', HOUSES', GROUND_COVER's and STONES' for the size estimate
MESH_TRIS = {
    "AleppoPine01": 5164, "AleppoPine02": 8266, "AleppoPine03": 4004, "AleppoPine04": 5676, "AleppoPine05": 4781,
    "AleppoPine06": 4789, "AleppoPine07": 1121, "AleppoPine08": 602, "AleppoPine09": 2412, "AleppoPine10": 2916,
    "AleppoPine11": 5163, "AleppoPine14": 3844, "AleppoPine15": 5565, "Boxthorn01": 3222, "Boxthorn02": 2026,
    "Boxthorn03": 4838, "Cypress01": 2386, "Cypress02": 3994, "Cypress03": 2652, "Cypress04": 3356, "Fig01": 5332,
    "Fig02": 5751, "Olivetree01": 6693, "Olivetree02": 7107, "Olivetree03": 6580, "Smoketree01": 5425,
    "Smoketree04": 3477, "Smoketree06": 5389,
}  # fmt: skip
MESH_TRIS.update({n: v[4] for n, v in MORE_TREES.items()})
# bytes the builder writes into the stage's visuals per drawn triangle of a game mesh (vertices with normals, tangents,
# UV0..UV3 and colours, and indices): about 1.1 MB for a 5,000-triangle tree, 21 KB for a 110-triangle grass clump
BYTES_PER_TRIANGLE = 210
COUNTRY_PALETTE = {"ES": "mediterranean", "PT": "mediterranean", "GR": "mediterranean", "IT": "mediterranean",
                   "HR": "mediterranean", "FR": "temperate", "GB": "temperate", "DE": "temperate",
                   "EE": "boreal", "FI": "boreal", "SE": "boreal", "NO": "boreal", "LV": "boreal"}  # fmt: skip
BUILDING_TEMPLATE = "acrmg_building"  # a box: a footprint no game house fits
HOUSE_SCALE = (0.75, 1.3)  # a game house stretched at most this much along each side (and its height) to fit
HOUSE_LOD = 0

# Ground cover ([scenery] ground_cover): decoration the car drives through (no collider; the builder draws it as
# "decor"), from process/scenery.py's samples (cover.json): grass clumps within COVER_BAND m of the road's edge, bushes
# as far as the trees, stones on bare rock. Each kept clear of the road like the rest.
# name -> (package, half extent along x, across, top (m), LOD0 triangles); acr-ref mesh-uv
GROUND_COVER = {
    "Drygrass04": ("/Game/Foliage/GroundCover/DryGrass04/SM_Drygrass04", 1.2, 1.0, 0.9, 78),
    "Drygrass07": ("/Game/Foliage/GroundCover/DryGrass07/SM_Drygrass07", 0.4, 0.7, 1.7, 45),
    "HighGrass_01": ("/Game/Foliage/GroundCover/Greece/HighGrass/SM_HighGrass_01", 0.8, 1.1, 1.4, 27),
    "FieldGrass_01": ("/Game/Foliage/GroundCover/Greece/FieldGrass/SM_FieldGrass_01", 0.4, 0.4, 0.3, 88),
    "DryStrawGrass_01": ("/Game/Foliage/GroundCover/Greece/DryStrawGrass/SM_DryStrawGrass_01", 0.4, 0.4, 0.3, 44),
    "WildGrass05": ("/Game/Foliage/GroundCover/WildGrass/SM_WildGrass05", 0.5, 0.5, 0.3, 110),  # dry tint
    "WildGrass01": ("/Game/Foliage/GroundCover/WildGrass/SM_WildGrass01", 0.4, 0.5, 0.3, 110),  # green
    "WildGrass02": ("/Game/Foliage/GroundCover/WildGrass/SM_WildGrass02", 0.5, 0.5, 0.3, 110),  # green
    "Ribwort_01": ("/Game/Foliage/GroundCover/Ribwort/SM_Ribwort_01", 0.5, 0.5, 0.2, 102),  # green
    "GrassClump_01": ("/Game/Foliage/GroundCover/Greece/GrassClump/SM_GrassClump_01", 0.3, 0.4, 0.1, 56),  # olive
    "GrassTall_01": ("/Game/Foliage/GroundCover/Greece/GrassTall/SM_GrassTall_01", 0.4, 0.4, 0.3, 97),  # olive
}
# palette -> (grass mesh, weight): summer-dry grass in the south, green elsewhere (looks from each material's base
# texture and colour-variation tint)
GRASS_MIX = {
    "mediterranean": (("Drygrass04", 0.35), ("FieldGrass_01", 0.2), ("DryStrawGrass_01", 0.15), ("WildGrass05", 0.1),
                      ("HighGrass_01", 0.1), ("Drygrass07", 0.1)),
    "temperate": (("WildGrass01", 0.3), ("WildGrass02", 0.25), ("Ribwort_01", 0.15), ("GrassClump_01", 0.15),
                  ("GrassTall_01", 0.15)),
    "boreal": (("WildGrass01", 0.35), ("WildGrass02", 0.25), ("GrassTall_01", 0.2), ("GrassClump_01", 0.2)),
}  # fmt: skip
SHRUBS = ("Boxthorn01", "Boxthorn02", "Boxthorn03")  # bushes: the game's boxthorn (MESHES), scaled to their height
GRASS_SCALE = (0.8, 1.25)
SHRUB_SCALE = (0.2, 1.0)
GRASS_KEEP = {"sparse": 0.2, "normal": 0.45, "dense": 1.0}  # [scenery] grass_density: share of the 1 m samples drawn
MAX_GRASS = 9000  # clumps at most, the nearest the road kept (about 30-110 triangles each)
MAX_SHRUBS = 120  # bushes at most (2,000-4,800 triangles, ~0.9 MB of visuals export each); with the grass
# within the builder's [objects] max_decor_bytes (400 MB)
MAX_STONES = 1500
# The builder's config, read for [objects] game_mesh_by_reference (by_reference)
BUILDER_VISUALS = paths.INSTALL_DIR / "builder" / "config" / "visuals.toml"
# Placed by reference, an instance costs the installed stage BYTES_PER_INSTANCE (its component's matrix and cluster
# tree: 130-240 bytes measured, Perafort SS1) instead of its triangles, and the game draws it with the mesh's own
# LODs and impostors: the caps are then for the game's draw cost and the colliders (a trunk per tree), not bytes
CAPS_BY_REFERENCE = {"trees": 10000, "grass": 30000, "shrub": 3000, "stone": 5000}
BYTES_PER_INSTANCE = 200


def by_reference(path: Path = BUILDER_VISUALS) -> bool:
    """Whether the builder places the game's meshes by reference ([objects] game_mesh_by_reference = true in its
    config/visuals.toml) rather than copying their triangles into the stage's visuals; False when it cannot be read.
    Read line by line: the builder's TOML is its own (Windows paths with single backslashes), not tomllib's."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    table = None
    for line in lines:
        if m := re.match(r"\s*\[([^\]]+)\]", line):
            table = m.group(1).strip()
        elif table == "objects" and (m := re.match(r"\s*game_mesh_by_reference\s*=\s*(\w+)", line)):
            return m.group(1) == "true"
    return False


def caps(by_ref: bool) -> dict[str, int]:
    """How many trees, grass clumps, bushes and stones at most (the nearest the road kept): CAPS_BY_REFERENCE when the
    builder places them by reference, else MAX_TREES, MAX_GRASS, MAX_SHRUBS, MAX_STONES."""
    if by_ref:
        return dict(CAPS_BY_REFERENCE)
    return {"trees": MAX_TREES, "grass": MAX_GRASS, "shrub": MAX_SHRUBS, "stone": MAX_STONES}


def tree_template(name: str) -> str:
    return f"acrmg_tree_{name.lower()}"


def palette_name(stage: Stage) -> str:
    p = stage.config.scenery.palette
    return COUNTRY_PALETTE.get(stage.config.location.country, "mediterranean") if p == "auto" else p


def palette(stage: Stage) -> dict[str, list[str]]:
    return PALETTES[palette_name(stage)]


def decor_template(name: str) -> str:
    return f"acrmg_decor_{name.lower()}"


def house_template(name: str) -> str:
    return f"acrmg_house_{name.lower()}"


def pick_house(style: str, length: float, width: float, height: float, rng) -> dict | None:
    """The game house a footprint (length >= width, m; its height, m) is drawn with: of the style's, the nearest in
    plan and height, one of the best three at random, and how it is turned and stretched to fit inside the footprint
    (HOUSE_SCALE; a house that would have to shrink more is not one): {"name", "across" (its x across the footprint's
    length), "sx", "sy" (along the footprint's length and width), "sh"}; None when none fits."""
    prefixes = HOUSE_STYLES.get(style, HOUSE_STYLES["mediterranean"])
    cand = []
    for n, (_, ex, ey, _z0, top, *_rest) in HOUSES.items():
        if not n.startswith(prefixes):
            continue
        for across, (a, b) in ((False, (ex, ey)), (True, (ey, ex))):
            sx, sy = length / a, width / b
            if min(sx, sy) < HOUSE_SCALE[0]:
                continue  # bigger than the footprint even shrunk
            score = abs(np.log(sx)) + abs(np.log(sy)) + 0.3 * abs(np.log(max(height, 2.5) / top))
            cand.append((score, n, across, sx, sy))
    if not cand:
        return None
    cand.sort()
    best = cand[: min(3, len(cand))]
    score, n, across, sx, sy = best[int(rng.integers(len(best)))]
    if score > 1.2:  # nothing like it (a long shed, a warehouse block): a box of its own size instead
        return None
    top = HOUSES[n][4]
    down = lambda v: float(np.floor(v * 1e4) / 1e4)  # noqa: E731 - rounded down: never wider than the footprint
    return {
        "name": n,
        "across": across,
        "sx": down(min(sx, HOUSE_SCALE[1])),
        "sy": down(min(sy, HOUSE_SCALE[1])),
        "sh": round(float(np.clip(max(height, 2.5) / top, *HOUSE_SCALE)), 4),
    }


def _box_ring(c, hx: float, hy: float, yaw: float, step: float = BOX_STEP) -> np.ndarray:
    """Points around a plan rectangle (centre c, half sides hx along the yawed x, hy across) every `step` m."""
    u = np.array([np.cos(yaw), np.sin(yaw)])
    v = np.array([-u[1], u[0]])
    out = []
    for (a, b), (e, f) in (((-1, -1), (1, -1)), ((1, -1), (1, 1)), ((1, 1), (-1, 1)), ((-1, 1), (-1, -1))):
        p0 = c + a * hx * u + b * hy * v
        p1 = c + e * hx * u + f * hy * v
        n = max(2, int(np.ceil(np.hypot(*(p1 - p0)) / step)) + 1)
        out.append(p0 + np.linspace(0, 1, n)[:-1, None] * (p1 - p0))
    return np.vstack(out)


def _yaw_quat(yaw: float) -> list[float]:
    """IR (x east, y up, z south): template x turned `yaw` rad from east towards north."""
    x = np.array([np.cos(yaw), 0.0, -np.sin(yaw)])
    y = np.array([0.0, 1.0, 0.0])
    return np.round(_quat(np.column_stack([x, y, np.cross(x, y)])), 6).tolist()


def _rng(*v: float) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32(np.round(np.asarray(v, float), 2).tobytes()))


def pick_mesh(kinds: dict[str, list[str]], kind: str, height: float, crown_r: float, rng) -> str:
    """The mesh a tree is drawn with: of its kind's, the nearest in height (and less so in crown), one of the best
    three at random."""
    names = kinds.get(kind) or kinds["broadleaf"]
    score = []
    for n in names:
        _, h, hx, hy = TREE_MESHES[n]
        sc = height / h
        r = max(hx, hy) * sc
        score.append(abs(np.log(sc)) + 0.5 * abs(np.log(max(r, 0.3) / max(crown_r, 0.3))))
    best = [names[i] for i in np.argsort(score)[:3]]
    return best[int(rng.integers(len(best)))]


def fit_tree(edge: EdgeDistance, xy, hx: float, hy: float, scale: float, yaw0: float, need: float):
    """(scale, yaw) for a tree whose (plan) box clears the road's edge by `need` m: the yaw tried first, then the
    other YAWS turns (the farthest from the road), then made smaller; None when it would be under MIN_SHRINK."""
    c = np.asarray(xy, float)

    def clear(s, yaw):
        return float(edge(_box_ring(c, hx * s, hy * s, yaw)).min())

    if clear(scale, yaw0) >= need:
        return scale, yaw0
    yaws = yaw0 + np.arange(1, YAWS) * np.pi / YAWS
    gaps = [clear(scale, y) for y in yaws]
    k = int(np.argmax(gaps))
    if gaps[k] >= need:
        return scale, float(yaws[k])
    yaw = float(yaws[k])
    centre = float(edge(c[None])[0])
    if centre <= need:
        return None
    s = scale
    for _ in range(4):  # the box shrinks about the trunk: its gap grows about linearly as it does
        g = clear(s, yaw)
        if g >= need:
            return (s, yaw) if s >= MIN_SHRINK * scale else None
        s *= max(0.0, (centre - need) / max(centre - g, 1e-6)) * 0.98
        if s < MIN_SHRINK * scale:
            return None
    return (s, yaw) if clear(s, yaw) >= need and s >= MIN_SHRINK * scale else None


def fit_building(edge: EdgeDistance, b: dict, need: float) -> dict | None:
    """A building piece (centre x, y, length, width, angle) with the strip facing the road taken off until it clears
    the road's edge by `need` m; None when a side would be under BLD_MIN_SIDE."""
    x, y, L, W, a = b["x"], b["y"], b["length"], b["width"], b["angle"]
    u = np.array([np.cos(a), np.sin(a)])
    v = np.array([-u[1], u[0]])
    for _ in range(8):
        c = np.array([x, y])
        ring = _box_ring(c, L / 2, W / 2, a)
        d = edge(ring)
        i = int(np.argmin(d))
        if d[i] >= need:
            return {**b, "x": x, "y": y, "length": L, "width": W}
        cut = need - float(d[i]) + 0.05
        q = ring[i] - c
        pu, pv = q @ u / (L / 2), q @ v / (W / 2)  # which side the closest point is on
        if abs(pu) >= abs(pv):
            L -= cut
            x, y = c + np.sign(pu) * -cut / 2 * u
        else:
            W -= cut
            x, y = c + np.sign(pv) * -cut / 2 * v
        if min(L, W) < BLD_MIN_SIDE:
            return None
    return None


def pick_facade(b: dict, height: float, town: int = -1) -> int | None:
    """The façade colour (export/facades.py) of a building (its whole footprint, before splitting; its height, m;
    town: 1 / 0 the land cover says a town / not, -1 no land cover there), picked by its place; None for a plain box:
    not a town's, or outside FACADE_MIN_H .. FACADE_MAX_H(_TOWN) m high, FACADE_DEPTH deep, FACADE_SLENDER."""
    depth = min(b["length"], b["width"])
    top = FACADE_MAX_H_TOWN if town == 1 else FACADE_MAX_H
    if town == 0 or not FACADE_MIN_H <= height <= top or not FACADE_DEPTH[0] <= depth <= FACADE_DEPTH[1]:
        return None
    if height > FACADE_SLENDER * depth:
        return None
    return int(_rng(b["y"], b["x"], height).integers(FACADE_COLOURS))


def split_building(b: dict, most: float = BLD_MAX_SIDE) -> list[dict]:
    """A building piece (centre x, y, length, width, angle) as equal pieces side by side, none with a side over `most`
    m; the piece itself when it has none."""
    nl, nw = max(1, int(np.ceil(b["length"] / most))), max(1, int(np.ceil(b["width"] / most)))
    if nl == nw == 1:
        return [b]
    a = b["angle"]
    u, v = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    L, W = b["length"] / nl, b["width"] / nw
    out = []
    for i in range(nl):
        for j in range(nw):
            c = (
                np.array([b["x"], b["y"]])
                + ((i + 0.5) * L - b["length"] / 2) * u
                + ((j + 0.5) * W - b["width"] / 2) * v
            )
            out.append({**b, "x": float(c[0]), "y": float(c[1]), "length": L, "width": W})
    return out


def _cylinder_cone(r0: float, h0: float, r1: float, h1: float, sides: int = 8):
    """A trunk (cylinder r0 x h0) under a crown (cone r1 from h0 to h1): the render prototype of a tree template (the
    builder draws the game's mesh; this is for the previews)."""
    a = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.column_stack([np.cos(a), np.zeros(sides), np.sin(a)])
    pos = np.vstack([ring * r0, ring * r0 + [0, h0, 0], ring * r1 + [0, h0, 0], [[0, h1, 0]]])
    tri = []
    for i in range(sides):
        j = (i + 1) % sides
        tri += [(i, sides + j, j), (i, sides + i, sides + j)]  # trunk
        tri += [(2 * sides + i, 3 * sides, 2 * sides + j), (2 * sides + i, 2 * sides + j, 2 * sides)]  # cone, base
    tri = np.array(tri, dtype=np.uint32)
    nrm = pos - np.array([0, h0, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    return pos.astype(np.float32), nrm.astype(np.float32), tri


def _unit_box():
    from .roadside import _box

    return _box(-0.5, 0.5, 0.0, 1.0, -0.5, 0.5, bottom=False)


def _shape(name, kind, dims, centre, shape_class, wall):
    return {
        "id": f"{name}_col",
        "kind": kind,
        "dimensions": {**dims, "shell": 0.0},
        "transform": {"position": list(centre), "rotation": [0, 0, 0, 1], "scale": None, "matrix": None},
        "shape_class": shape_class,
        "dr2_material": None,
        "acr_wall": wall,
        "breaks_on_impulse": None,
        "mesh_file": None,
    }


def _template(name, shape, game=None):
    return {
        **({"acr_render": game} if game else {}),
        "source": "acr-map-generator scenery",
        "renderables": [name],
        "inactive_subentities": 0,
        "constraints": 0,
        "bodies": [{"sub_entity": name, "static": True, "renderable": name, "shapes": [shape]}],
    }


def templates(used: set[str]) -> dict:
    out = {}
    for n, (path, *_rest) in TREE_MESHES.items():
        t = tree_template(n)
        if t in used:
            game = {"mesh": path, "material": None, "lod": TREE_LOD,
                    "transform": {"position": [0.0, 0.0, 0.0], "rotation": [0.0, 0.0, 0.0, 1.0], "scale": None,
                                  "matrix": None}}  # fmt: skip
            shape = _shape(t, "cylinder", {"radius": TRUNK[0], "height": TRUNK[1]}, (0.0, TRUNK[1] / 2, 0.0),
                           "sSolidTreeLeafy", "PM_WallWoodTreeTrunks")  # fmt: skip
            out[t] = _template(t, shape, game)
    if BUILDING_TEMPLATE in used:
        shape = _shape(BUILDING_TEMPLATE, "box", {"width": 1.0, "height": 1.0, "length": 1.0}, (0.0, 0.5, 0.0),
                       "sConcrete", "PM_WallConcrete")  # fmt: skip
        out[BUILDING_TEMPLATE] = _template(BUILDING_TEMPLATE, shape)
    for k in range(FACADE_COLOURS):  # the same box, drawn with façades (the builder's acr_facade)
        t = facade_template(k)
        if t in used:
            shape = _shape(t, "box", {"width": 1.0, "height": 1.0, "length": 1.0}, (0.0, 0.5, 0.0), "sConcrete",
                           "PM_WallConcrete")  # fmt: skip
            out[t] = {"acr_facade": facade_field(k), **_template(t, shape)}
    for n, (path, ex, ey, _z0, top, cx, cy, _tris) in HOUSES.items():
        t = house_template(n)
        if t in used:
            # the mesh's plan centred on the template's origin (its x along x, its y across: the builder's z)
            game = {"mesh": path, "material": None, "lod": HOUSE_LOD,
                    "transform": {"position": [-cx, 0.0, -cy], "rotation": [0.0, 0.0, 0.0, 1.0], "scale": None,
                                  "matrix": None}}  # fmt: skip
            shape = _shape(t, "box", {"width": ex, "height": top, "length": ey}, (0.0, top / 2, 0.0), "sConcrete",
                           "PM_WallConcrete")  # fmt: skip
            out[t] = _template(t, shape, game)
    return out


def decor_templates(paths: dict) -> dict:
    """Templates of the ground cover: a game mesh with no collider ("decor": drawn, driven through; the builder's
    fork extension). paths: template -> (package, kind, name, top)."""
    out = {}
    for tpl, (path, kind, name, _top) in paths.items():
        off = [0.0, 0.0, 0.0]
        if kind == "stone":
            st = stones()[name]
            off = [-st[5], 0.0, -st[6]]  # the stone's plan centred on the template's origin
        out[tpl] = {
            "acr_render": {
                "mesh": path,
                "material": None,
                "lod": 0,
                "transform": {"position": off, "rotation": [0.0, 0.0, 0.0, 1.0], "scale": None, "matrix": None},
            },  # fmt: skip
            "decor": True,
            "source": f"acr-map-generator scenery ({kind})",
            "renderables": [tpl],
            "inactive_subentities": 0,
            "constraints": 0,
            "bodies": [{"sub_entity": tpl, "static": True, "renderable": tpl, "shapes": []}],
        }
    return out


def load(stage: Stage) -> tuple[list[dict], list[dict]]:
    d = stage.area.data_dir / "scenery"
    try:
        trees = json.loads((d / "trees.json").read_text(encoding="utf-8"))["trees"]
        blds = json.loads((d / "buildings.json").read_text(encoding="utf-8"))["buildings"]
    except (OSError, ValueError, KeyError):
        return [], []
    return trees, blds


def place(
    stage: Stage,
    trees: list[dict],
    blds: list[dict],
    edge: EdgeDistance,
    along: tuple[float, float],
    by_ref: bool = False,
    town=None,
) -> dict:
    """Which trees and buildings go in, where and how big (plan, working CRS): {"trees": [{x, y, ground, mesh,
    scale, yaw}], "buildings": [{x, y, length, width, angle, top, ground, house, facade}], "left_out": {reason: n}}.
    by_ref: the builder places them by reference (caps). town: process/scenery.town_lookup's answer, or None."""
    cfg = stage.config.scenery
    max_trees = caps(by_ref)["trees"]
    need = max(cfg.clearance_m, SCENERY_CLEARANCE_M) + SAFETY
    kinds = palette(stage)
    style = palette_name(stage)
    out_t, out_b, left = [], [], {"too far": 0, "too close": 0, "outside the stage": 0}
    if cfg.trees and trees:
        xy = np.array([[t["x"], t["y"]] for t in trees])
        d, m = edge(xy, with_along=True)
        for t, dd, mm in zip(trees, d, m):
            if not along[0] <= mm <= along[1]:
                left["outside the stage"] += 1
                continue
            if t["height"] < MIN_TREE_H:
                continue
            rng = _rng(t["x"], t["y"])
            name = pick_mesh(kinds, t["kind"], t["height"], t["crown_r"], rng)
            _, mh, hx, hy = TREE_MESHES[name]
            scale = float(np.clip(t["height"] / mh, *SCALE_RANGE))
            yaw = float(rng.uniform(0, 2 * np.pi))
            if dd - max(hx, hy) * scale * np.sqrt(2) > cfg.max_distance_m:  # wholly beyond the limit
                left["too far"] += 1
                continue
            fit = fit_tree(edge, (t["x"], t["y"]), hx, hy, scale, yaw, need)
            if fit is None:
                left["too close"] += 1
                continue
            out_t.append({"x": t["x"], "y": t["y"], "ground": t["ground"], "mesh": name, "scale": round(fit[0], 4),
                          "yaw": round(fit[1], 4), "kind": t["kind"]})  # fmt: skip
    if len(out_t) > max_trees:
        gap = edge(np.array([[t["x"], t["y"]] for t in out_t]))
        keep = np.sort(np.argsort(gap, kind="stable")[:max_trees])
        left["over the limit"] = len(out_t) - max_trees
        out_t = [out_t[i] for i in keep]
    if cfg.buildings and blds:
        bxy = np.array([[b["x"], b["y"]] for b in blds])
        _, m = edge(bxy, with_along=True)
        towns = town(bxy[:, 0], bxy[:, 1]) if town is not None else np.full(len(blds), -1, np.int8)
        for b, mm, town in zip(blds, m, towns):
            if not along[0] <= mm <= along[1]:
                left["outside the stage"] += 1
                continue
            near = float(edge(_box_ring(np.array([b["x"], b["y"]]), b["length"] / 2, b["width"] / 2, b["angle"])).min())
            if near > cfg.max_distance_m:
                left["too far"] += 1
                continue
            fb = fit_building(edge, b, need)
            if fb is None:
                left["too close"] += 1
                continue
            pieces = split_building(fb)
            facade = pick_facade(fb, b["height"], int(town))
            for p in pieces:  # a game house only for a whole building
                house = (
                    pick_house(style, p["length"], p["width"], b["height"], _rng(b["x"], b["y"]))
                    if len(pieces) == 1
                    else None
                )
                out_b.append({**p, "top": b["ground"] + b["height"], "house": house,
                              "facade": facade if house is None else None})  # fmt: skip
    return {"trees": out_t, "buildings": out_b, "left_out": left}


def mod_bytes(placed_counts: dict[str, dict[str, int]], by_ref: bool = False) -> dict[str, int]:
    """About how many bytes the trees, houses and ground cover add to the installed stage: {"trees", "houses",
    "ground_cover", "total"}, from how many of each mesh ({"trees" | "houses" | "ground_cover": {mesh name: n}}). The
    builder copies each instance's triangles into the stage's visuals (BYTES_PER_TRIANGLE), or with by_ref places it by
    reference (BYTES_PER_INSTANCE)."""
    if by_ref:
        out = {k: int(sum(v.values()) * BYTES_PER_INSTANCE) for k, v in placed_counts.items()}
        out["total"] = sum(out.values())
        return out
    st = stones()

    def tris(kind: str, name: str) -> int:
        if kind == "houses":
            return HOUSES[name][7]
        if name in GROUND_COVER:
            return GROUND_COVER[name][4]
        if name in st:
            return st[name][7]
        return MESH_TRIS.get(name, 4000)

    out = {k: int(sum(tris(k, n) * c for n, c in v.items()) * BYTES_PER_TRIANGLE) for k, v in placed_counts.items()}
    out["total"] = sum(out.values())
    return out


def mod_bytes_of(instances: list[dict], by_ref: bool = False) -> dict[str, int] | None:
    """mod_bytes from an IR objects block's instances (by their templates' names), for a Stage IR built before
    objects.scenery carried it; None when none of them is a tree, house or ground cover."""
    names = {tree_template(n): ("trees", n) for n in TREE_MESHES}
    names.update({house_template(n): ("houses", n) for n in HOUSES})
    for n in [*GROUND_COVER, *TREE_MESHES, *stones()]:
        names.setdefault(decor_template(n), ("ground_cover", n))
    counts: dict[str, Counter] = {"trees": Counter(), "houses": Counter(), "ground_cover": Counter()}
    for i in instances:
        if i.get("template") in names:
            kind, n = names[i["template"]]
            counts[kind][n] += 1
    return mod_bytes(counts, by_ref) if any(counts.values()) else None


def stones() -> dict:
    """The stones scattered on bare rock: game_assets.STONES (name -> package, extents, bottom, top, centre,
    triangles), with the size each is drawn at (STONE_SIZE); empty until measured."""
    from . import game_assets

    return {n: v for n, v in getattr(game_assets, "STONES", {}).items()
            if v[7] <= STONE_MAX_TRIS and v[4] - v[3] >= 0.08}  # not the flat slabs, nor 1,000 triangles a pebble  # fmt: skip


STONE_SIZE = (0.4, 1.2)  # m: a stone's plan size drawn (its mesh scaled to it)
STONE_MAX_TRIS = 1700


def load_cover(stage: Stage) -> dict:
    try:
        return json.loads((stage.area.data_dir / "scenery" / "cover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def place_cover(
    stage: Stage, cover: dict, edge: EdgeDistance, along: tuple[float, float], by_ref: bool = False
) -> dict:
    """Grass clumps, bushes and stones (plan): {"grass" | "shrub" | "stone": [{x, y, ground, mesh, yaw, scale}],
    "left_out": {reason: n}}. Each one's plan box (its mesh's, turned and scaled) clears the road's edge by the
    clearance; a clump or stone that does not is left out, a bush is turned or made smaller as a tree. by_ref: the
    builder places them by reference (caps)."""
    cfg = stage.config.scenery
    need = max(cfg.clearance_m, SCENERY_CLEARANCE_M) + SAFETY
    style = palette_name(stage)
    out = {"grass": [], "shrub": [], "stone": [], "left_out": {"too close": 0, "over the limit": 0}}
    if not cfg.ground_cover or not cover:
        return out
    band = min(cfg.max_distance_m, cfg.cover_band_m)
    mix = GRASS_MIX.get(style, GRASS_MIX["mediterranean"])
    names, w = [m for m, _ in mix], np.array([x for _, x in mix])
    stone_meshes = stones()
    for kind, pts in (("grass", cover.get("grass", [])), ("stone", cover.get("stone", [])),
                      ("shrub", cover.get("shrub", []))):  # fmt: skip
        if not pts or (kind == "stone" and not stone_meshes):
            continue
        xy = np.array([q[:2] for q in pts])
        d, m = edge(xy, with_along=True)
        lim = band if kind != "shrub" else cfg.max_distance_m
        cand = []
        keep = GRASS_KEEP.get(cfg.grass_density, GRASS_KEEP["normal"])
        for q, dd, mm in zip(pts, d, m):
            if not (along[0] <= mm <= along[1]) or dd > lim or dd < need:
                continue
            if kind == "grass" and keep < 1.0 and _rng(q[0], q[1], 99).random() >= keep:
                continue  # thinned: grass_density
            rng = _rng(q[0], q[1], len(kind))
            yaw = float(rng.uniform(0, 2 * np.pi))
            if kind == "grass":
                name = names[int(rng.choice(len(names), p=w / w.sum()))]
                _, hx, hy, _top, _ = GROUND_COVER[name]
                s = float(rng.uniform(*GRASS_SCALE))
            elif kind == "stone":
                name = list(stone_meshes)[int(rng.integers(len(stone_meshes)))]
                _, ex, ey, *_ = stone_meshes[name]
                s = float(rng.uniform(*STONE_SIZE)) / max(ex, ey, 1e-3)
                hx, hy = ex / 2, ey / 2
            else:
                name = SHRUBS[int(rng.integers(len(SHRUBS)))]
                _, mh, hx, hy = TREE_MESHES[name]
                s = float(np.clip(max(q[3], SHRUB_MIN_H) / mh, *SHRUB_SCALE))
                fit = fit_tree(edge, q[:2], hx, hy, s, yaw, need)
                if fit is None:
                    out["left_out"]["too close"] += 1
                    continue
                s, yaw = fit
                cand.append((float(dd), {"x": q[0], "y": q[1], "ground": q[2], "mesh": name, "yaw": round(yaw, 4),
                                         "scale": round(s, 4)}))  # fmt: skip
                continue
            if float(edge(_box_ring(np.array(q[:2]), hx * s, hy * s, yaw, 0.5)).min()) < need:
                out["left_out"]["too close"] += 1
                continue
            cand.append((float(dd), {"x": q[0], "y": q[1], "ground": q[2], "mesh": name, "yaw": round(yaw, 4),
                                     "scale": round(s, 4)}))  # fmt: skip
        cap = caps(by_ref)[kind]
        cand.sort(key=lambda c: c[0])
        out["left_out"]["over the limit"] += max(0, len(cand) - cap)
        out[kind] = [c[1] for c in cand[:cap]]
    return out


def build_objects(stage: Stage, dtm, cl: np.ndarray, hw, origin: tuple[float, float], s0: float, s1: float):
    """The IR `objects` block of the trees and buildings (None when there are none), the render prototypes
    (template -> (positions, normals, triangles, material)) and what was placed (plan; for the preview)."""
    trees, blds = load(stage)
    cover_pts = load_cover(stage)
    if not trees and not blds and not any(cover_pts.get(k) for k in ("grass", "shrub", "stone")):
        return None, {}, None
    cfg = stage.config.scenery
    edge = EdgeDistance(cl, hw)
    along = (s0 - cfg.max_distance_m, s1 + cfg.max_distance_m)
    by_ref = by_reference()
    placed = place(stage, trees, blds, edge, along, by_ref, town_lookup(stage))
    cover = place_cover(stage, cover_pts, edge, along, by_ref)
    placed["cover"] = {k: cover[k] for k in ("grass", "shrub", "stone")}
    for k, v in cover["left_out"].items():
        placed["left_out"][f"ground cover {k}"] = v
    ox, oy = origin
    instances, used, meshes = [], set(), {}

    def ground(x, y, fallback):
        g = dtm.sample(np.atleast_1d(x), np.atleast_1d(y)) if dtm is not None else np.array([np.nan])
        g = np.where(np.isnan(g), fallback, g)
        return g

    for i, t in enumerate(placed["trees"]):
        tpl = tree_template(t["mesh"])
        used.add(tpl)
        z = float(ground(t["x"], t["y"], t["ground"])[0]) - TREE_SINK
        instances.append({"id": f"tree_{i}", "template": tpl, "kind": "basic", "tag": None, "transform": {
            "position": [round(t["x"] - ox, 3), round(z, 3), round(oy - t["y"], 3)],
            "rotation": _yaw_quat(t["yaw"]), "scale": [t["scale"]] * 3, "matrix": None}})  # fmt: skip
    for i, b in enumerate(placed["buildings"]):
        h = b.get("house")
        if h is not None:  # a game house: its origin on the ground, its foundation reaching under the lowest corner
            _, ex, ey, z0, top, *_ = HOUSES[h["name"]]
            ring = _box_ring(np.array([b["x"], b["y"]]), b["length"] / 2, b["width"] / 2, b["angle"], 1.0)
            g = ground(np.r_[b["x"], ring[:, 0]], np.r_[b["y"], ring[:, 1]], b["ground"])
            base = min(float(g[0]), float(g.min()) - z0 * h["sh"] - BLD_SINK)
            tpl = house_template(h["name"])
            used.add(tpl)
            flip = np.pi * int(_rng(b["y"], b["x"]).integers(2))  # front or back to the road
            yaw = b["angle"] + flip + (np.pi / 2 if h["across"] else 0.0)
            sx, sz = (h["sy"], h["sx"]) if h["across"] else (h["sx"], h["sy"])
            instances.append({"id": f"house_{i}", "template": tpl, "kind": "basic", "tag": None,
                              "transform": {"position": [round(b["x"] - ox, 3), round(base, 3), round(oy - b["y"], 3)],
                                            "rotation": _yaw_quat(yaw), "scale": [sx, h["sh"], sz], "matrix": None}})  # fmt: skip
            continue
        tpl = BUILDING_TEMPLATE if b.get("facade") is None else facade_template(b["facade"])
        used.add(tpl)
        ring = _box_ring(np.array([b["x"], b["y"]]), b["length"] / 2, b["width"] / 2, b["angle"], 1.0)
        base = float(np.min(ground(ring[:, 0], ring[:, 1], b["ground"]))) - BLD_SINK
        tall = max(float(b["top"]) - base, 2.5)
        instances.append({"id": f"building_{i}", "template": tpl, "kind": "basic", "tag": None,
                          "transform": {"position": [round(b["x"] - ox, 3), round(base, 3), round(oy - b["y"], 3)],
                                        "rotation": _yaw_quat(b["angle"]),
                                        "scale": [round(b["length"], 3), round(tall, 3), round(b["width"], 3)],
                                        "matrix": None}})  # fmt: skip
    sink = {"grass": 0.05, "shrub": 0.1, "stone": None}
    decor_paths = {}
    for kind in ("grass", "shrub", "stone"):
        for i, c in enumerate(cover[kind]):
            if kind == "grass":
                path, top = GROUND_COVER[c["mesh"]][0], GROUND_COVER[c["mesh"]][3]
            elif kind == "shrub":
                path, top = TREE_MESHES[c["mesh"]][0], TREE_MESHES[c["mesh"]][1]
            else:
                st = stones()[c["mesh"]]
                path, top = st[0], st[4] - st[3]
            tpl = decor_template(c["mesh"])
            decor_paths[tpl] = (path, kind, c["mesh"], top)
            used.add(tpl)
            z = float(ground(c["x"], c["y"], c["ground"])[0])
            if kind == "stone":  # a third of it in the ground, whatever its origin
                st = stones()[c["mesh"]]
                z -= (st[3] + 0.3 * (st[4] - st[3])) * c["scale"]
            else:
                z -= sink[kind]
            instances.append({"id": f"{kind}_{i}", "template": tpl, "kind": "basic", "tag": None, "transform": {
                "position": [round(c["x"] - ox, 3), round(z, 3), round(oy - c["y"], 3)],
                "rotation": _yaw_quat(c["yaw"]), "scale": [c["scale"]] * 3, "matrix": None}})  # fmt: skip
    for tpl, (_path, _kind, _name, top) in decor_paths.items():  # previews only: the builder draws the game's
        pos, nrm, tri = _unit_box()
        meshes[tpl] = (pos * np.array([0.6, max(top, 0.1), 0.6], np.float32), nrm, tri, "decor")
    for n in TREE_MESHES:
        if tree_template(n) in used:
            _, h, hx, hy = TREE_MESHES[n]
            meshes[tree_template(n)] = (*_cylinder_cone(0.2, 0.3 * h, max(hx, hy) * 0.8, h), "tree_proxy")
    for tpl in [BUILDING_TEMPLATE, *(facade_template(k) for k in range(FACADE_COLOURS))]:
        if tpl in used:
            meshes[tpl] = (*_unit_box(), "building")
    for n, (_, ex, ey, _z0, top, *_r) in HOUSES.items():
        if house_template(n) in used:  # the builder draws the game's; this box is for the previews
            pos, nrm, tri = _unit_box()
            meshes[house_template(n)] = (pos * np.array([ex, top, ey], np.float32), nrm, tri, "building")
    if not instances:
        return None, {}, placed
    obj = {
        "sources": {"producer": "acr-map-generator scenery (trees and buildings found in the LiDAR point cloud)"},
        "corridor_m": cfg.max_distance_m,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "render": {
            "file": "render/objects.glb",
            "materials": None,
            "prototypes": len(meshes),
            "triangles": int(sum(len(m[2]) for m in meshes.values())),
        },  # fmt: skip
        "templates": {**templates(used), **decor_templates(decor_paths)},
        "instances": instances,
        "scenery": {
            "trees": len(placed["trees"]),
            "buildings": len(placed["buildings"]),
            "game_houses": sum(b.get("house") is not None for b in placed["buildings"]),
            "facades": sum(b.get("facade") is not None for b in placed["buildings"]),
            "grass": len(cover["grass"]),
            "shrubs": len(cover["shrub"]),
            "stones": len(cover["stone"]),
            "left_out": placed["left_out"],
            "mod_bytes": mod_bytes(
                {
                    "trees": Counter(t["mesh"] for t in placed["trees"]),
                    "houses": Counter(b["house"]["name"] for b in placed["buildings"] if b.get("house") is not None),
                    "ground_cover": Counter(c["mesh"] for k in ("grass", "shrub", "stone") for c in cover[k]),
                },
                by_ref,
            ),
            "by_reference": by_ref,
            "clearance_m": cfg.clearance_m,
            "max_distance_m": cfg.max_distance_m,
        },  # fmt: skip
    }
    return obj, meshes, placed


def merge(a: dict | None, b: dict | None) -> dict | None:
    """Two IR `objects` blocks as one (the roadside's and the scenery's)."""
    if a is None or b is None:
        return a or b
    out = {**a}
    out["templates"] = {**a["templates"], **b["templates"]}
    out["instances"] = a["instances"] + b["instances"]
    out["instances_total"] = a["instances_total"] + b["instances_total"]
    out["instances_in_corridor"] = a["instances_in_corridor"] + b["instances_in_corridor"]
    out["sources"] = {"producer": f"{a['sources']['producer']}; {b['sources']['producer']}"}
    out["render"] = {**a["render"], "prototypes": a["render"]["prototypes"] + b["render"]["prototypes"],
                     "triangles": a["render"]["triangles"] + b["render"]["triangles"]}  # fmt: skip
    for k in ("runs", "scenery"):
        if k in b:
            out[k] = b[k]
    out["corridor_m"] = b.get("corridor_m") or a.get("corridor_m")
    return out
