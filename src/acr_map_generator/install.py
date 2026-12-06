"""Install (the app's step 5): build the ACR mod from the stages' Stage IRs with the bundled builder (builder/, ACR
Extra Stages) and install it into the game, next to the other stage mods. The builder's own scripts do the work, run
with PowerShell 7, as README.md "Building into ACR" does by hand:

1. scripts/gen-ir-spec.ps1: the stage's spec (<work>/acr/specs-ir/<id>.json) from its Stage IR's stage.json, with the
   project's options (location row, template, sky).
2. mods/additive/build.ps1 -SkipRegistry: the stage's container (<work>/acr/additive/dist/zz_acrmg_s_<id>_P.*).
3. scripts/install-ir-stages.ps1: one registry (the menu tables) for every spec in specs-ir, stacked on the other
   stage mods, verified, then linked into the game's ~mods with the containers. The game must be closed.

Uninstall takes the stage's spec and container away and installs the rest again (none left: -Uninstall).

The builder's work folder (ACRXS_WORK) must be on the game's drive: the builder hard-links the game's files. It holds
retoc and acr-mappings (work/bin/bin), the usmap of the game's build (work/mappings) and the host level extracted from
the game (work/acr/legacy-vanilla); `requirements` checks them, and the app can make the last two (`fix_job`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from .core import paths

PREFIX = "zz_acrmg"  # the containers' file prefix: only <PREFIX>_* files in ~mods are written or removed
CONTENT_ROOT = "AcrMg"  # the stages' packages: /Game/AcrMg/Stages/<id>/
BUILDER = paths.INSTALL_DIR / "builder"
GAME_EXES = ("acr.exe", "acr-win64-shipping.exe")  # Assetto Corsa Rally running: the install is refused
TEMPLATES = ("Wales", "Alsace", "Livigno")  # vanilla locations a new one copies (tile, info box); "" = by surface
# config/sky.toml's sections, by country (ISO 3166-1); a country without one keeps the host level's sky
SKY_BY_COUNTRY = {
    "AR": "argentina",
    "AU": "australia",
    "DE": "germany",
    "ES": "spain",
    "FI": "finland",
    "FR": "france",
    "GB": "wales",
    "GR": "greece",
    "NZ": "nz",
    "PL": "poland",
    "SE": "sweden",
    "US": "usa",
}
LEGACY_MARK = Path(
    "acr/legacy-vanilla/acr/Content/Environments/WalesS4HafrenSouth/DataAssets/DA_WalesS4HafrenSouthBakedData.uasset"
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI = re.compile(chr(27) + r"\[[0-9;?]*[A-Za-z]")  # PowerShell's colours in its output (ESC [ ... m)


# --- where things are ---


def game_dir() -> Path | None:
    """The Assetto Corsa Rally folder: the one chosen in Settings, else found (codriver.find_game)."""
    from .codriver import find_game

    return find_game()


def work_dir() -> Path:
    """The builder's work folder: the one chosen in Settings, else ACRXS_WORK, else builder/work."""
    return Path(paths.load_settings().get("builder_work") or os.environ.get("ACRXS_WORK") or BUILDER / "work")


def same_drive(a: Path, b: Path) -> bool:
    return Path(a).resolve().drive.lower() == Path(b).resolve().drive.lower()


def specs_dir(work: Path | None = None) -> Path:
    return (work or work_dir()) / "acr" / "specs-ir"


def dist_dir(work: Path | None = None) -> Path:
    return (work or work_dir()) / "acr" / "additive" / "dist"


def state_path(work: Path | None = None) -> Path:
    return (work or work_dir()) / "acr" / "install" / "state.json"


def container(acr: str, folder: Path) -> Path:
    """A stage's container (its .utoc; .ucas and .pak beside it)."""
    return folder / f"{PREFIX}_s_{acr.lower()}_P.utoc"


def mods_dir(game: Path) -> Path:
    return game / "acr" / "Content" / "Paks" / "~mods"


# --- names and options ---


def _pascal(text: str) -> str:
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", t) if w)


def acr_id(location_id: str, stage_id: str) -> str:
    """The stage's ACR row and package name: the location's and the stage's names in PascalCase, a stage named like a
    special stage in capitals ("perafort", "perafort_ss1" -> PerafortSS1). Letters and digits, starting with a letter."""
    rest = stage_id[len(location_id) + 1 :] if stage_id.startswith(location_id + "_") else stage_id
    tail = rest.upper() if re.fullmatch(r"[A-Za-z]{1,4}\d+", rest) else _pascal(rest)
    out = _pascal(location_id) + tail
    return out if out[:1].isalpha() else "Amg" + out


