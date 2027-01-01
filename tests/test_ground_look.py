"""The 3D view's Ground look (builds/ground_look.py): the classes in the colours the game draws their textures in, from
the builder's own config, a colour for every surface code, and the land cover map as a picture."""

import gzip
import json
from pathlib import Path

import numpy as np
from PIL import Image

from acr_map_generator.builds import ground_look as gl
from acr_map_generator.core.surfaces import OTHER_MESH_MATERIALS, SURFACES
from acr_map_generator.native_terrain_texturing import (
    CHOICES,
    DEFAULTS,
    LINING_TEXTURES,
    STYLES,
    TEXTURES,
    land_cover_textures,
)

CONFIG = Path(__file__).resolve().parents[1] / "builder" / "config" / "native-ground.toml"
VISUALS = CONFIG.with_name("visuals.toml")


def test_a_textures_colour_is_its_mean_mixed_with_grey_and_tinted():
    looks = {"T_A": {"mean": [0.2, 0.1, 0.0], "saturation": 0.5, "tint": [2.0, 1.0, 1.0]}}
    grey = 0.2 * 0.2126 + 0.1 * 0.7152
    lin = [(grey + 0.5 * (m - grey)) * t for m, t in zip((0.2, 0.1, 0.0), (2.0, 1.0, 1.0))]
    want = "#" + "".join(f"{round((1.055 * v ** (1 / 2.4) - 0.055) * 255):02x}" for v in lin)
    assert gl.drawn_colour("/Game/X/T_A", looks) == want
    assert gl.drawn_colour("/Game/X/T_GravelOnSoil_00_BC", {}) == gl.FALLBACK["T_GravelOnSoil_00_BC"]
    assert gl.drawn_colour("/Game/X/T_Unknown", {}) == gl.GRASS


def test_every_texture_the_app_offers_has_a_colour_of_its_own():
    """From the builder's [ground_look.*] means, or picked by eye: none falls back to the plain grass."""
    looks = gl._looks(CONFIG)
    textures = {t for by in CHOICES.values() for tex, _ in by.values() for t in tex}
    textures |= {t for s in STYLES for tex, _ in land_cover_textures(s).values() for t in tex}
    plain = {t for t in textures if t.rsplit("/", 1)[-1] not in looks and t.rsplit("/", 1)[-1] not in gl.FALLBACK}
    assert not plain


def test_a_look_has_the_stages_choices_and_a_colour_for_every_code():
    cfg = dict(DEFAULTS, **STYLES["greece"], dirt_slope_deg=30.0)
    got = gl.look(cfg, CONFIG)
    assert set(got["classes"]) == set(CHOICES) and got["dirt_slope_deg"] == 30.0
    assert got["terrain"] == "GRS+" and "GRS+" not in got["codes"]
    codes = {s.code for s in SURFACES.values()} | {c for m, (c, _) in OTHER_MESH_MATERIALS.items() if m != "terrain"}
    assert set(got["codes"]) == codes
    assert got["codes"]["DB0+"] == got["classes"]["verge"]  # the verge, as the builder's codes_verge
    assert got["codes"]["DitchEarth"] == got["classes"]["dirt"]
    assert got["codes"]["TSD+"] == gl.TARMAC and got["codes"]["GM0+"] == gl.GRAVEL
    other = gl.look(dict(DEFAULTS, **STYLES["wales"]), CONFIG)
    assert got["classes"]["verge"] != other["classes"]["verge"]  # pebbles, not gravel on soil


def test_the_land_cover_map_as_a_picture(tmp_path):
    ir = tmp_path / "ir_x"
    folder = ir / "render" / "land_cover"
    folder.mkdir(parents=True)
    grid = np.array([[0, 1], [2, 0], [1, 1]], np.uint8)  # 3 rows (north first), 2 columns
    (folder / "cover.u8.gz").write_bytes(gzip.compress(grid.tobytes()))
    m = {"grid": "cover.u8.gz", "width": 2, "height": 3, "cell_m": 1.0, "min_x": -5.0, "min_z": 10.0,
         "classes": ["", "meadow", "forest"]}  # fmt: skip
    (folder / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    got = gl.cover_image(ir, {"meadow": "#102030", "forest": "#405060"}, tmp_path / "viewer")
    assert got["bounds_xz"] == [-5.0, 10.0, -3.0, 13.0]
    px = np.asarray(Image.open(got["path"]))
    assert px.shape == (3, 2, 4)
    assert tuple(px[0, 1]) == (0x10, 0x20, 0x30, 255) and tuple(px[1, 0]) == (0x40, 0x50, 0x60, 255)
    assert px[0, 0, 3] == 0 and px[1, 1, 3] == 0  # no class: clear
    again = gl.cover_image(ir, {"meadow": "#102030", "forest": "#405060"}, tmp_path / "viewer")
    assert again["path"] == got["path"]
    other = gl.cover_image(ir, {"meadow": "#ffffff", "forest": "#405060"}, tmp_path / "viewer")
    assert other["path"] != got["path"] and not Path(got["path"]).exists()  # another style: a new picture
    assert gl.cover_image(tmp_path / "none", {}, tmp_path / "viewer") is None


def test_the_scene_has_a_ground_look_only_when_the_stage_draws_the_games_textures(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from acr_map_generator.builds import scene3d

    st = SimpleNamespace(area=SimpleNamespace(data_dir=tmp_path / "data"))
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: "")
    assert scene3d._native_ground("x", st, {}, tmp_path / "ir")["enabled"] is False  # the view can still switch to it
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: '[native_ground]\nenabled = true\nrock = "lichen"\n')
    got = scene3d._native_ground("x", st, {}, tmp_path / "ir")
    assert got["cover"] is None and got["rock_slope_deg"] == DEFAULTS["rock_slope_deg"] and got["worn"] == []
    assert got["classes"]["rock"] == gl.FALLBACK["T_LichenedRockVclkdculw_B"]
    text = "[native_ground]\nenabled = true\nland_cover = true\n"
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: text)
    assert scene3d._native_ground("x", st, {}, tmp_path / "ir")["cover"] is None  # no map in the Stage IR


