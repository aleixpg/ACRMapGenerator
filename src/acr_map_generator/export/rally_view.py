"""The rally day in the app (3 · Props): what is on the map, and the rules placing some of it again."""

from __future__ import annotations

import json

import numpy as np

from ..core import manifest
from ..core.rally import GROUPS, KINDS, MAX_SPECTATORS, SETTINGS, RallyConfig
from .rally_objects import generate

NEAR_PUBLIC = 4.0  # m: a tape this near a spectator is the one in front of them


def view(stage) -> dict:
    """The stage's rally day for the map: its settings, `placed` (the stage file lists the objects: edited) or not (the
    build places them by the rules, as shown), the objects {kind, at: [lon, lat], heading} or {kind: "tape", line:
    [[lon, lat], ...]}, and the rules' notes (what had no room)."""
    cfg = stage.config.rally
    path = manifest.layer_path(stage.area, "centreline")
    out = {
        "built": path is not None and path.exists(),
        "config": {k: getattr(cfg, k) for k in SETTINGS},
        "groups": {k: list(v) for k, v in GROUPS.items()},
        "most_spectators": MAX_SPECTATORS,
        "placed": cfg.objects is not None,
        "objects": [],
        "notes": [],
    }
    if cfg.objects is not None:
        out["objects"] = [o.model_dump(exclude_none=True) for o in cfg.objects]
    elif out["built"] and cfg.enabled:
        out["objects"], out["notes"] = generate(stage)
    return out


def replaced(stage, kinds) -> list[dict]:
    """The stage's objects with those of `kinds` as the rules place them now; the others stay as they are on the map.
    The spectators take the tape in front of them along."""
    kinds = set(kinds)
    if not kinds or not kinds <= set(KINDS):
        raise ValueError(f"rally kinds to place: some of {', '.join(KINDS)}")
    new, _ = generate(stage)
    cfg: RallyConfig = stage.config.rally
    if cfg.objects is None:
        return new
    old = [o.model_dump(exclude_none=True) for o in cfg.objects]
    keep = [o for o in old if o["kind"] not in kinds]
    add = [o for o in new if o["kind"] in kinds]
    if "spectator" in kinds and "tape" not in kinds:
        theirs = _public_tapes(keep, [o for o in old if o["kind"] == "spectator"])
        keep = [o for i, o in enumerate(keep) if i not in theirs]
        fronts = _public_tapes(new, [o for o in add if o["kind"] == "spectator"])
        add += [o for i, o in enumerate(new) if i in fronts]
    return keep + add


def _public_tapes(objects: list[dict], people: list[dict]) -> set[int]:
    """The indices of the tapes in `objects` that stand in front of these spectators."""
    if not people:
        return set()
    at = np.array([p["at"] for p in people], float)
    k = np.array([111320 * np.cos(np.radians(at[0, 1])), 111320.0])
    out = set()
    for i, o in enumerate(objects):
        if o["kind"] == "tape":
            mid = np.mean(o["line"], axis=0)
            ends = np.vstack([o["line"], mid])
            if np.hypot(*((at[:, None] - ends) * k).transpose(2, 0, 1)).min() < NEAR_PUBLIC:
                out.add(i)
    return out


def clean(objects) -> list[dict] | None:
    """Objects as the map sends them, only the stage file's keys."""
    if objects is None:
        return None
    keys = ("kind", "at", "heading", "line")
    return [{k: o[k] for k in keys if o.get(k) is not None} for o in json.loads(json.dumps(objects))]
