"""The rally day's objects ([rally]): from the stage file's list, or by the rules (rally.py), to the Stage IR's `objects`
and the app's map.

Each piece is one of the game's own meshes, drawn where it is by the builder (acr_render). As in the game's own stages,
bales and vehicles are solid (a collider), and signs, cones, plastic barriers and the tape's poles are loose props the
car knocks over (`knock_over`, by the builder), with a tape between the poles that breaks (`acr_tape`). People are decor.
`on_road` on a template lets it stand on the road (the builder otherwise leaves out what reaches into it): a chicane is
placed there by hand. The tape is the game's own, stretched by the builder from pole to pole; a build that cannot place
it draws a band along a line instead (`acr_strip`) with the generator's texture, render/rally_tape.dds.

Measured with the game's files (acr-ref mesh-uv): the signs' front is the mesh's +Y, the vehicles' nose +X. A template's
frame is x = mesh X, y = mesh Z, z = mesh Y; unturned, its z points south.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..core.rally import GROUPS, RallyConfig
from .ir_objects import box, collider, game_mesh, quad_mesh, quat, template, unique_ids, yaw_quat
from .rally import SideRoads, Track, Where, place

PROPS = "/Game/Props/RallyProps/"
SIGNS = PROPS + "Signs/"
CARS = "/Game/Props/NonDrivableVehicles/"
CROWD = "/Game/Data/Crowd/CrowdMeshes/"
PREFIX = "acrmg_rally_"
TAPE_TEXTURE = "render/rally_tape.dds"

HAY, BODY = "PM_WallHayBale", "PM_WallBasic"


@dataclass(frozen=True)
class Piece:
    """A kind's game mesh and, in the template's frame, its extent (x0, x1, y0, y1, z0, z1: the preview's box and the
    collider's); front: the mesh axis that looks where `heading` says; solid: (shape class, wall material)."""

    mesh: str
    size: tuple[float, float, float, float, float, float]
    look: str  # the preview's material
    front: str = "y"
    lod: int = 0
    solid: tuple[str, str] | None = None
    tilt: bool = False  # lies on the ground's slope (the others stand upright)
    loose: bool = False  # the car knocks it over
    round: bool = False  # the collider is a cylinder


def _sign(name: str, half: float = 0.38, top: float = 0.73, look: str = "rally_sign", bottom: float = 0.0) -> Piece:
    # one on feet lies on the ground as it is, one on a stick driven into it (bottom) stands upright
    return Piece(SIGNS + name, (-half, half, bottom, top, -0.04, 0.04), look, tilt=bottom == 0, loose=True)


PIECES: dict[str, Piece] = {
    "start": _sign("SM_RaceStart"),
    "time_control": _sign("SM_RaceTimePreControl"),
    "zone_end": _sign("SM_RaceControlZoneEnd"),
    "finish_warning": _sign("SM_RacePreFlyingFinish"),
    "finish": _sign("SM_RaceFlyingFinish"),
    "stop_3": _sign("SM_LevelCrossingSign3A", 0.15, 1.25, bottom=-0.25),
    "stop_2": _sign("SM_LevelCrossingSign2A", 0.15, 1.25, bottom=-0.25),
    "stop_1": _sign("SM_LevelCrossingSign1A", 0.15, 1.25, bottom=-0.25),
    "stop": _sign("SM_RaceStopControl"),
    "radio_warning": _sign("SM_RaceRadioWarningA", 0.3, 0.8),
    "radio_point": _sign("SM_RaceRadioPointA", 0.3, 0.8),
    "medical_warning": _sign("SM_RaceMedicWarningA", 0.3, 0.8),
    "medical_point": _sign("SM_RaceMedicA", 0.3, 0.8),
    "no_public": _sign("SM_NopublicSign", 0.25, 1.8, bottom=-0.25),
    "plastic_barrier": Piece(
        PROPS + "PlasticBarrierA/SM_PlasticBarrierAFix", (-0.76, 0.76, 0.0, 0.81, -0.27, 0.27), "rally_white",
        tilt=True, loose=True,
    ),
    "hay_bale": Piece(
        "/Game/Props/WalesProps/WalHafHaybaleA/SM_WalHafHaybaleA1", (-0.75, 0.75, 0.0, 1.5, -0.92, 0.83), "rally_hay",
        solid=("sHaybail", HAY), tilt=True,
    ),
    "ambulance": Piece(
        CARS + "VanA/SM_VanCrew", (-3.12, 2.94, 0.0, 2.7, -1.24, 1.24), "rally_white", "x", 1, ("sMetalCar", BODY), True
    ),
    "intervention_car": Piece(
        CARS + "SuvA/SM_SuvA", (-2.55, 2.55, 0.0, 1.88, -1.19, 1.19), "rally_red", "x", 2, ("sMetalCar", BODY), True
    ),
    "service_car": Piece(
        CARS + "SecurityCarA/SM_SecurityCarA", (-2.56, 2.56, 0.0, 1.78, -1.11, 1.11), "rally_white", "x", 2,
        ("sMetalCar", BODY), True,
    ),
    # the game's bale has its chevrons pointing left; upside down (no mirror: the letters of none) they point right
    "bale_left": Piece(
        PROPS + "ChicaneBaleA/SM_ChicaneBaleA", (-0.8, 0.8, 0.0, 1.2, -0.8, 0.8), "rally_red", solid=("sHaybail", HAY),
        tilt=True, round=True,
    ),
    "bale_right": Piece(
        PROPS + "ChicaneBaleA/SM_ChicaneBaleA", (-0.8, 0.8, 0.0, 1.2, -0.8, 0.8), "rally_red", solid=("sHaybail", HAY),
        tilt=True, round=True,
    ),
    "chevron_left": _sign("SM_ChicaneSignLeftB", 0.45, 1.0, "rally_red", -0.25),
    "chevron_right": _sign("SM_ChicaneSignRightB", 0.45, 1.0, "rally_red", -0.25),
    "cone": Piece(PROPS + "TrafficConeA/SM_TrafficConeA2", (-0.12, 0.12, 0.0, 0.71, -0.12, 0.12), "rally_cone", tilt=True, loose=True),
}  # fmt: skip
BALE_FLIP = 1.13  # m up once upside down: what was 0.09 m in the ground is again

# the tape's poles: the red and white tube on its black foot (tarmac, a side road), the wooden stake (soft ground; not the one
# with a striped top, whose tape material cannot be instanced: a component for each of some hundreds)
POLES = {
    "pole": Piece(
        PROPS + "TapePlasticPoleA/SM_PlasticTapePoleA", (-0.03, 0.03, 0.0, 1.03, -0.03, 0.03), "rally_red", loose=True
    ),
    "stake": Piece(
        PROPS + "WoodenNarrowBeam/SM_WoodenNarrowBeamShort",
        (-0.03, 0.03, 0.0, 1.0, -0.03, 0.03),
        "rally_wood",
        loose=True,
    ),
}
STAKE_LIFT = 0.5  # m: the stake's mesh is centred on its middle
TAPE_TOP, TAPE_H, TAPE_SAG = 0.97, 0.08, 0.05  # m: its upper edge at a pole, its height, how much it hangs between two
POLE_GAP = 4.0  # m between two poles at most
TAPE_GAME = PROPS + "SafetyNetting/M_NarrowTapes_Inst1"  # the game's tape: red and white
TAPE_TENSION = 0.65  # of the game's (0.5 to 0.8): how tight it is between two poles
TAPE_REPEAT = 0.4  # m of tape per repeat of its texture: a red and a white stripe

# the game's spectators: mesh folder -> (material name's stem, its hands-in-pockets set); by their clothes
_SUMMER = ("Amit_Summer", "Carla_Summer", "Isabelle_Summer", "James_Summer", "Nathan_Summer", "Rin_Summer")
_AUTUMN = ("Christine_Autumn", "Corey_Autumn", "Janet_Autumn", "Paige_Autumn", "Ryo_Autumn", "Simon_Autumn")
_WINTER = ("Carla_Winter", "Corey_Winter", "Isabelle_Winter", "Otto_Winter", "Philip_Winter", "Tori_Winter")
_POCKETS_2 = ("Carla_Summer", "Carla_Winter", "Corey_Autumn")
PERSON = (-0.25, 0.25, 0.0, 1.75, -0.15, 0.15)
POSES = ("standing", "standing", "pockets", "talking")  # standing twice: half of them

# the ambulance's livery by country (the game's eight); others: the nearest in looks
LIVERY = {
    "ES": "Spain", "FR": "France", "GR": "Greece", "JP": "Japan", "MC": "MonteCarlo", "SE": "Sweden", "FI": "Finland",
    "GB": "Wales", "IE": "Wales", "NO": "Sweden", "DK": "Sweden", "EE": "Finland", "LV": "Finland", "CY": "Greece",
    "PT": "Spain", "AD": "Spain", "BE": "France", "LU": "France", "CH": "France", "IT": "MonteCarlo",
}  # fmt: skip


def _crowd(name: str, pose: str) -> dict:
    """acr_render of a person in a pose. The mesh's own material draws the bind pose (arms out); the pose is in the
    game's baked animation materials, one per LOD slot of the mesh."""
    act = {"standing": "DA_StandingAnimations", "talking": "DA_TalkingAnimations",
           "pockets": f"DA_HandsPocket0{2 if name in _POCKETS_2 else 1}_Animations"}[pose]  # fmt: skip
    g = game_mesh(f"{CROWD}{name}/SM_{name}_Generated")
    g["materials"] = [f"{CROWD}{name}/{act}/LOD{k}/MI_{name}_Generated_AnimLOD{k}" for k in range(3)] + [None]
    return g


def _template(key: str, p: Piece, game: dict) -> dict:
    x0, x1, y0, y1, z0, z1 = p.size
    shapes = []
    if p.solid:
        c = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
        kind = "cylinder" if p.round else "box"
        dims = (
            {"radius": (x1 - x0) / 2, "height": y1 - y0}
            if p.round
            else {"width": round(x1 - x0, 3), "height": round(y1 - y0, 3), "length": round(z1 - z0, 3)}
        )
        shapes.append(collider(key, kind, dims, [round(v, 3) for v in c], *p.solid))
    loose = {"knock_over": True} if p.loose else {}
    return {"on_road": True, **loose, **template(key, "acr-map-generator rally day", shapes, game, decor=not p.solid)}


def templates(kinds, people, livery: str) -> dict[str, dict]:
    """The templates of these kinds (and POLES' names), and of these people ((name, pose))."""
    out = {}
    for k in sorted(kinds):
        p = PIECES.get(k) or POLES[k]
        g = game_mesh(p.mesh, p.lod)
        if k == "bale_right":
            g["transform"]["position"], g["transform"]["rotation"] = [0.0, BALE_FLIP, 0.0], [0.0, 0.0, 1.0, 0.0]
        if k == "stake":
            g["transform"]["position"] = [0.0, STAKE_LIFT, 0.0]
        if k == "ambulance":
            a = CARS + "Ambulance/"
            g["materials"] = [None, None, f"{a}MI_VanAmbulance{livery}"]
            lights = game_mesh(a + "SM_AmbulanceAccessories01")
            lights["materials"] = [
                f"{a}MI_AmbulanceAccessoriesGlass{livery}",
                f"{a}MI_VanAmbulanceAccessories{livery}",
            ]
            out[PREFIX + "ambulance_lights"] = _template(
                PREFIX + "ambulance_lights", Piece("", (-2.86, 3.04, 2.4, 2.71, -1.08, 1.08), p.look), lights
            )
        out[PREFIX + k] = _template(PREFIX + k, p, g)
    for name, pose in sorted(people):
        key = f"{PREFIX}person_{name}_{pose}"
        out[key] = _template(key, Piece("", PERSON, "rally_person"), _crowd(name, pose))
    return out


# --- where they are, in the Stage IR's frame ---


def _turn(heading: float, front: str) -> float:
    """The template's turn (rad, east towards north) that points its front at a heading: unturned, a sign's front (z)
    looks south, a vehicle's (x) east."""
    return float(np.radians((180.0 if front == "y" else 90.0) - heading))


def _lying(yaw: float, g_e: float, g_n: float) -> list[float]:
    """The rotation turned `yaw` about the vertical and laid on ground rising g_e, g_n per m to the east, north."""
    up = np.array([-g_e, 1.0, g_n])  # IR: x east, y up, z south
    up /= np.linalg.norm(up)
    x = np.array([np.cos(yaw), 0.0, -np.sin(yaw)])
    x -= up * (x @ up)
    x /= np.linalg.norm(x)
    return np.round(quat(np.column_stack([x, up, np.cross(x, up)])), 6).tolist()


def _poles(line: np.ndarray) -> np.ndarray:
    """Where a tape's poles go (n, 2): at each of the line's points and every POLE_GAP m at most between them."""
    pts = [line[:1]]
    for a, b in zip(line[:-1], line[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / POLE_GAP)))
        pts.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(pts)


