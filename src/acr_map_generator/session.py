"""A route file being turned into stage files: what the CLI's import-route and the GUI share.

    s = Session("lozere.kml")              # the file: one location, one stage per folder
    s.stages                               # [FileStage(label="SS1 Maurines", stage_id="lozere_ss1", marks=7), ...]
    s.preview("SS1 Maurines")              # JSON-ready: route, placemarks, surfaces (and OSM's), warnings, errors
    s.write("SS1 Maurines")                # stages/lozere_ss1.toml

Each stage is analysed once per set of options; the OSM roads are fetched once per stage. Nothing is written until
`write` (the check views under data/<stage>/import/ included).
"""

from __future__ import annotations

import shutil
import threading
from dataclasses import replace
from pathlib import Path

import numpy as np

from .core.kml_edit import StageEdit, line_colors, save_kml
from .core.stage import STAGES_DIR
from .core.trace import Mark, TraceError, classify, distance_m, pick_trace, read_trace, stage_entries
from .process.route_import import (
    DEFAULT_SURFACE,
    FilePlan,
    FileStage,
    ImportResult,
    RouteAnalysis,
    RouteImportError,
    SurfacePlan,
    analyse_route,
    check_waypoints,
    import_route,
    load_stage,
    plan_file,
    route_segments,
    stage_id_for,
    stage_text,
)


def _quiet(*_args, **_kw) -> None:
    pass


