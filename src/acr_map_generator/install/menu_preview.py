"""What the game's menu will carry for a project, worked out from its Stage IRs as the builder works it out at install
(7 · Menu shows it, read only, #414). Each value says whether it is the stage's own or still the template's:

- the location (gen-ir-spec.ps1): its name up to the first comma, its country's flag, its surface split (MenuSurfaces.cs:
  its stages' surface_mix weighted by their length), the info box's text (gen-ir-spec's default Description: the first
  stage's place and its sources' attribution, then the credit; with Install's text, credits.menu_text, that one) and
  its difficulty: the mean of its stages' rounded half up (MenuDifficulty.cs), else the template's (Alsace, Wales or
  Livigno by its surface);
- each stage: its name, its length (km, 3 places), its start as the game writes it (coordinates.start_geo, MenuInfo.cs),
  its sectors (StageRoute.SectorEnds in MenuArt.cs, km to 0.1 as Registry.AddMenu) with the kind of most of each
  (MenuSurfaces.SectorKinds), its surface split (surface_mix, two kinds or more; else 100 % of its surface), its
  elevation (the route's heights, ElevationOffset 0), its difficulty (the Stage IR's estimate, export/difficulty.py; an
  older IR without one: Hafren South's) and its road width (the estimate's width_m to 0.1 m, MenuRoadWidth.cs; an
  older IR without one: Hafren South's);
- each variant of a stage ([[variants]], a row of its own under the stage's track, gen-ir-spec.ps1): the same from its
  own Stage IR (variants/<name>/stage.json), but its surface split: its own, one kind too, when the stage's is mixed,
  else the template's (MenuSurfaces.Of). The location's values are worked out from the full stages alone;
- the pictures: the route map, the track map and the elevation drawn from the route; the location's tile and each
  stage's backdrop, banner and lobby picture from the project's own pictures (menu_pictures.py, #457), else the
  template's (Wales).

The builder is the reference: a change there is a change here (tests/test_menu_preview.py)."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .. import menu_pictures
from ..core.files import beside
from ..export import difficulty
from . import stage_spec

KINDS = ("Gravel", "Tarmac", "Snow")  # DT_SurfaceTypes' rows (MenuSurfaces.Kinds)
LOCATION_TEMPLATE = {"Tarmac": "Alsace", "Gravel": "Wales", "Snow": "Livigno"}  # gen-ir-spec.ps1 -Template by surface
# the templates' difficulties in the game (DT_TracksLocations DifficultyLevelData, DT_TracksVariants DifficultyLevel; #415)
LOCATION_DIFFICULTY = {"Alsace": (5, "Medium"), "Wales": (6, "Medium"), "Livigno": (3, "Easy")}
STAGE_DIFFICULTY = 7  # Hafren South's
STAGE_TEMPLATE = (
    "Hafren South"  # gen-ir-spec.ps1 Track.Template WalesS4HafrenSouth: its variant's difficulty, road width
)
TEMPLATE_ROAD_WIDTH_M = 4.5  # Hafren South's AverageRoadWidness (stage_spec.start_min_width): without the IR's own
GENERATED_PICTURES = ("route_map", "track_map", "elevation")  # MenuArt.cs, from the route
TEMPLATE_PICTURES = ("backdrop", "banner", "lobby", "tile")  # the template's (Wales) without the project's own (#457)
ART_PICTURES = ("backdrop", "banner", "lobby")  # cropped from a stage's own art


kind_of = difficulty.kind_of  # MenuSurfaces.KindOf


def sector_ends(ir: dict) -> list[float]:
    """The race sectors' ends in metres from the start line, the last the route's length (StageRoute.SectorEnds): with
    three splits or more, every split; else the split nearest 1/3 and 2/3 of the stage (gates at 1/3 and 2/3 without
    splits)."""
    gd = [float(g["distance"]) for g in ir["gates"]]
    timing = ir["timing"]
    g0 = next(int(t["gate"]) for t in timing if t["type"] == "start")
    g1 = next(int(t["gate"]) for t in timing if t["type"] == "finish")
    s0 = gd[g0]
    length = gd[g1] - s0
    splits = [int(t["gate"]) for t in timing if t["type"] == "time"]
    if len(splits) >= 3:
        return [gd[g] - s0 for g in splits] + [length]

    def near(frac: float) -> int:
        if not splits:
            return int(round(g0 + frac * (g1 - g0)))  # C# Math.Round: to even, as Python's round
        return min(splits, key=lambda g: abs(gd[g] - s0 - frac * length))

    a, b = near(1 / 3), near(2 / 3)
    if b == a:
        b = splits[-1] if len(splits) > 1 else int(round(g0 + 2 / 3 * (g1 - g0)))
    return [gd[a] - s0, gd[b] - s0, length]


def sector_kinds(ir: dict, ends: list[float], fallback: str) -> list[str]:
    """Each sector's kind: the one of most of it (MenuSurfaces.SectorKinds), fallback where no stretch covers it."""
    segs = [
        (float(s["from_start_m"]), float(s["to_start_m"]), kind_of(str(s.get("surface") or "")))
        for s in ir.get("surface_segments") or []
        if "from_start_m" in s and "to_start_m" in s
    ]
    out = []
    for i, end in enumerate(ends):
        start = 0.0 if i == 0 else ends[i - 1]
        metres: dict[str, float] = {}
        for a, b, kind in segs:
            metres[kind] = metres.get(kind, 0.0) + max(0.0, min(end, b) - max(start, a))
        best = [(m, k) for k, m in metres.items() if m > 0]
        out.append(max(best, key=lambda x: x[0])[1] if best else fallback)
    return out