def _edge(poles: np.ndarray) -> np.ndarray:
    """The tape's upper edge (m, 3) between its poles (n, 3: E, N, height), hanging a little."""
    top = poles + [0, 0, TAPE_TOP]
    u = np.linspace(0, 1, 5)[:-1]
    edge = (top[:-1, None] + (top[1:] - top[:-1])[:, None] * u[None, :, None]).reshape(-1, 3)
    edge[:, 2] -= np.tile(TAPE_SAG * 4 * u * (1 - u), len(top) - 1)
    return np.vstack([edge, top[-1:]])


def _tape(key: str, poles: np.ndarray, ids: list[str]) -> tuple[dict, tuple]:
    """The template of the tape between these poles (n, 3: E, N, height; their instances' ids), in metres from the first
    one, and its preview mesh."""

    def local(p: np.ndarray) -> np.ndarray:
        d = p - poles[0]
        return np.round(np.column_stack([d[:, 0], d[:, 2], 0.0 - d[:, 1]]), 3)

    line, ties = local(_edge(poles)), local(poles + [0, 0, TAPE_TOP - TAPE_H / 2])
    return {
        "on_road": True,
        "acr_strip": {"texture": TAPE_TEXTURE, "height_m": TAPE_H, "repeat_m": TAPE_REPEAT, "line": line.tolist()},
        "acr_tape": {"poles": ids, "ties": ties.tolist(), "material": TAPE_GAME, "tension": TAPE_TENSION},
        **template(key, "acr-map-generator rally day", [], None, decor=True),
    }, (*_ribbon(line), "rally_tape")


