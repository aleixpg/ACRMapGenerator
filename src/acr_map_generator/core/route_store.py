"""A project's route: one GeoJSON file per stage, <project>/<stage>/<stage>.route.geojson (docs/projects.md).

Each file is a FeatureCollection (RFC 7946, WGS84 lon / lat) with the stage's own properties at the top
("properties": schema, code, place, colour, whether it has side roads) and its features, each with a "role":

    route        the stage's line, LineString, in driving order (one)
    mark         a timing point or surface change, Point, named as in a route file without the stage code
                 ("start", "split", "TarmacSmooth", "stop")
    side_road    a side road from its junction to the tape, LineString, named "<name> <surface>"
    side_zone    a zone where side roads reach "length_m", Polygon

The app reads a project as a route file of format "acrmg" (core/trace.read_trace on <project>.acrmg): one stage
folder per stage, named by its code with its place as the folder's description, as a route file the app saved before
0.4.0 had them. Save writes every stage's file (write_project). Route files (KML, KMZ, GPX, GeoJSON) are only read,
by Import; a project's <project>.acrmg.kml from before is moved into the stage files once (migrate_kml).
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from .trace import (
    SIDE_ROADS_FOLDER,
    Mark,
    SideZone,
    TraceError,
    TraceFile,
    TraceLine,
    TracePoint,
    pick_trace,
    stage_code,
    stage_entries,
)

SUFFIX = ".route.geojson"  # <stage>/<stage>.route.geojson
SCHEMA = "acrmg/route"
VERSION = 1
SIDE_FOLDER = "sideRoads"  # the stage's side roads, as a sub-folder of its own in the TraceFile
assert SIDE_FOLDER.casefold() == SIDE_ROADS_FOLDER


def route_file(stage_folder: Path) -> Path:
    return stage_folder / f"{stage_folder.name}{SUFFIX}"


def stage_folders(project: Path) -> list[Path]:
    """The stage folders of a project that have a route file, in stage order (ss2 before ss10)."""

    def key(p: Path):
        return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p.name)]

    if not project.is_dir():
        return []
    return sorted(
        (p for p in project.iterdir() if p.is_dir() and not p.name.startswith((".", "_")) and route_file(p).is_file()),
        key=key,
    )


def _pos(c, where: str) -> tuple[float, float]:
    try:
        lon, lat = float(c[0]), float(c[1])
    except (TypeError, ValueError, IndexError):
        raise TraceError(f"{where}: not a lon / lat position: {c!r}") from None
    return lon, lat


def _project_meta(project_file: Path) -> dict:
    try:
        raw = tomllib.loads(project_file.read_text(encoding="utf-8")) if project_file.is_file() else {}
    except tomllib.TOMLDecodeError as e:
        raise TraceError(f"{project_file.name}: {e}") from None
    author = raw.get("author") or {}
    return {
        "name": str((raw.get("location") or {}).get("name") or ""),
        "description": str((raw.get("project") or {}).get("description") or ""),
        "author": {k: str(author[k]) for k in ("name", "email", "url") if author.get(k)},
    }


def read_project(project_file: str | Path) -> TraceFile:
    """A project (its .acrmg file) as a route file: one folder per stage (its code; its place as the folder's
    description), with its line "route", its marks, and its side roads and zones in a sideRoads sub-folder."""
    project_file = Path(project_file)
    project = project_file.parent
    meta = _project_meta(project_file)
    tf = TraceFile(project_file, "acrmg", document=meta["name"])
    tf.meta = {"description": meta["description"], "author": meta["author"], "colors": {}}
    for folder in stage_folders(project):
        path = route_file(folder)
        where = f"{folder.name}/{path.name}"
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            raise TraceError(f"{where}: {e}") from None
        props = doc.get("properties") or {}
        code = str(props.get("code") or folder.name.upper())
        if code in tf.folders:
            raise TraceError(f"{where}: a second stage with the code {code!r}")
        tf.folders.add(code)
        if props.get("place"):
            tf.folder_descriptions[code] = str(props["place"])
        if props.get("color"):
            tf.meta["colors"][code] = str(props["color"])
        if props.get("side_roads"):
            tf.folders.add(f"{code}/{SIDE_FOLDER}")
        line = None
        for f in doc.get("features") or []:
            p, g = f.get("properties") or {}, f.get("geometry") or {}
            role, c = p.get("role"), g.get("coordinates")
            if role == "route" and g.get("type") == "LineString":
                line = [_pos(x, where) for x in c or []]
            elif role == "mark" and g.get("type") == "Point":
                tf.points.append(TracePoint(str(p.get("name") or ""), *_pos(c, where), code))
            elif role == "side_road" and g.get("type") == "LineString":
                tf.side_roads.append(TraceLine(str(p.get("name") or ""), [_pos(x, where) for x in c or []], code))
            elif role == "side_zone" and g.get("type") == "Polygon" and c:
                ring = [_pos(x, where) for x in c[0]]
                if len(ring) > 1 and ring[0] == ring[-1]:
                    ring = ring[:-1]
                length = float(p.get("length_m") or 0)
                tf.side_zones.append(SideZone(length, ring, code, f"{length:g} m"))
        if line is None or len(line) < 2:
            raise TraceError(f'{where}: no line (a feature with the role "route", two points or more)')
        tf.lines.append(TraceLine("route", line, code))
    return tf


def _ll(c) -> list[float]:
    return [round(float(c[0]), 7), round(float(c[1]), 7)]


def stage_document(
    code: str,
    place: str,
    color: str | None,
    coords,
    marks: list[Mark],
    side_roads: list[tuple[str, list]] | None,
    side_zones: list[tuple[float, list]] | None,
) -> dict:
    """One stage's route file, as a dict to write as JSON."""
    line = {"type": "LineString", "coordinates": [_ll(c) for c in coords]}
    feats = [{"type": "Feature", "properties": {"role": "route"}, "geometry": line}]
    for m in marks:
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "mark", "name": m.name},
                "geometry": {"type": "Point", "coordinates": _ll((m.lon, m.lat))},
            }
        )
    for name, c in side_roads or []:
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "side_road", "name": name},
                "geometry": {"type": "LineString", "coordinates": [_ll(x) for x in c]},
            }
        )
    for length, ring in side_zones or []:
        closed = [_ll(x) for x in ring] + [_ll(ring[0])] if ring else []
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "side_zone", "length_m": float(length)},
                "geometry": {"type": "Polygon", "coordinates": [closed]},
            }
        )
    props = {"schema": SCHEMA, "version": VERSION, "code": code, "place": place}
    if color:
        props["color"] = color
    props["side_roads"] = side_roads is not None
    return {"type": "FeatureCollection", "properties": props, "features": feats}