def surface_split(ir: dict, surface: str) -> tuple[list[dict], bool]:
    """The stage card's split [{kind, pct}], largest first, and whether it is the stage's own: its surface_mix with two
    kinds or more (MenuSurfaces.Mix); else the vanilla surface stage's 100 % of its surface."""
    mix = ir.get("surface_mix")
    if isinstance(mix, dict):
        rows = [(k, float(v)) for k, v in mix.items() if k in KINDS and float(v) > 0]
        if len(rows) > 1:
            rows.sort(key=lambda x: -x[1])
            return [{"kind": k, "pct": round(p, 1)} for k, p in rows], True
    return ([{"kind": surface, "pct": 100.0}] if surface else []), False


def start_text(geo: dict | None) -> str:
    """The start as the game's menu writes it: degrees and whole minutes, 52°27'N 3°41'W; "" without one."""
    if not geo or geo.get("lat") is None or geo.get("lon") is None:
        return ""

    def part(v: float, pos: str, neg: str) -> str:
        a = abs(float(v))
        d = int(a)
        m = int(math.floor((a - d) * 60 + 1e-6))  # 33.9 is 33.8999…: still 54
        return f"{d}°{m:02d}'{pos if v >= 0 else neg}"

    return f"{part(geo['lat'], 'N', 'S')} {part(geo['lon'], 'E', 'W')}"


def description(ir: dict) -> str:
    """The location's info box text as gen-ir-spec.ps1 writes it without -Description: "<place>. Built from
    <attribution>." and the credit."""
    loc = ir.get("location") or {}
    full = str(loc.get("name") or ir.get("name") or "")
    src = ir.get("sources") or {}
    attr = [str(a) for a in src.get("attribution") or [] if a]
    text = f"{full}. Built from {', '.join(attr)}." if attr else f"{full}."
    credit = str(src.get("credit") or "")
    if credit:
        text += f" {credit.rstrip('.')}."
    return text


def elevation(ir: dict) -> dict | None:
    """The route's heights from the start line to the finish (StageRoute: ElevationOffset 0): min, max and at the start."""
    try:
        cl = ir["centreline"]
        timing = ir["timing"]
        g0 = next(int(t["gate"]) for t in timing if t["type"] == "start")
        g1 = next(int(t["gate"]) for t in timing if t["type"] == "finish")
        ys = [float(p[1]) for p in cl[g0 : g1 + 1]]
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        return None
    if not ys:
        return None
    return {"min": round(min(ys)), "max": round(max(ys)), "start": round(ys[0])}


@lru_cache(maxsize=128)  # a stage, and up to core.stage.MAX_VARIANTS variants each
def _stage(path: str, mtime: float) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    surface = str((d.get("location") or {}).get("surface") or "")
    out: dict = {
        "name": d.get("name") or "",
        "surface": surface,
        "length_km": round(float(d["length_m"]) / 1000, 3) if d.get("length_m") is not None else None,
        "length_m": float(d["length_m"]) if d.get("length_m") is not None else None,
        "start": start_text((d.get("coordinates") or {}).get("start_geo")),
        "description": description(d),
        "elevation": elevation(d),
    }
    split, own = surface_split(d, surface)
    out["split"], out["split_own"] = split, own
    mix = d.get("surface_mix")
    out["mix"] = {k: float(v) for k, v in mix.items() if k in KINDS} if isinstance(mix, dict) else None
    try:
        ends = sector_ends(d)
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        ends = []
    kinds = sector_kinds(d, ends, surface or "Gravel") if ends else []
    out["sectors"] = [
        {"km": round((end - (ends[i - 1] if i else 0.0)) / 1000, 1), "kind": kinds[i]} for i, end in enumerate(ends)
    ]
    diff = d.get("difficulty")
    out["estimate"] = diff if isinstance(diff, dict) and diff.get("level") is not None else None
    # its variants as built (export/variants.py): {name, label, reverse, file}
    out["variants"] = [v for v in d.get("variants") or [] if isinstance(v, dict) and v.get("file")]
    return out