def build(objects: list[dict], track: Track, origin, livery: str = "Spain", winter: bool = False, seed: int = 1,
          side_roads=(), stand=None) -> tuple[dict | None, dict]:  # fmt: skip
    """The IR `objects` block (None: nothing) and the preview meshes {template: (positions, normals, triangles,
    material)} of the rally day's objects (E, N: rally.place's, or the stage file's). stand(points) -> heights: the
    ground as built (None: the track's)."""
    if not objects:
        return None, {}
    stand = stand or track.height
    ox, oy = origin
    rng = np.random.default_rng([seed, 0xC0A7])
    who = _WINTER if winter else _SUMMER + _AUTUMN
    points = [(i, o) for i, o in enumerate(objects) if o["kind"] != "tape"]
    instances: list[dict] = []
    used: set[str] = set()
    people: set[tuple[str, str]] = set()
    strips: dict[str, dict] = {}
    meshes: dict[str, tuple] = {}

    def add(i: str, tpl: str, e: float, n: float, z: float, rot) -> None:
        instances.append({
            "id": f"rally_{i}", "template": PREFIX + tpl, "kind": "basic", "tag": None,
            "transform": {"position": [round(float(e - ox), 3), round(float(z), 3), round(float(oy - n), 3)],
                          "rotation": rot, "scale": None, "matrix": None},
        })  # fmt: skip

    tapes = {i: _poles(np.asarray(o["line"], float)[:, :2]) for i, o in enumerate(objects) if o["kind"] == "tape"}
    p = np.vstack([np.empty((0, 2)), *tapes.values()])  # every tape's poles
    xy = np.array([o["xy"] for _, o in points], float).reshape(-1, 2)
    lie = np.array([getattr(PIECES.get(o["kind"]), "tilt", False) for _, o in points], bool)
    # the ground under each, and about what lies on it (its slope): as far out as the piece reaches, 0.3 to 1.2 m
    far = np.array(
        [np.clip(PIECES[o["kind"]].size[1], 0.3, 1.2) if t else 0.0 for (_, o), t in zip(points, lie)], float
    )
    about = xy[lie] + far[lie, None] * np.array([[1, 0], [-1, 0], [0, 1], [0, -1]], float)[:, None]
    z, around, foot = np.split(stand(np.vstack([xy, about.reshape(-1, 2), p])), np.cumsum([len(xy), 4 * lie.sum()]))
    around, grade = around.reshape(4, -1), np.zeros((len(xy), 2))
    grade[lie] = ((around[[0, 2]] - around[[1, 3]]) / (2 * far[lie])).T.clip(-0.35, 0.35)
    for (i, o), (e, n), h, t, g in zip(points, xy, z, lie, grade):
        kind = o["kind"]
        if kind == "spectator":
            name, pose = who[rng.integers(len(who))], POSES[rng.integers(len(POSES))]
            people.add((name, pose))
            add(f"{kind}_{i}", f"person_{name}_{pose}", e, n, h, yaw_quat(_turn(o["heading"], "y")))
            continue
        used.add(kind)
        yaw = _turn(o["heading"], PIECES[kind].front)
        rot = _lying(yaw, *g) if t else yaw_quat(yaw)
        add(f"{kind}_{i}", kind, e, n, h, rot)
        if kind == "ambulance":
            add(f"{kind}_{i}_lights", "ambulance_lights", e, n, h, rot)

    if tapes:
        ends = np.cumsum([len(q) for q in tapes.values()])[:-1]
        # a stake goes into the ground: not on the road nor at a side road's mouth
        soft = (track.locate(p)[2] > 0.3) & ~SideRoads(side_roads).near(p, 2.0)
        stood = zip(tapes, np.split(np.column_stack([p, foot]), ends), np.split(soft, ends))
    else:
        stood = ()
    for i, poles, in_ground in stood:
        for k, ((e, n, h), stake) in enumerate(zip(poles, in_ground)):
            used.add(w := "stake" if stake else "pole")
            add(f"tape_{i}_{k}", w, e, n, h, [0.0, 0.0, 0.0, 1.0])
        key = f"{PREFIX}tape_{i}"  # a template of its own
        strips[key], meshes[key] = _tape(key, poles, [f"rally_tape_{i}_{k}" for k in range(len(poles))])
        add(f"tape_{i}", f"tape_{i}", *poles[0], [0.0, 0.0, 0.0, 1.0])

    tpls = {**templates(used, people, livery), **strips}
    for key in tpls:
        if key not in meshes:
            meshes[key] = _stand_in(key)
    unique_ids(instances)
    counts = Counter(o["kind"] for o in objects)
    return {
        "sources": {"producer": "acr-map-generator rally day (by rules, or placed by hand)"},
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
        "rally": {k: counts[k] for g in GROUPS.values() for k in g if counts[k]},
    }, meshes