def _dumps(doc: dict) -> str:
    """JSON with one feature per line block and short coordinate lists kept on one line: diffs stay readable."""
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    # [\n  lon,\n  lat\n ] -> [lon, lat]
    return re.sub(r"\[\s+(-?[\d.eE+-]+),\s+(-?[\d.eE+-]+)\s+\]", r"[\1, \2]", text) + "\n"


def _code_place(name: str, place: str | None) -> tuple[str, str]:
    """ "SS1 Maurines" with no place of its own: code "SS1", place "Maurines" (as a route file folder saved by the
    app had them)."""
    code, _, rest = name.strip().partition(" ")
    if place is None or not place.strip():
        return (code, rest.strip()) if rest.strip() else (name.strip(), (place or "").strip())
    return (code if rest.strip() else name.strip()), place.strip()


def project_stages(tf: TraceFile, edits: list, location_id: str) -> list[tuple[str, object]]:
    """Every stage of `tf` with the edits (core.kml_edit.StageEdit; new stages too), whole: (stage id, a StageEdit
    with every field: name = its code, place, colour, line, marks without the stage code, side roads and zones)."""
    from ..process.route_import import stage_id_for
    from .kml_edit import StageEdit, line_colors

    by_label = {e.label: e for e in edits}
    colors = line_colors(tf)
    out: list[tuple[str, StageEdit]] = []
    entries = stage_entries(tf) if tf.lines else []
    for entry in entries:
        ed = by_label.get(entry.label)
        tr = pick_trace(tf, pick=entry.label)
        name = (ed.name if ed and ed.name else None) or entry.label
        place = ed.place if ed and ed.place is not None else entry.place
        code, place = _code_place(name, place)
        marks = ed.marks if ed and ed.marks is not None else tr.marks
        plain = []
        for m in marks:
            words = m.name.split()
            if len(words) > 1 and words[0].casefold() in (entry.code.casefold(), code.casefold()):
                words = words[1:]  # the stage code is the folder's
            plain.append(Mark(" ".join(words), m.lon, m.lat, m.timing, m.surface))
        side = ed.side_roads if ed and ed.side_roads is not None else None
        zones = ed.side_zones if ed and ed.side_roads is not None else None
        if side is None and tr.side_roads is not None:
            side = [(sr.name, list(sr.coords)) for sr in tr.side_roads]
            zones = [(z.length_m, list(z.coords)) for z in tr.side_zones]
        coords = ed.coords if ed and ed.coords is not None else entry.line.coords
        color = (ed.color if ed and ed.color else None) or colors.get(entry.label)
        whole = StageEdit(entry.label, plain, list(coords), color, code, place, True, side, zones)
        out.append((stage_id_for(location_id, code), whole))
    for ed in edits:
        if not ed.new:
            continue
        code, place = _code_place(ed.name or ed.label, ed.place)
        marks, coords = list(ed.marks or []), list(ed.coords or [])
        whole = StageEdit(ed.label, marks, coords, ed.color, code, place, True, ed.side_roads, ed.side_zones)
        out.append((stage_id_for(location_id, code), whole))
    ids = [sid for sid, _ in out]
    if len(set(ids)) != len(ids):
        raise TraceError(f"two stages would share a folder: {', '.join(sorted({i for i in ids if ids.count(i) > 1}))}")
    return out


