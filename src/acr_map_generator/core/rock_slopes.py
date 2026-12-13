"""[rock_slopes] in the stage file: which of the steep slopes beside the road are rock (process/rock_slopes.py finds
them). The table's keys, and the Terrain step's edits of them (2 · Terrain, Rocky slopes), kept in its draft until Save.

So far only the app's map uses it, so nothing here makes a step of the build out of date."""

from __future__ import annotations

import tomllib

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RockSlopesConfig(BaseModel):
    """[rock_slopes]: how steep and how high a slope is to be rock."""

    model_config = ConfigDict(extra="forbid")

    min_slope_deg: float = Field(50.0, ge=35, le=80)  # ground at least this steep can be rock
    min_height_m: float = Field(1.5, ge=0.5, le=10)  # none on a face lower than this
    half_height_m: float = Field(4.0, ge=1, le=40)  # half of the faces this high are rock, more of the higher ones
    seed: int = Field(1, ge=0, le=999_999)  # which of them

    @model_validator(mode="after")
    def _heights(self) -> RockSlopesConfig:
        if self.half_height_m <= self.min_height_m:
            raise ValueError(
                f"half_height_m ({self.half_height_m:g}) must be higher than min_height_m ({self.min_height_m:g})"
            )
        return self


DEFAULTS = RockSlopesConfig().model_dump()


def read(text: str) -> dict:
    """A stage file's [rock_slopes], every key filled with its default."""
    from .stage import StageError

    try:
        return RockSlopesConfig(**(tomllib.loads(text).get("rock_slopes") or {})).model_dump()
    except ValueError as e:
        raise StageError(f"[rock_slopes]: {e}") from None


def set_text(text: str, change: dict) -> str:
    """Stage-file text with some [rock_slopes] keys set (None: back to its default), checked. Only the keys that are
    not their default are written; none, and the table goes."""
    from ..process.route_import import replace_blocks
    from .stage import StageError

    bad = set(change) - set(DEFAULTS)
    if bad:
        raise StageError(f"[rock_slopes]: {', '.join(sorted(bad))} not one of {', '.join(DEFAULTS)}")
    new = read(text) | {k: DEFAULTS[k] if v is None else v for k, v in change.items()}
    try:
        new = RockSlopesConfig(**new).model_dump()
    except ValueError as e:
        raise StageError(f"[rock_slopes]: {e}") from None
    keys = {k: v for k, v in new.items() if v != DEFAULTS[k]}
    if not keys and "rock_slopes" not in tomllib.loads(text):
        return text
    head = "[rock_slopes]  # which steep slopes are rock: 2 · Terrain's Rocky slopes (docs/stage-format.md)\n"
    block = head + "".join(f"{k} = {v!r}\n" for k, v in keys.items()) + "\n" if keys else ""
    return replace_blocks(text, {"rock_slopes": block})


def _bounds(key: str) -> list[float]:
    """[least, most] a key takes (its Field's ge/le)."""
    meta = RockSlopesConfig.model_fields[key].metadata
    return [next(m.ge for m in meta if hasattr(m, "ge")), next(m.le for m in meta if hasattr(m, "le"))]


def settings(stage_id: str) -> dict:
    """The Terrain step's Rocky slopes: the stage's [rock_slopes] (`config`, every key), the `defaults`, the `ranges`
    ({key: [least, most]}); `file`: it has a stage file (without one nothing can be set yet)."""
    from .stage import stage_exists, terrain_text

    has = stage_exists(stage_id)
    return {
        "config": read(terrain_text(stage_id)) if has else dict(DEFAULTS),
        "defaults": dict(DEFAULTS),
        "ranges": {k: _bounds(k) for k in DEFAULTS},
        "file": has,
    }


def set_settings(stage_id: str, change: dict) -> dict:
    """Set some of a stage's [rock_slopes] keys into its Terrain draft (the stage file on Save, like the step's other
    choices); its settings() after. A stage without a stage file is refused: Fetch writes it first."""
    from .stage import StageError, edit_terrain, stage_exists

    if not stage_exists(stage_id):
        raise StageError("no stage file yet: fetch the stage first (1 · Route), then choose its rocky slopes")
    edit_terrain(stage_id, lambda text: set_text(text, change))
    return settings(stage_id)