def test_the_edge_is_worn_beside_the_asphalt_looks_that_have_one():
    """The builder's road_edge: in its asphalt looks, not Greece's, and not on gravel. A stretch without a look of its
    own takes the stage's main look (its menu surface) or its kind's."""
    seg = lambda a, b, surface, style: {"from": a, "to": b, "surface": surface, "style": style}  # noqa: E731
    ir = {
        "location": {"surface": "Tarmac"},
        "surface_segments": [
            seg(0, 100, "TarmacSmooth", "tarmac_alsace_dark"),
            seg(100, 150, "TarmacSmooth", "tarmac_montecarlo"),  # runs on: one stretch
            seg(150, 300, "GravelFine", "gravel_fine"),
            seg(300, 400, "TarmacSmooth", "tarmac_greece"),  # Greece's asphalt has no worn edge
            seg(400, 500, "TarmacSmooth", None),  # the main look
            seg(500, 600, "GravelHard", None),  # Hafren's gravel
        ],
    }
    got = gl.worn_edges(ir, "tarmac_alsace", VISUALS)
    assert got["worn"] == [[0, 150], [400, 500]]
    assert set(got["open"]) == {"DitchEarth", "DB0+", "VergeEdge"}
    assert gl.worn_edges(ir, "tarmac_greece", VISUALS)["worn"] == [[0, 150]]
    assert gl.worn_edges({}, None, VISUALS)["worn"] == []


def test_the_textures_the_view_may_read_are_all_those_a_look_can_have():
    used = {t for by in CHOICES.values() for tex, _ in by.values() for t in tex}
    used |= {t for s in STYLES for tex, _ in land_cover_textures(s).values() for t in tex}
    assert used | set(LINING_TEXTURES) == TEXTURES
    assert len({t.rsplit("/", 1)[-1] for t in TEXTURES}) == len(TEXTURES)  # kept as files by this name


def test_each_class_has_its_textures_by_the_builders_repeat():
    cfg = dict(DEFAULTS, **STYLES["greece"], tile_scale=2.0, mixed=True)
    got = gl.look(cfg, CONFIG)["textures"]["classes"]
    own, looks = gl._config(CONFIG)["native_ground"], gl._looks(CONFIG)
    for c, by in CHOICES.items():
        assert [x["texture"] for x in got[c]] == list(by[cfg[c]][0])
        assert len(got[c]) <= 2  # what the page's material mixes
    for x in got["grass"]:
        look = looks[x["texture"].rsplit("/", 1)[-1]]
        assert x["tile_m"] == 2.0 * look["tile_m"] and x["tint"] == look["tint"]
    for c in ("verge", "rock"):  # never mixed by the builder: plain, by the class's own repeat
        assert all(
            (x["tile_m"], x["saturation"], x["tint"]) == (2.0 * own[f"tile_{c}_m"], 1.0, [1, 1, 1]) for x in got[c]
        )
    plain = gl.look(dict(cfg, mixed=False), CONFIG)["textures"]["classes"]
    assert all(x["tile_m"] == 2.0 * own["tile_grass_m"] and x["saturation"] == 1.0 for x in plain["grass"])


def test_each_colour_of_the_land_cover_picture_has_its_textures():
    for style in STYLES:
        cfg = dict(DEFAULTS, **STYLES[style])
        cover = gl.look(cfg, CONFIG)["textures"]["cover"]
        sets = {tuple(tex) for tex, _ in land_cover_textures(style).values()}
        assert {tuple(x["texture"] for x in v) for v in cover.values()} == sets, style
        assert all(len(v) <= 2 for v in cover.values())


def test_the_codes_drawn_as_a_class_are_named():
    got = gl.look(dict(DEFAULTS), CONFIG)
    assert got["code_classes"]["DB0+"] == "verge" and got["code_classes"]["GroundRock"] == "rock"
    assert "TSD+" not in got["code_classes"]  # the road: its plain colour
    assert all(got["codes"][code] == got["classes"][c] for code, c in got["code_classes"].items())


def test_ditches_and_the_strip_are_in_the_builders_textures_whatever_the_look():
    """[textured] ground_look_<code> in the builder's visuals.toml: the Ground look's choices do not change them."""
    for style in ("wales", "greece"):
        got = gl.look(dict(DEFAULTS, **STYLES[style], tile_scale=2.0), CONFIG)
        linings = {c: (x["texture"].rsplit("/", 1)[-1], x["tile_m"]) for c, (x,) in got["textures"]["linings"].items()}
        assert linings["DitchEarth"] == ("T_TrampledSoil_BC", 3.0)
        assert linings["DitchDirtDark"] == ("T_ForestPathXdmpferga_B", 2.0)
        assert linings["VergeEdge"] == linings["DitchGravel"] == ("T_GravelOnSoil_00_BC", 2.0)
        assert "DB0+" not in linings and "RoadLine" not in linings
    own = {c for m, (c, _) in OTHER_MESH_MATERIALS.items() if m not in ("terrain", "verge", "road_line")}
    assert set(linings) == own  # the view may read each of them (LINING_TEXTURES)
