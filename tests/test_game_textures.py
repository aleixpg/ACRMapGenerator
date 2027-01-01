"""The game's files for the 3D view and the command line (install/game_textures.py): read once from each build of the game, kept, and
why some are missing. No game and no builder: a Python script stands for acr-textures."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

from acr_map_generator import cli, install
from acr_map_generator.core.files import run_text
from acr_map_generator.gui.api import Api
from acr_map_generator.install import game_textures as gt
from acr_map_generator.install import lock, needs, status
from acr_map_generator.native_terrain_texturing import TEXTURES

GRASS, SOIL, ROCK = sorted(TEXTURES)[:3]
MODEL, MATERIAL = "/Game/Props/Walls/SM_Wall", "/Game/Props/Walls/MI_Wall"
FILES = {
    "acr/Content/Props/Walls/SM_Wall.uasset": 10,
    "acr/Content/Props/Walls/T_Wall.ubulk": 20,
    "acr/Content/Maps/Alsace.umap": 30,
    "Engine/Content/Shapes/Cube.uasset": 40,
    "Engine/Plugins/FX/Niagara/Content/Wall/P_Dust.uasset": 50,
    "acr/Config/DefaultGame.ini": 60,
}

TOOL = """
import json, struct, sys
from pathlib import Path
a = sys.argv[1:]
here = Path(__file__).parent
said = {a[i]: a[i + 1] for i in range(0, len(a), 2)}
if "--files" in said:
    (here / "listed").open("a").write("x")
    Path(said["--files"]).write_text((here / "files").read_text())
    sys.exit()
wanted = [line.split("\\t") for line in Path(said["--list"]).read_text().splitlines()]
with open(here / "calls", "a") as f:
    f.write(" ".join(p for p, _ in wanted) + "\\n")
if (here / "broken").exists():
    sys.exit("\\n  the game's files cannot be read\\n")
for n, (p, most) in enumerate(wanted):
    name = p.rsplit("/", 1)[-1]
    out = Path(said["--out"])
    if (here / f"no-{name}").exists():
        print((here / f"no-{name}").read_text().replace("P", p))
    elif p[0] != "/":
        (out / f"{n}.raw").write_bytes(f"bytes of {p}".encode() if "empty" not in p else b"")
    elif name.endswith(".json"):
        (out / f"{n}.json").write_text(json.dumps([{"Package": p}]))
    elif name.startswith(("SM_", "MI_")):
        h = json.dumps({"materials": [{"textures": {"Bark": "/Game/Foliage/T_Bark", "Odd": "/Engine/T_White"}}]}).encode()
        (out / f"{n}.model").write_bytes(b"ACRM" + struct.pack("<I", len(h)) + h + b"arrays")
    else:
        (out / f"{n}.dds").write_bytes(f"{name} of {said['--usmap']} up to {most}".encode())
