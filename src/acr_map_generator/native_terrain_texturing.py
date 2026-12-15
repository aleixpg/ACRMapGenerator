"""The ground's look in the game: the game's own tiling textures instead of the aerial imagery.

A stage file's [native_ground] (the app's 2 · Terrain, Ground look): off by default. On, 7 · Install builds the stage
with the builder's native ground (builder/config/native-ground.toml, tools/acr-ref/NativeGround.cs; gen-ir-spec.ps1
-NativeGround): each terrain triangle drawn with one of the game's own ground textures by its surface code (the verge),
its slope (dirt on banks, rock on the steepest faces) or the default (grass), several textures of a class mixed in
patches, box-projected UVs every few metres (no stretching on banks and cuttings). The aerial imagery stays what it is
for the rest (the build's ground bake: the menu's top-down view, the app's 3D view); the game's ground no longer
shows it.

Only the look changes: heights, triangles and each triangle's surface code (what the car drives on) stay as the
Stage IR has them, so nothing here needs the stage built again (only installed again).

Every texture below is a Texture2D of the game that is not a virtual texture (acr-ref tex-scan: DXT1 sRGB, "VT
False"), so the builder's materials can use it; textures of one choice have about the same mean colour (acr-ref
tex-mean), so their patches do not show as blotches.
"""

from __future__ import annotations

import json
import tomllib

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_W = "/Game/Environments/WalesShared/TerrainTextures/"
_MC = "/Game/Environments/MonteCarloShared/TerrainTextures/"
_GR = "/Game/Environments/GreeceShared/TerrainTextures/"
_AL = "/Game/Environments/AlsaceShared/TerrainTextures/"

# class -> choice -> (the game textures, what it looks like); the first choice is the default (the builder's own,
# builder/config/native-ground.toml)
CHOICES: dict[str, dict[str, tuple[tuple[str, ...], str]]] = {
    "grass": {
        "green": ((_W + "T_TallGrass_00_BC", _MC + "T_Uncut_Grass_B"), "Green grass (Wales, Monte Carlo)"),
        "dry": ((_GR + "T_GrassDried_01_BC", _W + "T_LowGrass_00_BC"), "Dry grass (Greece, Wales)"),
        "lush": ((_AL + "T_AlsaceGreenGrass1_C", _AL + "T_AlsaceGreenGrass2_C"), "Lush dark grass (Alsace)"),
        "mossy": ((_W + "T_MossyGround_00_BC",), "Mossy ground (Wales)"),
    },
    "dirt": {
        "soil": (
            (_GR + "T_TrampledSoil_BC", _MC + "T_Stones_On_Soil_B"),
            "Brown soil and stones (Greece, Monte Carlo)",
        ),
        "light": ((_MC + "T_Dirt_Ground_B",), "Light dirt (Monte Carlo)"),
        "mud": ((_AL + "T_DryMudGroundVbigfc2lw_C",), "Dry mud (Alsace)"),
    },
    "rock": {
        "warm": (("/Game/Props/MonteCarloProps/MonBolRockfaces/T_Rock_Surface_rmshykp0_2K_D",), "Warm grey rock"),
        "lichen": (
            ("/Game/Environments/RallyShared/TileableMaterialsTextures/T_LichenedRockVclkdculw_B",),
            "Grey-brown rock with lichen",
        ),
    },
    "verge": {
        "gravel": ((_W + "T_GravelOnSoil_00_BC",), "Gravel on soil (Wales)"),
        "pebbles": ((_GR + "T_PebblesSoilGrit_BC",), "Pebbles and grit (Greece)"),
    },
}
CLASSES: tuple[str, ...] = tuple(CHOICES)
TILE_SCALES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)  # the app's Texture size choices (x the builder's metres per repeat)