def stage_menu(ir: Path) -> dict | None:
    """What the menu shows of one stage, from its Stage IR folder; None when its stage.json cannot be read."""
    f = Path(ir) / "stage.json"
    try:
        return dict(_stage(str(f), f.stat().st_mtime))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def location_split(stages: list[dict]) -> list[dict] | None:
    """The location's info box split [{kind, pct}]: its stages' surface_mix weighted by their length
    (MenuSurfaces.Share); None without any (the template's)."""
    total: dict[str, float] = {}
    weight = 0.0
    for s in stages:
        if not s.get("mix") or not s.get("length_m"):
            continue
        weight += s["length_m"]
        for k, pct in s["mix"].items():
            total[k] = total.get(k, 0.0) + pct * s["length_m"]
    if weight <= 0:
        return None
    rows = sorted(((k, v / weight) for k, v in total.items() if v > 0), key=lambda x: -x[1])
    return [{"kind": k, "pct": round(p, 1)} for k, p in rows]


def _shown(kind: str, project: Path | None, stage_id: str | None = None, st=None) -> dict:
    """A picture as 7 · Menu shows it (menu_pictures.shown, its draft over what is saved): {own, origin, placement,
    unsaved}; none without a project folder or a stage file that loads. st: the stage, read by the caller."""
    s = None
    if project is not None:
        try:
            s = menu_pictures.shown(kind, project, stage_id, st)
        except Exception:  # noqa: BLE001 - a stage file that does not load: as its IR
            s = None
    if s is None:
        return {"own": False, "origin": None, "placement": dict(menu_pictures.DEFAULT), "unsaved": False}
    return {"own": s["path"] is not None, "origin": s["origin"], "placement": s["placement"], "unsaved": s["unsaved"]}


def pictures(rows: list[dict], tile: dict) -> dict:
    """The menu's pictures: drawn from the route (generated), the location's tile (_shown) and what is still the
    template's: the tile without an own one, the art's three pictures when a stage has no art of its own (its row's
    art says which)."""
    template = [] if tile["own"] else ["tile"]
    if not all(r["art"]["own"] for r in rows):
        template = list(ART_PICTURES) + template
    return {"generated": list(GENERATED_PICTURES), "tile": tile, "template": template, "slots": menu_pictures.SLOTS}


def _measured(row: dict) -> None:
    """A stage's or a variant's difficulty and road width as the builder gives them: its Stage IR's estimate, else
    (an IR built before it) the template's (gen-ir-spec.ps1)."""
    est = row.pop("estimate", None)
    if est:  # the Stage IR's estimate from its pacenotes, with its inputs (gen-ir-spec.ps1 passes it)
        row["difficulty"] = {"own": True, **est}
    else:  # an IR built before the estimate: the template's until Build makes it again
        row["difficulty"] = {"own": False, "level": STAGE_DIFFICULTY, "template": STAGE_TEMPLATE, "old_ir": True}
    width = (est or {}).get("width_m")
    row["road_width"] = (
        {"own": True, "m": round(float(width), 1)}
        if width is not None
        else {"own": False, "m": TEMPLATE_ROAD_WIDTH_M, "template": STAGE_TEMPLATE}
    )


