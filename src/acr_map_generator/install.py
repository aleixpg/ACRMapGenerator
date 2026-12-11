"""Install (the app's step 7): build the ACR mod from the stages' Stage IRs with the bundled builder (builder/, ACR
Extra Stages) and install it into the game, next to the other stage mods. The builder's own scripts do the work, run
with PowerShell 7, as README.md "Building into ACR" does by hand:

1. scripts/gen-ir-spec.ps1: the stage's spec from its Stage IR's stage.json, with the location row from the
   project's name (the template: by the stage's surface; the sky: the sun of the stage's own place, from its start;
   the weather: the game region of the project's [location] weather, else of its climate, weather.py).
   It is written to <work>/acr/install/pending/<id>.json first.
2. mods/additive/build.ps1 -SkipRegistry: the stage's container (<work>/acr/additive/dist/zz_acrmg_s_<id>_P.*) from
   that spec, which then goes to <work>/acr/specs-ir/<id>.json. So a spec in specs-ir is always the one its container
   was built from: a build that fails or is stopped leaves the stage's spec there as it was (or none).
3. scripts/install-ir-stages.ps1: one registry (the menu tables) for every spec in specs-ir with its container,
   stacked on the other stage mods, verified, then linked into the game's ~mods with the containers. The game must be
   closed.

Uninstall takes the stage's spec and container away and installs the rest again (none left: -Uninstall).

The builder's work folder (Settings, else ACRXS_WORK) is the user's to choose, with no default: it must be on the game's
drive (the builder hard-links the game's files) and outside the app's own folder, which is read only. It holds
retoc and acr-mappings (work/bin/bin), the usmap of the game's build (work/mappings) and the host level extracted from
the game (work/acr/legacy-vanilla); `requirements` checks them, and the app can make the last two (`fix_job`).
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from . import weather
from .core import paths
from .core.files import console_text, run_text
from .native_terrain_texturing import spec_matches, stage_value

PREFIX = "zz_acrmg"  # the containers' file prefix: only <PREFIX>_* files in ~mods are written or removed
CONTENT_ROOT = "AcrMg"  # the stages' packages: /Game/AcrMg/Stages/<id>/
BUILDER = paths.INSTALL_DIR / "builder"
GAME_EXES = ("acr.exe", "acr-win64-shipping.exe")  # Assetto Corsa Rally running: the install is refused
LEGACY_MARK = Path(
    "acr/legacy-vanilla/acr/Content/Environments/WalesS4HafrenSouth/DataAssets/DA_WalesS4HafrenSouthBakedData.uasset"
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI = re.compile(chr(27) + r"\[[0-9;?]*[A-Za-z]")  # PowerShell's colours in its output (ESC [ ... m)


# --- where things are ---


def game_dir() -> Path | None:
    """The Assetto Corsa Rally folder: the one chosen in Settings, else found (codriver.find_game)."""
    from .codriver import find_game

    return find_game()


WORK_NOT_CHOSEN = "the builder's work folder is not chosen: choose one on the game's drive in Settings"


def work_dir() -> Path | None:
    """The builder's work folder: the one chosen in Settings, else ACRXS_WORK; None until one is chosen. There is no
    default: it holds several GB and must be on the game's drive, and the app's own folder is read only (the next
    version replaces it)."""
    chosen = paths.load_settings().get("builder_work") or os.environ.get("ACRXS_WORK")
    return Path(chosen) if chosen else None


def in_app_folder(folder: Path) -> bool:
    return Path(folder).resolve().is_relative_to(paths.INSTALL_DIR.resolve())


def work_problem(work: Path | None, game: Path | None) -> str | None:
    """Why the builder cannot work in this folder, None when it can."""
    if work is None:
        return WORK_NOT_CHOSEN
    if in_app_folder(work):
        return f"{work} is in the app's own folder, which is read only: choose another one on the game's drive"
    if game is not None and not same_drive(work, game):
        return f"{work} is not on the game's drive ({game}): the builder hard-links the game's files"
    return None


def require_work() -> Path:
    """The chosen work folder, or what to do about it as an error."""
    work = work_dir()
    problem = work_problem(work, None)
    if problem:
        raise RuntimeError(problem)
    return work


def same_drive(a: Path, b: Path) -> bool:
    return Path(a).resolve().drive.lower() == Path(b).resolve().drive.lower()


def specs_dir(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "specs-ir"


def dist_dir(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "additive" / "dist"


def pending_dir(work: Path | None = None) -> Path:
    """Where a stage's new spec is written and built from; it goes to specs_dir once its container is built."""
    return (work or require_work()) / "acr" / "install" / "pending"


