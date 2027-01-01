"""What the menu tables take of an installed stage's Stage IR, kept as the stage is built. Every install makes the tables
again from all the stages installed: read from their projects, a stage built again since (another variant) or deleted
stopped the install of any other."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

from . import folders, status

NOT_READ = "objects"  # of a stage.json: most of it (72 MB in a 35 km stage), nothing the tables take
SPEC = (
    "spec.sha256"  # the spec it was kept with: one written since by a version of the app that keeps nothing is another
)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _images(table: dict, path: str = "") -> Iterator[tuple[dict, str, str]]:
    """(table, key, a file name of its own) of each image a spec's Location names (LogoPng, TilePng, Plate.Png)."""
    for k, v in table.items():
        if isinstance(v, dict):
            yield from _images(v, f"{path}{k}.")
        elif isinstance(v, str) and k.endswith("Png"):
            yield table, k, f"{path}{k}{Path(v).suffix}"


def keep(spec_file: Path, ir: Path, out: Path) -> None:
    """Write to `out` (anew) what the tables read of the Stage IR for this spec: its stage.json and those of the spec's
    variants, without NOT_READ, and the location's images. Raises RuntimeError when the Stage IR has no such variant."""
    spec = _read(spec_file)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    stage = _read(ir / "stage.json")
    names = [v["Ir"] for v in spec.get("Variants") or [] if v.get("Ir")]
    of = {v.get("name"): v for v in stage.get("variants") or []}
    gone = [n for n in names if n not in of or not (ir / "variants" / n / "stage.json").is_file()]
    if gone:
        raise RuntimeError(
            f"{spec.get('Id') or spec_file.stem} was built again without {', '.join(gone)}, which it has in the game: "
            "install it again from its project first, or take it out of the game (8 · Install)"
        )
    stage["variants"] = [of[n] for n in names]
    for rel, data in [("stage.json", stage), *((f"variants/{n}/stage.json", None) for n in names)]:
        data = data if data is not None else _read(ir / rel)
        data.pop(NOT_READ, None)
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for table, key, name in _images(spec.get("Location") or {}):
        if Path(table[key]).is_file():
            shutil.copyfile(table[key], out / name)
    (out / SPEC).write_text(_sha(spec_file), encoding="utf-8")  # last: without it, it is not whole


def kept_ir(spec_file: Path, work: Path) -> Path | None:
    """The folder kept for an installed stage, None without one or with another spec's."""
    d = folders.kept_dir(work) / spec_file.stem.lower()
    try:
        return d if (d / SPEC).read_text(encoding="utf-8") == _sha(spec_file) else None
    except OSError:
        return None


def renamed(spec_file: Path, spec: dict, work: Path) -> None:
    """Write an installed spec with another text for the menu (status.write_spec): what was kept for it stays its own."""
    d = kept_ir(spec_file, work)
    status.write_spec(spec_file, spec)
    if d is not None:
        (d / SPEC).write_text(_sha(spec_file), encoding="utf-8")


def pending(acr: str, work: Path) -> Path:
    """Where a stage's is written as its build starts; done() makes it the installed one with the spec."""
    return folders.kept_dir(work) / f"{acr.lower()}.pending"


def done(acr: str, work: Path) -> None:
    new, d = pending(acr, work), folders.kept_dir(work) / acr.lower()
    if new.is_dir():
        shutil.rmtree(d, ignore_errors=True)
        os.replace(new, d)


def remove(acr: str, work: Path) -> None:
    for d in (folders.kept_dir(work) / acr.lower(), pending(acr, work)):
        shutil.rmtree(d, ignore_errors=True)


def keep_missing(work: Path, but: set[str], log: Callable[[str], None]) -> None:
    """Keep what is not kept yet of the stages installed (by a version of the app that did not) from their Stage IR as
    it is now, except `but` (ACR ids in lowercase: installed again or taken out). Before the builds: it raises when a
    stage's Stage IR no longer has a variant the stage has in the game."""
    for f in status.installed_with(work, lambda line: None):
        if f.stem.lower() in but or kept_ir(f, work):
            continue
        try:
            ir = Path(_read(f).get("IrDir") or "")
            if not (ir / "stage.json").is_file():
                continue  # gone: jobs.lost_ir says so
            keep(f, ir, pending(f.stem, work))
        except (OSError, ValueError, AttributeError) as e:  # as before: the install reads it where it is
            log(f"  {f.name}: its Stage IR could not be kept ({e})")
            continue
        done(f.stem, work)


def menu_specs(work: Path, specs: list[Path]) -> list[Path]:
    """These installed specs as the install step is to read them, in menu_specs_dir: each with the Stage IR kept for it.
    An image is the kept one only when it is gone from where it was: a location's is one for all its stages, and one
    chosen since shows with the first of them installed again."""
    out = folders.menu_specs_dir(work)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for f in specs:
        d = kept_ir(f, work)
        if d is None:
            shutil.copyfile(f, out / f.name)
            continue
        spec = _read(f)
        spec["IrDir"] = str(d)
        for table, key, name in list(_images(spec.get("Location") or {})):
            if not Path(table[key]).is_file() and (d / name).is_file():
                table[key] = str(d / name)
        (out / f.name).write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return [out / f.name for f in specs]