def write_project(project: Path, tf: TraceFile, edits: list, location_id: str) -> list[Path]:
    """Every stage of `tf` with the edits (core.kml_edit.StageEdit; new stages too) written as the project's stage
    route files; route files of stages that are no longer there (renamed, removed) are removed. Returns the files."""
    from .files import write_atomic

    written = []
    for sid, st in project_stages(tf, edits, location_id):
        doc = stage_document(st.name, st.place, st.color, st.coords, st.marks, st.side_roads, st.side_zones)
        stem = sid[len(location_id) + 1 :]
        path = route_file(project / stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, _dumps(doc))
        written.append(path)
    keep = {p.resolve() for p in written}
    for folder in stage_folders(project):
        old = route_file(folder)
        if old.resolve() not in keep:
            old.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
    return written


def migrate_kml(project: Path, log=print) -> bool:
    """A project whose route is still the app's route file from before 0.4.0 (<project>.acrmg.kml or .kmz, and no
    stage route file yet): its stages written as stage route files, read back and checked against it (lines, marks,
    side roads), then the old file removed. Returns True when it moved; on any difference nothing is kept."""
    from .stage import location_file

    olds = [project / f"{project.name}.acrmg{ext}" for ext in (".kml", ".kmz")]
    old = next((p for p in olds if p.is_file()), None)
    if old is None or stage_folders(project):
        return False
    from .trace import read_trace

    try:
        tf = read_trace(old)
        written = write_project(project, tf, [], project.name) if tf.lines else []
        back = read_project(location_file(project))
        _same(tf, back)
    except (TraceError, OSError, ValueError) as e:
        for folder in stage_folders(project):
            route_file(folder).unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
        log(f"route: {old.name} not moved into the stages' route files ({e}); it stays as it is")
        return False
    old.unlink()
    log(f"route: {old.name} -> {len(written)} stage route file(s) (<stage>/<stage>{SUFFIX})")
    return True


def _same(a: TraceFile, b: TraceFile) -> None:
    """The stages of two route files carry the same lines, marks, places and side roads (to 1e-6 degrees)."""

    def close(p, q) -> bool:
        return len(p) == len(q) and all(abs(x[0] - y[0]) < 1e-6 and abs(x[1] - y[1]) < 1e-6 for x, y in zip(p, q))

    ea, eb = stage_entries(a) if a.lines else [], stage_entries(b) if b.lines else []
    if len(ea) != len(eb):
        raise ValueError(f"{len(ea)} stages, read back {len(eb)}")
    for x, y in zip(ea, eb):
        ta, tb = pick_trace(a, pick=x.label), pick_trace(b, pick=y.label)
        if stage_code(x.label) != stage_code(y.label) or x.place != y.place:
            raise ValueError(f"{x.label}: read back as {y.label} ({y.place})")
        if not close(ta.coords, tb.coords):
            raise ValueError(f"{x.label}: its line differs read back")
        if [(m.timing, m.surface) for m in ta.marks] != [(m.timing, m.surface) for m in tb.marks] or not close(
            [(m.lon, m.lat) for m in ta.marks], [(m.lon, m.lat) for m in tb.marks]
        ):
            raise ValueError(f"{x.label}: its marks differ read back")
        sa = [(s.name, s.coords) for s in ta.side_roads or []]
        sb = [(s.name, s.coords) for s in tb.side_roads or []]
        if (ta.side_roads is None) != (tb.side_roads is None) or len(sa) != len(sb):
            raise ValueError(f"{x.label}: its side roads differ read back")
        if any(n1 != n2 or not close(c1, c2) for (n1, c1), (n2, c2) in zip(sa, sb)):
            raise ValueError(f"{x.label}: its side roads differ read back")
