"""The projects folder changed (Settings): its projects moved or copied into the new one, whole (builds too).

All or nothing: every project is first copied (or, on the same drive, renamed) under a temporary name in the new
folder and checked (every file there, with its size); only when all are there do they take their names, and, for a
move, are the old ones removed. When anything fails, what was made is removed (renames are undone) and the old
folder is as it was. A project whose name is in the new folder already is not touched (reported), nor are projects
outside the old folder (opened from elsewhere: they stay where they are, remembered).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .migrate import _copy, _files, _remove


@dataclass
class Transfer:
    done: list[tuple[Path, Path]] = field(default_factory=list)  # (old, new)
    skipped: list[str] = field(default_factory=list)


def size_of(folder: Path) -> int:
    return sum(_files(folder).values())


def same_drive(a: Path, b: Path) -> bool:
    b = next((p for p in [b, *b.parents] if p.exists()), b)
    return os.stat(a).st_dev == os.stat(b).st_dev


def transfer(projects: list[Path], dest: Path, mode: str, log=print) -> Transfer:
    """Move (mode "move") or copy ("copy") the projects into dest. Raises OSError (with nothing changed) when one
    fails."""
    if mode not in ("move", "copy"):
        raise ValueError(f"mode {mode!r}: move or copy")
    dest.mkdir(parents=True, exist_ok=True)
    out = Transfer()
    todo = []
    for p in projects:
        if (dest / p.name).exists():
            out.skipped.append(f"{p.name}: {dest / p.name} is there already, left in {p.parent}")
        else:
            todo.append(p)
    staged: list[tuple[Path, Path, bool]] = []  # (project, its temporary copy, renamed rather than copied)
    try:
        for p in todo:
            tmp = dest / f".{p.name}.moving"
            if tmp.exists():
                _remove(tmp)  # a run that stopped half-way
            if mode == "move" and same_drive(p, dest):
                p.rename(tmp)
                staged.append((p, tmp, True))
                continue
            log(f"{'Moving' if mode == 'move' else 'Copying'} {p.name}…")
            staged.append((p, tmp, False))
            _copy(p, tmp)
            if _files(p) != _files(tmp):
                raise OSError(f"the copy of {p} differs from it")
        for p, tmp, _ in staged:
            tmp.rename(dest / p.name)
    except OSError:
        for p, tmp, renamed in reversed(staged):
            for made in (tmp, dest / p.name):
                if not made.exists():
                    continue
                if renamed:
                    made.rename(p)  # undo
                else:
                    _remove(made)
        raise
    for p, _, renamed in staged:
        new = dest / p.name
        out.done.append((p, new))
        if mode == "move":
            if not renamed:
                try:
                    _remove(p)
                except OSError as e:
                    out.skipped.append(f"{p.name}: moved, but {p} could not be removed ({e}); remove it by hand")
            paths.moved_project(p, new)
    return out