def default_options(location: dict) -> dict:
    """The spec options for a project, from its location: the menu row from its name, the sky from its country."""
    return {
        "location_row": _pascal(location.get("name") or location.get("id") or ""),
        "template": "",
        "sky": SKY_BY_COUNTRY.get((location.get("country") or "").upper(), ""),
    }


def options_for(project: Path, location: dict) -> dict:
    """The project's options as set (the settings keep them per project folder), over the defaults. An empty
    location row is the default one; an empty sky is the host level's."""
    saved = paths.load_settings().get("install_options", {}).get(str(Path(project).resolve()), {})
    out = default_options(location)
    out.update({k: v for k, v in saved.items() if k in ("template", "sky")})
    if saved.get("location_row"):
        out["location_row"] = saved["location_row"]
    return out


def save_options(project: Path, options: dict | None) -> None:
    """Keep the project's options (None: back to the defaults)."""
    s = paths.load_settings()
    key = str(Path(project).resolve())
    if options is None:
        s.get("install_options", {}).pop(key, None)
        paths.save_settings(s)
        return
    row = (options.get("location_row") or "").strip()
    if row and not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", row):
        raise ValueError("the location row: letters and digits, starting with a letter")
    s.setdefault("install_options", {})[key] = {
        "location_row": row,
        "template": options.get("template") or "",
        "sky": options.get("sky") or "",
    }
    paths.save_settings(s)


def sky_sections() -> list[str]:
    names = re.findall(r"^\[([A-Za-z0-9_]+)\]", (BUILDER / "config" / "sky.toml").read_text(encoding="utf-8"), re.M)
    return [n for n in names if n != "host"]


def ir_folder(stage_id: str) -> Path | None:
    """The stage's Stage IR (its first variant, the full stage unless the stage file says otherwise), None when not
    built yet."""
    from .builds import _ir_paths
    from .core.stage import load_stage, stage_exists

    if not stage_exists(stage_id):
        return None
    for p in _ir_paths(load_stage(stage_id)):
        if p.is_file():
            return p.parent
    return None


def spec_args(ir: Path, acr: str, options: dict) -> list[str]:
    """gen-ir-spec.ps1's arguments for a stage."""
    args = ["-Ir", str(ir), "-Id", acr, "-ContentRoot", CONTENT_ROOT, "-OutDir", str(specs_dir())]
    if options.get("location_row"):
        args += ["-LocationRow", options["location_row"]]
    if options.get("template"):
        args += ["-Template", options["template"]]
    if options.get("sky"):
        args += ["-SkySection", options["sky"]]
    return args


# --- what is there ---