class NativeGroundConfig(BaseModel):
    """[native_ground]: the game's own ground textures instead of the aerial imagery (off by default)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    grass: str = "green"  # the default class: open ground (CHOICES["grass"])
    dirt: str = "soil"  # banks at least dirt_slope_deg steep
    rock: str = "warm"  # faces at least rock_slope_deg steep
    verge: str = "gravel"  # the strip beside the road the generator makes (code DB0+)
    tile_scale: float = Field(1.0, ge=0.25, le=4.0)  # every texture's repeat times this (bigger: larger texture)
    dirt_slope_deg: float = Field(35.0, ge=10.0, le=89.0)
    rock_slope_deg: float = Field(55.0, ge=10.0, le=89.0)
    patch_m: float = Field(20.0, ge=5.0, le=200.0)  # a class's textures mixed in patches about this wide
    seed: int = Field(1, ge=0, le=999_999)  # which texture goes where
    blend: bool = False  # near the road the textures run into each other, not one triangle's against the next's

    @field_validator(*CLASSES)
    @classmethod
    def _choice(cls, v: str, info) -> str:
        if v not in CHOICES[info.field_name]:
            raise ValueError(f"{info.field_name} {v!r}: one of {', '.join(CHOICES[info.field_name])}")
        return v

    @model_validator(mode="after")
    def _slopes(self) -> NativeGroundConfig:
        if self.rock_slope_deg <= self.dirt_slope_deg:
            raise ValueError(
                f"rock_slope_deg ({self.rock_slope_deg:g}) must be steeper than dirt_slope_deg ({self.dirt_slope_deg:g})"
            )
        return self


DEFAULTS = NativeGroundConfig().model_dump()


# --- the stage file ---


def read(text: str) -> dict:
    """A stage file's [native_ground], every key filled with its default."""
    from .core.stage import StageError

    try:
        return NativeGroundConfig(**(tomllib.loads(text).get("native_ground") or {})).model_dump()
    except ValueError as e:
        raise StageError(f"[native_ground]: {e}") from None


def block(cfg: dict) -> str:
    """The [native_ground] table's text: enabled and the keys that are not their default ("" when it is off with every
    key its default: the table goes)."""
    keys = {k: v for k, v in cfg.items() if k == "enabled" or v != DEFAULTS[k]}
    if keys == {"enabled": False}:
        return ""

    def lit(v) -> str:
        return ("true" if v else "false") if isinstance(v, bool) else json.dumps(v) if isinstance(v, str) else repr(v)

    head = (
        "[native_ground]  # the ground in the game's own textures, not the aerial imagery: 2 · Terrain's Ground look;"
        " Install (7) uses it (docs/stage-format.md)\n"
    )
    return head + "".join(f"{k} = {lit(v)}\n" for k, v in keys.items()) + "\n"


def set_text(text: str, change: dict) -> str:
    """Stage-file text with some [native_ground] keys set (None: back to its default), checked as the build checks them."""
    from .core.stage import StageError
    from .process.route_import import replace_blocks

    bad = set(change) - set(DEFAULTS)
    if bad:
        raise StageError(f"[native_ground]: {', '.join(sorted(bad))} not one of {', '.join(DEFAULTS)}")
    cur = read(text)
    for k, v in change.items():
        cur[k] = DEFAULTS[k] if v is None else v
    try:
        cfg = NativeGroundConfig(**cur).model_dump()
    except ValueError as e:
        raise StageError(f"[native_ground]: {e}") from None
    if not block(cfg) and "native_ground" not in tomllib.loads(text):
        return text
    return replace_blocks(text, {"native_ground": block(cfg)})


SLIDERS = ("dirt_slope_deg", "rock_slope_deg", "patch_m")  # the app's sliders: their range is the model's


def _bounds(key: str) -> list[float]:
    """[least, most] a [native_ground] key takes (its Field's ge/le)."""
    meta = NativeGroundConfig.model_fields[key].metadata
    return [next(m.ge for m in meta if hasattr(m, "ge")), next(m.le for m in meta if hasattr(m, "le"))]


