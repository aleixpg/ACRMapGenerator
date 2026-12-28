"""The style of a location's generated menu logo (logo_style.py), kept in the project file's [location]."""

import base64
import shutil
import sys
import tomllib
from pathlib import Path

import pytest

from acr_map_generator import logo_style
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.install import stage_spec

ASSETS = Path(__file__).resolve().parents[1] / "builder" / "assets" / "rally-plate"


def test_every_style_has_its_background_in_the_builder():
    assert {p.name for p in ASSETS.glob("banner-round-*.png")} == {f"banner-round-{s}.png" for s in logo_style.STYLES}
    assert logo_style.DEFAULT in logo_style.STYLES


def test_the_style_of_a_location():
    assert logo_style.style({}) == logo_style.DEFAULT
    assert logo_style.style({"logo_style": "petrol-white"}) == "petrol-white"
    with pytest.raises(ValueError, match="mars"):
        logo_style.style({"logo_style": "mars"})


def test_the_choice_is_kept_in_the_project_file(tmp_path):
    project = tmp_path / "vissi"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text(stage_mod.location_text({"id": "vissi", "name": "Vissi", "country": "EE"}), encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    assert logo_style.read(project) == logo_style.DEFAULT
    assert logo_style.write(project, "navy-white")
    assert logo_style.read(project) == "navy-white"  # as 7 · Menu shows it
    assert logo_style.read(project, draft=False) == logo_style.DEFAULT and f.read_text(encoding="utf-8") == before
    assert logo_style.write(project, "green-gold")
    assert not logo_style.write(project, "green-gold")  # no change
    assert logo_style.has_draft(project)
    assert logo_style.save_draft(project)  # the project's Save
    assert not logo_style.has_draft(project) and not (project / logo_style.DRAFT_DIR).exists()
    assert f.read_text(encoding="utf-8").count("logo_style = ") == 1
    loc = stage_mod.read_location(project)
    assert stage_mod.LocationInfo(**loc).logo_style == "green-gold"  # the stage files' [location] takes it
    assert logo_style.write(project, logo_style.DEFAULT) and logo_style.save_draft(project)
    assert f.read_text(encoding="utf-8") == before  # the default: the key goes
    with pytest.raises(ValueError):
        logo_style.write(project, "mars")


def test_info_shows_an_unknown_choice_as_the_default(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    stage_mod.location_file(project).write_text(
        '[location]\nid = "p"\nname = "P"\nlogo_style = "mars"\n', encoding="utf-8"
    )
    i = logo_style.info(project)
    assert i["choice"] == logo_style.DEFAULT and "mars" in i["error"] and i["own"] is None
    (project / "logo.png").write_bytes(b"png")
    i = logo_style.info(project)
    assert i["own"].endswith("logo.png") and i["own_where"] == "project" and i["own_key"]
    assert i["frame"] and i["tag"]
    assert logo_style.remove_own(project) and logo_style.info(project)["own"] is None
    assert not logo_style.remove_own(project)


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None, reason="needs PowerShell 7 on Windows (System.Drawing)"
)
def test_an_own_image_is_kept_as_the_projects_logo_png(tmp_path):
    from PIL import Image

    src = tmp_path / "mine.jpg"
    Image.new("RGB", (300, 120), (200, 30, 30)).save(src)
    project = tmp_path / "p"
    project.mkdir()
    dst = logo_style.save_own(project, src)
    assert dst == project / logo_style.DRAFT_DIR / "logo.png" and not dst.with_name("logo.png.part").exists()
    assert logo_style.own_logo(project) is None and logo_style.own_logo(project, draft=True) == dst
    assert logo_style.save_draft(project)  # the project's Save
    dst = project / "logo.png"
    with Image.open(dst) as im:
        assert im.format == "PNG" and im.size == (300, 120)
    builder = Path(__file__).parents[1] / "builder"
    for opts in (
        {},
        {"frame": False},
        {"style": "navy-white", "tag": False},
        {"zoom": 2.0, "x": -0.3, "y": 0.1},
        {"zoom": 0.3, "rotate": 25.0, "background": "#ffffff", "text": True, "text_colour": "black", "name": "Vissi"},
    ):
        assert logo_style.own_preview(builder, dst, **opts).startswith("data:image/png;base64,")


def test_how_an_own_logo_is_shown_is_kept_in_the_project_file(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n\n[install]\nedge_posts = true\n', encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    on = {
        "frame": True,
        "tag": True,
        "zoom": 1.0,
        "x": 0.0,
        "y": 0.0,
        "rotate": 0.0,
        "background": None,
        "text": False,
        "text_colour": "white",
        "text_y": 0.0,
    }
    assert logo_style.read_frame(project) == on
    assert logo_style.write_frame(project, True, False, 1.5, -0.25, 0.123456, "#FFAA00", -30, True, "black")
    assert logo_style.read_frame(project) == {
        **on,
        "tag": False,
        "zoom": 1.5,
        "x": -0.25,
        "y": 0.1235,
        "rotate": -30.0,
        "text": True,
        "text_colour": "black",
        "background": "#ffaa00",
    }
    stage_mod.LocationInfo(**tomllib.loads(f.read_text(encoding="utf-8"))["location"])  # the schema takes them
    with pytest.raises(ValueError):
        logo_style.write_frame(project, True, True, background="red")
    assert logo_style.write(project, "navy-white") and logo_style.write_frame(project, False, False)
    assert (
        logo_style.read_frame(project) == {**on, "frame": False, "tag": False}
        and logo_style.read(project) == "navy-white"
    )
    assert logo_style.frame_options({"logo_zoom": 0.05, "logo_x": "a", "logo_y": 99}) == {
        **on,
        "zoom": 0.1,
        "y": 4.0,
    }  # held, or the default
    assert "[install]\nedge_posts = true" in f.read_text(encoding="utf-8")
    assert logo_style.write_frame(project, True, True) and logo_style.write(project, logo_style.DEFAULT)
    assert f.read_text(encoding="utf-8") == before


def test_install_sees_an_own_logo_put_in_or_taken_away(tmp_path):
    from acr_map_generator.install.status import logo_changed

    own = tmp_path / "logo.png"
    own.write_bytes(b"one")
    copy = tmp_path / "ir-logo.png"
    copy.write_bytes(b"one")
    assert not logo_changed({"GenLogo": True}, None)
    assert logo_changed({"GenLogo": True}, own)  # put in
    assert logo_changed({"LogoPng": str(copy)}, None)  # taken away
    assert not logo_changed({"LogoPng": str(copy)}, own)
    own.write_bytes(b"two")
    assert logo_changed({"LogoPng": str(copy)}, own)  # another image
    assert not logo_changed({"Logo": "Sweden"}, own)  # a vanilla row given by hand
    copy.write_bytes(b"two")
    framed = {"LogoPng": str(copy), "LogoFrame": True, "LogoTag": True, "LogoStyle": "navy-white"}
    opts = {"logo_frame": True, "logo_tag": True, "logo_style": "navy-white"}
    assert not logo_changed(framed, own, opts)
    assert logo_changed(framed, own, {**opts, "logo_tag": False})
    assert logo_changed(framed, own, {**opts, "logo_style": "slate-white"})
    assert logo_changed(framed, own, {**opts, "logo_frame": False})
    assert not logo_changed({"LogoPng": str(copy)}, own, {**opts, "logo_frame": False, "logo_style": "slate-white"})
    assert logo_changed(framed, own, {**opts, "logo_zoom": 2.0})
    assert not logo_changed(
        {**framed, "LogoZoom": 2.0, "LogoOffsetX": -0.5}, own, {**opts, "logo_zoom": 2.0, "logo_x": -0.5}
    )


def test_install_passes_how_an_own_logo_is_shown(tmp_path, monkeypatch):
    from acr_map_generator.install import folders

    monkeypatch.setattr(folders, "work_dir", lambda: tmp_path / "work")
    loc = {"id": "vissi", "name": "Vissi", "country": "EE"}
    o = stage_spec.spec_options(loc)
    assert o["logo_frame"] and o["logo_tag"]
    o = stage_spec.spec_options({**loc, "logo_tag": False})
    assert not o["logo_tag"]
    assert not stage_spec.spec_options({**loc, "logo_frame": False})["logo_frame"]
    args = stage_spec.spec_args(Path("ir"), "X", stage_spec.spec_options({**loc, "logo_zoom": 1.5, "logo_x": -0.25}))
    assert "-LogoFrame" in args and "-LogoZoom:1.5" in args and "-LogoOffsetX:-0.25" in args
    assert not any(a.startswith("-LogoOffsetY") for a in args)
    args = stage_spec.spec_args(
        Path("ir"), "X", stage_spec.spec_options({**loc, "logo_rotate": -15, "logo_background": "#123456"})
    )
    assert "-LogoRotate:-15.0" in args and "#123456" in args


def test_install_passes_the_style_to_the_builder():
    options = stage_spec.spec_options({"id": "vissi", "name": "Vissi", "country": "EE", "logo_style": "slate-white"})
    assert options["logo_style"] == "slate-white"


def test_an_own_logo_kept_as_a_template_and_used_for_another_location(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRMG_HOME", str(tmp_path / "home"))
    a, b = tmp_path / "vissi", tmp_path / "otepaa"
    for p in (a, b):
        p.mkdir()
        stage_mod.location_file(p).write_text(
            f'[location]\nid = "{p.name}"\nname = "X"\ncountry = "EE"\n', encoding="utf-8"
        )
    assert logo_style.list_templates() == []
    with pytest.raises(FileNotFoundError):
        logo_style.save_template(a, "Mine")  # no own logo yet
    (a / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nimage")
    logo_style.write(a, "navy-white")
    logo_style.write_frame(a, True, False, 1.5, 0.1, 0, "#ffaa00", 12, True, "black", -20)
    with pytest.raises(ValueError):
        logo_style.save_template(a, "  ")
    pv = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\npreview").decode()
    assert logo_style.save_template(a, "My  club!", pv) == "my-club"
    assert logo_style.save_template(a, "My club!") == "my-club-2"  # the same name: another id
    t1, t2 = logo_style.list_templates()
    assert (t1["id"], t1["name"], t1["style"], t1["preview"]) == ("my-club", "My club!", "navy-white", pv)
    assert t2["preview"] is None
    assert {k: t1[k] for k in ("tag", "zoom", "x", "background", "rotate", "text", "text_colour", "text_y")} == {
        "tag": False, "zoom": 1.5, "x": 0.1, "background": "#ffaa00", "rotate": 12.0, "text": True,
        "text_colour": "black", "text_y": -20.0,
    }  # fmt: skip
    logo_style.apply_template(b, "my-club")
    assert logo_style.own_logo(b) is None and logo_style.own_logo(b, draft=True).read_bytes().endswith(b"image")
    assert logo_style.save_draft(b)
    assert (b / "logo.png").read_bytes() == b"\x89PNG\r\n\x1a\nimage"
    assert (
        logo_style.info(b)["frame_style"] == "navy-white" and logo_style.info(b)["own_used"]
    )  # its frame, not the tiles' style
    assert logo_style.read(b) == logo_style.DEFAULT and logo_style.read_frame(b) == logo_style.read_frame(a)
    for bad in ("../vissi", "nope", ""):
        with pytest.raises((ValueError, FileNotFoundError)):
            logo_style.apply_template(b, bad)
    logo_style.delete_template("my-club")
    assert [t["id"] for t in logo_style.list_templates()] == ["my-club-2"]
    assert (b / "logo.png").is_file()  # a project that used it keeps its logo


def test_the_door_plates_border_is_kept_in_the_project_file(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    assert logo_style.info(project)["plate_border"] is True
    assert logo_style.write_plate_border(project, False) and logo_style.info(project)["plate_border"] is False
    stage_mod.LocationInfo(**tomllib.loads(f.read_text(encoding="utf-8"))["location"])  # the schema takes it
    assert logo_style.write_plate_border(project, True) and f.read_text(encoding="utf-8") == before


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None, reason="needs PowerShell 7 on Windows (System.Drawing)"
)
def test_the_rally_plates_are_drawn_as_the_builder_draws_them():
    from io import BytesIO

    from PIL import Image

    builder = Path(__file__).parents[1] / "builder"
    for border in (True, False):
        got = logo_style.plate_previews(builder, "MAARITSA KÜLA", "navy-white", border)
        sizes = {k: Image.open(BytesIO(base64.b64decode(v.split(",")[1]))).size for k, v in got.items()}
        assert sizes == {"round": (800, 352), "wide": (800, 240)}


def test_a_style_picked_over_an_own_logo_keeps_the_image_and_its_frame(tmp_path):
    from acr_map_generator.install import stage_spec

    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    (project / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nimage")
    assert logo_style.write_frame_style(project, "maroon-white")
    i = logo_style.info(project)
    assert i["own_used"] and i["frame_style"] == "maroon-white" and i["choice"] == logo_style.DEFAULT
    loc = logo_style.location_keys(project, draft=True)
    assert stage_spec.spec_options({"id": "p", "name": "P", **loc})["logo_style"] == "maroon-white"  # the frame's
    logo_style.write(project, "green-gold")
    assert logo_style.write_own_used(project, False)  # the tile picked over the image
    i = logo_style.info(project)
    assert not i["own_used"] and i["own"] and i["frame_style"] == "maroon-white"
    opts = stage_spec.spec_options({"id": "p", "name": "P", **logo_style.location_keys(project, draft=True)})
    assert opts["logo_style"] == "green-gold" and opts["logo_own"] is False
    assert logo_style.location_keys(project) == {}  # install's: saved
    assert logo_style.save_draft(project)
    assert logo_style.location_keys(project)["logo_own"] is False
    stage_mod.LocationInfo(**tomllib.loads(f.read_text(encoding="utf-8"))["location"])  # the schema takes them
    assert logo_style.remove_own(project) and (project / "logo.png").is_file()  # until saved
    assert logo_style.own_logo(project, draft=True) is None and logo_style.info(project)["own"] is None
    assert logo_style.save_draft(project) and not (project / "logo.png").exists()
    assert "logo_own" not in f.read_text(encoding="utf-8")
    assert "logo_frame_style" not in f.read_text(encoding="utf-8")


def test_an_own_image_of_the_door_banner_is_kept_apart_from_the_logo(tmp_path):
    from acr_map_generator.install import stage_spec, status

    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    assert list(logo_style.PARTS) == ["plate"]  # the round sticker is the logo
    assert logo_style.part_file(project, "plate") is None
    assert logo_style.part_args({}, "plate") == "style=charcoal-gold"  # nothing but the logo's style
    with pytest.raises(ValueError):
        logo_style.part_args({}, "sticker")
    (project / "plate.png").write_bytes(b"\x89PNG\r\n\x1a\nplate")
    logo_style.write_part(project, "plate", None, zoom=1.25, x=-0.1, background="#FFFFFF")
    loc = logo_style.location_keys(project, draft=True)
    assert logo_style.part_args(loc, "plate") == "style=charcoal-gold;zoom=1.25;x=-0.1;background=#ffffff"
    assert "plate_style" not in loc  # follows the logo's style until one is picked
    logo_style.write_part(project, "plate", "maroon-white", tag=False, rotate=-10, text=True, text_colour="black",
                          text_y=-12)  # fmt: skip
    assert logo_style.save_draft(project)
    loc = logo_style.location_keys(project)
    assert (
        logo_style.part_args(loc, "plate")
        == "style=maroon-white;tag=false;rotate=-10.0;text=true;text_colour=black;text_y=-12.0"
    )
    assert logo_style.part_spec(logo_style.part_args(loc, "plate")) == {
        "Style": "maroon-white", "Tag": False, "Rotate": -10.0, "Text": True, "TextColour": "black", "TextOffsetY": -12.0
    }  # fmt: skip
    stage_mod.LocationInfo(**tomllib.loads(f.read_text(encoding="utf-8"))["location"])  # the schema takes them
    assert logo_style.read_frame(project) == logo_style.frame_options({})  # the logo's own keys untouched
    opts = stage_spec.spec_options({"id": "p", "name": "P", **loc})
    assert opts["plate_options"].startswith("style=maroon-white;tag=false")
    # installed with the image as it is: up to date; another option or no image: out of date
    spec_loc = {"Plate": {"Png": str(project / "plate.png"), **logo_style.part_spec(opts["plate_options"])}}
    own = logo_style.part_file(project, "plate")
    assert not status.part_changed(spec_loc, "plate", own, opts["plate_options"])
    assert status.part_changed(spec_loc, "plate", own, "style=maroon-white")
    assert status.part_changed({}, "plate", own, opts["plate_options"])
    assert status.part_changed(spec_loc, "plate", None, "")
    assert logo_style.info(project)["plate"]["file"] and "sticker" not in logo_style.info(project)
    assert logo_style.remove_part(project, "plate") and logo_style.remove_part(project, "plate") is False
    assert logo_style.save_draft(project) and not (project / "plate.png").exists()
    assert f.read_text(encoding="utf-8") == before


def test_the_round_sticker_is_drawn_from_the_logo_in_use(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    stage_mod.location_file(project).write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    assert logo_style.logo_spec(project) == {}  # the generated logo
    key = logo_style.plates_key(project)
    (project / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nlogo")
    assert logo_style.plates_key(project) != key  # the round sticker drawn again
    logo_style.write_frame(project, frame=True, tag=False, zoom=1.5, text=True, text_colour="black")
    assert logo_style.logo_spec(project) == {
        "LogoPng": str(project / "logo.png"), "LogoFrame": True, "LogoTag": False, "LogoZoom": 1.5, "LogoOffsetX": 0.0,
        "LogoOffsetY": 0.0, "LogoRotate": 0.0, "LogoText": True, "LogoTextColour": "black", "LogoTextOffsetY": 0.0,
    }  # fmt: skip
    logo_style.write_frame(project, frame=False, tag=True)
    assert logo_style.logo_spec(project) == {"LogoPng": str(project / "logo.png")}  # fitted as it is
    logo_style.write_own_used(project, False)  # a style picked over it
    assert logo_style.logo_spec(project) == {}


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None, reason="needs PowerShell 7 on Windows (System.Drawing)"
)
def test_the_cars_plates_are_drawn_with_the_own_logo_and_banner_image(tmp_path):
    from io import BytesIO

    from PIL import Image

    project = tmp_path / "p"
    project.mkdir()
    stage_mod.location_file(project).write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    Image.new("RGB", (300, 120), (200, 30, 30)).save(project / "logo.png")
    Image.new("RGB", (300, 120), (30, 30, 200)).save(project / "plate.png")
    logo_style.write_frame(project, frame=False, tag=True)
    logo_style.write_part(project, "plate", "navy-white", text=True)
    builder = Path(__file__).parents[1] / "builder"
    got = logo_style.plate_previews(builder, "VISSI", project=project)
    im = {k: Image.open(BytesIO(base64.b64decode(v.split(",")[1]))).convert("RGBA") for k, v in got.items()}
    assert im["round"].size == (800, 352) and im["wide"].size == (800, 240)
    assert im["round"].getpixel((400, 176))[0] > 150  # the red logo, fitted as it is
    assert im["wide"].getpixel((400, 200))[2] > 150  # the blue image covers the banner


def test_the_logos_changes_wait_for_the_projects_save_with_the_menus_pictures(tmp_path):
    from acr_map_generator import menu_pictures

    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    (project / "plate.png").write_bytes(b"saved")
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nmine").decode()
    logo_style.save_own_png(project, png)
    logo_style.write_plate_border(project, False)
    assert logo_style.remove_part(project, "plate") and (project / "plate.png").is_file()
    assert logo_style.part_file(project, "plate") and logo_style.part_file(project, "plate", True) is None
    assert menu_pictures.has_draft(project)  # the app's Save lit
    menu_pictures.draft_place(project, "tile", None, {"zoom": 2})
    menu_pictures.draft_place(project, "tile", None, dict(menu_pictures.DEFAULT))  # the pictures' draft emptied
    assert logo_style.has_draft(project) and (project / logo_style.DRAFT_DIR / "logo.png").is_file()  # the logo's stays
    assert menu_pictures.discard_draft(project)
    assert not menu_pictures.has_draft(project) and not (project / logo_style.DRAFT_DIR).exists()
    assert f.read_text(encoding="utf-8") == before and (project / "plate.png").read_bytes() == b"saved"
    logo_style.save_own_png(project, png)
    logo_style.write_plate_border(project, False)
    assert logo_style.remove_part(project, "plate")
    assert menu_pictures.save_draft(project) == ["logo"]
    assert (project / "logo.png").read_bytes().endswith(b"mine") and not (project / "plate.png").exists()
    assert "plate_border = false" in f.read_text(encoding="utf-8")
    assert not menu_pictures.has_draft(project) and not (project / logo_style.DRAFT_DIR).exists()


def test_the_door_banners_editor_gets_an_image_chosen_before_the_save(tmp_path, monkeypatch):
    # #499: the image chosen waits in 7 · Menu's draft; the editor moving it is drawn from there, not from what is saved
    from types import SimpleNamespace

    from acr_map_generator.gui.api import Api

    project = tmp_path / "p"
    project.mkdir()
    stage_mod.location_file(project).write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    monkeypatch.setattr(stage_mod, "project_dir", lambda lid: project)
    api = Api()
    api._session = SimpleNamespace(location={"id": "p", "name": "P", "country": "EE"})
    assert api.part_layers("plate") == {"image": None}
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nmine").decode()
    logo_style.save_part(project, "plate", data_url=png)
    logo_style.write_part(project, "plate", "maroon-white")
    assert not (project / "plate.png").exists()  # not saved yet
    r = api.part_layers("plate")
    assert r["image"] == png and r["key"].endswith("|maroon-white|P")


@pytest.mark.parametrize(
    "name", ["Captura de pantalla 1.png", "foto (1).jpg", "l'any $x & y;z.png", "Ana López/logo.png"]
)
def test_an_own_image_is_taken_whatever_its_path(tmp_path, name):
    # read by PowerShell from a command line before: a space, an accent or a sign in the path and it was not found
    from PIL import Image

    src = tmp_path / name
    src.parent.mkdir(exist_ok=True)
    Image.new("RGB", (300, 120), (200, 30, 30)).save(src)
    project = tmp_path / "p"
    project.mkdir()
    for dst in (logo_style.save_own(project, src), logo_style.save_part(project, "plate", src=src)):
        with Image.open(dst) as im:
            assert im.format == "PNG" and im.size == (300, 120)
    assert logo_style.info(project)["own"] and logo_style.part_file(project, "plate", draft=True)


def test_an_own_image_is_read_by_what_is_in_it_and_keeps_its_transparency(tmp_path):
    from PIL import Image

    project = tmp_path / "p"
    project.mkdir()
    webp = tmp_path / "downloaded.png"  # a WebP with a PNG's name, as browsers save some
    Image.new("RGBA", (300, 120), (200, 30, 30, 0)).save(webp, format="WEBP", lossless=True)
    with Image.open(logo_style.save_own(project, webp)) as im:
        assert im.mode == "RGBA" and im.getpixel((5, 5))[3] == 0
    exif = Image.Exif()
    exif[0x112] = 6  # a phone held upright
    Image.new("RGB", (300, 120)).save(tmp_path / "phone.jpg", exif=exif)
    with Image.open(logo_style.save_own(project, tmp_path / "phone.jpg")) as im:
        assert im.size == (120, 300)


def test_a_file_that_is_no_image_says_so_and_leaves_no_draft(tmp_path):
    from PIL import Image

    from acr_map_generator import menu_pictures

    project = tmp_path / "p"
    project.mkdir()
    src = tmp_path / "notes.png"
    src.write_bytes(b"text")
    takes = (
        lambda: logo_style.save_own(project, src),
        lambda: logo_style.save_part(project, "plate", src=src),
        lambda: menu_pictures.draft_choose(project, "tile", None, src=src),
    )
    for take in takes:
        with pytest.raises(ValueError, match="notes.png: not an image"):
            take()
    Image.effect_noise((300, 120), 50).save(src)
    src.write_bytes(src.read_bytes()[:9000])  # a download cut off
    for take in takes:
        with pytest.raises(ValueError, match="notes.png: a damaged or incomplete image"):
            take()
    assert not (project / logo_style.DRAFT_DIR).exists()


def test_the_previews_are_drawn_from_copies_so_a_save_meanwhile_does_not_stop_them(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from PIL import Image

    from acr_map_generator.gui.api import Api

    project = tmp_path / "p"
    project.mkdir()
    stage_mod.location_file(project).write_text('[location]\nid = "p"\nname = "P"\ncountry = "EE"\n', encoding="utf-8")
    src = tmp_path / "mine.png"
    Image.new("RGB", (300, 120), (200, 30, 30)).save(src)
    logo_style.save_own(project, src)
    logo_style.save_part(project, "plate", src=src)
    drawn = []

    def pwsh(args, what):  # the project is saved while PowerShell draws
        logo_style.save_draft(project)
        if "-Specs" in args:
            loc = json.loads(Path(args[args.index("-Specs") + 1]).read_text(encoding="utf-8"))["Location"]
            images, out = [loc["LogoPng"], loc["Plate"]["Png"]], Path(args[args.index("-Out") + 1])
            out.mkdir()
            outs = [out / "Preview.round.png", out / "Preview.wide.png"]
        else:
            images, outs = [args[args.index("-In") + 1]], [Path(args[args.index("-Out") + 1])]
        for f in images:
            assert Path(f).read_bytes() and project not in Path(f).parents
        for f in outs:
            f.write_bytes(b"png")
        drawn.append(what)

    monkeypatch.setattr(logo_style, "_pwsh", pwsh)
    logo_style.plate_previews(tmp_path, "P", project=project)
    logo_style.save_own(project, src)
    monkeypatch.setattr(stage_mod, "project_dir", lambda lid: project)
    api = Api()
    api._session = SimpleNamespace(location={"id": "p", "name": "P", "country": "EE"})
    r = api.own_logo_preview()
    assert "error" not in r and r["key"] == logo_style.info(project)["own_key"]  # the image saved is the one drawn
    assert len(drawn) == 2 and (project / "logo.png").is_file() and (project / "plate.png").is_file()