def _run(args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=20, check=False, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def game_running() -> bool:
    r = _run(["tasklist", "/FO", "CSV", "/NH"])
    if r is None:
        return False
    names = {line.split('","')[0].strip('"').lower() for line in r.stdout.splitlines() if line}
    return any(n in names for n in GAME_EXES)


def usmap(game: Path | None, work: Path) -> tuple[Path | None, bool]:
    """The usmap of the installed game build in the work folder, and whether acr-mappings validated it."""
    tool = work / "bin" / "bin" / "acr-mappings.exe"
    if game is None or not tool.is_file():
        return None, False
    r = _run([str(tool), "path", "--unvalidated", "--game", str(game), "--cache-dir", str(work / "mappings")])
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None, False
    found = Path(r.stdout.strip().splitlines()[-1].strip())
    try:
        validated = bool(json.loads(found.with_suffix(".json").read_text(encoding="utf-8")).get("validated"))
    except (OSError, ValueError):
        validated = False
    return (found if found.is_file() else None), validated


def dotnet_sdk() -> str | None:
    """The newest .NET SDK 10 or later, None when there is none."""
    exe = shutil.which("dotnet")
    r = _run([exe, "--list-sdks"]) if exe else None
    if r is None:
        return None
    versions = [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]
    ok = [v for v in versions if v.split(".")[0].isdigit() and int(v.split(".")[0]) >= 10]
    return ok[-1] if ok else None


def requirements() -> list[dict]:
    """What the builder needs, each {key, ok, title, detail, fix?, command?}: `fix` names a job the app can run
    (fix_job), `command` is what to run by hand."""
    game, work = game_dir(), work_dir()
    out = []

    def add(key: str, ok: bool, title: str, detail: str = "", **more) -> None:
        out.append({"key": key, "ok": bool(ok), "title": title, "detail": detail, **more})

    add(
        "game",
        game is not None,
        "Assetto Corsa Rally",
        str(game) if game else "not found: choose its folder in Settings",
        settings=True,
    )
    pwsh = shutil.which("pwsh")
    add(
        "pwsh",
        pwsh is not None,
        "PowerShell 7",
        pwsh or "not found",
        command="winget install --id Microsoft.PowerShell --source winget",
    )
    sdk = dotnet_sdk()
    add(
        "dotnet",
        sdk is not None,
        ".NET SDK 10",
        sdk or "not found",
        command="winget install --id Microsoft.DotNet.SDK.10 --source winget",
    )
    drive_ok = game is not None and same_drive(work, game)
    add(
        "work",
        drive_ok,
        "Builder work folder on the game's drive",
        str(work) + ("" if drive_ok or game is None else f": the game is on {Path(game).resolve().drive or '/'}"),
        settings=True,
    )
    bin_dir = work / "bin"
    add(
        "retoc",
        (bin_dir / "bin" / "retoc.exe").is_file(),
        "retoc",
        str(bin_dir / "bin" / "retoc.exe"),
        command=f'cargo install --git https://github.com/trumank/retoc retoc_cli --root "{bin_dir}"',
    )
    add(
        "mappings_tool",
        (bin_dir / "bin" / "acr-mappings.exe").is_file(),
        "acr-mappings",
        str(bin_dir / "bin" / "acr-mappings.exe"),
        command=f'cargo install --path "{BUILDER / "tools" / "acr-mappings"}" --root "{bin_dir}" --locked',
    )
    found, validated = usmap(game, work)
    add(
        "usmap",
        found is not None,
        "Mappings (usmap) of the game's build",
        (f"{found}{'' if validated else ' (not validated)'}" if found else "none for this game build")
        + "; reading them starts the game and closes it",
        fix="mappings",
    )
    add(
        "legacy",
        (work / LEGACY_MARK).is_file(),
        "Host level extracted from the game",
        str(work / "acr" / "legacy-vanilla"),
        fix="extract",
    )
    add("closed", not game_running(), "The game closed", "Assetto Corsa Rally is running" if game_running() else "")
    return out


def ready(reqs: list[dict]) -> str | None:
    """None when everything needed to build and install is there, else what is missing (the first one)."""
    missing = [r for r in reqs if not r["ok"]]
    return f"{missing[0]['title']}: {missing[0]['detail']}" if missing else None


def read_state(work: Path | None = None) -> dict:
    p = state_path(work)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}
    except ValueError:
        return {}


def stage_states(stages: list[tuple[str, str]], location_id: str, options: dict) -> dict:
    """Per stage (label, stage id): its ACR id, its Stage IR and whether it is installed:
    - "no_ir": no Stage IR yet (4 · Build makes it);
    - "none": not installed;
    - "installed": installed from the Stage IR as it is, with these options;
    - "outdated": installed, but the Stage IR was built again since, or the options changed."""
    work, game = work_dir(), game_dir()
    state = read_state(work)
    ids = set(state.get("ids") or [])
    mods = mods_dir(game) if game else None
    out = {}
    for label, sid in stages:
        acr = acr_id(location_id, sid)
        try:
            ir = ir_folder(sid)
        except Exception as e:  # noqa: BLE001 - a stage file that does not load: shown, the others still are
            ir, error = None, str(e)
        else:
            error = None
        row: dict = {"acr_id": acr}
        if error:
            row["error"] = error
        installed = mods is not None and acr in ids and container(acr, mods).is_file()
        if installed:
            at = container(acr, mods).stat().st_mtime
            row["installed_at"] = at
            row["state"] = "installed"
            why = []
            if ir is not None and (ir / "stage.json").stat().st_mtime > at:
                why.append("the Stage IR was built again")
            spec = specs_dir(work) / f"{acr.lower()}.json"
            try:
                s = json.loads(spec.read_text(encoding="utf-8-sig"))
                if ir is not None and Path(s.get("IrDir", "")).resolve() != ir.resolve():
                    why.append("another Stage IR")
                loc = s.get("Location") or {}
                if options.get("location_row") and loc.get("Row") != options["location_row"]:
                    why.append("the location row changed")
                if options.get("template") and loc.get("Template") != options["template"]:
                    why.append("the template changed")
                if (s.get("SkySection") or "") != (options.get("sky") or ""):
                    why.append("the sky changed")
            except (OSError, ValueError):
                why.append("its spec is gone")
            if why:
                row["state"], row["why"] = "outdated", why
        else:
            row["state"] = "none" if ir else "no_ir"
        out[label] = row
    return out


