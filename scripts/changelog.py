"""The changelog, one file per change (#712): `changelogs/` holds the entries until a release puts them in CHANGELOG.md.

    uv run python scripts/changelog.py check            # the files are as they should be; CI runs it on every push
    uv run python scripts/changelog.py release 0.15.0   # at a release: put them in CHANGELOG.md, delete them

builder/changelogs/ goes to builder/CHANGELOG.md the same way, but stays under [Unreleased] there: the builder has no
releases of its own. How to write a file: changelogs/README.md.
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADINGS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")  # in the order a new one is placed
UNRELEASED = "## [Unreleased]"
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.md")


def files(folder: Path) -> list[Path]:
    """The folder's changes: those of a ticket first, by its number, then the others by name."""

    def order(p: Path):
        number = re.match(r"\d+(?=-|\.)", p.name)
        return (0, int(number[0]), p.name) if number else (1, 0, p.name)

    return sorted((p for p in folder.glob("*") if p.name != "README.md"), key=order)


def read(path: Path) -> dict[str, str]:
    """A file's entries by heading. ValueError says what is wrong with it."""
    if not NAME.fullmatch(path.name):
        raise ValueError("the name is small letters, digits and hyphens, ending in .md, as 614-game-on-another-pc.md")
    before, *parts = re.split(r"^#+ *(.*?) *$", path.read_text(encoding="utf-8"), flags=re.M)
    if before.strip() or not parts:
        raise ValueError("it starts with a heading, as ### Added")
    out: dict[str, str] = {}
    for heading, body in zip(parts[::2], parts[1::2]):
        if heading not in HEADINGS:
            raise ValueError(f"'{heading}' is not one of the headings: {', '.join(HEADINGS)}")
        if heading in out:
            raise ValueError(f"'{heading}' is there twice")
        body = body.strip()
        if not body.startswith("- "):
            raise ValueError(f"an entry under '{heading}' starts with '- '")
        out[heading] = body
    return out


def check(folder: Path, changelog: Path) -> list[str]:
    """What is wrong with the folder's files, a line each."""
    known = " ".join(changelog.read_text(encoding="utf-8").split())
    problems = []
    for path in files(folder):
        try:
            entries = read(path)
        except ValueError as e:
            problems.append(f"{folder.name}/{path.name}: {e}")
            continue
        # a fix released from a branch of its own: the release deleted the file there, main still has it
        if any(" ".join(body.split()) in known for body in entries.values()):
            problems.append(f"{folder.name}/{path.name}: already in {changelog.name}, delete the file")
    return problems


def _insert(section: str, heading: str, entries: str) -> str:
    """The [Unreleased] section with these entries first under the heading, which is added in its place if missing."""
    if m := re.search(rf"^### {heading}\n+", section, flags=re.M):
        return section[: m.end()] + entries + "\n" + section[m.end() :]
    for later in HEADINGS[HEADINGS.index(heading) + 1 :]:
        if m := re.search(rf"^### {later}$", section, flags=re.M):
            return f"{section[: m.start()]}### {heading}\n\n{entries}\n\n{section[m.start() :]}"
    return f"{section.rstrip()}\n\n### {heading}\n\n{entries}\n\n"


def put_together(text: str, changes: list[dict[str, str]], version: str = "", date: str = "") -> str:
    """The changelog with these changes added to what [Unreleased] has. With a version, all of it becomes that
    version's section, under a new empty [Unreleased]."""
    start = re.search(rf"^{re.escape(UNRELEASED)}\n", text, flags=re.M)
    if not start:
        raise ValueError(f"no '{UNRELEASED}' section")
    if version and re.search(rf"^## \[{re.escape(version)}\]", text, flags=re.M):
        raise ValueError(f"there is a '## [{version}]' section already")
    following = re.compile(r"^## ", flags=re.M).search(text, start.end())
    end = following.start() if following else len(text)
    section = text[start.end() : end]
    for heading in HEADINGS:
        if entries := "\n".join(c[heading] for c in changes if heading in c):
            section = _insert(section, heading, entries)
    if version:
        if not section.strip():
            raise ValueError("nothing to release: no files, and nothing under [Unreleased]")
        section = f"\n## [{version}] - {date}\n\n{section.strip()}\n\n"
    return text[: start.end()] + section + text[end:]


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="The changelog, one file per change (changelogs/README.md)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="check the files")
    release = commands.add_parser("release", help="put the files in the changelogs, then delete them")
    release.add_argument("version", help="the version released, as 0.15.0")
    release.add_argument("--date", default=datetime.date.today().isoformat(), help="its date (default: today)")
    args = parser.parse_args(argv)

    places = [(p / "changelogs", p / "CHANGELOG.md") for p in (root, root / "builder")]
    problems = [line for folder, changelog in places for line in check(folder, changelog)]
    if problems:
        print("\n".join(problems))
        return 1
    count = sum(len(files(folder)) for folder, _ in places)
    if args.command == "check":
        print(f"checked {count} changelog files: OK")
        return 0

    written = []
    try:
        for folder, changelog in places:
            changes = [read(p) for p in files(folder)]
            version = args.version if folder.parent == root else ""
            written.append(
                (changelog, put_together(changelog.read_text(encoding="utf-8"), changes, version, args.date))
            )
    except ValueError as e:
        print(f"{changelog}: {e}")
        return 1
    # only once both are made, so that a problem leaves everything as it was
    for changelog, text in written:
        changelog.write_text(text, encoding="utf-8", newline="\n")
    for folder, _ in places:
        for path in files(folder):
            path.unlink()
    print(f"{args.version}: {count} files put in the changelogs and deleted. Read CHANGELOG.md before committing it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
