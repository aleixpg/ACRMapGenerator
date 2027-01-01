"""One changelog file per change, put together at the release (scripts/changelog.py, changelogs/README.md; #712)."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts/changelog.py"
spec = importlib.util.spec_from_file_location("changelog_script", SCRIPT)
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)

ROOT_LOG = """# Changelog

## [Unreleased]

### Added

- Already here.

### Fixed

- An old fix.

## [0.1.0] - 2026-01-01

### Added

- Released.
"""
BUILDER_LOG = """# Changelog

## [Unreleased]

### Fixed

- Newer.

### Fixed

- Older.
"""


@pytest.fixture
def repo(tmp_path):
    for folder, log in ((tmp_path, ROOT_LOG), (tmp_path / "builder", BUILDER_LOG)):
        (folder / "changelogs").mkdir(parents=True)
        (folder / "changelogs/README.md").write_text("# One file per change\n", encoding="utf-8")
        (folder / "CHANGELOG.md").write_text(log, encoding="utf-8", newline="\n")
    return tmp_path


def add(folder: Path, name: str, text: str) -> Path:
    path = folder / "changelogs" / name
    path.write_text(text, encoding="utf-8")
    return path


def test_release_puts_the_files_in_the_version_and_deletes_them(repo):
    add(repo, "no-ticket.md", "### Added\n\n- Third.\n")
    add(repo, "614-second.md", "### Added\n\n- Second (#614),\n  on two lines – é.\n\n### Changed\n\n- Changed.\n")
    add(repo, "38-first.md", "### Added\n\n- First (#38).\n")
    add(repo / "builder", "614-tool.md", "### Fixed\n\n- Of the builder.\n\n### Added\n\n- A tool.\n")
    assert changelog.main(["release", "0.2.0", "--date", "2026-02-03"], repo) == 0
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == ROOT_LOG.replace(
        "## [Unreleased]\n\n### Added\n\n- Already here.\n\n",
        "## [Unreleased]\n\n## [0.2.0] - 2026-02-03\n\n### Added\n\n- First (#38).\n- Second (#614),\n"
        "  on two lines – é.\n- Third.\n- Already here.\n\n### Changed\n\n- Changed.\n\n",
    )
    # the builder has no releases of its own
    assert (repo / "builder/CHANGELOG.md").read_text(encoding="utf-8") == BUILDER_LOG.replace(
        "### Fixed\n\n- Newer.", "### Added\n\n- A tool.\n\n### Fixed\n\n- Of the builder.\n- Newer."
    )
    assert b"\r" not in (repo / "CHANGELOG.md").read_bytes()
    for folder in (repo, repo / "builder"):
        assert [p.name for p in (folder / "changelogs").iterdir()] == ["README.md"]


def test_next_release_starts_from_an_empty_unreleased(repo):
    assert changelog.main(["release", "0.2.0"], repo) == 0
    assert changelog.main(["release", "0.3.0"], repo) == 1  # nothing to release
    add(repo, "fix.md", "### Fixed\n\n- A fix.\n")
    assert changelog.main(["release", "0.3.0", "--date", "2026-03-04"], repo) == 0
    text = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [Unreleased]\n\n## [0.3.0] - 2026-03-04\n\n### Fixed\n\n- A fix.\n\n## [0.2.0] - " in text


def test_a_version_already_there_changes_nothing(repo, capsys):
    path = add(repo, "fix.md", "### Fixed\n\n- A fix.\n")
    assert changelog.main(["release", "0.1.0"], repo) == 1
    assert "already" in capsys.readouterr().out
    assert path.exists() and (repo / "CHANGELOG.md").read_text(encoding="utf-8") == ROOT_LOG


@pytest.mark.parametrize(
    "name, text, says",
    [
        ("My Change.md", "### Added\n\n- A.\n", "small letters"),
        ("change.txt", "### Added\n\n- A.\n", "small letters"),
        ("change.md", "- A.\n", "starts with a heading"),
        ("change.md", "", "starts with a heading"),
        ("change.md", "### New\n\n- A.\n", "'New' is not one of"),
        ("change.md", "### Added\n\nA.\n", "starts with '- '"),
        ("change.md", "### Added\n", "starts with '- '"),
        ("change.md", "### Added\n\n- A.\n\n### Added\n\n- B.\n", "twice"),
        ("change.md", "### Added\n\n- Released.\n", "delete the file"),
    ],
)
def test_check_says_what_is_wrong(repo, capsys, name, text, says):
    assert changelog.main(["check"], repo) == 0
    add(repo, name, text)
    assert changelog.main(["check"], repo) == 1
    assert says in capsys.readouterr().out
    assert changelog.main(["release", "0.2.0"], repo) == 1  # and a release stops before writing
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == ROOT_LOG


def test_the_files_of_this_repository_are_fine():
    assert changelog.main(["check"]) == 0
