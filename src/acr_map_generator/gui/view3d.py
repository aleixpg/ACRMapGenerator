"""Settings, The 3D view: whether it shows the game's own trees, houses and ground textures (gui/web/viewer3d.js), for every
project, how far from the camera the textures and how many triangles of trees and houses, the simple shapes and the plain
colours for the rest; the sun's shadows, the relief of the textures; and whether it is drawn less sharp while it moves on a slow graphics card."""

from __future__ import annotations

from ..core import paths

SETTING = "view3d"  # settings.json: {name: value}, those changed
OPTIONS = {  # name: (default, most); a yes or no: (default, None)
    "game": (True, None),  # off: nothing of the game is asked for
    "triangles": (3_000_000, 20_000_000),  # of the trees and houses in view, at most
    "ground_m": (10_000, 10_000),  # past the view's fog
    "shadows": (True, None),  # the sun's, around the camera
    "relief": (True, None),  # the way the game's walls, vehicles and roads catch the light
    "less_sharp": (True, None),  # while it moves, on a graphics card that falls behind
}


def _within(name: str, value) -> int | bool | None:
    if OPTIONS[name][1] is None:
        return value if type(value) is bool else None
    if type(value) not in (int, float) or not 0 <= value <= OPTIONS[name][1]:  # NaN is not
        return None
    return round(value)


def options() -> dict[str, int | bool]:
    kept = paths.load_settings().get(SETTING)
    kept = kept if isinstance(kept, dict) else {}
    chosen = {name: _within(name, kept.get(name)) for name in OPTIONS}
    return {name: default if chosen[name] is None else chosen[name] for name, (default, _) in OPTIONS.items()}


def change(new: dict | None) -> None:
    """Keep these options ({name: value}); None: every one as it was at first."""
    s = paths.load_settings()
    s.pop(SETTING, None)
    if new is not None:
        for name, value in new.items():
            if name not in OPTIONS or _within(name, value) is None:
                raise ValueError(f"no such option of the 3D view: {name} = {value!r}")
        now = {**options(), **{name: _within(name, value) for name, value in new.items()}}
        if changed := {name: v for name, v in now.items() if v != OPTIONS[name][0]}:
            s[SETTING] = changed
    paths.save_settings(s)
