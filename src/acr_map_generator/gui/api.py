"""What the GUI page calls (window.pywebview.api.<name> in web/app.js). Every call returns plain data; errors
come back as {"error": message} so the page can show them."""

from __future__ import annotations

import traceback
from pathlib import Path

from ..core.stage import STAGES_DIR
from ..core.surfaces import SURFACES
from ..preview import surface_color
from ..session import Session

ROUTE_FILES = ("Route files (*.kml;*.kmz;*.gpx;*.geojson;*.json)", "All files (*.*)")


def _safe(fn):
    def call(self, *args):
        try:
            return fn(self, *args)
        except Exception as e:  # shown in the page; the traceback goes to the console
            traceback.print_exc()
            msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            return {"error": msg or type(e).__name__}

    call.__name__ = fn.__name__
    call.__doc__ = fn.__doc__
    return call


class Api:
    def __init__(self, initial_file: str | None = None):
        self._window = None  # set by app.py; underscore: not exposed to the page
        self._session: Session | None = None
        self._initial = initial_file

    def _opts(self, opts: dict | None) -> dict:
        opts = opts or {}
        return {"gravel": opts.get("gravel") or "GravelHard"}

    @_safe
    def info(self) -> dict:
        return {
            "surfaces": [
                {"name": s.name, "category": s.category, "color": surface_color(s.name)} for s in SURFACES.values()
            ],
            "gravels": [n for n in SURFACES if n.startswith("Gravel")],
            "initial_file": self._initial,
        }

    @_safe
    def choose_file(self) -> dict | None:
        import webview

        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=ROUTE_FILES)
        return self.open_file(paths[0]) if paths else None

    @_safe
    def open_file(self, path: str) -> dict:
        self._session = Session(path)
        s = self._session
        return {
            "file": str(s.trace_file),
            "name": s.trace_file.name,
            "location": s.location,
            "stages": [
                {
                    "label": st.label,
                    "stage_id": st.stage_id,
                    "marks": st.marks,
                    "exists": (STAGES_DIR / f"{st.stage_id}.toml").exists(),
                }
                for st in s.stages
            ],
        }

    @_safe
    def outline(self, key: str) -> dict:
        return self._session.outline(key)

    @_safe
    def outlines(self) -> dict:
        """Every stage as drawn (line and placemarks): the file tree and the overview map, with no download."""
        return {"stages": [self._session.outline(st.label) for st in self._session.stages]}

    @_safe
    def preview(self, key: str, opts: dict | None = None) -> dict:
        return self._session.preview(key, **self._opts(opts))

    @_safe
    def stage_text(self, key: str, opts: dict | None = None) -> dict:
        return {"text": self._session.stage_text(key, **self._opts(opts))}

    @_safe
    def write(self, key: str, opts: dict | None = None) -> dict:
        res = self._session.write(key, **self._opts(opts))
        return {"path": str(Path(res.stage_path).resolve()), "created": res.created}

    def page_error(self, message: str) -> None:
        """A script error in the page, printed to the console (where the GUI was started)."""
        print(f"[page] {message}", flush=True)

    @_safe
    def log(self) -> dict:
        """Log lines since the last call (OSM download, matching)."""
        if not self._session:
            return {"lines": []}
        lines, self._session.log[:] = list(self._session.log), []
        return {"lines": lines}