"""


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """The game's PC: a work folder and the usmap of the game's build; `dotnet publish` writes TOOL as acr-textures."""
    game, work = tmp_path / "game", tmp_path / "work"
    game.mkdir()
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(needs, "usmap", lambda game, work: (work / "build-1.usmap", False))
    monkeypatch.setattr(needs, "dotnet_sdk", lambda: "10.0.100")
    monkeypatch.setattr(gt.prebuilt, "there", lambda: False)

    def run(cmd, **kw):
        if cmd[0] != "dotnet":
            return run_text([sys.executable, *cmd], **kw)
        out = Path(cmd[cmd.index("-o") + 1])
        assert Path(cmd[2]).is_file()
        if (work / "no-build").exists():
            return subprocess.CompletedProcess(cmd, 1, "\nerror CS1002\n", "")
        out.mkdir(parents=True, exist_ok=True)
        (out / "acr-textures.exe").write_text(TOOL, encoding="utf-8")
        with open(work / "builds", "a") as f:
            f.write("built\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(gt, "run_text", run)
    return work


def tool_file(work, name):
    return work / "bin" / "acr-textures" / name


def calls(work):
    """What the tool was asked, a line each time."""
    f = tool_file(work, "calls")
    return f.read_text().splitlines() if f.exists() else []


def refuse(pc, texture, line):
    """The tool says this line of the texture (P: its path) and does not write it."""
    f = tool_file(pc, f"no-{texture.rsplit('/', 1)[-1]}")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(line)


def test_the_textures_are_read_once_from_each_build_of_the_game(pc, monkeypatch):
    first = gt.read([GRASS, SOIL])
    assert set(first.files) == {GRASS, SOIL} and first.why == ""
    assert b"build-1" in first.files[GRASS].read_bytes()
    assert gt.read([GRASS, SOIL]).files == first.files and len(calls(pc)) == 1
    gt.read([GRASS, ROCK])  # only the one not kept
    assert calls(pc)[1].split() == [ROCK]
    monkeypatch.setattr(needs, "usmap", lambda game, work: (work / "build-2.usmap", False))
    assert set(gt.kept([GRASS])) == {GRASS}  # shown until the new ones are there
    new = gt.read([GRASS])
    assert b"build-2" in new.files[GRASS].read_bytes() and new.files[GRASS] != first.files[GRASS]
    assert not first.files[GRASS].exists() and first.files[SOIL].exists()


def test_after_a_game_update_one_that_cannot_be_read_stays_as_it_was(pc, monkeypatch):
    first = gt.read([GRASS, SOIL]).files
    monkeypatch.setattr(needs, "usmap", lambda game, work: (work / "build-2.usmap", False))
    refuse(pc, GRASS, "unread P: the file is in use")
    refuse(pc, SOIL, "unread P: the file is in use")
    got = gt.read([GRASS, SOIL])
    assert got.files == first and got.why == "failed"
    assert first[GRASS].is_file()
    assert gt.missing([GRASS, SOIL], "build-2") == [GRASS, SOIL]


def test_two_apps_keep_their_textures_side_by_side(pc, tmp_path):
    def app(texture):
        for i in range(15):
            f = tmp_path / f"{texture.rsplit('/', 1)[-1]}-{i}"
            f.write_text(f"{texture} {i}")
            gt.keep({texture: (f, "1")})

    threads = [threading.Thread(target=app, args=(t,)) for t in (GRASS, SOIL, ROCK)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {p: f.read_text() for p, f in gt.kept([GRASS, SOIL, ROCK]).items()} == {
        t: f"{t} 14" for t in (GRASS, SOIL, ROCK)
    }


def test_a_texture_that_could_not_be_read_is_said_and_tried_again(pc):
    refuse(pc, SOIL, "unread P: the file is in use")
    got = gt.read([GRASS, SOIL])
    assert set(got.files) == {GRASS}
    assert (got.why, got.detail) == ("failed", f"unread {SOIL}: the file is in use")
    assert set(gt.entries([GRASS, SOIL])) == {GRASS}
    tool_file(pc, f"no-{SOIL.rsplit('/', 1)[-1]}").unlink()
    got = gt.read([GRASS, SOIL])
    assert set(got.files) == {GRASS, SOIL} and got.why == ""
    assert calls(pc)[1].split() == [SOIL]


def test_the_tool_is_built_when_its_sources_change(pc, tmp_path, monkeypatch):
    builder = tmp_path / "builder"
    shutil.copytree(install.folders.BUILDER / "tools" / "acr-textures", builder / "tools" / "acr-textures")
    (builder / "tools" / "acr-ref").mkdir()
    for f in ("acr-ref/OodleFile.cs", "acr-ref/GameMesh.cs", "Directory.Build.props"):
        shutil.copy(install.folders.BUILDER / "tools" / f, builder / "tools" / f)
    monkeypatch.setattr(install.folders, "BUILDER", builder)
    gt.read([GRASS])
    gt.read([SOIL])
    assert (pc / "builds").read_text() == "built\n"
    (builder / "tools" / "acr-textures" / "Program.cs").write_text("other")
    gt.read([ROCK])
    assert (pc / "builds").read_text() == "built\n" * 2


def test_the_windows_packages_tool_is_run_from_the_package(pc, tmp_path, monkeypatch):
    exe = tmp_path / "prebuilt" / "acr-textures" / "acr-textures.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text(TOOL, encoding="utf-8")
    monkeypatch.setattr(gt.prebuilt, "DIR", tmp_path / "prebuilt")
    monkeypatch.setattr(gt.prebuilt, "there", lambda: True)
    monkeypatch.setattr(needs, "dotnet_sdk", lambda: None)
    assert set(gt.read([GRASS]).files) == {GRASS} and not (pc / "builds").exists()


def test_an_install_can_run_meanwhile(pc):
    with lock.held(pc):
        assert gt.read([GRASS]).why == ""


def test_a_lock_waits_for_the_other_app(tmp_path):
    file, order, taken = tmp_path / "a" / "x.lock", [], threading.Event()

    def other():
        with lock.waited(file, "taken", wait=0):
            taken.set()
            time.sleep(0.3)
            order.append("other")

    t = threading.Thread(target=other)
    t.start()
    assert taken.wait(5)
    with pytest.raises(RuntimeError, match="taken"), lock.waited(file, "taken", wait=0):
        pass
    with lock.waited(file, "taken", wait=20):
        order.append("this one")
    t.join()
    assert order == ["other", "this one"]


def test_the_tool_makes_no_stage_out_of_date():
    """status.builder_content: a change to what makes a stage's container has every stage installed again."""
    assert not [g for g in status.BUILDER_SOURCES if "acr-textures" in g]


