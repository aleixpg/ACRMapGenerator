"""A project's stages as the install takes them, without the window that shows them: 8 · Install (gui/api.py) and the
command line (cli.py) install the same."""

from __future__ import annotations

from pathlib import Path

from .. import logo_style, weather
from . import stage_spec


def location(loc: dict) -> dict:
    """A project's [location] with what its project file says of the menu and the install, as written: the weather, the
    logo's and the rally plates' keys, the edge posts."""
    from ..core import stage as stage_mod

    project = stage_mod.project_dir(loc["id"])
    return {
        **loc,
        "weather": weather.read(project),
        **logo_style.location_keys(project),
        "edge_posts": stage_mod.read_edge_posts(project),
    }


def to_install(
    location_id: str, stages: list[tuple[str, str]], read: dict[str, stage_spec.Read]
) -> list[tuple[str, Path, str]]:
    """These stages (label, stage id) as jobs.install_job takes them: stage id, its Stage IR, its ACR id. read: the
    stages as stage_spec.read_stage gives them. Raises for one that cannot be installed: its file does not load, it is
    not built, or it was renamed since."""
    todo = []
    for label, sid in stages:
        stage, error = read[sid]
        if error:
            raise RuntimeError(f"{label}: {error}")
        ir = stage_spec.ir_folder(stage) if stage is not None else None
        if ir is None:
            raise RuntimeError(f"{label}: no Stage IR yet: build it first (6 · Build)")
        head = stage_spec.ir_head(ir)
        if head and (old := stage_spec.renamed(stage, head["name"])):
            raise RuntimeError(f"{label}: built as {old!r}, renamed since: build it again first (6 · Build)")
        todo.append((sid, ir, stage_spec.acr_id(location_id, sid)))
    return todo