def state_path(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "install" / "state.json"


def container(acr: str, folder: Path) -> Path:
    """A stage's container (its .utoc; .ucas and .pak beside it)."""
    return folder / f"{PREFIX}_s_{acr.lower()}_P.utoc"


def mods_dir(game: Path) -> Path:
    return game / "acr" / "Content" / "Paks" / "~mods"


# --- names ---


def _pascal(text: str) -> str:
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", t) if w)


def acr_id(location_id: str, stage_id: str) -> str:
    """The stage's ACR row and package name: the location's and the stage's names in PascalCase, a stage named like a
    special stage in capitals ("perafort", "perafort_ss1" -> PerafortSS1). Letters and digits, starting with a letter."""
    rest = stage_id[len(location_id) + 1 :] if stage_id.startswith(location_id + "_") else stage_id
    tail = rest.upper() if re.fullmatch(r"[A-Za-z]{1,4}\d+", rest) else _pascal(rest)
    out = _pascal(location_id) + tail
    return out if out[:1].isalpha() else "Amg" + out


def menu_name(location: dict) -> str:
    """The location's name in the game's menu: up to the first comma, as gen-ir-spec.ps1 takes it."""
    return (location.get("name") or location.get("id") or "").split(",")[0].strip()


def spec_options(location: dict) -> dict:
    """The spec options for a project, from its location: the menu row from its name, its country (the legal time
    of the sky's sun, sky_time_zone) and the game region whose weather its stages draw from (weather.region: its
    [location] weather, else by its climate)."""
    return {
        "location_row": _pascal(menu_name(location)),
        "country": (location.get("country") or "").upper(),
        "weather": weather.region(location),
    }


# --- the sky: the sun of the stage's own place (the builder's gen-ir-spec.ps1 writes the spec's Sky) ---

SKY_DAY = 15  # the builder's sky date: 15 July 2025, 15 January south of the equator (gen-ir-spec.ps1)


@functools.lru_cache(maxsize=64)
def _ir_head(path: str, mtime: float) -> dict:
    """What install needs of a Stage IR's stage.json (read once per version of the file): its name, length, location,
    menu surface and start."""
    from .core.stage import CATEGORY

    d = json.loads(Path(path).read_text(encoding="utf-8"))
    loc = d.get("location") or {}
    gravel: dict[str, float] = {}  # metres of each gravel surface: the longest one picks the road's look (auto)
    kinds: dict[str, float] = {}  # metres of each surface kind (Tarmac, Gravel, Snow): one road look each
    # metres of each (kind, style) the stretches have: a Stage IR with a look per stretch (its segments' "style")
    styles: dict[tuple[str, str | None], float] = {}
    per_stretch = False
    for seg in d.get("surface_segments") or []:
        name = str(seg.get("surface") or "")
        metres = float(seg.get("to", 0)) - float(seg.get("from", 0))
        if name.startswith("Gravel"):
            gravel[name] = gravel.get(name, 0.0) + metres
        if CATEGORY.get(name):
            kinds[CATEGORY[name]] = kinds.get(CATEGORY[name], 0.0) + metres
            key = (CATEGORY[name], seg.get("style") or None)
            styles[key] = styles.get(key, 0.0) + metres
        per_stretch |= "style" in seg
    return {
        "gravel": max(gravel, key=gravel.get) if gravel else "",
        "styles": styles if per_stretch else None,
        "kinds": kinds,
        "name": d.get("name") or "",
        "length_m": d.get("length_m"),
        "location": loc.get("name") or "",
        "country": loc.get("country") or "",
        "surface": loc.get("surface") or "",
        "start_geo": (d.get("coordinates") or {}).get("start_geo"),
        # the road's narrowest width 30 m either side of the start line (export/stage_ir.py start_check)
        "start_width_m": ((d.get("validation") or {}).get("start_line") or {}).get("width_m"),
    }


def start_min_width() -> float:
    """The road's width the start needs (export/stage_ir.py START_MIN_WIDTH): Wales' stages average 4.5 m
    (DT_TracksVariants AverageRoadWidness), and a start narrower than that did not start in the game (#90)."""
    from .export.stage_ir import START_MIN_WIDTH  # numpy, scipy: only when asked

    return START_MIN_WIDTH


def ir_head(ir: Path) -> dict | None:
    """The Stage IR's name, length, location, menu surface and start; None when it cannot be read."""
    f = Path(ir) / "stage.json"
    try:
        return _ir_head(str(f), f.stat().st_mtime)
    except (OSError, ValueError):
        return None


# --- the road's look: config/visuals.toml [textured.<style>] (core.stage.ROAD_LOOKS) ---


def road_look(stage_id: str) -> dict[str, str]:
    """The stage file's [install] road_look: {surface kind: look} (core.stage.ROAD_LOOKS; a kind left out: auto)."""
    from .core.stage import load_stage

    return load_stage(stage_id).config.install.road_look


def set_road_look(stage_id: str, kind: str, look: str) -> None:
    """Keep the road's look for one surface kind (Tarmac, Gravel, Snow) in the stage file's [install] (auto: the kind
    goes), as 2 · Terrain writes it; the other kinds' stay."""
    from .core.stage import edit_stage_file, merge_looks, set_look, stage_file_for

    try:
        merge_looks({}, {kind: look})
    except Exception as e:  # noqa: BLE001 - a StageError: said as a ValueError, as before
        raise ValueError(f"road look: {e}") from None
    # through the app's one stage-file lock: Terrain writes the same file (its road look, the roadside, the scenery)
    edit_stage_file(stage_file_for(stage_id), lambda text: set_look(text, {"road_look": {kind: look}}))


def road_style(ir: Path, look: dict[str, str] | str | None = None) -> str | None:
    """The builder's road style for a stage (gen-ir-spec.ps1 -VisualStyle): the road's main look. A Stage IR with a
    look per stretch (its segments' "style"): the style most of the IR's surface (its menu category) is drawn with;
    the other stretches are drawn with their own (the builder reads them from the IR). An older one: the look chosen
    for its surface (look: {kind: look}, core.stage.ROAD_LOOKS). Without either, by its surface (a gravel stage mostly
    GravelFine: gravel_fine); None: by the menu surface (the builder's own: Monte Carlo's asphalt, Hafren's gravel)."""
    from .core.stage import ROAD_LOOKS, road_looks_of

    head = ir_head(ir) or {}
    surface = head.get("surface")
    if head.get("styles") is not None:
        mine = {st: m for (kind, st), m in head["styles"].items() if kind == surface}
        style = max(mine, key=mine.get) if mine else None
        if style:
            return style
    else:
        looks = road_looks_of(look) if not isinstance(look, dict) else look
        chosen = ROAD_LOOKS.get(looks.get(surface, "auto"), {}).get(surface)
        if chosen:
            return chosen[0]
    return "gravel_fine" if surface == "Gravel" and head.get("gravel") == "GravelFine" else None


def looks_used(ir: Path) -> list[dict]:
    """The looks a Stage IR's road is drawn with, most of the road first: [{kind, style, text, km}] (style None: the
    kind's own, text: what it looks like, core/surfaces.py ROAD_LOOKS); [] for an IR from before the looks per
    stretch."""
    from .core.surfaces import ROAD_AUTO, ROAD_LOOKS

    styles = (ir_head(ir) or {}).get("styles")
    if not styles:
        return []
    text = {by[k][0]: by[k][1] for by in ROAD_LOOKS.values() for k in by}
    out = [
        {
            "kind": kind,
            "style": st,
            "text": text.get(st, st) if st else f"{kind}: its own ({ROAD_AUTO[kind]})",
            "km": m / 1000,
        }
        for (kind, st), m in styles.items()
    ]
    return sorted(out, key=lambda x: -x["km"])


# a surface kind's road style when its look is auto and it is not the stage's main kind (the builder's own for a
# stage of that kind; snow: Hafren's gravel, as a snow stage gets)
AUTO_STYLE = {"Tarmac": "tarmac", "Gravel": "gravel_hard", "Snow": "gravel_hard"}


def road_styles(ir: Path, look: dict[str, str] | str | None = None) -> str | None:
    """The road's look per surface kind for a mixed road (gen-ir-spec.ps1 -VisualStyles, "Gravel=gravel_elatia"): each
    kind the Stage IR has besides its main one (its menu surface: those stretches keep road_style's), in the look chosen
    for it or the builder's own for that kind (Loutraki's gravel where the stretches are mostly GravelFine). None for a
    road of one kind: the whole road in road_style's look, as before. A Stage IR with a look per stretch: each kind's own
    look, for its stretches without one (the others are drawn with theirs)."""
    from .core.stage import ROAD_LOOKS, road_looks_of

    head = ir_head(ir) or {}
    if head.get("styles") is not None:
        looks = {}
    else:
        looks = road_looks_of(look) if not isinstance(look, dict) else look
    out = []
    for kind in sorted(head.get("kinds") or {}):
        if kind == head.get("surface"):
            continue
        style = ROAD_LOOKS.get(looks.get(kind, "auto"), {}).get(kind)
        if style:
            out.append(f"{kind}={style[0]}")
        elif kind == "Gravel" and head.get("gravel") == "GravelFine":
            out.append("Gravel=gravel_fine")
        else:
            out.append(f"{kind}={AUTO_STYLE[kind]}")
    return ",".join(out) or None


def start_geo(ir: Path) -> tuple[float, float] | None:
    """The Stage IR's start (lat, lon), None when it has none."""
    geo = (ir_head(ir) or {}).get("start_geo")
    try:
        return float(geo["lat"]), float(geo["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def _deg(text: str, width: int) -> float:
    """A zone.tab coordinate part: +DDMM[SS] (latitude, width 2) or +DDDMM[SS] (longitude, width 3)."""
    d = text[1:]
    v = int(d[:width]) + int(d[width : width + 2]) / 60 + int(d[width + 2 :] or 0) / 3600
    return -v if text[0] == "-" else v


@functools.cache
def _zones() -> list[tuple[str, float, float, str]]:
    """tzdata's zone.tab: (country, lat, lon, zone) of each zone's main place."""
    from importlib.resources import files

    out = []
    for line in (files("tzdata") / "zoneinfo" / "zone.tab").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            cc, coord, zone = line.split("\t")[:3]
            lat, lon = re.fullmatch(r"([+-]\d+)([+-]\d+)", coord).groups()
            out.append((cc, _deg(lat, 2), _deg(lon, 3), zone))
    return out


def sky_time_zone(lat: float, lon: float, country: str | None = None) -> float:
    """The UTC offset (hours) in force at a place on the sky's date, summer time included: the legal time of the
    nearest zone of its country (tzdata's zone.tab; any country's when it lists none), so the game's fixed 15:59 is
    four in the afternoon by the local clock."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    zones = _zones()
    mine = [z for z in zones if z[0] == (country or "").upper()] or zones
    k = math.cos(math.radians(lat))
    zone = min(mine, key=lambda z: (z[1] - lat) ** 2 + ((z[2] - lon) * k) ** 2)[3]
    return datetime(*sky_date(lat), 16, tzinfo=ZoneInfo(zone)).utcoffset().total_seconds() / 3600


def sky_date(lat: float) -> tuple[int, int, int]:
    """The sky's date (year, month, day): a summer day of the hemisphere."""
    return 2025, (7 if lat >= 0 else 1), SKY_DAY


def stage_sky(ir: Path, country: str | None = None) -> dict | None:
    """The sky the builder gives a stage, for the app to show: its start, the date and the UTC offset; None when the
    Stage IR has no start (the host's sky)."""
    geo = start_geo(ir)
    if geo is None:
        return None
    y, m, d = sky_date(geo[0])
    return {"lat": geo[0], "lon": geo[1], "date": f"{y}-{m:02d}-{d:02d}", "utc_offset": sky_time_zone(*geo, country)}


def ir_folder(stage_id: str) -> Path | None:
    """The stage's Stage IR (its first variant, the full stage unless the stage file says otherwise), None when not
    built yet."""
    from .builds import _ir_paths
    from .core.stage import load_stage, stage_exists

    if not stage_exists(stage_id):
        return None
    for p in _ir_paths(load_stage(stage_id)):
        if p.is_file():
            return p.parent
    return None


def spec_args(
    ir: Path,
    acr: str,
    options: dict,
    time_zone: float | None = None,
    style: str | None = None,
    out_dir: Path | None = None,
    styles: str | None = None,
    native: str | None = None,
) -> list[str]:
    """gen-ir-spec.ps1's arguments for a stage; time_zone: the legal time of its sky (sky_time_zone); style: its road
    look (road_style); out_dir: where the spec is written (specs_dir); styles: the other surface kinds' looks
    (road_styles); native: its ground in the game's own textures (native_terrain_texturing.stage_value)."""
    args = ["-Ir", str(ir), "-Id", acr, "-ContentRoot", CONTENT_ROOT, "-OutDir", str(out_dir or specs_dir())]
    if options.get("location_row"):
        args += ["-LocationRow", options["location_row"]]
    if time_zone is not None:
        args.append(f"-SkyTimeZone:{time_zone:g}")  # one argument: a negative value is not read as a parameter
    if style:
        args += ["-VisualStyle", style]
    if styles:
        args += ["-VisualStyles", styles]
    if native:
        args += ["-NativeGround", native]
    if options.get("weather"):
        args += ["-Weather", options["weather"]]
    return args


# --- what is there ---


def _run(args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return run_text(args, timeout=20, check=False, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def game_running() -> bool:
    r = _run(["tasklist", "/FO", "CSV", "/NH"])
    if r is None:
        return False
    names = {line.split('","')[0].strip('"').lower() for line in r.stdout.splitlines() if line}
    return any(n in names for n in GAME_EXES)


def usmap(game: Path | None, work: Path) -> tuple[Path | None, bool]:
    """The usmap of the installed game build in the work folder, and whether acr-mappings validated it."""
    tool = work / "bin" / "bin" / "acr-mappings.exe"
    if game is None or not tool.is_file():
        return None, False
    r = _run([str(tool), "path", "--unvalidated", "--game", str(game), "--cache-dir", str(work / "mappings")])
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None, False
    found = Path(r.stdout.strip().splitlines()[-1].strip())
    try:
        validated = bool(json.loads(found.with_suffix(".json").read_text(encoding="utf-8")).get("validated"))
    except (OSError, ValueError):
        validated = False
    return (found if found.is_file() else None), validated


def dotnet_sdk() -> str | None:
    """The newest .NET SDK 10 or later, None when there is none."""
    exe = shutil.which("dotnet")
    r = _run([exe, "--list-sdks"]) if exe else None
    if r is None:
        return None
    versions = [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]
    ok = [v for v in versions if v.split(".")[0].isdigit() and int(v.split(".")[0]) >= 10]
    return ok[-1] if ok else None


def requirements() -> list[dict]:
    """What the builder needs, each {key, ok, title, detail, fix?, command?}: `fix` names a job the app can run
    (fix_job), `command` is what to run by hand."""
    game, work = game_dir(), work_dir()
    out = []

    def add(key: str, ok: bool, title: str, detail: str = "", **more) -> None:
        out.append({"key": key, "ok": bool(ok), "title": title, "detail": detail, **more})

    add(
        "game",
        game is not None,
        "Assetto Corsa Rally",
        str(game) if game else "not found: choose its folder in Settings",
        settings=True,
    )
    pwsh = shutil.which("pwsh")
    add(
        "pwsh",
        pwsh is not None,
        "PowerShell 7",
        pwsh or "not found",
        command="winget install --id Microsoft.PowerShell --source winget",
    )
    sdk = dotnet_sdk()
    add(
        "dotnet",
        sdk is not None,
        ".NET SDK 10",
        sdk or "not found",
        command="winget install --id Microsoft.DotNet.SDK.10 --source winget",
    )
    problem = work_problem(work, game)
    add(
        "work",
        game is not None and problem is None,
        "Builder work folder on the game's drive",
        problem or str(work),
        settings=True,
    )
    if work is None or in_app_folder(work):  # the rest is in the work folder
        add("closed", not game_running(), "The game closed", "Assetto Corsa Rally is running" if game_running() else "")
        return out
    bin_dir = work / "bin"
    add(
        "retoc",
        (bin_dir / "bin" / "retoc.exe").is_file(),
        "retoc",
        str(bin_dir / "bin" / "retoc.exe"),
        command=f'cargo install --git https://github.com/trumank/retoc retoc_cli --root "{bin_dir}"',
    )
    add(
        "mappings_tool",
        (bin_dir / "bin" / "acr-mappings.exe").is_file(),
        "acr-mappings",
        str(bin_dir / "bin" / "acr-mappings.exe"),
        command=f'cargo install --path "{BUILDER / "tools" / "acr-mappings"}" --root "{bin_dir}" --locked',
    )
    found, validated = usmap(game, work)
    add(
        "usmap",
        found is not None,
        "Mappings (usmap) of the game's build",
        (f"{found}{'' if validated else ' (not validated)'}" if found else "none for this game build")
        + "; reading them starts the game and closes it",
        fix="mappings",
    )
    add(
        "legacy",
        (work / LEGACY_MARK).is_file(),
        "Host level extracted from the game",
        str(work / "acr" / "legacy-vanilla"),
        fix="extract",
    )
    add("closed", not game_running(), "The game closed", "Assetto Corsa Rally is running" if game_running() else "")
    return out


def ready(reqs: list[dict]) -> str | None:
    """None when everything needed to build and install is there, else what is missing (the first one)."""
    missing = [r for r in reqs if not r["ok"]]
    return f"{missing[0]['title']}: {missing[0]['detail']}" if missing else None


def read_state(work: Path | None = None) -> dict:
    if work is None and work_dir() is None:
        return {}  # nothing installed by the app on this PC yet
    p = state_path(work)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}
    except ValueError:
        return {}


def menu_location(location: dict, options: dict, rows: dict) -> dict:
    """The location the stages are listed under in the game's menu: its name (up to the first comma, as gen-ir-spec.ps1
    takes it), its row, its country and the surfaces of its stages (rows: stage_states')."""
    return {
        "name": menu_name(location),
        "row": options.get("location_row") or "",
        "country": options.get("country") or "",
        "surfaces": sorted({r["surface"] for r in rows.values() if r.get("surface")}),
        "weather": options.get("weather") or "",
    }


def stage_states(stages: list[tuple[str, str]], location_id: str, options: dict) -> dict:
    """Per stage (label, stage id): its ACR id, its Stage IR and whether it is installed:
    - "no_ir": no Stage IR yet (6 · Build makes it);
    - "none": not installed;
    - "installed": installed from the Stage IR as it is, with these options;
    - "outdated": installed, but the Stage IR was built again since, the project's name changed, its spec has no sky
      of its own place (installed before the sky followed the stage), or a new container was built and not installed
      (an install whose last step failed)."""
    work, game = work_dir(), game_dir()
    state = read_state(work) if work else {}
    ids = set(state.get("ids") or [])
    mods = mods_dir(game) if game else None
    out = {}
    for label, sid in stages:
        acr = acr_id(location_id, sid)
        try:
            ir = ir_folder(sid)
        except Exception as e:  # noqa: BLE001 - a stage file that does not load: shown, the others still are
            ir, error = None, str(e)
        else:
            error = None
        row: dict = {"acr_id": acr}
        if error:
            row["error"] = error
        head = ir_head(ir) if ir is not None else None
        if head:  # what the menu shows of it
            row["name"], row["surface"] = head["name"], head["surface"]
            if head["length_m"] is not None:
                row["length_km"] = round(head["length_m"] / 1000, 2)
            w = head.get("start_width_m")
            if w is not None and w < start_min_width():  # the game may not start it (#90)
                row["start_narrow_m"] = w
        look: dict[str, str] = {}
        if not error:
            try:
                look = road_look(sid)
            except Exception:  # noqa: BLE001 - no stage file: the default
                pass
        native = None  # the ground in the game's own textures ([native_ground]), when on
        if not error:
            try:
                native = stage_value(sid)
            except Exception:  # noqa: BLE001 - a stage file that does not load: as road_look
                pass
        style = road_style(ir, look) if ir is not None else None
        styles = road_styles(ir, look) if ir is not None else None
        # road_look: the look of the IR's surface (an IR from before the looks per stretch), road_looks: every kind's;
        # looks: the IR's stretches' (Install's column)
        row["road_look"], row["road_looks"], row["road_style"] = look.get(row.get("surface"), "auto"), look, style
        row["looks"] = looks_used(ir) if ir is not None else []
        sky = stage_sky(ir, options.get("country")) if ir is not None else None
        if sky:
            row["sky"] = sky
        if options.get("weather"):
            row["weather"] = options["weather"]
        installed = mods is not None and acr in ids and container(acr, mods).is_file()
        if installed:
            at = container(acr, mods).stat().st_mtime
            row["installed_at"] = at
            row["state"] = "installed"
            why = []
            if ir is not None and (ir / "stage.json").stat().st_mtime > at:
                why.append("the Stage IR was built again")
            spec = specs_dir(work) / f"{acr.lower()}.json"
            try:
                if spec.stat().st_mtime > at:  # its new container was built, then the install did not finish
                    why.append("built again, not installed yet")
                s = json.loads(spec.read_text(encoding="utf-8-sig"))
                if ir is not None and Path(s.get("IrDir", "")).resolve() != ir.resolve():
                    why.append("another Stage IR")
                loc = s.get("Location") or {}
                if options.get("location_row") and loc.get("Row") != options["location_row"]:
                    why.append("the location row changed")
                if (s.get("VisualStyle") or None) != style or (s.get("VisualStyles") or None) != styles:
                    why.append("the road's look changed")
                if not error and not spec_matches(s, native):
                    why.append("the ground's look changed")
                if options.get("weather") and (s.get("Weather") or weather.TEMPLATE) != options["weather"]:
                    why.append("the weather changed")
                if "Sky" not in s:  # a country's sky section or the host's: before the sky followed the stage
                    why.append("the sky now follows the stage's place")
                if "ServicePark" not in s:  # built before the service park stood at the start of the road
                    why.append("a service park now stands at the start")
            except (OSError, ValueError):
                why.append("its spec is gone")
            if why:
                row["state"], row["why"] = "outdated", why
        else:
            row["state"] = "none" if ir else "no_ir"
        out[label] = row
    return out


# --- running the builder ---


def environment(game: Path, work: Path, usmap_file: Path | None) -> dict:
    env = {
        **os.environ,
        "ACR_GAME_DIR": str(game),
        "ACRXS_WORK": str(work),
        "ACRXS_PREFIX": PREFIX,
        "ACRXS_CONTENT_ROOT": CONTENT_ROOT,
    }
    if usmap_file:
        env["ACR_USMAP"] = str(usmap_file)
    return env


def pwsh(script: str, *args: str) -> list[str]:
    return [
        "pwsh",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(BUILDER / script),
        *args,
    ]


def pwsh_call(script: str, *args: str, stages: list[Path] | None = None) -> list[str]:
    """The script run through -Command, for a list (-Stages a, b) that -File cannot pass: each value in single quotes."""

    def q(v: str) -> str:
        return "'" + str(v).replace("'", "''") + "'"

    line = "& " + q(BUILDER / script) + "".join(f" {a}" if a.startswith("-") else f" {q(a)}" for a in args)
    if stages is not None:
        line += " -Stages " + ", ".join(q(f) for f in stages)
    return ["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", line]


def installed_with(work: Path, log: Callable[[str], None]) -> list[Path]:
    """The specs to install: each one whose container is built. A spec without one (left from a build by hand, never
    built) is left out, said in the log."""
    out = []
    for f in sorted(specs_dir(work).glob("*.json")):
        key = f.stem.lower()
        if container(key, dist_dir(work)).is_file():
            out.append(f)
        else:
            log(f"  {f.name}: no container built for it ({dist_dir(work)}): left out of the install")
    return out


def lost_ir(work: Path, keep: set[str]) -> str | None:
    """Why the install step would fail, None when it would not: it builds the menu tables from every spec installed
    with its container, and one whose Stage IR is gone (its project moved or deleted) stops it. `keep`: the ACR ids
    (lowercase) whose spec is written again before then. Checked before the builds, which take minutes."""
    lost = []
    for f in installed_with(work, lambda line: None):
        if f.stem.lower() in keep:
            continue
        try:
            spec = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        ir = Path(spec.get("IrDir") or "")
        if not (ir / "stage.json").is_file():
            lost.append(f"{spec.get('Id') or f.stem} (its Stage IR was in {ir})")
    if not lost:
        return None
    return (
        "the install also takes the stages already installed, and the Stage IR of "
        + "; ".join(lost)
        + " is gone: install it again from its project where it is now, or uninstall it"
    )


def _decode(raw: bytes) -> str:
    """A line of the builder's output: UTF-8, else the console's code page; without colour codes."""
    return ANSI.sub("", console_text(raw))


class Cancelled(Exception):
    pass


class InstallJob:
    """Runs the builder's steps one after the other in a background thread: (stage, step name, command line or a
    Python callable; a callable that returns a command line has it run, made when the step starts). A failed step
    ends the job. Cancel stops the step running (the install step itself, once started, is let finish: it replaces
    the files in ~mods)."""

    def __init__(
        self,
        kind: str,
        steps: list[tuple[str | None, str, list[str] | Callable[[], None]]],
        *,
        env: dict,
        cwd: Path,
        log: Callable[[str], None] | None = None,
    ):
        self.kind = kind  # install, uninstall, check, mappings, extract
        self.plan = steps
        self.env = env
        self.cwd = cwd
        self.log = log or (lambda line: None)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.state = "waiting"  # running, done, failed, cancelled
        self.stage: str | None = None
        self.step: str | None = None
        self.steps: list[dict] = [{"stage": s, "step": n, "status": "waiting"} for s, n, _ in steps]
        self.error: str | None = None
        self.exit_code: int | None = None  # the last command's
        self.started = time.time()
        self.finished: float | None = None

    def start(self) -> InstallJob:
        self.state = "running"
        self._thread = threading.Thread(target=self._run, name="acrmg-install", daemon=True)
        self._thread.start()
        return self

    @property
    def running(self) -> bool:
        return self.state == "running"

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            proc, step = self._proc, self.step
        if proc and proc.poll() is None and step != "install":  # pwsh, and the dotnet / retoc it started
            if _run(["taskkill", "/T", "/F", "/PID", str(proc.pid)]) is None:  # no taskkill (CI on Linux)
                proc.kill()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "kind": self.kind,
                "state": self.state,
                "running": self.running,
                "cancelling": self.running and self._cancel.is_set(),
                "stage": self.stage,
                "step": self.step,
                "steps": [dict(s) for s in self.steps],
                "error": self.error,
                "exit_code": self.exit_code,
                "seconds": round((self.finished or time.time()) - self.started, 1),
            }

    def _command(self, args: list[str]) -> int:
        proc = subprocess.Popen(
            args,
            cwd=self.cwd,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
        with self._lock:
            self._proc = proc
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = _decode(raw).rstrip()
                if line.strip():
                    self.log(f"  {line}")
            return proc.wait()
        finally:
            proc.stdout.close()
            with self._lock:
                self._proc = None

    def _run(self) -> None:
        state = "done"
        try:
            for i, (stage, name, what) in enumerate(self.plan):
                if self._cancel.is_set():
                    raise Cancelled()
                with self._lock:
                    self.stage, self.step = stage, name
                    self.steps[i]["status"] = "running"
                self.log(f"{stage + ': ' if stage else ''}{name}")
                t0 = time.time()
                command = what() if callable(what) else what
                if command is None:
                    code = 0
                else:
                    code = self._command(command)
                    with self._lock:
                        self.exit_code = code
                if self._cancel.is_set() and code != 0:
                    raise Cancelled()
                ok = code == 0 or (self.kind == "check" and code == 3)  # -Check: 3 = out of date
                with self._lock:
                    self.steps[i]["status"] = "done" if ok else "failed"
                if not ok:
                    raise RuntimeError(f"{stage + ': ' if stage else ''}{name} failed (exit code {code})")
                self.log(f"{stage + ': ' if stage else ''}{name} done in {time.time() - t0:.0f} s")
        except Cancelled:
            state = "cancelled"
            self.log("stopped")
            with self._lock:
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "cancelled"
        except Exception as e:  # noqa: BLE001 - shown in the app
            state = "failed"
            with self._lock:
                self.error = str(e)
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "failed"
            self.log(f"FAILED: {e}")
        finally:
            with self._lock:
                self.state, self.step = state, None
                self.finished = time.time()


def _setup() -> tuple[Path, Path, Path | None]:
    game, work = game_dir(), work_dir()
    if game is None:
        raise RuntimeError("Assetto Corsa Rally not found: choose its folder in Settings")
    problem = work_problem(work, game)
    if problem:
        raise RuntimeError(problem)
    found, _ = usmap(game, work)
    return game, work, found


def clash(stages: list[tuple[str, Path, str]], work: Path | None = None) -> str | None:
    """Why these stages (stage id, its Stage IR, its ACR id) cannot be installed as named, None when they can: a spec
    and a container are named by the ACR id in lowercase, so two stages whose ids differ only in case ("perafort_ss1":
    PerafortSS1, "perafort_ss_1": PerafortSs1) would take each other's place. Checked among these stages and against
    the specs there are, whose Stage IR is in another stage's folder (<project>/<stage>/stage_ir/<IR id>/) still
    there."""
    seen: dict[str, str] = {}
    for sid, ir, acr in stages:
        key = acr.lower()
        if key in seen:
            return f"{seen[key]} and {sid} get the same ACR id ({acr.lower()}): rename one of them"
        seen[key] = sid
        try:
            spec = json.loads((specs_dir(work) / f"{key}.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        other = Path(spec.get("IrDir") or ".").resolve().parent.parent
        if other.is_dir() and other != Path(ir).resolve().parent.parent:
            return (
                f"{sid}: its ACR id ({acr.lower()}) is taken by the stage in {other}: rename one, or uninstall that one"
            )
    return None


def keep_spec(spec: Path, work: Path, log: Callable[[str], None]) -> Callable[[], None]:
    """The step after a stage's build: its spec (in pending_dir) goes to specs_dir, in place of the one before."""

    def keep() -> None:
        specs_dir(work).mkdir(parents=True, exist_ok=True)
        os.replace(spec, specs_dir(work) / spec.name)
        log(f"  {spec.name}: in {specs_dir(work)}")

    return keep


def install_job(stages: list[tuple[str, Path, str]], options: dict, log: Callable[[str], None]) -> InstallJob:
    """Spec and container of each stage (stage id, its Stage IR, its ACR id), then the install of every spec there is.
    The spec is written to pending_dir and goes to specs_dir once its container is built (keep_spec). Raises when
    something it needs is missing."""
    missing = ready(requirements())
    if missing:
        raise RuntimeError(missing)
    game, work, found = _setup()
    taken = clash(stages, work)
    if taken:
        raise RuntimeError(taken)
    gone = lost_ir(work, {acr.lower() for _, _, acr in stages})
    if gone:
        raise RuntimeError(gone)
    steps: list = []
    for i, (sid, ir, acr) in enumerate(stages):
        sky = stage_sky(ir, options.get("country"))
        tz = sky["utc_offset"] if sky else None
        looks = road_look(sid)
        style = road_style(ir, looks)
        spec = pending_dir(work) / f"{acr.lower()}.json"
        args = spec_args(
            ir,
            acr,
            options,
            tz,
            style,
            out_dir=pending_dir(work),
            styles=road_styles(ir, looks),
            native=stage_value(sid),
        )
        steps.append((sid, "spec", pwsh("scripts/gen-ir-spec.ps1", *args)))
        build = ["-Stages", str(spec), "-Prefix", PREFIX, "-SkipRegistry"]
        if i:
            build.append("-SkipToolBuild")  # acr-ref and acr-additive: built by the first stage's
        steps.append((sid, "build", pwsh("mods/additive/build.ps1", *build)))
        steps.append((sid, "keep spec", keep_spec(spec, work, log)))

    def install_all() -> list[str]:  # when the builds are done: a stage installed for the first time has its spec now
        return pwsh_call("scripts/install-ir-stages.ps1", "-Prefix", PREFIX, stages=installed_with(work, log))

    steps.append((None, "install", install_all))
    return InstallJob("install", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def uninstall_job(acr_ids: list[str], log: Callable[[str], None]) -> InstallJob:
    """Take these stages out: their specs and containers go, then the other stages are installed again (none left:
    the registry goes too)."""
    if game_running():
        raise RuntimeError("Assetto Corsa Rally is running: close it first")
    game, work, found = _setup()
    drop = {a.lower() for a in acr_ids}
    gone = lost_ir(work, drop)
    if gone:
        raise RuntimeError(gone)

    def remove() -> None:
        for a in sorted(drop):
            for f in [specs_dir(work) / f"{a}.json", *dist_dir(work).glob(f"{PREFIX}_s_{a}_P.*")]:
                if f.is_file():
                    f.unlink()
                    log(f"  removed {f}")

    rest = [f for f in installed_with(work, log) if f.stem.lower() not in drop]
    steps = [
        (None, "remove", remove),
        (
            None,
            "install" if rest else "uninstall",
            pwsh_call("scripts/install-ir-stages.ps1", "-Prefix", PREFIX, stages=rest)
            if rest
            else pwsh("scripts/install-ir-stages.ps1", "-Prefix", PREFIX, "-Uninstall"),
        ),
    ]
    return InstallJob("uninstall", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def check_job(log: Callable[[str], None]) -> InstallJob:
    """install-ir-stages.ps1 -Check: whether the other stage mods the install stacked on changed since (exit code 3)."""
    if not read_state().get("ids"):
        raise RuntimeError("nothing installed from the app yet: nothing to check")
    game, work, found = _setup()
    steps = [(None, "check", pwsh("scripts/install-ir-stages.ps1", "-Prefix", PREFIX, "-Check"))]
    return InstallJob("check", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def fix_job(what: str, log: Callable[[str], None]) -> InstallJob:
    """A missing piece the app can make: "mappings" (acr-mappings dump: starts the game, reads its types, closes it)
    or "extract" (mods/stage/build.ps1 -ExtractOnly: the host level and texture templates from the game's paks)."""
    game, work, found = _setup()
    if what == "mappings":
        tool = work / "bin" / "bin" / "acr-mappings.exe"
        if game_running():
            raise RuntimeError("Assetto Corsa Rally is running: close it first (reading the mappings starts it)")
        args = [str(tool), "dump", "--game", str(game), "--cache-dir", str(work / "mappings")]
        steps = [(None, "mappings", args)]
    elif what == "extract":
        steps = [(None, "extract", pwsh("mods/stage/build.ps1", "-ExtractOnly"))]
    else:
        raise ValueError(f"nothing to do for {what!r}")
    return InstallJob(what, steps, env=environment(game, work, found), cwd=BUILDER, log=log)