@pytest.mark.parametrize(
    "path",
    [
        "../../etc/passwd",
        "/Game/../../x",
        "C:/Windows/win.ini",
        "acr/../x.ini",
        "/etc",
        "a\\b/c",
        "acr/x\n",
        "/Game/A\tB",
        "",
    ],
)
def test_nothing_but_a_file_of_the_game_has_a_name(pc, path):
    assert gt.read([path]).files == {} and calls(pc) == []


def test_any_file_of_the_game_can_be_asked_for(pc):
    raw, whole = "acr/Content/Props/Walls/SM_Wall.uasset", f"{MODEL}.json"
    car, sphere = "/Game/Cars/T_Paint", "/Engine/Shapes/T_Sphere"
    got = gt.read([MODEL, MATERIAL, whole, raw, car, sphere])
    assert got.why == "" and {p: f.suffix for p, f in got.files.items()} == {
        MODEL: ".model", MATERIAL: ".model", whole: ".json", raw: ".raw", car: ".dds", sphere: ".dds",
    }  # fmt: skip
    assert got.files[raw].read_bytes() == f"bytes of {raw}".encode()
    assert json.loads(got.files[whole].read_text()) == [{"Package": whole}]
    assert gt.read([MODEL, whole, raw, car]).files.items() <= got.files.items() and len(calls(pc)) == 1


def test_one_too_large_or_empty_is_said(pc, monkeypatch):
    got = gt.read(["acr/empty.ini", GRASS])
    assert set(got.files) == {GRASS} and got.why == "failed" and "acr/empty.ini: it is empty" in got.detail
    monkeypatch.setattr(gt, "MOST", 5)
    assert gt.read([SOIL]).files == {}


@pytest.fixture
def listed(pc):
    f = tool_file(pc, "files")
    f.parent.mkdir(parents=True)
    f.write_text("".join(f"{p}\t{n}\n" for p, n in FILES.items()))
    return f


def test_files_are_found_by_words_of_their_name(pc, listed, monkeypatch):
    def names(text):
        return [n for n, _ in gt.find(text).files]

    assert gt.find("props WALL sm_").files == [[MODEL, 10]]
    assert names("wall") == [
        "/Game/Props/Walls/SM_Wall",
        "/Niagara/Wall/P_Dust",
        "acr/Content/Props/Walls/T_Wall.ubulk",
    ]
    assert names("/game/*alsace") == ["/Game/Maps/Alsace"] and names("/engine/") == ["/Engine/Shapes/Cube"]
    assert names(".ini") == ["acr/Config/DefaultGame.ini"] and names(".uasset sm_") == [MODEL]
    assert gt.find("nothing") == gt.Names()
    assert all(gt.WANTED.fullmatch(n) for n in names("*"))  # each can be asked for
    assert tool_file(pc, "listed").read_text() == "x"  # asked of the game once
    monkeypatch.setattr(gt, "FIND_MOST", 2)
    assert len(names("*")) == 2 and gt.find("*").total == len(FILES)
    monkeypatch.setattr(needs, "usmap", lambda game, work: (work / "build-2.usmap", False))
    listed.write_text("acr/Content/New.uasset\t1\n")
    assert names("*") == ["/Game/New"]


def test_why_nothing_can_be_found(pc, monkeypatch):
    assert gt.find("x").why == "failed"  # no list: the tool stops
    monkeypatch.setattr(needs, "usmap", lambda game, work: (None, False))
    assert gt.find("x").why == "prepare"
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    assert gt.find("x").why == "game"


