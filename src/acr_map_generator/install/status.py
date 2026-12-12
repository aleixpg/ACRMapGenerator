"""What is installed: per stage its ACR id, its Stage IR, and whether it is installed as it is now or out of date."""

from __future__ import annotations

import json
from pathlib import Path

from .. import native_terrain_texturing as ntt
from .. import weather
from . import folders, stage_spec


def state_problem(work: Path | None = None) -> str | None:
    """Why the install record (state.json) cannot be read, or None (read, or none yet). read_state then gives {} and
    every stage shows as not installed, and the install script stops on it: the Install step lists it as missing."""
    if work is None and folders.work_dir() is None:
        return None
    p = folders.state_path(work)
    if not p.is_file():
        return None
    try:
        json.loads(p.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as e:
        return f"{p} cannot be read ({e}): delete it, then install again (the app takes the stages as not installed)"
    return None


def read_state(work: Path | None = None) -> dict:
    if work is None and folders.work_dir() is None:
        return {}  # nothing installed by the app on this PC yet
    p = folders.state_path(work)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}
    except ValueError:
        return {}


def menu_location(location: dict, options: dict, rows: dict) -> dict:
    """The location the stages are listed under in the game's menu: its name (up to the first comma, as gen-ir-spec.ps1
    takes it), its row, its country and the surfaces of its stages (rows: stage_states')."""
    return {
        "name": stage_spec.menu_name(location),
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
    work, game = folders.work_dir(), folders.game_dir()
    state = read_state(work) if work else {}
    ids = set(state.get("ids") or [])
    mods = folders.mods_dir(game) if game else None
    out = {}
    for label, sid in stages:
        acr = stage_spec.acr_id(location_id, sid)
        try:
            ir = stage_spec.ir_folder(sid)
        except Exception as e:  # noqa: BLE001 - a stage file that does not load: shown, the others still are
            ir, error = None, str(e)
        else:
            error = None
        row: dict = {"acr_id": acr}
        if error:
            row["error"] = error
        head = stage_spec.ir_head(ir) if ir is not None else None
        if head:  # what the menu shows of it
            row["name"], row["surface"] = head["name"], head["surface"]
            if head["length_m"] is not None:
                row["length_km"] = round(head["length_m"] / 1000, 2)
            w = head.get("start_width_m")
            if w is not None and w < stage_spec.start_min_width():  # the game may not start it (#90)
                row["start_narrow_m"] = w
        look: dict[str, str] = {}
        if not error:
            try:
                look = stage_spec.road_look(sid)
            except Exception:  # noqa: BLE001 - no stage file: the default
                pass
        native = None  # the ground in the game's own textures ([native_ground]), when on
        if not error:
            try:
                native = ntt.stage_value(sid)
            except Exception:  # noqa: BLE001 - a stage file that does not load: as road_look
                pass
        style = stage_spec.road_style(ir, look) if ir is not None else None
        styles = stage_spec.road_styles(ir, look) if ir is not None else None
        # road_look: the look of the IR's surface (an IR from before the looks per stretch), road_looks: every kind's;
        # looks: the IR's stretches' (Install's column)
        row["road_look"], row["road_looks"], row["road_style"] = look.get(row.get("surface"), "auto"), look, style
        row["looks"] = stage_spec.looks_used(ir) if ir is not None else []
        sky = stage_spec.stage_sky(ir, options.get("country")) if ir is not None else None
        if sky:
            row["sky"] = sky
        if options.get("weather"):
            row["weather"] = options["weather"]
        installed = mods is not None and acr in ids and folders.container(acr, mods).is_file()
        if installed:
            at = folders.container(acr, mods).stat().st_mtime
            row["installed_at"] = at
            row["state"] = "installed"
            why = []
            if ir is not None and (ir / "stage.json").stat().st_mtime > at:
                why.append("the Stage IR was built again")
            spec = folders.specs_dir(work) / f"{acr.lower()}.json"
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
                if not error and not ntt.spec_matches(s, native):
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