def _variants(row: dict, ir: Path, saved: dict) -> list[dict]:
    """The rows of a stage's variants: those its Stage IR has (built), each as the menu shows it, then those its stage
    file has that are not built yet (saved: {name: StageVariant}). One built and since removed from the stage file, or
    built under another name than it now has, says so: Build makes it again."""
    out = []
    for v in row.get("variants") or []:
        menu = stage_menu(beside(ir, v["file"]).parent)
        vr: dict = {"variant": v["name"], "reverse": bool(v.get("reverse"))}
        if not menu:
            out.append({**vr, "name": v.get("label") or v["name"], "no_ir": True})
            continue
        vr.update(menu)
        _measured(vr)
        if row.get("split_own"):  # the stage mixed: its own split, of one kind too (MenuSurfaces.Of)
            mix = sorted(((k, p) for k, p in (vr.get("mix") or {}).items() if p > 0), key=lambda x: -x[1])
            if mix:
                vr["split"], vr["split_own"] = [{"kind": k, "pct": round(p, 1)} for k, p in mix], True
        else:  # the template's (its surface's 100 %)
            vr["split"], vr["split_own"] = surface_split({}, row.get("surface") or vr.get("surface") or "")
        sv = saved.get(v["name"])
        if sv is None:
            vr["removed"] = True
        else:
            vr["title"] = sv.title  # as 1 · Route's tree names it
            name = sv.label.strip() or f"{row.get('name')} ({sv.title})"  # export/variants.py
            if vr["name"] != name:
                vr["built_name"], vr["name"] = vr["name"], name
        out.append(vr)
    built = {v["name"] for v in row.get("variants") or []}
    for name, sv in saved.items():
        if name not in built:
            title = sv.label.strip() or f"{row.get('name') or row['label']} ({sv.title})"
            out.append({"variant": name, "reverse": sv.reverse, "name": title, "title": sv.title, "no_ir": True})
    for vr in out:
        for k in ("mix", "length_m", "description", "variants", "surface"):
            vr.pop(k, None)
    return out


def _saved_variants(st) -> dict:
    """The stage file's variants by name (st: its core.stage.Stage); none without a stage file that loads (None)."""
    return {v.name: v for v in st.config.variants} if st is not None else {}


def preview(
    stages: list[tuple[str, str]], location: dict, options: dict, read: dict[str, stage_spec.Read] | None = None
) -> dict:
    """The menu for a project's stages [(label, stage id)] under its location (options: stage_spec.spec_options):
    {location, stages, pictures}, each stage with its variants (`variants`, _variants). A stage without a Stage IR has
    only its label: measured at Build. The pictures are as 7 · Menu shows them, its changes not saved yet too. read:
    the stages already read by the caller (stage_spec.read_stage); each is read once here otherwise."""
    from ..core.stage import is_project, project_dir

    project = project_dir(location["id"]) if location.get("id") else None
    project = project if project is not None and is_project(project) else None
    rows = []
    for label, sid in stages:
        row: dict = {"label": label, "stage_id": sid, "acr_id": stage_spec.acr_id(location["id"], sid)}
        st, error = read[sid] if read and sid in read else stage_spec.read_stage(sid)  # once: the helpers take it
        if error:  # a stage file that does not load: shown, the others still are
            row["error"] = error
        ir = stage_spec.ir_folder(st) if st is not None else None
        menu = stage_menu(ir) if ir is not None else None
        if menu:
            row.update(menu)
            old = stage_spec.renamed(st, menu["name"])
            if old:  # built before the stage was renamed: the stage's name, not one the project no longer has
                row["built_name"], row["name"] = old, stage_spec.stage_name(st)
            _measured(row)
            row["variants"] = _variants(row, ir, _saved_variants(st))
        else:
            row["no_ir"] = True
        # its own art (not its Stage IR's copy: Install passes the project's), where it is and where it is cropped
        row["art"] = _shown("art", project, sid, st)  # one that does not load still shows its own art and draft
        rows.append(row)
    built = [r for r in rows if not r.get("no_ir")]
    first = built[0] if built else None
    surface = first["surface"] if first else ""
    split = location_split(built)
    loc = {
        "name": stage_spec.menu_name(location),
        "country": options.get("country") or "",
        "row": options.get("location_row") or "",
        "surface": surface,
        "split": split or [],
        "split_own": split is not None,
        # the info box: Install's text for every stage (credits.menu_text, spec_options with the stages), else
        # gen-ir-spec's default from the first stage
        "description": options.get("description") or (first["description"] if first else ""),
        "template": LOCATION_TEMPLATE.get(surface, "Wales") if first else "",
    }
    if first:
        own = [r["difficulty"]["level"] for r in built if r["difficulty"]["own"]]
        if own:  # the mean of its stages' that have one (MenuDifficulty.cs)
            level = difficulty.location_level(own)
            loc["difficulty"] = {"own": True, "level": level, "band": difficulty.band(level), "of": own}
        else:
            level, band = LOCATION_DIFFICULTY[loc["template"]]
            loc["difficulty"] = {"own": False, "level": level, "band": band, "template": loc["template"]}
    for r in rows:  # the values the location row needs only
        r.setdefault("variants", [])
        r.pop("mix", None)
        r.pop("length_m", None)
        r.pop("description", None)
    return {
        "location": loc,
        "stages": rows,
        "pictures": pictures(rows, _shown("tile", project)),
    }