def settings(stage_id: str) -> dict:
    """The Terrain step's Ground look: the stage's [native_ground] (`config`, every key), the choices per class
    (`choices`: {class: {choice: text}}), the texture sizes (`tile_scales`), the sliders' ranges (`ranges`: {key:
    [least, most]}, the stage file's own); `file`: it has a stage file (without one nothing can be set yet)."""
    from .core.stage import stage_exists, terrain_text

    has = stage_exists(stage_id)
    config = read(terrain_text(stage_id)) if has else dict(DEFAULTS)
    return {
        "config": config,
        "defaults": dict(DEFAULTS),
        "choices": {c: {k: text for k, (_, text) in by.items()} for c, by in CHOICES.items()},
        "tile_scales": list(TILE_SCALES),
        "ranges": {k: _bounds(k) for k in SLIDERS},
        "file": has,
    }


def set_settings(stage_id: str, change: dict) -> dict:
    """Set some of a stage's [native_ground] keys into its Terrain draft (the stage file on Save, like the step's
    other choices); its settings() after. A stage without a stage file is refused: Fetch writes it first."""
    from .core.stage import StageError, edit_terrain, stage_exists

    if not stage_exists(stage_id):
        raise StageError("no stage file yet: fetch the stage first (1 · Route), then choose its ground")
    edit_terrain(stage_id, lambda text: set_text(text, change))
    return settings(stage_id)


# --- the builder ---


def builder_value(cfg: NativeGroundConfig | dict | None, rock_ruled: bool = False) -> str | None:
    """gen-ir-spec.ps1's -NativeGround for a stage's [native_ground] ("key=value;...", the keys of the builder's
    config/native-ground.toml), or None when it is off (the builder's ground bake, as before). rock_ruled: the build
    says which slopes are rock ([rock_slopes] enabled: surface codes of their own), so none is by its slope alone."""
    if cfg is None:
        return None
    c = cfg if isinstance(cfg, NativeGroundConfig) else NativeGroundConfig(**cfg)
    if not c.enabled:
        return None
    parts = [
        f"seed={c.seed}",
        f"tile_scale={c.tile_scale:g}",
        f"patch_m={c.patch_m:g}",
        f"slope_dirt_deg={c.dirt_slope_deg:g}",
        f"slope_rock_deg={90 if rock_ruled else c.rock_slope_deg:g}",
    ]
    if c.blend:  # (not named when off: a stage installed before there was such a key stays as it is)
        parts.append("blend=1")
    parts += [f"class_{k}=" + "|".join(CHOICES[k][getattr(c, k)][0]) for k in CLASSES]
    return ";".join(parts)


def stage_value(stage_id: str) -> str | None:
    """builder_value of a stage's stage file ([native_ground], [rock_slopes]); None without one or when it is off."""
    from .core.stage import load_stage

    try:
        cfg = load_stage(stage_id).config
    except FileNotFoundError:
        return None
    return builder_value(cfg.native_ground, cfg.rock_slopes is not None and cfg.rock_slopes.enabled)


def spec_entry(value: str | None) -> dict | None:
    """The spec's NativeGround that gen-ir-spec.ps1 writes for a -NativeGround value (native-ground-lib.ps1
    ConvertTo-NativeGroundSpec): {"Enabled": True, key: number, string or list}; None for none."""
    if not value:
        return None
    out: dict = {"Enabled": True}
    if value in ("on", "1", "true"):
        return out
    for pair in value.split(";"):
        if not pair:
            continue
        key, _, raw = pair.partition("=")
        items = []
        for x in raw.split("|"):
            x = x.strip()
            if not x:
                continue
            try:
                items.append(float(x))
            except ValueError:
                items.append(x)
        out[key.strip()] = items if key.startswith(("class_", "codes_")) or len(items) > 1 else items[0]
    return out


def spec_matches(spec: dict, value: str | None) -> bool:
    """Whether a built spec's NativeGround is the one a stage's -NativeGround value makes (7 · Install: the ground's
    look changed since the stage was installed)."""
    have = spec.get("NativeGround") or None
    if have is not None and not have.get("Enabled"):
        have = None
    want = spec_entry(value)
    if have is None or want is None:
        return have is None and want is None

    def norm(d: dict) -> dict:
        return {
            k: (
                [float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x for x in v]
                if isinstance(v, list)
                else float(v)
                if isinstance(v, (int, float)) and not isinstance(v, bool)
                else v
            )
            for k, v in d.items()
        }

    return norm(have) == norm(want)
