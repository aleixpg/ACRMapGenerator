"""The Log is in English whatever language Windows and the app are in: it goes into bug reports."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from acr_map_generator.core import english
from acr_map_generator.gui import common
from acr_map_generator.install import folders, jobs
from acr_map_generator.job import Job

SPANISH = {
    2: ("El sistema no puede encontrar el archivo especificado", "The system cannot find the file specified"),
    5: ("Acceso denegado", "Access is denied"),
    112: ("Espacio en disco insuficiente", "There is not enough space on the disk"),
    1234: ("No hay ningún servicio funcionando", "No service is operating"),  # not one of CODES
}


@pytest.fixture
def spanish(monkeypatch):
    """A Windows that words its errors in Spanish."""
    monkeypatch.setattr(english.sys, "platform", "win32")
    monkeypatch.setattr(
        english, "_message", lambda code, language: SPANISH.get(code, ("", ""))[1 if language == english.ENGLISH else 0]
    )
    english._pair.cache_clear(), english._known.cache_clear()
    yield
    english._pair.cache_clear(), english._known.cache_clear()


@pytest.mark.parametrize(
    ("said", "logged"),
    [
        ("[WinError 5] Acceso denegado: 'C:\\\\Año'", "[WinError 5] Access is denied: 'C:\\\\Año'"),  # Python
        ("IO error: Acceso denegado. (os error 5)", "IO error: Access is denied. (os error 5)"),  # Rust
        ("Espacio en disco insuficiente. : 'D:\\x'", "There is not enough space on the disk. : 'D:\\x'"),  # .NET
        ("[WinError 1234] No hay ningún servicio funcionando", "[WinError 1234] No service is operating"),
        ("  ss1: Peña de Francia, 12 tiles", "  ss1: Peña de Francia, 12 tiles"),
    ],
)
def test_a_system_error_is_in_english(spanish, said, logged):
    assert english.in_english(said) == logged


def test_the_log_and_the_errors_have_it_in_english(spanish):
    lines = []
    Job(lines.append).log("  not removed ([WinError 5] Acceso denegado)")
    assert lines == ["  not removed ([WinError 5] Access is denied)"]
    assert jobs._decode(b"FAIL Acceso denegado.") == "FAIL Access is denied."
    assert common.error_lines("save", OSError("Acceso denegado"))[0] == "error in save: OSError: Access is denied"

    class Api:
        _errors = []

        @common._safe
        def call(self):
            raise OSError("[WinError 5] Acceso denegado")

    assert Api().call() == {"error": "[WinError 5] Access is denied"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own words")
def test_windows_own_errors(tmp_path):
    with pytest.raises(OSError) as e:
        os.listdir(tmp_path / "gone")
    assert "[WinError 3] The system cannot find the path specified: " in english.in_english(str(e.value))


def test_every_builder_script_speaks_english():
    """Each script that can be started by itself (a library, dot-sourced, has no $ErrorActionPreference) sets it."""
    scripts = [*(folders.BUILDER / "scripts").glob("*.ps1"), *(folders.BUILDER / "mods").glob("*/build.ps1")]
    texts = {f: f.read_text(encoding="utf-8-sig") for f in scripts}
    started = {f: t for f, t in texts.items() if re.search(r"(?m)^\$ErrorActionPreference", t)}
    assert len(started) > 20
    for f, text in started.items():
        m = re.search(r"(?m)^\. \(Join-Path \$PSScriptRoot '(\S+english\.ps1)'\)$", text)
        assert m and (f.parent / Path(*m[1].split("\\"))).is_file(), f.name


@pytest.mark.skipif(sys.platform != "win32" or shutil.which("pwsh") is None, reason="needs PowerShell 7 on Windows")
def test_a_warning_and_an_error_of_powershell(tmp_path):
    """In Spanish first ("ADVERTENCIA"), as PowerShell is on a Spanish Windows; numbers stay as they are written there."""
    script = tmp_path / "s.ps1"
    script.write_text(
        "[cultureinfo]::CurrentUICulture = [cultureinfo]::CurrentCulture = 'es-ES'\n"
        f". '{folders.BUILDER / 'mods/common/english.ps1'}'\n"
        "Write-Warning 'one'\n\"$((1.5).ToString()) $env:DOTNET_CLI_UI_LANGUAGE\"\n"
        "$ErrorActionPreference = 'Stop'\nGet-Item (Join-Path $PSScriptRoot gone)\n",
        encoding="utf-8",
    )
    r = subprocess.run(["pwsh", "-NoProfile", "-File", str(script)], capture_output=True, timeout=120)
    lines = [jobs._decode(x).rstrip() for x in (r.stdout + b"\n" + r.stderr).splitlines()]
    assert "WARNING: one" in lines and "1,5 en" in lines and r.returncode == 1
    assert "because it does not exist" in " ".join(lines)


def test_the_page_logs_its_own_texts_in_english():
    """reportError takes what is shown; a text of the app goes through reportText, which logs it in English."""
    web = Path(common.__file__).parent / "web"
    for f in web.glob("*.js"):
        text = f.read_text(encoding="utf-8")
        if f.name == "app.js":  # reportText itself
            text = text.replace("reportError(t(key, opts), inEnglish(key, opts))", "")
        assert not re.search(r"reportError\(\s*t\(", text), f.name
        for line in text.splitlines():
            assert not re.search(r"new Error\(t\(", line) or "logged: inEnglish(" in line, f"{f.name}: {line.strip()}"