def _ribbon(line: np.ndarray):
    """The tape as drawn (line: its upper edge), seen from both sides."""
    a, b, d = line[:-1], line[1:], np.diff(line, axis=0)
    n = np.column_stack([-d[:, 2], np.zeros(len(d)), d[:, 0]]) / np.maximum(np.hypot(d[:, 0], d[:, 2]), 1e-9)[:, None]
    down = np.array([0.0, -TAPE_H, 0.0])
    q = np.stack([a, b, b + down, a + down], axis=1)
    return quad_mesh(np.stack([n, -n], axis=1).reshape(-1, 3), np.repeat(q, 2, axis=0))


def _stand_in(key: str):
    """A preview's box for a piece the builder draws with the game's mesh."""
    kind = key.removeprefix(PREFIX)
    if kind.startswith("person_"):
        return (*box(*PERSON), "rally_person")
    if kind == "ambulance_lights":
        return (*box(-0.2, 0.4, 2.7, 2.85, -0.7, 0.7), "rally_blue")
    p = PIECES.get(kind) or POLES[kind]
    return (*box(*p.size), p.look)


def write_tape(ir_dir: Path) -> int:
    """render/rally_tape.dds in the Stage IR folder: red and white stripes at a slant, one repeat wide; its bytes."""
    from .dds import write_bc1_dds

    w, h = 128, 128  # square: mip_chain's
    x, y = np.meshgrid((np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h)
    red = (x + y * TAPE_H / TAPE_REPEAT) % 1.0 < 0.5
    img = np.where(red[..., None], np.array([196, 22, 28]), np.array([232, 232, 228])).astype(np.uint8)
    path = Path(ir_dir) / TAPE_TEXTURE
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_bc1_dds(path, img)


# --- a stage's own ---


def side_roads_of(stage) -> list[tuple[np.ndarray, float]]:
    """The kept side roads (working CRS) and about half their width: their surface tells a road from a track."""
    from ..core import manifest

    path = manifest.layer_path(stage.area, "junctions")
    if path is None or not path.exists():
        return []
    out = []
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        p, c = f["properties"], f["geometry"]["coordinates"]
        if p.get("enabled", True) and len(c) > 1:
            out.append((np.array(c, float)[:, :2], 2.75 if "Tarmac" in str(p.get("acr_surface")) else 2.0))
    return out


def _standing(stage) -> np.ndarray | None:
    """E, N of the trees and buildings the stage draws ([scenery]), or None."""
    if not stage.config.scenery.enabled:
        return None
    out = []
    for name in ("trees", "buildings"):
        f = stage.area.data_dir / "scenery" / f"{name}.json"
        if f.exists():
            rows = json.loads(f.read_text(encoding="utf-8"))[name]
            for t in rows:
                r = 0.0 if name == "trees" else min(t["length"], t["width"]) / 2
                out.append((t["x"], t["y"]))
                if r > 3:  # a building: its corners too
                    c, s = np.cos(t["angle"]) * t["length"] / 2, np.sin(t["angle"]) * t["length"] / 2
                    out += [(t["x"] + c, t["y"] + s), (t["x"] - c, t["y"] - s)]
    return np.array(out, float) if out else None


def _buildings(stage) -> np.ndarray | None:
    """The footprints of the buildings the stage draws ([scenery]): E, N, length, width, angle; or None."""
    f = stage.area.data_dir / "scenery" / "buildings.json"
    if not stage.config.scenery.enabled or not f.exists():
        return None
    rows = json.loads(f.read_text(encoding="utf-8"))["buildings"]
    return np.array([(b["x"], b["y"], b["length"], b["width"], b["angle"]) for b in rows], float) if rows else None


def where_of(stage, road, sec, runs, side_roads) -> Where:
    """What the rules go by (road, sec: stage_ir's; runs: the roadside's as built)."""
    return Where(
        sec.start, sec.finish, sec.plan.stop, sec.s0, sec.s1, side_roads, runs, road.props.get("structures", []),
        _standing(stage), _buildings(stage),
    )  # fmt: skip


def placed(stage, cfg: RallyConfig) -> list[dict]:
    """The stage file's objects in the working CRS."""
    from pyproj import Transformer

    objs = cfg.objects or []
    if not objs:
        return []
    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    ll = np.array([p for o in objs for p in (o.line or [o.at])], float)
    xy = np.column_stack(t.transform(ll[:, 0], ll[:, 1]))
    out, i = [], 0
    for o in objs:
        n = len(o.line or [0])
        q = xy[i : i + n]
        i += n
        out.append({"kind": "tape", "line": q} if o.line else {"kind": o.kind, "xy": tuple(q[0]), "heading": o.heading})
    return out


def lonlat(stage, objects: list[dict]) -> list[dict]:
    """Objects in the working CRS as the stage file has them."""
    from pyproj import Transformer

    if not objects:
        return []
    t = Transformer.from_crs(stage.area.crs, "EPSG:4326", always_xy=True)
    xy = np.vstack([np.atleast_2d(o["line"] if o["kind"] == "tape" else o["xy"]) for o in objects])
    ll = np.round(np.column_stack(t.transform(xy[:, 0], xy[:, 1])), 7)
    out, i = [], 0
    for o in objects:
        n = len(o["line"]) if o["kind"] == "tape" else 1
        q = ll[i : i + n].tolist()
        i += n
        out.append(
            {"kind": "tape", "line": q}
            if o["kind"] == "tape"
            else {"kind": o["kind"], "at": q[0], "heading": round(o["heading"], 1) % 360}
        )
    return out


def stage_objects(stage, road, sec, ground, runs, origin, mesh=None) -> tuple[dict | None, dict, list[str]]:
    """The IR's rally day of a stage being exported: (objects block, preview meshes, notes). ground: the land for the
    rules; mesh (mesh_ground.MeshGround): the one built, which everything stands on."""
    from ..core.stage import CATEGORY

    cfg = stage.config.rally
    track = Track(road.cl, (road.hl, road.hr), road.cf, ground)
    roads, notes = side_roads_of(stage), []
    if cfg.objects is None:
        objs, notes = place(track, where_of(stage, road, sec, runs, roads), cfg)
    else:
        objs = placed(stage, cfg)
        xy = np.array([o["line"][0] if o["kind"] == "tape" else o["xy"] for o in objs], float).reshape(-1, 2)
        if len(objs):  # beside the part of the road that is built only
            m, _, edge = track.locate(xy)
            keep = (m >= sec.s0) & (m <= sec.s1) & (edge < 200)
            if not keep.all():
                notes.append(f"{int((~keep).sum())} objects left out: not beside the road that is built")
                objs = [o for o, k in zip(objs, keep) if k]
    winter = CATEGORY.get(stage.config.route.surface) == "Snow"  # the spectators' clothes
    livery = LIVERY.get(stage.config.location.country, "Spain")

    def stand(xy):
        z = track.height(xy)
        on = z if mesh is None else mesh.height(xy, z)
        return np.where(np.isnan(on), z, on)

    obj, meshes = build(objs, track, origin, livery, winter, cfg.seed, roads, stand)
    return obj, meshes, notes


def generate(stage, seed: int | None = None) -> tuple[list[dict], list[str]]:
    """What the rules place for the stage now, as stage-file objects, and the notes: for the app (the terrain model's
    ground, without the ditches the build shapes)."""
    from ..core.raster import load_terrain
    from .stage_ir import _read_road, _section

    road = _read_road(stage)
    sec = _section(stage, road, None, None)
    cfg = stage.config.rally if seed is None else stage.config.rally.model_copy(update={"seed": seed})
    dtm, roads = load_terrain(stage.area), side_roads_of(stage)
    track = Track(road.cl, (road.hl, road.hr), road.cf, dtm)
    objs, notes = place(track, where_of(stage, road, sec, _runs(stage, road, dtm, roads), roads), cfg)
    return lonlat(stage, objs), notes


def _runs(stage, road, dtm, roads) -> list[dict]:
    """The roadside's runs as the build has them: the placed ones, else the rules'."""
    from .roadside import plan_roadside, runs_in_metres

    rs = stage.config.roadside
    if not rs.built:
        return []
    if rs.runs is not None:
        return runs_in_metres(stage, road.cl, road.s)[0]
    from ..process.rock_slopes import rock_at

    return plan_roadside(
        dtm, road.cl, (road.hl, road.hr), road.cf, rs, road.props.get("structures", []), [r for r, _ in roads],
        stage.name, rock_at=rock_at(stage),
    ).runs  # fmt: skip
