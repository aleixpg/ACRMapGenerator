"""Stage definitions: locations/<location>/<stage>.toml, schema "acrmg/stage" version 1 (docs/stage-format.md).

A location is a folder: locations/<location>/location.toml holds the menu location ([location]: id, name, country),
and every other <stage>.toml in it is one of its stages. The stage id is "<location folder>_<file name>", e.g.
locations/la_fauge/ss1.toml is la_fauge_ss1; files that belong to a stage start with its file name
(ss2.pacenotes.json). A stage is a route (waypoints along named roads, from where the road begins to where it ends),
timing points and surface changes on it, and export settings. The names follow ACR's tables (location, stage, three
sectors, stop zone; surfaces named as ACR's physical materials). Start a new one with `acr-map-generator new <id>`
(copies locations/_template.toml) and check it with `acr-map-generator validate <id>`. The models below are the single
source of truth for the format; the same models can back a web API later.

A stage's fetch area (core.area.Area) is the waypoint envelope plus a margin.
"""

from __future__ import annotations

import datetime as _dt
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pyproj import Transformer

from .area import PROJECT_ROOT, Area
from .surfaces import SURFACE_NAMES, SURFACES

LOCATIONS_DIR = PROJECT_ROOT / "locations"
TEMPLATE = LOCATIONS_DIR / "_template.toml"
LOCATION_FILE = "location.toml"  # a location folder's own file: its [location]
SCHEMA, VERSION = "acrmg/stage", 1
OLD_SCHEMA = "acr-map-generator/stage"  # deprecated format (until 2026-11)
STAGE_ID = re.compile(r"^[a-z0-9][a-z0-9_]*$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Waypoint(_Strict):
    name: str = ""
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    # "road": snapped to an OSM road node and reached along OSM roads (default).
    # "line": used where it is and reached by a straight line from the waypoint before: for stretches OSM has no
    # road for (the LiDAR centreline step still finds the road there).
    link: Literal["road", "line"] = "road"


# Road surfaces, named as ACR's physical materials (PM_Surface<name>); the table is core/surfaces.py
Surface = Literal[SURFACE_NAMES]
# ACR's menu surface categories (DT_TracksLocations SurfaceTypesData)
Category = Literal["Gravel", "Tarmac", "Snow"]
CATEGORY = {name: s.category for name, s in SURFACES.items()}


class Point(_Strict):
    """A point on the route (WGS84), placed on the road centreline at build time (core/placement.py)."""

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    note: str = ""


class SurfaceChange(Point):
    """The road surface from this point on, until the next change."""

    surface: Surface


class Link(_Strict):
    """A reference page about the real stage (organiser, results, a map). Shown with the stage, never fetched."""

    title: str
    url: str = Field(pattern=r"^https?://\S+$")


class LocationInfo(_Strict):
    """The menu location the stage is listed under (ACR DT_TracksLocations)."""

    id: str = Field(pattern=r"^[a-z0-9_]+$")  # row id; locations/<id>/ holds its logo and tile
    name: str  # menu name, e.g. "Lozère"
    country: str = Field(pattern=r"^[A-Z]{2}$")  # ISO 3166-1 alpha-2
    surface: Category | None = None  # menu category; default: the longer of Gravel / Tarmac along the route


class StageInfo(_Strict):
    """The stage (ACR DT_Tracks / DT_TracksVariants)."""

    name: str  # menu name: places only, no event trademarks
    title: str = ""  # internal name, may mention the event


class Event(_Strict):
    """The real event the stage was run in (optional)."""

    name: str = ""
    year: int | None = Field(default=None, ge=1900, le=2100)
    code: str = ""  # stage code, e.g. "SS1"
    date: _dt.date | None = None


class Source(_Strict):
    """Where the route came from. Written by import-route."""

    file: str = ""  # file name only, never a local path
    line: str = ""
    imported: _dt.date | None = None
    note: str = ""
    author: str = ""  # who made the route file: a name or nickname (its KML author)
    author_email: str = ""  # optional
    author_url: str = ""  # optional: a website, a GitHub page, ...


class RouteConfig(_Strict):
    roads: list[str] = []  # road refs the route follows (OSM `ref`), preferred by the router
    length_km: float | None = Field(default=None, gt=0)  # published timed length (start to finish), checked
    # line start (where the road begins, before the start line), junctions, line end (after the stop)
    waypoints: list[Waypoint] = Field(min_length=2)
    surface: Surface  # surface at the line start
    surfaces: list[SurfaceChange] = []  # surface changes along the route, "from here on"


class Timing(_Strict):
    """Timing points (ACR RaceSector0..3 and the stop zone). Missing ones default as in docs/stage-format.md."""

    start: Point | None = None  # start line; the road before it is the run-up
    splits: list[Point] = []  # none (1/3 and 2/3 of the stage) or two
    finish: Point | None = None  # flying finish
    stop: Point | None = None  # stop control: the stop zone

    @field_validator("splits")
    @classmethod
    def _two_splits(cls, v):
        if len(v) not in (0, 2):
            raise ValueError(f"give no splits or two, not {len(v)} (ACR has three sectors)")
        return v


class ManualStretch(_Strict):
    """A stretch of the centre line drawn by hand (the app's step 2), for roads the automatic search cannot find
    (tight hairpins, road under trees): points [lon, lat] in driving order, joined by a smooth curve. The build uses
    this shape as it is; heights, width and crossfall still come from the terrain."""

    points: list[tuple[float, float]] = Field(min_length=2)
    note: str = ""

    @field_validator("points")
    @classmethod
    def _lon_lat(cls, v):
        for lon, lat in v:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError(f"[{lon}, {lat}] is not [lon, lat]")
        return v


class CentrelineConfig(_Strict):
    manual: list[ManualStretch] = []


class PacenoteEdit(_Strict):
    """A change to the co-driver's call of the corner at a point (the app's step 3): its grade, its direction, don't
    cut, or no call at all. The point ([lon, lat], on the corner) finds the corner again after a new build."""

    at: tuple[float, float]
    severity: str | None = None  # a grade of core/pacenote_words.GRADES ("1".."6", "kink", "hairpin", "kinks", ...)
    direction: Literal["left", "right"] | None = None
    cut: Literal["dont_cut", "cut", "small_cut", "big_cut", "cut_in"] | None = None
    plus_minus: Literal["plus", "minus"] | None = None
    length: str | None = None  # the corner's length: core/pacenote_words.LENGTHS ("long")
    change: str | None = None  # how it changes: CHANGES ("tightens", "tighten2_late")
    # how the next corner follows this one: in the same call with "into" / "and", or a call of its own ("none");
    # not set: by the distance between them (export/pacenotes.py)
    link_next: Literal["into", "and", "none"] | None = None
    extras: list[str] = []  # more of the co-driver's words after the corner, in order (core/pacenote_words.py)
    delete: bool = False
    # a call where the detection found no corner: a corner (severity, and direction when the grade has a side), or
    # words alone with no corner (no severity, extras: "caution, jump", "keep middle", "over crest")
    add: bool = False

    @model_validator(mode="before")
    @classmethod
    def _earlier_forms(cls, v):
        """Edits written before: dont_cut = true, and cut words among the extras, become the cut; words dropped from
        the lists go."""
        if not isinstance(v, dict):
            return v
        from .pacenote_words import CHANGE_WORDS, DROPPED_WORDS, LENGTH_WORDS, MOVED_WORDS

        v = dict(v)
        if v.pop("dont_cut", None) and not v.get("cut"):
            v["cut"] = "dont_cut"
        extras = []
        words = list(v.get("extras") or [])
        for w in words:
            if w in MOVED_WORDS:
                v.setdefault("cut", MOVED_WORDS[w])
            elif w in LENGTH_WORDS:
                v.setdefault("length", LENGTH_WORDS[w])
            elif w in CHANGE_WORDS:
                late = CHANGE_WORDS[w].startswith("tighten") and CHANGE_WORDS[w][-1].isdigit() and "Late" in words
                v.setdefault("change", CHANGE_WORDS[w] + ("_late" if late else ""))
            elif w == "Late" and any(x in CHANGE_WORDS for x in words if x.startswith("Tighten") and x[-1].isdigit()):
                continue  # went with "TightenN" into the change
            elif w not in DROPPED_WORDS:
                extras.append(w)
        if "extras" in v:
            v["extras"] = extras
        return v

    @field_validator("length", "change")
    @classmethod
    def _known_shape(cls, v, info):
        from .pacenote_words import CHANGES, LENGTHS

        known = LENGTHS if info.field_name == "length" else CHANGES
        if v is not None and v not in known:
            raise ValueError(f"not a corner {info.field_name}: {v!r} (one of {', '.join(known)})")
        return v

    @field_validator("severity")
    @classmethod
    def _known_grade(cls, v):
        from .pacenote_words import GRADES

        if v is not None and v not in GRADES:
            raise ValueError(f"not a grade: {v!r} (one of {', '.join(GRADES)})")
        return v

    @field_validator("extras")
    @classmethod
    def _known_words(cls, v):
        from .pacenote_words import ALL_WORDS

        unknown = [w for w in v if w not in ALL_WORDS]
        if unknown:
            raise ValueError(f"not words of the game's co-driver: {unknown} (see core/pacenote_words.py)")
        return v

    @model_validator(mode="after")
    def _added_is_whole(self) -> PacenoteEdit:
        from .pacenote_words import GRADES

        if self.add and self.severity is None and not self.extras:
            raise ValueError("an added call needs a corner (its severity) or words")
        if self.add and self.severity is not None and GRADES[self.severity][3] and self.direction is None:
            raise ValueError("an added corner needs its direction")
        return self

    @field_validator("at")
    @classmethod
    def _lon_lat(cls, v):
        lon, lat = v
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError(f"[{lon}, {lat}] is not [lon, lat]")
        return v


class PacenotesConfig(_Strict):
    edits: list[PacenoteEdit] = []


class SideRoad(_Strict):
    """A side road at a junction, from the route file's sideRoads folder: points [lon, lat] from the junction to
    where the road is taped off (either way round: the end nearer the route is the junction)."""

    name: str = ""
    surface: Surface | None = None  # its surface (the last word of its name in the route file); None: not given
    points: list[tuple[float, float]] = Field(min_length=2)

    @field_validator("points")
    @classmethod
    def _lon_lat(cls, v):
        for lon, lat in v:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError(f"[{lon}, {lat}] is not [lon, lat]")
        return v


class JunctionsConfig(_Strict):
    """The side roads at the route's junctions. from_file: the route file has a sideRoads folder for this stage, and
    side_roads are its lines (the build uses only these; OSM only suggests). Otherwise the build finds them in OSM."""

    from_file: bool = False
    side_roads: list[SideRoad] = []


class TerrainConfig(_Strict):
    # Working CRS in metres. None: the country's official CRS at the first waypoint (France: EPSG:2154), else the
    # terrain provider's, else UTM (core/crs.py).
    crs: str | None = Field(default=None, pattern=r"^EPSG:\d+$")
    resolution: float = Field(default=1.0, gt=0)  # base DTM cell size (m)
    margin: float = Field(default=1000.0, ge=0)  # m around the waypoints for the fetch area
    sources: dict[str, str] = {}  # pin a provider per data kind, e.g. {terrain = "ign_lidarhd"}


class PackageConfig(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9]+$")
    road_width: float = Field(default=6.0, gt=0)  # m; fallback when the width is not measured


class StageIrVariant(_Strict):
    name: str = Field(pattern=r"^[a-z0-9_]+$")
    id: str | None = Field(
        default=None, pattern=r"^[a-z0-9_]+$"
    )  # default: <stage_ir.id>_<name> ("full": <stage_ir.id>)
    from_m: float | None = Field(default=None, ge=0)
    to_m: float | None = Field(default=None, gt=0)
    fit_host: bool = False  # longest section that fits the host level (overrides from_m / to_m)


class StageIrConfig(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    surfaces: dict[str, str] = {}  # mesh material -> surface code overrides
    variants: list[StageIrVariant] = [StageIrVariant(name="full")]

    def variant_id(self, v: StageIrVariant) -> str:
        return v.id or (self.id if v.name == "full" else f"{self.id}_{v.name}")


class ExportConfig(_Strict):
    package: PackageConfig | None = None
    stage_ir: StageIrConfig | None = None


class StageConfig(_Strict):
    schema_: Literal["acrmg/stage"] = Field(alias="schema")
    version: Literal[1]
    location: LocationInfo
    stage: StageInfo
    event: Event = Event()
    source: Source = Source()
    route: RouteConfig
    timing: Timing = Timing()
    terrain: TerrainConfig = TerrainConfig()
    centreline: CentrelineConfig = CentrelineConfig()  # stretches of the LiDAR centre line drawn by hand
    junctions: JunctionsConfig = JunctionsConfig()  # side roads at the junctions (route file's sideRoads folder)
    pacenotes: PacenotesConfig = PacenotesConfig()  # the co-driver's calls changed by hand (the app's step 3)
    links: list[Link] = []  # reference pages, carried into the exports
    notes: str = ""  # free text about the real stage; never used for geometry
    export: ExportConfig = ExportConfig()

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _ids_unique(self) -> StageConfig:
        ir = self.export.stage_ir
        if ir:
            ids = [ir.variant_id(v) for v in ir.variants]
            if len(set(ids)) != len(ids):
                raise ValueError(f"duplicate stage_ir variant ids: {ids}")
        return self

    @field_validator("schema_", mode="before")
    @classmethod
    def _schema(cls, v):
        if v == OLD_SCHEMA:
            raise ValueError(
                f"{OLD_SCHEMA} is the deprecated stage format; convert it to {SCHEMA} version {VERSION}"
                " (docs/stage-format.md, 'From the deprecated format')"
            )
        return v

    @field_validator("version", mode="before")
    @classmethod
    def _version(cls, v):
        if v != VERSION:
            raise ValueError(f"stage file version {v} is not supported (expected {VERSION})")
        return v


@dataclass(frozen=True)
class Stage:
    name: str  # stage id = file name
    config: StageConfig
    area: Area
    path: Path

    # shortcuts used by the processing steps
    @property
    def title(self) -> str:
        return self.config.stage.title

    @property
    def roads(self) -> list[str]:
        return self.config.route.roads

    @property
    def length_km(self) -> float | None:
        return self.config.route.length_km

    @property
    def waypoints(self) -> list[Waypoint]:
        return self.config.route.waypoints

    @property
    def location_id(self) -> str:
        return self.config.location.id

    def surface_at(self, s_m, cl_xy, s_cl):
        """Surface (ACR material name) per distance s_m along a centreline (cl_xy: projected x, y per vertex;
        s_cl: metres along it): route.surface, then each route.surfaces change from where it lies on the line."""
        import numpy as np

        from .placement import place_points

        s_m = np.asarray(s_m, dtype=np.float64)
        out = np.full(s_m.shape, self.config.route.surface, dtype=object)
        marks = self.config.route.surfaces
        at = place_points(self, [(m.lon, m.lat) for m in marks], cl_xy, s_cl, what="route.surfaces")
        for a, m in sorted(zip(at, marks), key=lambda x: x[0]):
            out[s_m >= a] = m.surface
        return out

    def surface_runs(self, s0: float, s1: float, cl_xy, s_cl, step: float = 1.0) -> list[dict]:
        """Contiguous runs [{from_m, to_m, surface}] between s0 and s1 (m along the centreline)."""
        import numpy as np

        t = np.arange(s0, s1, step)
        lab = self.surface_at(t, cl_xy, s_cl)
        runs, a = [], 0
        for i in range(1, len(t) + 1):
            if i == len(t) or lab[i] != lab[a]:
                runs.append(
                    {"from_m": float(t[a]), "to_m": float(t[i]) if i < len(t) else float(s1), "surface": str(lab[a])}
                )
                a = i
        return runs

    def menu_surface(self, runs: list[dict]) -> dict:
        """ACR menu surface from surface runs: category (location.surface or the longest) and the mix in %."""
        total: dict[str, float] = {}
        for r in runs:
            c = CATEGORY[r["surface"]]
            total[c] = total.get(c, 0.0) + r["to_m"] - r["from_m"]
        length = sum(total.values()) or 1.0
        mix = {c: round(100 * m / length) for c, m in sorted(total.items(), key=lambda x: -x[1])}
        category = self.config.location.surface or (next(iter(mix)) if mix else "Gravel")
        return {"category": category, "mix_pct": mix}


def _is_stage_file(p: Path) -> bool:
    return p.suffix == ".toml" and not p.name.startswith("_") and p.name != LOCATION_FILE and "." not in p.stem


def stage_id_of(path: Path) -> str:
    """The stage id of a stage file: "<location folder>_<file name>"."""
    return f"{path.parent.name}_{path.stem}"


def stage_files() -> dict[str, Path]:
    """Every stage file under locations/, by stage id. Two files with one id (a_b/c.toml, a/b_c.toml) are an error."""
    out: dict[str, Path] = {}
    if not LOCATIONS_DIR.is_dir():
        return out
    for d in sorted(p for p in LOCATIONS_DIR.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        for f in sorted(p for p in d.iterdir() if p.is_file() and _is_stage_file(p)):
            sid = stage_id_of(f)
            if sid in out:
                raise StageError(f"two stage files have the id {sid!r}: {out[sid]} and {f}")
            out[sid] = f
    return out


def stage_path(name: str) -> Path | None:
    """Path of a stage file for an id or path, or None if there is no such stage."""
    p = Path(name)
    if p.suffix:
        return p if p.is_file() and _is_stage_file(p) else None
    return stage_files().get(name)


def stage_exists(stage_id: str) -> bool:
    return stage_path(stage_id) is not None


def stage_file_for(stage_id: str, location_id: str | None = None) -> Path:
    """Where a stage's file is, or goes when it is new: locations/<location>/<rest of the id>.toml. The location is
    `location_id`, else the longest location folder the id starts with ("<location>_")."""
    found = stage_path(stage_id)
    if found is not None:
        return found
    if not STAGE_ID.match(stage_id):
        raise StageError(f"stage id {stage_id!r} must match {STAGE_ID.pattern}")
    if location_id is None:
        folders = [p.name for p in LOCATIONS_DIR.iterdir() if p.is_dir()] if LOCATIONS_DIR.is_dir() else []
        prefixes = sorted((n for n in folders if stage_id.startswith(n + "_")), key=len, reverse=True)
        if not prefixes:
            raise StageError(
                f"stage id {stage_id!r}: no location for it in {LOCATIONS_DIR} (a stage id is <location>_<stage>; "
                "make the location folder or give the location)"
            )
        location_id = prefixes[0]
    rest = stage_id[len(location_id) + 1 :]
    if not stage_id.startswith(location_id + "_") or not rest:
        raise StageError(f"stage id {stage_id!r} must be <location>_<stage> for the location {location_id!r}")
    return LOCATIONS_DIR / location_id / f"{rest}.toml"


def location_file(folder: Path) -> Path:
    return folder / LOCATION_FILE


def read_location(folder: Path) -> dict | None:
    """The [location] of a location folder's location.toml, or None without that file."""
    path = location_file(folder)
    if not path.is_file():
        return None
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise StageError(f"{path}: TOML syntax: {e}") from None
    loc = raw.get("location")
    if not isinstance(loc, dict):
        raise StageError(f"{path}: needs a [location] table (id, name, country)")
    return loc


def _q(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def author_text(author: dict | None) -> str:
    """location.toml's [author] for {name, email, url} (email, url optional); "" without a name."""
    if not (author or {}).get("name"):
        return ""
    out = "# Who made the location's routes (the route file's author): a name or nickname, an email and a website.\n"
    out += "[author]\n" + f"name = {_q(author['name'])}\n"
    for key in ("email", "url"):
        if author.get(key):
            out += f"{key} = {_q(author[key])}\n"
    return out


def read_location_author(folder: Path) -> dict:
    """The [author] of a location folder's location.toml: {name, email?, url?}, or {}."""
    path = location_file(folder)
    if not path.is_file():
        return {}
    a = tomllib.loads(path.read_text(encoding="utf-8")).get("author") or {}
    return {k: str(a[k]) for k in ("name", "email", "url") if a.get(k)}


def set_location_author(folder: Path, author: dict | None) -> bool:
    """location.toml's [author] set to `author` (removed without a name); True when the file changed."""
    from ..process.route_import import replace_blocks

    path = location_file(folder)
    if not path.is_file() or read_location_author(folder) == {k: v for k, v in (author or {}).items() if v}:
        return False
    text = replace_blocks(path.read_text(encoding="utf-8"), {"author": author_text(author)}).rstrip("\n") + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def location_text(location: dict, author: dict | None = None) -> str:
    """A new location.toml: the [location] keys given, the rest as TODOs; [author] when given."""

    def q(key: str) -> str:
        return _q(location.get(key) or "TODO")

    return (
        "# A location (ACR DT_TracksLocations): the menu entry its stages are listed under. Every other .toml in this\n"
        "# folder is one of its stages; logo.png and tile.png here are its menu images (docs/menu-images.md).\n\n"
        'schema = "acrmg/location"\nversion = 1\n\n'
        "[location]\n"
        f'id = {q("id")}  # lowercase id, e.g. "lozere"\n'
        f'name = {q("name")}  # menu name, e.g. "Lozère"\n'
        f'country = {q("country")}  # ISO 3166-1 alpha-2, e.g. "FR"\n'
        '# surface = "Gravel"  # menu category: Gravel, Tarmac or Snow (default: the longer one along each stage)\n'
    ) + ("\n" + author_text(author) if author_text(author) else "")


def write_location(folder: Path, location: dict, author: dict | None = None) -> Path | None:
    """A location.toml for a folder that has none yet; an existing one is kept as it is. Returns the new file."""
    path = location_file(folder)
    if path.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(location_text(location, author), encoding="utf-8", newline="\n")
    return path


def _follow_stage_id(f: Path, old_id: str, new_id: str) -> list[str]:
    """After a stage's id changed (its file `f` already where it now is): a Stage IR id that was the stage id becomes
    the new one (its folders in out/<location>/stage_ir/ renamed), the stage id in its pacenote files too, and its
    data folder moves (data/<old id>/ to data/<new id>/, nothing fetched again). Returns what moved."""
    import json

    from ..process.route_import import set_keys
    from .area import DATA_DIR, OUT_DIR

    done = []
    text = f.read_text(encoding="utf-8")
    ir = tomllib.loads(text).get("export", {}).get("stage_ir", {}).get("id")
    if ir == old_id:  # the Stage IR id followed the stage id: it still does (a new stage in the game)
        f.write_text(set_keys(text, "export.stage_ir", {"id": new_id}), encoding="utf-8", newline="\n")
        irs = OUT_DIR / f.parent.name / "stage_ir"
        for d in sorted(irs.glob(f"{old_id}*")) if irs.is_dir() else []:  # the IR and its variants
            if d.is_dir() and (d.name == old_id or d.name.startswith(old_id + "_")):
                d.rename(irs / (new_id + d.name[len(old_id) :]))
    for pn in sorted(f.parent.glob(f"{f.stem}.pacenotes*.json")):
        if json.loads(pn.read_text(encoding="utf-8")).get("stage") == old_id:
            text = pn.read_text(encoding="utf-8").replace(f'"stage": "{old_id}"', f'"stage": "{new_id}"')
            pn.write_text(text, encoding="utf-8", newline="\n")
    if (DATA_DIR / old_id).is_dir():
        (DATA_DIR / old_id).rename(DATA_DIR / new_id)
        done.append(f"data/{old_id} -> data/{new_id}")
    return done + [f"{old_id} -> {new_id}"]


def move_stage(old_id: str, new_id: str) -> list[str]:
    """Rename a stage within its location (its code changed: SS1 to SS4): <stage>.toml and the files that belong to it
    (<stage>.pacenotes*.json, <stage>.art.png) take the new name, and its Stage IR id, pacenote files and data follow
    (_follow_stage_id). Nothing moves when the new stage file or its data folder is there already."""
    from .area import DATA_DIR

    src = stage_path(old_id)
    if src is None:
        raise StageError(f"no stage file for {old_id}")
    loc = src.parent.name
    if not new_id.startswith(loc + "_") or len(new_id) == len(loc) + 1:
        raise StageError(f"{new_id!r} is not a stage of the location {loc!r}")
    dst = src.with_name(f"{new_id[len(loc) + 1 :]}.toml")
    if dst.exists() or (DATA_DIR / new_id).exists():
        raise StageError(f"{dst.name} or data/{new_id} is there already: the stage {old_id!r} cannot become {new_id!r}")
    side = [x for x in src.parent.iterdir() if x.is_file() and x.name.startswith(src.stem + ".") and x != src]
    src.rename(dst)
    for x in side:
        x.rename(x.with_name(dst.stem + x.name[len(src.stem) :]))
    return [f"{src.name} -> {dst.name}"] + _follow_stage_id(dst, old_id, new_id)


def move_location(old: str, new: str, name: str | None = None) -> list[str]:
    """Rename a location: locations/<old>/ becomes locations/<new>/, and with it every stage id (<old>_<stage> to
    <new>_<stage>), the stages' data folders (data/<id>/, so nothing is fetched again), a Stage IR id that was the stage
    id, the stage id written in the pacenote files, the app's saved route file (<old>.acrmg.kml) and location.toml's
    id (and name), and its results in out/<old>/ (a Stage IR folder named after a Stage IR id that changes is renamed
    with it). Nothing moves when the new folder, out/<new>/, or a data folder of a new stage id, is there already.
    Returns what moved, one line each."""
    from ..process.route_import import set_keys
    from .area import DATA_DIR, OUT_DIR

    src, dst = LOCATIONS_DIR / old, LOCATIONS_DIR / new
    if not src.is_dir():
        raise StageError(f"no location folder {src}")
    if dst.exists() or (OUT_DIR / new).exists():
        raise StageError(f"{dst} or {OUT_DIR / new} is there already: the location {old!r} cannot become {new!r}")
    stages = sorted(p.stem for p in src.iterdir() if p.is_file() and _is_stage_file(p))
    taken = [f"{new}_{s}" for s in stages if (DATA_DIR / f"{new}_{s}").exists()]
    if taken:
        raise StageError(f"data folders are there already for {', '.join(taken)}: move or remove them first")
    src.rename(dst)
    done = [f"{src} -> {dst}"]
    if (OUT_DIR / old).is_dir():
        (OUT_DIR / old).rename(OUT_DIR / new)
        done.append(f"out/{old} -> out/{new}")
    loc = location_file(dst)
    if loc.is_file():
        keys = {"id": new, **({"name": name} if name else {})}
        loc.write_text(set_keys(loc.read_text(encoding="utf-8"), "location", keys), encoding="utf-8", newline="\n")
    for s in stages:
        done += _follow_stage_id(dst / f"{s}.toml", f"{old}_{s}", f"{new}_{s}")
    for ext in (".acrmg.kml", ".acrmg.kmz"):
        if (dst / f"{old}{ext}").is_file():
            (dst / f"{old}{ext}").rename(dst / f"{new}{ext}")
    return done


def ir_dir(stage: Stage, ir_id: str) -> Path:
    """Where a Stage IR goes: out/<location>/stage_ir/<IR id>/ (the stage file's location folder)."""
    from . import area

    return area.OUT_DIR / stage.path.parent.name / "stage_ir" / ir_id


PACENOTE_VERSION = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # a named version: letters, digits, "_" and "-"


def _beside(stage_id: str, suffix: str) -> Path:
    f = stage_file_for(stage_id)
    return f.with_name(f"{f.stem}{suffix}")


def pacenotes_path(stage_id: str, name: str | None = None) -> Path:
    """The stage's pacenote edits, beside its stage file: <stage>.pacenotes.json, the ones in use (the app's step
    3 writes it), or a named version kept aside, <stage>.pacenotes.<name>.json."""
    if name is None:
        return _beside(stage_id, ".pacenotes.json")
    if not PACENOTE_VERSION.match(name):
        raise StageError(f"pacenote version name {name!r}: letters, digits, _ and - only (40 at most)")
    return _beside(stage_id, f".pacenotes.{name}.json")


def pacenotes_draft_path(stage_id: str) -> Path:
    """The pacenote edits not saved yet (the app's step 3 writes each change here; Save turns them into a named
    version and the ones in use): <stage>.pacenotes.~draft.json. The build does not read it."""
    return _beside(stage_id, ".pacenotes.~draft.json")


def read_pacenotes_file(path: Path) -> dict | None:
    """A pacenotes file (schema acrmg/pacenotes) as a dict, or None without that file."""
    import json

    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != "acrmg/pacenotes":
        raise StageError(f"{path}: not a pacenotes file (schema acrmg/pacenotes)")
    return data


def read_pacenote_edits(stage_id: str, name: str | None = None) -> list[dict] | None:
    """The edits of the stage's <stage>.pacenotes[.<name>].json, or None without that file."""
    data = read_pacenotes_file(pacenotes_path(stage_id, name))
    return None if data is None else data.get("edits", [])


def list_stages() -> list[str]:
    return sorted(stage_files())


class StageError(ValueError):
    pass


def parse_stage(text: str, source: str = "<string>", location: dict | None = None) -> StageConfig:
    """Parse and validate stage TOML text. `location`: the [location] of its folder's location.toml, which the stage
    takes (a stage file of its own [location] must agree with it). Raises StageError with readable messages."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise StageError(f"{source}: TOML syntax: {e}") from None
    if location is not None:
        own = raw.get("location")
        if own is not None and own != location:
            raise StageError(f"{source}: its [location] differs from the location's {LOCATION_FILE}; keep one")
        raw["location"] = location
    todo = [k for k, v in _walk(raw) if isinstance(v, str) and "TODO" in v]
    if todo:
        raise StageError(f"{source}: fill in the TODO values: {', '.join(todo)}")
    try:
        return StageConfig.model_validate(raw)
    except ValidationError as e:
        lines = [f"{source}: {len(e.errors())} problem(s)"]
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            lines.append(f"  {loc}: {err['msg']}")
        raise StageError("\n".join(lines)) from None


def _walk(d, prefix=""):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _walk(v, f"{prefix}{k}.")
    elif isinstance(d, list):
        for i, v in enumerate(d):
            yield from _walk(v, f"{prefix}{i}.")
    else:
        yield prefix.rstrip("."), d


def parse_stage_file(text: str, path: Path) -> StageConfig:
    """parse_stage for the text of the stage file at `path`, with its location's location.toml."""
    return parse_stage(text, str(path), read_location(path.parent))


def load_stage(name: str) -> Stage:
    path = stage_path(name)
    if path is None:
        raise FileNotFoundError(f"no stage {name!r} in {LOCATIONS_DIR}")
    sid = stage_id_of(path)
    if not STAGE_ID.match(sid):
        raise StageError(f"stage id {sid!r} must match {STAGE_ID.pattern}")
    cfg = parse_stage_file(path.read_text(encoding="utf-8"), path)
    side_path = path.with_name(f"{path.stem}.pacenotes.json")
    side = read_pacenotes_file(side_path)  # the pacenote edits beside the stage file take the place of its own
    if side is not None:
        try:
            cfg = cfg.model_copy(update={"pacenotes": PacenotesConfig.model_validate({"edits": side.get("edits", [])})})
        except ValidationError as e:
            raise StageError(f"{side_path}: {e}") from None
    t = cfg.terrain
    if t.crs is None:
        from .crs import stage_crs

        w0 = cfg.route.waypoints[0]
        t = t.model_copy(update={"crs": stage_crs(w0.lon, w0.lat, cfg.location.country)})
    # Envelope in the projected CRS (metres), expanded by the margin, then back to WGS84.
    fwd = Transformer.from_crs("EPSG:4326", t.crs, always_xy=True)
    inv = Transformer.from_crs(t.crs, "EPSG:4326", always_xy=True)
    xs, ys = zip(*(fwd.transform(w.lon, w.lat) for w in cfg.route.waypoints))
    x0, y0, x1, y1 = min(xs) - t.margin, min(ys) - t.margin, max(xs) + t.margin, max(ys) + t.margin
    lons, lats = zip(*(inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
    area = Area(
        name=sid,
        title=cfg.stage.title,
        west=min(lons),
        south=min(lats),
        east=max(lons),
        north=max(lats),
        crs=t.crs,
        resolution=t.resolution,
        sources=dict(t.sources),
    )
    return Stage(name=sid, config=cfg, area=area, path=path)


def new_stage(stage_id: str, location_id: str | None = None) -> Path:
    """Create locations/<location>/<stage>.toml from the template (and the location's location.toml, with TODOs,
    when the folder has none)."""
    if stage_path(stage_id) is not None:
        raise FileExistsError(stage_path(stage_id))
    out = stage_file_for(stage_id, location_id)
    write_location(out.parent, {"id": out.parent.name})
    text = TEMPLATE.read_text(encoding="utf-8").replace("{{stage_id}}", stage_id)
    out.write_text(text, encoding="utf-8", newline="\n")
    return out
