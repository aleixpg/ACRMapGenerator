"""5 · Install (install.py): names, spec options, what is installed, and the job that runs the builder. No PowerShell,
builder or game: the commands run here are Python."""

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

from acr_map_generator import install


def test_acr_ids_are_the_location_and_stage_names():
    assert install.acr_id("perafort", "perafort_ss1") == "PerafortSS1"
    assert install.acr_id("perafort", "perafort_col_de_lès") == "PerafortColDeLes"
    assert install.acr_id("la_fauge", "la_fauge_ss12") == "LaFaugeSS12"
    assert install.acr_id("3valls", "3valls_ss1") == "Amg3vallsSS1"  # starts with a letter


def test_spec_options_from_the_location():
    assert install.spec_options({"id": "perafort", "name": "Perafort", "country": "ES"}) == {
        "location_row": "Perafort",
        "sky": "spain",
    }
    assert install.spec_options({"id": "x", "name": "Côte d'Or", "country": "BE"})["sky"] == ""  # no sky of its own
    assert install.spec_options({"id": "x", "name": "Côte d'Or"})["location_row"] == "CoteDOr"


def test_every_country_sky_is_a_section_of_the_builder():
    sky = (install.BUILDER / "config" / "sky.toml").read_text(encoding="utf-8")
    sections = set(re.findall(r"^\[([A-Za-z0-9_]+)\]", sky, re.M))
    assert set(install.SKY_BY_COUNTRY.values()) <= sections
    assert install.spec_options({"id": "x", "name": "Estonia", "country": "EE"})["sky"] == "estonia"


def test_spec_arguments(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "work_dir", lambda: tmp_path / "work")
    args = install.spec_args(Path("ir"), "PerafortSS1", {"location_row": "Perafort", "sky": "spain"})
    assert args[args.index("-Id") + 1] == "PerafortSS1"
    assert args[args.index("-ContentRoot") + 1] == install.CONTENT_ROOT
    assert args[args.index("-OutDir") + 1] == str(tmp_path / "work" / "acr" / "specs-ir")
    assert args[args.index("-SkySection") + 1] == "spain"
    assert "-Template" not in args


def test_the_work_folder_is_chosen_in_the_settings(tmp_path, monkeypatch):
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRXS_WORK", raising=False)
    assert install.work_dir() == install.BUILDER / "work"
    monkeypatch.setenv("ACRXS_WORK", str(tmp_path / "env"))
    assert install.work_dir() == tmp_path / "env"
    paths.save_settings({"builder_work": str(tmp_path / "chosen")})
    assert install.work_dir() == tmp_path / "chosen"


def test_the_game_folder_chosen_in_the_settings_is_used(tmp_path, monkeypatch):
    from acr_map_generator import codriver
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRMG_ACR_DIR", raising=False)
    bank = tmp_path / "game" / codriver.BANK
    bank.parent.mkdir(parents=True)
    bank.write_bytes(b"")
    paths.save_settings({"acr_dir": str(tmp_path / "game")})
    assert codriver.find_game() == tmp_path / "game"


@pytest.fixture
def builder(tmp_path, monkeypatch):
    """A game folder with ~mods and a builder work folder; the stages' Stage IRs are in tmp_path/ir/<stage id>."""
    game, work = tmp_path / "game", tmp_path / "work"
    install.mods_dir(game).mkdir(parents=True)
    install.dist_dir(work).mkdir(parents=True)
    install.specs_dir(work).mkdir(parents=True)
    monkeypatch.setattr(install, "game_dir", lambda: game)
    monkeypatch.setattr(install, "work_dir", lambda: work)

    def ir_folder(stage_id):
        f = tmp_path / "ir" / stage_id
        return f if (f / "stage.json").is_file() else None

    monkeypatch.setattr(install, "ir_folder", ir_folder)
    return tmp_path


def _ir(root: Path, stage_id: str, when: float) -> Path:
    f = root / "ir" / stage_id
    f.mkdir(parents=True)
    (f / "stage.json").write_text("{}", encoding="utf-8")
    os.utime(f / "stage.json", (when, when))
    return f