# --- running the builder ---


def environment(game: Path, work: Path, usmap_file: Path | None) -> dict:
    env = {
        **os.environ,
        "ACR_GAME_DIR": str(game),
        "ACRXS_WORK": str(work),
        "ACRXS_PREFIX": PREFIX,
        "ACRXS_CONTENT_ROOT": CONTENT_ROOT,
    }
    if usmap_file:
        env["ACR_USMAP"] = str(usmap_file)
    return env


def pwsh(script: str, *args: str) -> list[str]:
    return [
        "pwsh",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(BUILDER / script),
        *args,
    ]


def _decode(raw: bytes) -> str:
    """A line of the builder's output: UTF-8, else the console's code page; without colour codes."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp850", errors="replace")
    return ANSI.sub("", text)


class Cancelled(Exception):
    pass


class InstallJob:
    """Runs the builder's steps one after the other in a background thread: (stage, step name, command line or a
    Python callable). A failed step ends the job. Cancel stops the step running (the install step itself, once
    started, is let finish: it replaces the files in ~mods)."""

    def __init__(
        self,
        kind: str,
        steps: list[tuple[str | None, str, list[str] | Callable[[], None]]],
        *,
        env: dict,
        cwd: Path,
        log: Callable[[str], None] | None = None,
    ):
        self.kind = kind  # install, uninstall, check, mappings, extract
        self.plan = steps
        self.env = env
        self.cwd = cwd
        self.log = log or (lambda line: None)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.state = "waiting"  # running, done, failed, cancelled
        self.stage: str | None = None
        self.step: str | None = None
        self.steps: list[dict] = [{"stage": s, "step": n, "status": "waiting"} for s, n, _ in steps]
        self.error: str | None = None
        self.exit_code: int | None = None  # the last command's
        self.started = time.time()
        self.finished: float | None = None

    def start(self) -> InstallJob:
        self.state = "running"
        self._thread = threading.Thread(target=self._run, name="acrmg-install", daemon=True)
        self._thread.start()
        return self

    @property
    def running(self) -> bool:
        return self.state == "running"

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            proc, step = self._proc, self.step
        if proc and proc.poll() is None and step != "install":  # pwsh, and the dotnet / retoc it started
            if _run(["taskkill", "/T", "/F", "/PID", str(proc.pid)]) is None:  # no taskkill (CI on Linux)
                proc.kill()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "kind": self.kind,
                "state": self.state,
                "running": self.running,
                "cancelling": self.running and self._cancel.is_set(),
                "stage": self.stage,
                "step": self.step,
                "steps": [dict(s) for s in self.steps],
                "error": self.error,
                "exit_code": self.exit_code,
                "seconds": round((self.finished or time.time()) - self.started, 1),
            }

    def _command(self, args: list[str]) -> int:
        proc = subprocess.Popen(
            args,
            cwd=self.cwd,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
        with self._lock:
            self._proc = proc
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = _decode(raw).rstrip()
                if line.strip():
                    self.log(f"  {line}")
            return proc.wait()
        finally:
            proc.stdout.close()
            with self._lock:
                self._proc = None

    def _run(self) -> None:
        state = "done"
        try:
            for i, (stage, name, what) in enumerate(self.plan):
                if self._cancel.is_set():
                    raise Cancelled()
                with self._lock:
                    self.stage, self.step = stage, name
                    self.steps[i]["status"] = "running"
                self.log(f"{stage + ': ' if stage else ''}{name}")
                t0 = time.time()
                if callable(what):
                    what()
                    code = 0
                else:
                    code = self._command(what)
                    with self._lock:
                        self.exit_code = code
                if self._cancel.is_set() and code != 0:
                    raise Cancelled()
                ok = code == 0 or (self.kind == "check" and code == 3)  # -Check: 3 = out of date
                with self._lock:
                    self.steps[i]["status"] = "done" if ok else "failed"
                if not ok:
                    raise RuntimeError(f"{stage + ': ' if stage else ''}{name} failed (exit code {code})")
                self.log(f"{stage + ': ' if stage else ''}{name} done in {time.time() - t0:.0f} s")
        except Cancelled:
            state = "cancelled"
            self.log("stopped")
            with self._lock:
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "cancelled"
        except Exception as e:  # noqa: BLE001 - shown in the app
            state = "failed"
            with self._lock:
                self.error = str(e)
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "failed"
            self.log(f"FAILED: {e}")
        finally:
            with self._lock:
                self.state, self.step = state, None
                self.finished = time.time()


def _setup() -> tuple[Path, Path, Path | None]:
    game, work = game_dir(), work_dir()
    if game is None:
        raise RuntimeError("Assetto Corsa Rally not found: choose its folder in Settings")
    found, _ = usmap(game, work)
    return game, work, found


def install_job(stages: list[tuple[str, Path, str]], options: dict, log: Callable[[str], None]) -> InstallJob:
    """Spec and container of each stage (stage id, its Stage IR, its ACR id), then the install of every spec there is.
    Raises when something it needs is missing."""
    missing = ready(requirements())
    if missing:
        raise RuntimeError(missing)
    game, work, found = _setup()
    steps: list = []
    for i, (sid, ir, acr) in enumerate(stages):
        steps.append((sid, "spec", pwsh("scripts/gen-ir-spec.ps1", *spec_args(ir, acr, options))))
        build = ["-Stages", str(specs_dir(work) / f"{acr.lower()}.json"), "-Prefix", PREFIX, "-SkipRegistry"]
        if i:
            build.append("-SkipToolBuild")  # acr-ref and acr-additive: built by the first stage's
        steps.append((sid, "build", pwsh("mods/additive/build.ps1", *build)))
    steps.append((None, "install", pwsh("scripts/install-ir-stages.ps1", "-Prefix", PREFIX)))
    return InstallJob("install", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def uninstall_job(acr_ids: list[str], log: Callable[[str], None]) -> InstallJob:
    """Take these stages out: their specs and containers go, then the other stages are installed again (none left:
    the registry goes too)."""
    if game_running():
        raise RuntimeError("Assetto Corsa Rally is running: close it first")
    game, work, found = _setup()
    drop = {a.lower() for a in acr_ids}

    def remove() -> None:
        for a in sorted(drop):
            for f in [specs_dir(work) / f"{a}.json", *dist_dir(work).glob(f"{PREFIX}_s_{a}_P.*")]:
                if f.is_file():
                    f.unlink()
                    log(f"  removed {f}")

    rest = [f for f in specs_dir(work).glob("*.json") if f.stem.lower() not in drop]
    last = ["-Prefix", PREFIX] if rest else ["-Prefix", PREFIX, "-Uninstall"]
    steps = [
        (None, "remove", remove),
        (None, "install" if rest else "uninstall", pwsh("scripts/install-ir-stages.ps1", *last)),
    ]
    return InstallJob("uninstall", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def check_job(log: Callable[[str], None]) -> InstallJob:
    """install-ir-stages.ps1 -Check: whether the other stage mods the install stacked on changed since (exit code 3)."""
    game, work, found = _setup()
    steps = [(None, "check", pwsh("scripts/install-ir-stages.ps1", "-Prefix", PREFIX, "-Check"))]
    return InstallJob("check", steps, env=environment(game, work, found), cwd=BUILDER, log=log)


def fix_job(what: str, log: Callable[[str], None]) -> InstallJob:
    """A missing piece the app can make: "mappings" (acr-mappings dump: starts the game, reads its types, closes it)
    or "extract" (mods/stage/build.ps1 -ExtractOnly: the host level and texture templates from the game's paks)."""
    game, work, found = _setup()
    if what == "mappings":
        tool = work / "bin" / "bin" / "acr-mappings.exe"
        if game_running():
            raise RuntimeError("Assetto Corsa Rally is running: close it first (reading the mappings starts it)")
        args = [str(tool), "dump", "--game", str(game), "--cache-dir", str(work / "mappings")]
        steps = [(None, "mappings", args)]
    elif what == "extract":
        steps = [(None, "extract", pwsh("mods/stage/build.ps1", "-ExtractOnly"))]
    else:
        raise ValueError(f"nothing to do for {what!r}")
    return InstallJob(what, steps, env=environment(game, work, found), cwd=BUILDER, log=log)