class Session:
    def __init__(
        self,
        trace_file: str | Path,
        *,
        location: str | None = None,
        prefix: str | None = None,
        country: str | None = None,
        roads_file: str | Path | None = None,
    ):
        self.trace_file = Path(trace_file)
        self.roads_file = roads_file
        self._plan_args = {"location": location, "prefix": prefix, "country": country}
        self.plan: FilePlan = plan_file(self.trace_file, **self._plan_args)
        self._features: dict[str, list[dict]] = {}  # stage label -> OSM roads
        self._analyses: dict[tuple, RouteAnalysis] = {}
        self.log: list[str] = []
        self._file = None  # the parsed route file, for outlines
        self._edits: dict[str, list[Mark]] = {}  # stage label -> its placemarks as edited (GUI)
        self._lines: dict[str, list[tuple[float, float]]] = {}  # stage label -> its line as edited (GUI)
        self._colors: dict[str, str] = {}  # stage label -> its line colour as edited, "#rrggbb" (GUI)
        self._names: dict[str, str] = {}  # stage label -> its new name (GUI)
        self._file_colors: dict[str, str] | None = None  # the line colours in the file
        self._lock = threading.Lock()  # the GUI calls from several threads

    @property
    def stages(self) -> list[FileStage]:
        """The file's stages; a renamed one has the stage id of its new name (its label stays the file's)."""
        names = getattr(self, "_names", {})
        return [
            replace(st, stage_id=stage_id_for(self.location["id"], names[st.label])) if st.label in names else st
            for st in self.plan.stages
        ]

    @property
    def location(self) -> dict[str, str]:
        return self.plan.location

    def stage(self, key: str) -> FileStage:
        """A stage by its label ("SS1 Maurines") or stage id ("lozere_ss1")."""
        for st in self.stages:
            if key in (st.label, st.stage_id):
                return st
        raise KeyError(f"no stage {key!r} in {self.trace_file.name}: {', '.join(s.label for s in self.stages)}")

    def analyse(
        self, key: str, *, surface: str | None = None, gravel: str = DEFAULT_SURFACE, reverse: bool = False
    ) -> RouteAnalysis:
        st = self.stage(key)
        k = (st.stage_id, surface, gravel, reverse)
        with self._lock:
            return self._analyse(st, k, surface, gravel, reverse)

    def _analyse(self, st: FileStage, k: tuple, surface, gravel, reverse) -> RouteAnalysis:
        if k not in self._analyses:
            a = analyse_route(
                st.stage_id,
                self.trace_file,
                pick=st.label,
                reverse=reverse,
                surface=surface,
                gravel=gravel,
                roads_file=self.roads_file,
                features=self._features.get(st.label),
                marks=self._edits.get(st.label),
                coords=self._lines.get(st.label),
                log=self.log.append,
            )
            self._features[st.label] = a.features
            self._analyses[k] = a
        return self._analyses[k]

    def outline(self, key: str) -> dict:
        """The stage as drawn in the file (line and placemarks), with no download: the file tree, the overview map,
        and what is shown while the roads load."""
        st = self.stage(key)
        if self._file is None:
            self._file = read_trace(self.trace_file)
        tr = pick_trace(self._file, pick=st.label)
        marks = self._edits.get(st.label, tr.marks)
        entry = next(e for e in stage_entries(self._file) if e.label == st.label)
        coords = self._lines.get(st.label, tr.coords)
        length = sum(distance_m(a, b) for a, b in zip(coords, coords[1:]))
        return {
            "label": st.label,
            "stage_id": st.stage_id,
            "exists": (STAGES_DIR / f"{st.stage_id}.toml").exists(),
            "line": tr.name or tr.description,
            "length_km": round(length / 1000, 2),
            "trace": [[round(lon, 7), round(lat, 7)] for lon, lat in coords],
            "marks": [
                {"name": m.name, "timing": m.timing, "surface": m.surface, "lon": m.lon, "lat": m.lat} for m in marks
            ],
            "edited": st.label in self.edited,
            "name": self._names.get(st.label, st.label),
            "color": self._colors.get(st.label) or self._colours_in_file().get(st.label),
            "in_folder": entry.alone,  # placemark names need no stage code
            "code": entry.code,
            "unknown": tr.unknown,  # placemarks with this stage's code but no known name
        }

    # --- editing the placemarks (GUI) ---

    def set_marks(self, key: str, marks: list[dict]) -> None:
        """Replace a stage's placemarks: [{name, lon, lat}], names as in a route file ("start", "split",
        "TarmacSmooth", "start GravelHard"; a leading stage code is allowed). Until saved, only this session sees
        them."""
        st = self.stage(key)
        code = stage_entries(self._parsed())[[s.label for s in self.stages].index(st.label)].code
        new = []
        for m in marks:
            name = " ".join(str(m["name"]).split())
            words = name.split()
            plain = " ".join(words[1:]) if len(words) > 1 and words[0].casefold() == code.casefold() else name
            got = classify(plain)
            if got is None:
                raise TraceError(f"{name!r} is not a placemark name (start, split, finish, stop or a surface)")
            new.append(Mark(name, float(m["lon"]), float(m["lat"]), *got))
        with self._lock:
            self._edits[st.label] = new
            for k in [k for k in self._analyses if k[0] == st.stage_id]:
                del self._analyses[k]

    def set_line(self, key: str, coords: list) -> None:
        """Replace a stage's line: [[lon, lat], ...] in driving order."""
        st = self.stage(key)
        line = [(float(lon), float(lat)) for lon, lat in coords]
        if len(line) < 2:
            raise TraceError("the line needs at least two points")
        with self._lock:
            self._lines[st.label] = line
            for k in [k for k in self._analyses if k[0] == st.stage_id]:
                del self._analyses[k]

    def set_color(self, key: str, color: str) -> None:
        """A stage's line colour ("#rrggbb"), saved into the KML as the line's style."""
        from .core.kml_edit import _hex_to_kml

        st = self.stage(key)
        _hex_to_kml(color)  # checks it
        self._colors[st.label] = color.lower()

    def rename(self, key: str, name: str) -> None:
        """A stage's new name, e.g. "SS3 Maurines": its folder (or line) in the KML when saved, and its stage file id
        (<location>_<stage code>)."""
        st = self.stage(key)
        name = " ".join(str(name).split())
        if not name:
            raise TraceError("a stage needs a name")
        for other in self.stages:
            if other.label == st.label:
                continue
            if self._names.get(other.label, other.label).casefold() == name.casefold():
                raise TraceError(f"another stage is called {name!r}")
            if other.stage_id == stage_id_for(self.location["id"], name):
                raise TraceError(
                    f"{name!r} would share the stage file of {self._names.get(other.label, other.label)!r}"
                )
        with self._lock:
            if name == st.label:
                self._names.pop(st.label, None)
            else:
                self._names[st.label] = name
            self._analyses.clear()  # stage ids may have changed

    def _colours_in_file(self) -> dict[str, str]:
        if self._file_colors is None:
            self._file_colors = line_colors(self._parsed())
        return self._file_colors

    def revert(self, key: str) -> None:
        """Back to the file's placemarks and line."""
        st = self.stage(key)
        with self._lock:
            self._edits.pop(st.label, None)
            self._lines.pop(st.label, None)
            self._colors.pop(st.label, None)
            self._names.pop(st.label, None)
            for k in [k for k in self._analyses if k[0] == st.stage_id]:
                del self._analyses[k]

    @property
    def edited(self) -> list[str]:
        return list(dict.fromkeys([*self._edits, *self._lines, *self._colors, *self._names]))

    def save_kml(self, out: str | Path) -> Path:
        """The route file with the edits written to `out` (.kml, or .kmz for a KMZ; see core/kml_edit.py). The
        session then works on `out`, with the edits saved."""
        edits = [
            StageEdit(k, self._edits.get(k), self._lines.get(k), self._colors.get(k), self._names.get(k))
            for k in self.edited
        ]
        out = save_kml(self._parsed(), edits, out)
        self._reload(out)
        return out

    @property
    def can_save(self) -> bool:
        """The file can take the edits itself (KML or KMZ); a GPX or GeoJSON is saved as a new KML."""
        return self._parsed().format in ("kml", "kmz")

    def save(self, backup: bool = True) -> Path:
        """The edits written into the open file itself. With `backup`, the file as it was is first copied to
        "<name>.bak" (once: an existing backup is kept)."""
        if not self.can_save:
            raise TraceError(
                f"{self.trace_file.name}: save it as a .kml (a {self._parsed().format} file cannot hold the edits)"
            )
        bak = self.trace_file.with_name(self.trace_file.name + ".bak")
        if backup and not bak.exists():
            shutil.copy2(self.trace_file, bak)
        return self.save_kml(self.trace_file)

    def _reload(self, path: Path) -> None:
        """Work on `path` (just written with the edits): edits cleared, the roads kept."""
        with self._lock:
            self.trace_file = Path(path)
            self.plan = plan_file(self.trace_file, **self._plan_args)
            self._file = None
            self._edits.clear()
            self._lines.clear()
            self._colors.clear()
            self._names.clear()
            self._file_colors = None
            self._analyses.clear()

    def _parsed(self):
        if self._file is None:
            self._file = read_trace(self.trace_file)
        return self._file

    def preview(self, key: str, **opts) -> dict:
        """One stage as plain data for a map view."""
        st = self.stage(key)
        a = self.analyse(key, **opts)

        def ll(x: float, y: float) -> list[float]:
            lon, lat = a.inv.transform(x, y)
            return [round(lon, 7), round(lat, 7)]

        return {
            "label": st.label,
            "stage_id": st.stage_id,
            "location": self.location,
            "crs": a.crs,
            "trace_km": round(a.trace_km, 3),
            "route_km": round(a.route_km, 3),
            "roads": a.roads,
            "road_runs": a.runs,
            "trace": [[round(lon, 7), round(lat, 7)] for lon, lat in a.trace.coords],
            "route": [ll(x, y) for x, y in a.plan.path],
            "waypoints": a.waypoints,
            "marks": [
                {
                    "name": p.mark.name,
                    "timing": p.mark.timing,
                    "surface": p.mark.surface,
                    "km": round(p.s / 1000, 3),
                    "off_m": round(p.off, 1),
                    "lon": round(p.lon, 7),
                    "lat": round(p.lat, 7),
                }
                for p in a.placed
            ],
            "surfaces": _surface_json(a.surfaces),
            "osm_surfaces": _surface_json(a.osm),
            "segments": [
                {"style": style, "coords": [ll(x, y) for x, y in xy]}
                for xy, style in route_segments(a.plan.path, a.surfaces, a.placed)
            ],
            "warnings": [_note_json(w) for w in a.warnings],
            "errors": [_note_json(e) for e in a.errors],
        }

    def stage_text(self, key: str, **opts) -> str:
        """The stage file as it would be written (no check views; raises on the analysis' errors)."""
        st = self.stage(key)
        a = self.analyse(key, **opts)
        if a.errors:
            raise RouteImportError(f"{a.desc}:\n  " + "\n  ".join(a.errors))
        check_waypoints(a)
        path, created, text = load_stage(st.stage_id)
        return stage_text(a, text, created, self.location, path, self._names.get(st.label))

    def write(self, key: str, *, dry_run: bool = False, log=_quiet, **opts) -> ImportResult:
        """Write stages/<stage id>.toml from the analysis (and the check views)."""
        st = self.stage(key)
        a = self.analyse(key, **opts)
        return import_route(
            st.stage_id,
            self.trace_file,
            pick=st.label,
            location=self.location,
            analysis=a,
            title=self._names.get(st.label),
            dry_run=dry_run,
            log=log,
        )


def _surface_json(sp: SurfacePlan) -> dict:
    return {
        "source": sp.source,
        "start": sp.start,
        "start_note": sp.start_note,
        "changes": [
            {
                "surface": c["surface"],
                "km": round(float(np.round(c["s"], 1)) / 1000, 3),
                "lon": round(c["lon"], 7),
                "lat": round(c["lat"], 7),
                "note": c["note"],
            }
            for c in sp.changes
        ],
    }


def _note_json(n: str) -> dict:
    """A message with the stretch of the route it is about, when known (km from the line start)."""
    span = getattr(n, "span", None)
    out = {"text": str(n)}
    if span:
        out["from_km"], out["to_km"] = round(span[0] / 1000, 3), round(span[1] / 1000, 3)
    return out