def _installed(root: Path, acr: str, ir: Path, when: float, sky: str = "spain") -> None:
    work, mods = root / "work", install.mods_dir(root / "game")
    spec = {"Id": acr, "IrDir": str(ir), "Location": {"Row": "Perafort", "Template": "Alsace"}}
    if sky:
        spec["SkySection"] = sky
    (install.specs_dir(work) / f"{acr.lower()}.json").write_text(json.dumps(spec), encoding="utf-8")
    for folder in (install.dist_dir(work), mods):
        f = install.container(acr, folder)
        f.write_bytes(b"")
        os.utime(f, (when, when))
    state = install.state_path(work)
    ids = json.loads(state.read_text(encoding="utf-8"))["ids"] if state.is_file() else []
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"ids": [*ids, acr], "registry": "zz_acrmg_registry_1_P"}), encoding="utf-8")


def test_what_is_installed(builder):
    now = time.time()
    opts = {"location_row": "Perafort", "sky": "spain"}
    ir1 = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "PerafortSS1", ir1, now - 50)  # installed after the IR
    ir2 = _ir(builder, "perafort_ss2", now)
    _installed(builder, "PerafortSS2", ir2, now - 50)  # the IR built again since
    _ir(builder, "perafort_ss3", now)  # an IR, not installed
    ir5 = _ir(builder, "perafort_ss5", now - 100)
    _installed(builder, "PerafortSS5", ir5, now - 50, sky="")  # installed without the sky
    stages = [(f"SS{i}", f"perafort_ss{i}") for i in (1, 2, 3, 4, 5)]
    got = install.stage_states(stages, "perafort", opts)
    assert got["SS1"]["state"] == "installed"
    assert got["SS1"]["acr_id"] == "PerafortSS1"
    assert got["SS2"]["state"] == "outdated"
    assert got["SS2"]["why"] == ["the Stage IR was built again"]
    assert got["SS3"]["state"] == "none"
    assert got["SS4"]["state"] == "no_ir"
    assert got["SS5"]["state"] == "outdated"
    assert got["SS5"]["why"] == ["the sky changed"]
    install.container("PerafortSS1", install.mods_dir(builder / "game")).unlink()  # taken out of ~mods by hand
    assert install.stage_states(stages[:1], "perafort", opts)["SS1"]["state"] == "none"


def test_stages_whose_acr_ids_differ_only_in_case_are_refused(builder):
    work, now = builder / "work", time.time()

    def ir(stage: str) -> Path:  # <project>/<stage>/stage_ir/<IR id>/
        f = builder / "perafort" / stage / "stage_ir" / "full"
        f.mkdir(parents=True)
        (f / "stage.json").write_text("{}", encoding="utf-8")
        return f

    ss1, ss_1 = ir("ss1"), ir("ss_1")
    assert install.clash([("perafort_ss1", ss1, "PerafortSS1")], work) is None
    both = [("perafort_ss1", ss1, "PerafortSS1"), ("perafort_ss_1", ss_1, "PerafortSs1")]
    assert "perafort_ss1 and perafort_ss_1" in install.clash(both, work)
    _installed(builder, "PerafortSS1", ss1, now)
    assert install.clash([("perafort_ss1", ss1, "PerafortSS1")], work) is None  # itself, installed again
    assert "perafort_ss_1" in install.clash([("perafort_ss_1", ss_1, "PerafortSs1")], work)
    shutil.rmtree(builder / "perafort" / "ss1")  # the stage installed first is gone from its project: its id is free
    assert install.clash([("perafort_ss_1", ss_1, "PerafortSs1")], work) is None


def test_a_stage_file_that_does_not_load_is_shown(builder, monkeypatch):
    def broken(stage_id):
        raise ValueError("roadside: Extra inputs are not permitted")

    monkeypatch.setattr(install, "ir_folder", broken)
    row = install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]
    assert row["state"] == "no_ir"
    assert "roadside" in row["error"]


def _job(kind, steps, tmp_path, lines):
    return install.InstallJob(kind, steps, env=dict(os.environ), cwd=tmp_path, log=lines.append).start()


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_the_job_runs_its_steps_in_order(tmp_path):
    lines, seen = [], []
    job = _job(
        "install",
        [
            ("s1", "spec", py("print('wrote spec')")),
            ("s1", "build", lambda: seen.append("built")),
            (None, "install", py("print('installed é')")),
        ],
        tmp_path,
        lines,
    )
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "done"
    assert [s["status"] for s in snap["steps"]] == ["done", "done", "done"]
    assert seen == ["built"]
    assert "  wrote spec" in lines
    assert any("installed" in ln for ln in lines)