def test_the_command_line_finds_and_gets_them(pc, listed, tmp_path, monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["acr-map-generator", "game-files", *args])
        cli.main()
        return capsys.readouterr().out.splitlines()

    monkeypatch.setattr(cli, "migrate_old_work", lambda: None)
    assert run("find", "sm_", "wall") == [f"{MODEL}\t10"]
    out, raw = tmp_path / "out", "acr/Config/DefaultGame.ini"
    run("extract", MODEL, f"{MODEL}.json", raw, GRASS, "--out", str(out))
    assert (out / "Game/Props/Walls/SM_Wall.model").is_file() and (out / "Game/Props/Walls/SM_Wall.json").is_file()
    assert (out / raw).read_text() == f"bytes of {raw}" and (out / f"{GRASS[1:]}.dds").is_file()
    assert run("extract", GRASS) == [f"{GRASS}\t{gt.kept([GRASS])[GRASS]}"]
    with pytest.raises(SystemExit):
        run("extract", "../x")
    assert "not read: ../x" in capsys.readouterr().err


def test_a_kept_file_that_is_gone_or_cut_short_is_read_again(pc):
    files = gt.read([GRASS, SOIL]).files
    files[GRASS].unlink()
    files[SOIL].write_bytes(b"x")
    assert gt.kept([GRASS, SOIL]) == {}
    assert set(gt.read([GRASS, SOIL]).files) == {GRASS, SOIL}


@pytest.mark.parametrize("index", ["", "[]", '{"x": 1}', f'{{"{GRASS}": ["../../x", 1, "b"]}}', f'{{"{GRASS}": null}}'])
def test_an_index_that_is_not_one_is_as_none(pc, index):
    gt.folder().mkdir(parents=True)
    (gt.folder() / "index.json").write_text(index)
    assert gt.kept([GRASS]) == {}
    assert set(gt.read([GRASS]).files) == {GRASS}


def test_why_there_are_none(pc, monkeypatch):
    def why():
        got = gt.read([GRASS])
        return got.why, got.detail

    pc.mkdir()
    (pc / "no-build").touch()
    assert why() == ("failed", "acr-textures could not be built: error CS1002")
    monkeypatch.setattr(needs, "dotnet_sdk", lambda: None)
    assert why() == ("prepare", "")
    (pc / "no-build").unlink()
    monkeypatch.setattr(needs, "dotnet_sdk", lambda: "10.0.100")
    tool_file(pc, "broken").parent.mkdir(parents=True, exist_ok=True)
    tool_file(pc, "broken").touch()
    assert why() == ("failed", "the game's files cannot be read")
    monkeypatch.setattr(needs, "usmap", lambda game, work: (None, False))
    assert why() == ("prepare", "")
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    assert why() == ("game", "")
    assert not (gt.folder() / "index.json").exists()


def test_those_kept_stay_without_the_game(pc, monkeypatch):
    files = gt.read([GRASS]).files
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    got = gt.read([GRASS, SOIL])
    assert got.files == files and got.why == "game"


def test_the_window_gets_an_address_for_each(pc):
    api = Api()
    assert api.ground_textures([GRASS])["urls"] == {} and calls(pc) == []  # nothing is read before it is asked for
    got = api.ground_textures([GRASS], True)
    assert set(got["urls"]) == {GRASS} and got["why"] == ""
    assert api.ground_textures([GRASS])["urls"] == got["urls"]
    with urlopen(got["urls"][GRASS]) as r:
        assert r.read() == gt.kept([GRASS])[GRASS].read_bytes()
        assert r.headers["Access-Control-Allow-Origin"] == "*"


def test_the_index_holds_no_folder_of_this_pc(pc, tmp_path):
    gt.read([GRASS])
    text = (gt.folder() / "index.json").read_text()
    assert str(tmp_path) not in text and set(json.loads(text)) == {GRASS}


def test_a_model_brings_the_textures_its_materials_name(pc):
    bark = "/Game/Foliage/T_Bark"
    file = gt.read([MODEL]).files[MODEL]
    assert file.suffix == ".model" and gt.model_materials(file)[0]["textures"]["Bark"] == bark
    files = gt.read([bark, GRASS]).files
    assert files[bark].read_bytes().endswith(b"up to 1024") and files[GRASS].read_bytes().endswith(b"up to 0")


def test_a_damaged_file_is_read_again(pc):
    file = gt.read([GRASS]).files[GRASS]
    right = file.read_bytes()
    file.write_bytes(right[::-1])
    os.utime(file, ns=(1, 1))
    assert gt.read([GRASS]).files[GRASS].read_bytes() == right


