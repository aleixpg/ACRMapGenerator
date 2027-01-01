"""The command line from a new project to the game (cli.py: new, list, install, uninstall). No builder or game: the
install's steps are Python."""

import json
import sys

import pytest

from acr_map_generator import cli, install
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.install import InstallJob


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run("list", ...) -> (exit code, stdout, stderr), on projects of its own."""
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(cli, "migrate_old_work", lambda: None)

    def go(*args):
        monkeypatch.setattr(sys, "argv", ["acr-map-generator", *args])
        code = 0
        try:
            cli.main()
        except SystemExit as e:
            code = e.code
        got = capsys.readouterr()
        return code, got.out, got.err

    return go


@pytest.fixture
def stages(run, tmp_path, monkeypatch):
    """Two projects, rally (ss1 and ss2 built, ss3 not) and other (ss1); what install_job and uninstall_job are given."""
    for pid, name in (("rally", "Rally"), ("other", "Other")):
        assert run("new", pid, "--name", name, "--country", "FR")[0] == 0
    for sid in ("rally_ss1", "rally_ss2", "rally_ss3", "other_ss1"):
        assert run("new", sid)[0] == 0

    class Built:
        def __init__(self, sid):
            self.name, self.line = sid, [(3.0, 44.8), (3.1, 44.9)]

    def ir(st):
        return None if st.name == "rally_ss3" else tmp_path / "ir" / st.name

    given = {}

    def job(kind, steps, log):
        return InstallJob(kind, steps, env={}, cwd=tmp_path, log=log)

    def install_job(todo, options, log):
        given["todo"], given["options"] = todo, options
        return job("install", given.get("steps") or [(None, "install", lambda: log("  linked"))], log)

    def uninstall_job(ids, log):
        given["out"] = ids
        return job("uninstall", [(None, "remove", lambda: None)], log)

    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (Built(sid), None))
    monkeypatch.setattr(install, "read_stage", lambda sid: (Built(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", ir)
    monkeypatch.setattr(install, "install_job", install_job)
    monkeypatch.setattr(install, "uninstall_job", uninstall_job)
    monkeypatch.setattr(install, "read_state", lambda: {"ids": ["AcrMgRallySS1"]})
    return given


def test_new_makes_a_project_then_a_stage_in_it(run, tmp_path):
    for args in (("rally_ss1",), ("rally",)):  # no project yet
        code, out, _ = run("new", *args)
        assert code == 1 and "--name NAME --country CC" in out
    assert run("new", "rally", "--name", "Rally")[0] == 1
    assert run("new", "rally", "--country", "EE")[0] == 1
    assert run("new", "My Rally", "--name", "Rally", "--country", "EE")[0] == 1
    assert run("new", "", "--name", "Rally", "--country", "EE")[0] == 1
    assert not (tmp_path / "projects").exists()  # nothing half made
    code, out, _ = run("new", "rally", "--name", "Rallye 2026", "--country", "ee")
    project = tmp_path / "projects" / "rally"
    assert code == 0 and "import-route rally_ss1" in out
    assert stage_mod.read_location(project) == {"id": "rally", "name": "Rallye 2026", "country": "EE"}
    assert [p.name for p in project.iterdir()] == ["rally.acrmg"]  # no stage yet
    code, out, _ = run("new", "rally", "--name", "Other", "--country", "FR")
    assert code == 1 and "there already" in out
    assert run("new", "rally_ss1")[0] == 0 and (project / "ss1/ss1.toml").is_file()


def test_list_as_json(run):
    run("new", "rally", "--name", "Rally", "--country", "FR")
    run("new", "rally_ss1")
    code, out, _ = run("list", "--json")
    rows = json.loads(out)
    assert code == 0 and [r["id"] for r in rows] == ["rally_ss1"]
    assert rows[0]["error"]  # its TODOs


def test_install_takes_the_stages_as_the_app_does(run, stages, tmp_path):
    code, out, _ = run("install", "rally_ss2")
    assert code == 0 and "linked" in out
    assert stages["todo"] == [("rally_ss2", tmp_path / "ir" / "rally_ss2", "AcrMgRallySS2")]
    assert stages["options"]["location_row"] == "AcrMgRally"
    assert stages["options"]["country"] == "FR"


def test_all_installs_what_is_built(run, stages):
    code, out, _ = run("install", "--all", "rally")
    assert code == 0 and "left out: rally_ss3: no Stage IR yet" in out
    assert [t[0] for t in stages["todo"]] == ["rally_ss1", "rally_ss2"]
    code, out, _ = run("install", "rally_ss3")  # named itself: it stops
    assert code == 1 and "no Stage IR yet" in out


def test_what_cannot_be_installed_is_said(run, stages, monkeypatch):
    code, out, _ = run("install", "rally_ss1", "other_ss1")
    assert code == 1 and "one project at a time" in out
    code, out, _ = run("install", "nothing")
    assert code == 1 and "no stage 'nothing'" in out
    code, out, _ = run("install", "rally")  # never all of them by mistake
    assert code == 1 and "--all rally" in out and "todo" not in stages
    code, out, _ = run("install", "--all", "rally", "other")
    assert code == 1 and "one project" in out

    def missing(*a, **kw):
        raise RuntimeError("PowerShell 7: not found")

    monkeypatch.setattr(install, "install_job", missing)
    assert run("install", "rally_ss1") == (1, "PowerShell 7: not found\n", "")
    code, out, _ = run("install", "rally_ss1", "--json")
    assert code == 1 and json.loads(out) == {"state": "failed", "error": "PowerShell 7: not found"}


def test_a_failed_step_ends_with_an_error_code(run, stages):
    def fail():
        raise RuntimeError("the build broke")

    stages["steps"] = [("rally_ss1", "build", fail)]
    code, out, err = run("install", "rally_ss1", "--json")
    got = json.loads(out)  # the log is not in it
    assert code == 1 and got["state"] == "failed" and got["error"] == "the build broke"
    assert "FAILED: the build broke" in err


def test_ctrl_c_stops_the_job(run, stages, monkeypatch):
    import threading

    began, go_on = threading.Event(), threading.Event()
    stages["steps"] = [(None, "build", lambda: (began.set(), go_on.wait(10)) and None), (None, "install", lambda: None)]
    wait = InstallJob.wait

    def interrupted(self, timeout=None):
        if not go_on.is_set():
            assert began.wait(10)
            go_on.set()
            self._cancel.set()  # as cancel() does, before the step ends
            raise KeyboardInterrupt
        wait(self, timeout)

    monkeypatch.setattr(InstallJob, "wait", interrupted)
    code, out, _ = run("install", "rally_ss1")
    assert code == 130 and "stopped" in out


def test_uninstall_takes_out_what_is_installed(run, stages):
    assert run("uninstall", "rally")[0] == 1 and "out" not in stages
    assert run("uninstall", "--all", "rally")[0] == 0
    assert stages.pop("out") == ["AcrMgRallySS1"]
    code, out, _ = run("uninstall", "rally_ss2")
    assert code == 1 and "not installed: rally_ss2" in out and "out" not in stages
    assert run("uninstall", "--all", "other")[0] == 1
    code, out, _ = run("uninstall", "--all", "rally_ss1")  # a stage, not a project
    assert code == 1 and "no project 'rally_ss1'" in out and "out" not in stages


@pytest.mark.parametrize("command", ["build", "status", "validate", "stage-ir", "preview"])
def test_a_stage_that_is_not_there_is_said_in_one_line(run, command):
    code, out, err = run(command, "nope_ss1")
    assert code == "no stage 'nope_ss1' (see: acr-map-generator list)" and not out + err


@pytest.mark.parametrize("command", ["build", "status", "validate", "stage-ir", "preview"])
def test_a_stage_file_that_does_not_load_is_said_without_a_traceback(run, command):
    assert run("new", "rally", "--name", "Rally", "--country", "FR")[0] == 0
    assert run("new", "rally_ss1")[0] == 0  # its TODOs not filled in
    code, out, _ = run(command, "rally_ss1")
    assert "fill in the TODO values" in (out if code == 1 else str(code))
