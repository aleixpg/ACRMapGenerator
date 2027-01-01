"""The builder's PowerShell scripts, run on dummy files with a stand-in for retoc: nothing of the game is needed."""

import json
import shutil
import subprocess
import sys

import pytest

from acr_map_generator.install import folders, jobs

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None, reason="needs PowerShell 7 on Windows"
)
SCRIPTS = [
    "mods/common/container.ps1",
    "mods/common/extract.ps1",
    "mods/stage/build.ps1",
    "mods/additive/build.ps1",
    "scripts/install-ir-stages.ps1",
]


def pwsh(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", *args], capture_output=True, timeout=120, **kw)


def script(path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("name", SCRIPTS)
def test_the_script_parses(tmp_path, name):
    check = script(
        tmp_path / "check.ps1",
        "param($File) $e = $null\n"
        "[void][Management.Automation.Language.Parser]::ParseFile($File, [ref]$null, [ref]$e)\n"
        "$e | Out-Host; exit @($e).Count\n",
    )
    r = pwsh("-File", str(check), str(folders.BUILDER / name))
    assert r.returncode == 0, r.stdout


PACK = """param($Common, $Retoc, $Work)
$ErrorActionPreference = 'Stop'
function Run([string]$exe) { & $exe @args 2>&1 | Out-Host; if ($LASTEXITCODE -ne 0) { throw "$exe failed" } }
. $Common
Build-Container $Retoc "$Work\\mod" "$Work\\dist" 'zz_acrmg_s_a_P' "$Work\\new-container"
"""
# a retoc that writes the files named, then ends with the code
RETOC = "$out = $args[-1] -replace '\\.utoc$', ''\n{}\nexit {}\n"


@pytest.mark.parametrize(
    ("writes", "code", "ok"),
    [
        ((".utoc", ".ucas", ".pak"), 0, True),
        ((".utoc", ".ucas"), 1, False),  # the drive is full
        ((".utoc", ".ucas"), 0, False),
    ],
)
def test_a_container_takes_the_old_ones_place_only_when_whole(tmp_path, writes, code, ok):
    dist, left = tmp_path / "dist", tmp_path / "new-container"
    dist.mkdir()
    left.mkdir()
    (left / "zz_acrmg_s_b_P.ucas").write_text("of a build that was stopped")
    for name in ("zz_acrmg_s_a_P", "zz_acrmg_s_ab_P"):
        for ext in (".utoc", ".ucas", ".pak"):
            (dist / f"{name}{ext}").write_text("old")
    lines = "\n".join(f"Set-Content -Path \"$out{ext}\" -Value 'new' -NoNewline" for ext in writes)
    retoc = script(tmp_path / "retoc.ps1", RETOC.format(lines, code))
    run = script(tmp_path / "run.ps1", PACK)
    r = pwsh("-File", str(run), str(folders.BUILDER / "mods/common/container.ps1"), str(retoc), str(tmp_path))
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    got = {f.name: f.read_text() for f in dist.iterdir()}
    want = "new" if ok else "old"
    assert got == {f"zz_acrmg_s_a_P{e}": want for e in (".utoc", ".ucas", ".pak")} | {
        f"zz_acrmg_s_ab_P{e}": "old" for e in (".utoc", ".ucas", ".pak")
    }
    assert not left.exists()


def test_build_ps1_packs_a_stage_with_it():
    text = (folders.BUILDER / "mods/additive/build.ps1").read_text(encoding="utf-8")
    assert "Build-Container $Retoc $outMod $dist" in text
    assert text.count("to-zen") == 1  # the registry's


# lists one menu table in every container; to-legacy writes it, as the one the mod has
STACKED = """
if ($args[0] -eq 'list') { 'acr/Content/Data/Database/Main/Common/DT_Levels.uasset'; exit 0 }
$to = Join-Path $args[-1] 'acr\\Content\\Data\\Database\\Main\\Common'
if (@(Get-ChildItem $args[-2] -File).Count -ne 4) { exit 9 }   # global.* and the mod's .utoc and .ucas
New-Item -ItemType Directory -Force $to | Out-Null
foreach ($e in '.uasset', '.uexp') { Set-Content -Path (Join-Path $to "DT_Levels$e") -Value 'of the mod' -NoNewline }
exit 0
"""


@pytest.mark.parametrize("name", ["Foo_5_P", "[Stages] Foo_5_P"])
def test_a_mod_with_brackets_in_its_name_is_stacked_on(tmp_path, name):
    """Twice, as the second try met what the first left. It stops at own-rows, which needs the real tool: the mod's
    table is in the base by then."""
    game, work = tmp_path / "game", tmp_path / "work"
    paks = game / "acr/Content/Paks"
    mod = paks / "~mods" / name.partition("_")[0]  # in a folder named like it
    mod.mkdir(parents=True)
    for f in (paks / "global.utoc", paks / "global.ucas", mod / f"{name}.utoc", mod / f"{name}.ucas"):
        f.write_text("x")
    vanilla = work / "acr/additive/legacy/acr/Content/Data/Database/Main/Common"
    vanilla.mkdir(parents=True)
    (vanilla / "DT_Levels.uasset").write_text("vanilla")
    dist = folders.dist_dir(work)
    dist.mkdir(parents=True)
    for ext in (".utoc", ".ucas", ".pak"):
        folders.container("AcrMgA", dist).with_suffix(ext).write_text("x")
    spec = script(work / "a.json", json.dumps({"Id": "AcrMgA", "Level": "/Game/AcrMg/Stages/AcrMgA/AcrMgA"}))
    retoc = script(tmp_path / "retoc.ps1", STACKED)
    env = jobs.environment(game, work, tmp_path / "none.usmap")
    args = ("-Stages", str(spec), "-Game", str(game), "-Retoc", str(retoc), "-DryRun")
    for _ in range(2):
        r = pwsh("-File", str(folders.BUILDER / "scripts/install-ir-stages.ps1"), *args, env=env)
        said = (r.stdout + r.stderr).decode("utf-8", "replace")
        assert "not extracted" not in said and "acr-additive.exe" in said, said
        base = work / "acr/install/base/acr/Content/Data/Database/Main/Common/DT_Levels.uasset"
        assert base.read_text() == "of the mod"


def test_a_mod_with_brackets_in_its_name_is_not_changed_by_itself(tmp_path):
    """-Check: the size of the mod's files is read, and is the one the install wrote down."""
    game, work, name = tmp_path / "game", tmp_path / "work", "[Stages] Foo_5_P"
    mods = game / "acr/Content/Paks/~mods"
    mods.mkdir(parents=True)
    for f in (f"{name}.utoc", f"{name}.ucas", "zz_acrmg_registry_6_P.utoc"):
        (mods / f).write_text("x")
    ticks = (mods / f"{name}.utoc").stat().st_mtime_ns // 100 + 621355968000000000  # .NET's, from the year 1
    base = [{"table": "Common/DT_Levels", "container": name, "size": 1, "time": ticks}]
    state = {"installed_at": "", "registry": "zz_acrmg_registry_6_P", "priority": 6, "ids": ["AcrMgA"], "base": base}
    script(folders.state_path(work), json.dumps(state))
    retoc = script(tmp_path / "retoc.ps1", STACKED)
    args = ("-Check", "-Game", str(game), "-Retoc", str(retoc))
    env = jobs.environment(game, work, tmp_path / "none.usmap")
    r = pwsh("-File", str(folders.BUILDER / "scripts/install-ir-stages.ps1"), *args, env=env)
    assert r.returncode == 0, r.stdout + r.stderr


def test_an_install_by_hand_wants_whole_containers(tmp_path):
    game, work = tmp_path / "game", tmp_path / "work"
    (game / "acr/Content/Paks").mkdir(parents=True)
    dist = folders.dist_dir(work)
    dist.mkdir(parents=True)
    folders.container("AcrMgA", dist).write_text("x")
    folders.container("AcrMgA", dist).with_suffix(".ucas").write_text("")
    spec = script(work / "a.json", json.dumps({"Id": "AcrMgA", "Level": "/Game/AcrMg/Stages/AcrMgA/AcrMgA"}))
    retoc = script(tmp_path / "retoc.ps1", "exit 0")
    args = ("-Stages", str(spec), "-Game", str(game), "-Retoc", str(retoc), "-DryRun")
    env = jobs.environment(game, work, tmp_path / "none.usmap")
    r = pwsh("-File", str(folders.BUILDER / "scripts/install-ir-stages.ps1"), *args, env=env)
    assert r.returncode != 0 and b"no whole stage container" in r.stderr + r.stdout


@pytest.mark.parametrize("name", ["Jean's", "Jean\u2019s", "\u2018a\u201a \u201bb", "a (b) $x & y"])
def test_pwsh_call_hands_over_a_path_as_it_is(tmp_path, monkeypatch, name):
    """PowerShell takes U+2018 to U+201B for a single quote too."""
    echo = script(
        tmp_path / name / "echo.ps1",
        "param($Prefix, [string[]]$Stages)\n$Stages | ConvertTo-Json -AsArray -EscapeHandling EscapeNonAscii\n",
    )
    monkeypatch.setattr(folders, "BUILDER", echo.parent)
    specs = [echo.parent / "a.json", echo.parent / "b.json"]
    command = jobs.pwsh_call("echo.ps1", "-Prefix", "zz", stages=specs)
    r = subprocess.run(command, capture_output=True, timeout=120)
    assert json.loads(r.stdout) == [str(s) for s in specs], r.stderr


EXTRACT = """param($Common, $Retoc, $Work)
$ErrorActionPreference = 'Stop'
. "$Common\\exit-hint.ps1"
. "$Common\\extract.ps1"
$legacy = "$Work\\legacy"
$missing = { 'A/one', 'B/two' | ? { -not (Test-Path "$legacy\\$_.uasset") } }
$whole = Expand-Vanilla $Retoc "$Work\\paks" $legacy @('A/one', 'B/two') $missing
"whole: $whole"
"""
# a retoc that writes two files, or only the first while its Oodle library is not the right one; always exit code 0
RETOC_TO_LEGACY = """$out = $args[-1]
Add-Content "$PSScriptRoot\\runs.txt" "$args"
$dll = "$PSScriptRoot\\oo2core_9_win64.dll"
if ((Test-Path "$PSScriptRoot\\online") -and -not (Test-Path $dll)) { Set-Content $dll 'good' }
$n = if ((Test-Path $dll) -and (Get-Content $dll) -eq 'good') { 2 } else { 1 }
foreach ($f in @('A/one', 'B/two')[0..($n - 1)]) { New-Item "$out\\$f.uasset" -Force | Out-Null }
$failed = if (Test-Path "$PSScriptRoot\\other") { 1 } else { 2 - $n }
"info: : Extracted $n ($failed failed) legacy assets"
exit 0
"""


def extract(tmp_path, dll: str | None, *flags: str):
    for name in flags:
        (tmp_path / name).touch()
    if dll is not None:
        (tmp_path / "oo2core_9_win64.dll").write_text(dll)
    (tmp_path / "legacy").mkdir()
    (tmp_path / "legacy/.source.json").write_text("{}")
    retoc = script(tmp_path / "retoc.ps1", RETOC_TO_LEGACY)
    run = script(tmp_path / "run.ps1", EXTRACT)
    r = pwsh("-File", str(run), str(folders.BUILDER / "mods/common"), str(retoc), str(tmp_path))
    said = (r.stdout + r.stderr).decode("utf-8", "replace")
    return r.returncode, said, len((tmp_path / "runs.txt").read_text().splitlines())


def test_an_extraction_that_wrote_everything_goes_on(tmp_path):
    code, said, runs = extract(tmp_path, "good")
    assert (code, runs) == (0, 1) and "whole: True" in said, said
    assert (tmp_path / "legacy/.source.json").exists()


def test_a_damaged_oodle_library_is_downloaded_again(tmp_path):
    code, said, runs = extract(tmp_path, "cut", "online")
    assert (code, runs) == (0, 2) and "whole: True" in said, said
    assert (tmp_path / "oo2core_9_win64.dll.kept").read_text() == "cut"


@pytest.mark.parametrize(("dll", "runs"), [(None, 1), ("cut", 2)])
def test_a_file_that_could_not_be_extracted_stops_the_build_and_is_named(tmp_path, dll, runs):
    code, said, ran = extract(tmp_path, dll)  # no internet: the library does not come
    assert code != 0 and ran == runs, said
    assert "B/two" in said and "A/one" not in said.split("could not be extracted:")[1], said
    assert not (tmp_path / "legacy/.source.json").exists()
    assert "Oodle library is not there" in said and "free space" in said, said


def test_a_file_nobody_asked_for_by_name_does_not_stop_the_build(tmp_path):
    code, said, runs = extract(tmp_path, "good", "other")
    assert (code, runs) == (0, 1) and "whole: False" in said, said
    assert not (tmp_path / "legacy/.source.json").exists()  # extracted again at the next install


@pytest.mark.parametrize("name", ["mods/additive/build.ps1", "mods/stage/build.ps1"])
def test_the_builds_extract_with_it(name):
    text = (folders.BUILDER / name).read_text(encoding="utf-8")
    assert "Expand-Vanilla $Retoc $paks $legacy" in text