def test_the_tool_takes_the_oodle_library_an_install_has(pc):
    """Offline, the user has put it beside acr-ref and acr-additive (builder/docs/troubleshooting.md)."""
    (pc / "bin" / "acr-ref").mkdir(parents=True)
    (pc / "bin" / "acr-ref" / gt.OODLE).write_text("library")
    gt.read([GRASS])
    assert tool_file(pc, gt.OODLE).read_text() == "library"
    (pc / "bin" / "acr-ref" / gt.OODLE).write_text("a good one")  # the first was damaged
    gt.read([SOIL])
    assert tool_file(pc, gt.OODLE).read_text() == "a good one"
    tool_file(pc, gt.OODLE).write_text("the tool's own")  # downloaded since, in place of the copy
    gt.read([ROCK])
    assert tool_file(pc, gt.OODLE).read_text() == "the tool's own"


def test_an_oodle_library_that_could_not_be_replaced_is_tried_again(pc, monkeypatch):
    theirs = pc / "bin" / "acr-ref" / gt.OODLE
    theirs.parent.mkdir(parents=True)
    theirs.write_text("damaged")
    gt.read([GRASS])
    theirs.write_text("a good one")

    def in_use(self, to):
        raise PermissionError("in use")

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", in_use)
        gt.read([SOIL])
    assert tool_file(pc, gt.OODLE).read_text() == "damaged"
    gt.read([SOIL])
    assert tool_file(pc, gt.OODLE).read_text() == "a good one"


def test_the_tools_own_oodle_library_does_not_become_a_copy(pc):
    theirs = pc / "bin" / "acr-ref" / gt.OODLE
    for file in (theirs, tool_file(pc, gt.OODLE)):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("the right one")
    gt.read([GRASS])
    theirs.write_text("damaged since")
    gt.read([SOIL])
    assert tool_file(pc, gt.OODLE).read_text() == "the right one"


def test_models_kept_from_an_older_version_of_the_tool_are_read_again(pc, monkeypatch):
    model = MODEL
    with monkeypatch.context() as m:
        m.setattr(gt, "MODEL_FORMAT", "models 1")
        gt.read([model, GRASS])
    assert set(gt.kept([model])) == {model}  # shown until it is
    gt.read([model, GRASS])
    assert calls(pc)[1].split("\t")[0] == model
    gt.read([model, GRASS])
    assert len(calls(pc)) == 2


def test_a_repaired_model_names_its_textures_again(pc):
    file = gt.read([MODEL]).files[MODEL]
    size = file.stat().st_size
    file.write_bytes(bytes(size))
    assert gt.model_materials(file) == []
    os.utime(file, ns=(1, 1))
    assert gt.model_materials(gt.read([MODEL]).files[MODEL])[0]["textures"]["Bark"] == "/Game/Foliage/T_Bark"


def test_two_files_with_the_same_content(pc, tmp_path):
    for t in (GRASS, SOIL):
        (tmp_path / "f").write_text("same")
        gt.keep({t: (tmp_path / "f", "1")})
    gt.kept([GRASS])[GRASS].unlink()
    assert gt.kept([GRASS, SOIL])[SOIL].read_text() == "same"


def test_what_was_read_before_a_failure_is_kept(pc, monkeypatch):
    monkeypatch.setattr(gt, "BATCH", 1)
    run, times = gt.run_text, []

    def slow(cmd, **kw):
        if cmd[0] != "dotnet":
            times.append(cmd)
            if len(times) == 2:
                raise subprocess.TimeoutExpired(cmd, 240)
        return run(cmd, **kw)

    monkeypatch.setattr(gt, "run_text", slow)
    got = gt.read([GRASS, SOIL])
    assert set(got.files) == {GRASS} and got.why == "failed"
    assert set(gt.read([GRASS, SOIL]).files) == {GRASS, SOIL}


def test_the_textures_of_a_road_are_read_at_their_full_size():
    from acr_map_generator.builds import ground_look

    styles = ground_look.road_styles(ground_look._builder_config("visuals.toml"))
    assert gt.WANTED.fullmatch(styles["tarmac"]["road"]) and styles["tarmac"]["road_uv0_along_m"] == 3.84
    assert styles["gravel_dirt"]["soil_texture_1"] in gt.TEXTURES
    assert styles["gravel_dirt"]["soil_Layer1Tile"] == [1.5, 1.5]


def test_a_material_is_kept_as_a_model_is(pc):
    files = gt.read([MATERIAL]).files
    assert files[MATERIAL].suffix == ".model"
    assert gt.model_materials(files[MATERIAL])[0]["textures"]["Bark"] == "/Game/Foliage/T_Bark"
