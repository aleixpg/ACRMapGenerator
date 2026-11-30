"""Stage definitions: stages/<id>.toml, schema "acrmg/stage" version 1 (docs/stage-format.md).

A stage is a route (waypoints along named roads, from where the road begins to where it ends), timing points and
surface changes on it, the menu location, and export settings. The names follow ACR's tables (location, stage,
three sectors, stop zone; surfaces named as ACR's physical materials). The file name is the stage id.
Start a new one with `acr-map-generator new <id>` (copies stages/_template.toml) and check it with
`acr-map-generator validate <id>`. The models below are the single source of truth for the format; the same
models can back a web API later.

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

STAGES_DIR = PROJECT_ROOT / "stages"
TEMPLATE = STAGES_DIR / "_template.toml"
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
    crs: str = Field(default="EPSG:2154", pattern=r"^EPSG:\d+$")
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


def stage_path(name: str) -> Path | None:
    """Path of a stage file for an id or path, or None if there is no such stage."""
    p = Path(name)
    if not p.suffix:
        p = STAGES_DIR / f"{name}.toml"
    return p if p.exists() and p.parent.name == "stages" and not p.name.startswith("_") else None


PACENOTE_VERSION = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # a named version: letters, digits, "_" and "-"


def pacenotes_path(stage_id: str, name: str | None = None) -> Path:
    """The stage's pace-note edits, beside its stage file: stages/<id>.pacenotes.json, the ones in use (the app's step
    3 writes it), or a named version kept aside, stages/<id>.pacenotes.<name>.json."""
    if name is None:
        return STAGES_DIR / f"{stage_id}.pacenotes.json"
    if not PACENOTE_VERSION.match(name):
        raise StageError(f"pace-note version name {name!r}: letters, digits, _ and - only (40 at most)")
    return STAGES_DIR / f"{stage_id}.pacenotes.{name}.json"


def pacenotes_draft_path(stage_id: str) -> Path:
    """The pace-note edits not saved yet (the app's step 3 writes each change here; Save turns them into a named
    version and the ones in use): stages/<id>.pacenotes.~draft.json. The build does not read it."""
    return STAGES_DIR / f"{stage_id}.pacenotes.~draft.json"


def read_pacenotes_file(path: Path) -> dict | None:
    """A pace-notes file (schema acrmg/pacenotes) as a dict, or None without that file."""
    import json

    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != "acrmg/pacenotes":
        raise StageError(f"{path}: not a pace-notes file (schema acrmg/pacenotes)")
    return data


def read_pacenote_edits(stage_id: str, name: str | None = None) -> list[dict] | None:
    """The edits of stages/<id>.pacenotes[.<name>].json, or None without that file."""
    data = read_pacenotes_file(pacenotes_path(stage_id, name))
    return None if data is None else data.get("edits", [])


def list_stages() -> list[str]:
    return sorted(p.stem for p in STAGES_DIR.glob("*.toml") if not p.name.startswith("_"))


class StageError(ValueError):
    pass


def parse_stage(text: str, source: str = "<string>") -> StageConfig:
    """Parse and validate stage TOML text. Raises StageError with readable messages."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise StageError(f"{source}: TOML syntax: {e}") from None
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


def load_stage(name: str) -> Stage:
    path = stage_path(name)
    if path is None:
        raise FileNotFoundError(f"no stage {name!r} in {STAGES_DIR}")
    if not STAGE_ID.match(path.stem):
        raise StageError(f"stage id {path.stem!r} must match {STAGE_ID.pattern}")
    cfg = parse_stage(path.read_text(encoding="utf-8"), str(path))
    side = read_pacenote_edits(path.stem)  # the pace-note edits beside the stage file take the place of its own
    if side is not None:
        try:
            cfg = cfg.model_copy(update={"pacenotes": PacenotesConfig.model_validate({"edits": side})})
        except ValidationError as e:
            raise StageError(f"{pacenotes_path(path.stem)}: {e}") from None
    t = cfg.terrain
    # Envelope in the projected CRS (metres), expanded by the margin, then back to WGS84.
    fwd = Transformer.from_crs("EPSG:4326", t.crs, always_xy=True)
    inv = Transformer.from_crs(t.crs, "EPSG:4326", always_xy=True)
    xs, ys = zip(*(fwd.transform(w.lon, w.lat) for w in cfg.route.waypoints))
    x0, y0, x1, y1 = min(xs) - t.margin, min(ys) - t.margin, max(xs) + t.margin, max(ys) + t.margin
    lons, lats = zip(*(inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
    area = Area(
        name=path.stem,
        title=cfg.stage.title,
        west=min(lons),
        south=min(lats),
        east=max(lons),
        north=max(lats),
        crs=t.crs,
        resolution=t.resolution,
        sources=dict(t.sources),
    )
    return Stage(name=path.stem, config=cfg, area=area, path=path)


def new_stage(stage_id: str) -> Path:
    """Create stages/<stage_id>.toml from the template."""
    if not STAGE_ID.match(stage_id):
        raise StageError(f"stage id {stage_id!r} must match {STAGE_ID.pattern}")
    out = STAGES_DIR / f"{stage_id}.toml"
    if out.exists():
        raise FileExistsError(out)
    text = TEMPLATE.read_text(encoding="utf-8").replace("{{stage_id}}", stage_id)
    out.write_text(text, encoding="utf-8")
    return out
