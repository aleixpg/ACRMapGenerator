"""Which location and which stage a stage pack holds, whatever their names (docs/acrmgpack.md, "Ids and revisions"): a
random uid and a revision for each, made at the first export.

Kept beside the files they belong to: `share.json` in the project folder, `<stage>.share.json` in the stage's, so a stage
renamed takes its own along (core/stage.py move_stage), and an app that does not know them still opens the project.

{"schema": "acrmg/share", "version": 1, "uid": ..., "of": the project's or the stage's id, "revision": the last exported
one (0: none yet), "content": the hash of what was exported, "access": whom the location's pack was last exported for,
when not for everyone}

A copy of a project or of a stage gets new ones: of two with one uid, the copy is the one whose `of` is not its own id."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from .files import write_atomic
from .stage import project_dirs, stage_files, stage_id_of

SCHEMA, VERSION = "acrmg/share", 1
FILE = "share.json"
UID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")  # version 4, lowercase


class ShareError(ValueError):
    pass


def location_share(project: Path) -> Path:
    return project / FILE


def stage_share(stage_file: Path) -> Path:
    return stage_file.with_name(f"{stage_file.stem}.{FILE}")


def read(path: Path) -> dict | None:
    """A share file's {uid, of, revision, content}; None without one. ShareError for one that cannot be read: a new uid
    in its place would make another stage of it for everyone who has it installed."""
    if not path.is_file():
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if d["schema"] != SCHEMA or d["version"] != VERSION:
            raise ShareError(f"{path}: made by a newer app ({d['schema']} {d['version']})")
        rec = {k: d[k] for k in ("uid", "of", "revision", "content")} | {k: d[k] for k in ("access",) if k in d}
    except (OSError, ValueError, KeyError, TypeError) as e:
        if isinstance(e, ShareError):
            raise
        raise ShareError(f"{path} cannot be read ({e!r}): put back a copy of it from a backup") from None
    if (
        not isinstance(rec["uid"], str)
        or not UID.fullmatch(rec["uid"])
        or type(rec["revision"]) is not int
        or rec["revision"] < 0
    ):
        raise ShareError(f"{path}: its uid or revision is not one")
    return rec


def _write(path: Path, rec: dict) -> None:
    write_atomic(path, json.dumps({"schema": SCHEMA, "version": VERSION, **rec}, indent=1) + "\n")


def _places() -> list[tuple[Path, str]]:
    """Every share file there may be: (its path, the id of what it is beside)."""
    return [(location_share(p), p.name) for p in project_dirs()] + [
        (stage_share(f), sid) for sid, f in stage_files().items()
    ]


def _is_copy(path: Path, rec: dict, own: str) -> bool:
    """Whether another project or stage has this uid by right: it is there under the id the uid was made for."""
    if rec["of"] == own:
        return False
    for p, other in _places():
        if p == path or other != rec["of"]:
            continue
        try:
            theirs = read(p)
        except ShareError:
            continue  # it says so at its own export
        if theirs and theirs["uid"] == rec["uid"]:
            return True
    return False


def _ensure(path: Path, own: str) -> dict:
    rec = read(path)
    if rec is None or _is_copy(path, rec, own):
        rec = {"uid": str(uuid.uuid4()), "of": own, "revision": 0, "content": ""}
    elif rec["of"] != own:  # renamed: the same location or stage
        rec = {**rec, "of": own}
    else:
        return rec
    _write(path, rec)
    return rec


def ensure_location(project: Path) -> dict:
    """The location's {uid, of, revision, content}, made when it has none or is a copy of another's."""
    return _ensure(location_share(project), project.name)


def ensure_stage(stage_file: Path) -> dict:
    """A stage's, as ensure_location."""
    return _ensure(stage_share(stage_file), stage_id_of(stage_file))


def next_revision(rec: dict, content: str) -> int:
    """The revision to export `content` as: the last one when it is the same content, else the next."""
    return rec["revision"] if rec["revision"] and rec["content"] == content else rec["revision"] + 1


def exported(path: Path, rec: dict, content: str) -> dict:
    """Keep what was exported (path: location_share or stage_share), once the pack is written; returns it."""
    rec = {**rec, "revision": next_revision(rec, content), "content": content}
    _write(path, rec)
    return rec