def test_a_failed_step_ends_the_job(tmp_path):
    lines = []
    job = _job(
        "install", [("s1", "spec", py("import sys; sys.exit(2)")), (None, "install", py("print(1)"))], tmp_path, lines
    )
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "failed"
    assert [s["status"] for s in snap["steps"]] == ["failed", "waiting"]
    assert "exit code 2" in snap["error"]


def test_check_out_of_date_is_not_a_failure(tmp_path):
    job = _job("check", [(None, "check", py("import sys; print('out of date'); sys.exit(3)"))], tmp_path, [])
    job.wait(30)
    assert job.snapshot()["state"] == "done"
    assert job.snapshot()["exit_code"] == 3


def test_cancel_stops_the_running_step(tmp_path):
    job = _job(
        "install", [("s1", "build", py("import time; time.sleep(60)")), (None, "install", py("print(1)"))], tmp_path, []
    )
    time.sleep(0.5)
    job.cancel()
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "cancelled"
    assert snap["steps"][1]["status"] == "waiting"


def test_uninstall_takes_the_stage_out_and_installs_the_rest(builder, monkeypatch):
    monkeypatch.setattr(install, "game_running", lambda: False)
    monkeypatch.setattr(install, "usmap", lambda game, work: (None, False))
    now = time.time()
    _installed(builder, "PerafortSS1", _ir(builder, "perafort_ss1", now), now)
    _installed(builder, "PerafortSS2", _ir(builder, "perafort_ss2", now), now)
    job = install.uninstall_job(["PerafortSS1"], log=lambda line: None)
    assert job.plan[1][2][-2:] == ["-Prefix", install.PREFIX]  # SS2 is installed again
    job.plan[0][2]()  # the "remove" step
    work = builder / "work"
    assert not (install.specs_dir(work) / "perafortss1.json").exists()
    assert not install.container("PerafortSS1", install.dist_dir(work)).exists()
    assert (install.specs_dir(work) / "perafortss2.json").exists()
    last = install.uninstall_job(["PerafortSS2"], log=lambda line: None)
    assert last.plan[1][1] == "uninstall"
    assert last.plan[1][2][-1] == "-Uninstall"


def test_a_stage_whose_build_does_not_finish_keeps_its_spec(tmp_path):
    specs = {s: tmp_path / f"{s}.json" for s in ("s1", "s2", "s3")}
    specs["s1"].write_text("old s1", encoding="utf-8")
    specs["s2"].write_text("old s2", encoding="utf-8")

    def spec(s):  # gen-ir-spec: the stage's spec written again
        return py(f"open({str(specs[s])!r}, 'w').write('new {s}')")

    lines = []
    steps = [
        ("s1", "spec", spec("s1")),
        ("s1", "build", py("pass")),
        ("s2", "spec", spec("s2")),
        ("s2", "build", py("raise SystemExit(1)")),
        ("s3", "spec", spec("s3")),
        ("s3", "build", py("pass")),
        (None, "install", py("pass")),
    ]
    job = install.InstallJob(
        "install", steps, env=dict(os.environ), cwd=tmp_path, log=lines.append, on_fail=install.keep_specs(specs)
    ).start()
    job.wait(30)
    assert job.snapshot()["state"] == "failed"
    assert specs["s1"].read_text(encoding="utf-8") == "new s1"  # built: the spec of its new container
    assert specs["s2"].read_text(encoding="utf-8") == "old s2"  # its build failed: as before
    assert not specs["s3"].exists()  # never got there, and had none
    assert any("s2: its spec as before" in line for line in lines)


def test_check_needs_something_installed(builder):
    with pytest.raises(RuntimeError, match="nothing installed"):
        install.check_job(log=lambda line: None)


def test_the_builder_output_is_read_without_colours():
    assert install._decode("\x1b[32;1mName\x1b[0m  Thiérache".encode()) == "Name  Thiérache"
    assert install._decode("caf\xe9".encode("cp850")) == "café"


def test_install_asks_for_a_project_first():
    from acr_map_generator.gui.api import Api

    api = Api(None)
    assert api.install(["SS1"]) == {"error": "open a project first"}
    assert api.uninstall(["SS1"]) == {"error": "open a project first"}
