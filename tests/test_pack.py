"""Export this project (Settings; core/pack.py): the zip holds what the author made, not what Fetch and Build get again."""

import tomllib
import zipfile

import pytest

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.pack import pack_project

AUTHOR = {"name": "Someone", "email": "someone@example.org", "url": "https://example.org"}


def _project(tmp_path):
    p = tmp_path / "projects" / "la_test"
    stage_mod.write_location(p, {"id": "la_test", "name": "La Test", "country": "FR"}, AUTHOR)
    (p / ".manifest.json").write_text("{}", encoding="utf-8")
    for d in ("_lidar", "_draw/import", "ss1/build/terrain", "ss1/stage_ir/la_test_ss1"):
        (p / d).mkdir(parents=True)
        (p / d / "data.bin").write_bytes(b"\0" * 64)
    (p / "ss1" / "ss1.toml").write_text(
        '[source]\nfile = "x.kml"\nauthor = "Someone"\nauthor_email = "someone@example.org"\n'
        'author_url = "https://example.org"\n\n[terrain]\nresolution_m = 1\n',
        encoding="utf-8",
    )
    (p / "ss1" / "ss1.route.geojson").write_text("{}", encoding="utf-8")
    (p / "ss1" / "ss1.pacenotes.json").write_text("[]", encoding="utf-8")
    (p / "ss1" / "ss1.pacenotes.~draft.json").write_text("[]", encoding="utf-8")
    (p / "la_test.acrmg.kml.bak-20261204").write_text("<kml/>", encoding="utf-8")
    (p / "logo.png").write_bytes(b"png")
    return p


def test_the_zip_leaves_out_downloads_and_builds(tmp_path):
    p = _project(tmp_path)
    r = pack_project(p, tmp_path / "out.zip")
    with zipfile.ZipFile(r["path"]) as z:
        names = sorted(z.namelist())
    assert names == [
        "la_test/la_test.acrmg",
        "la_test/logo.png",
        "la_test/ss1/ss1.pacenotes.json",
        "la_test/ss1/ss1.route.geojson",
        "la_test/ss1/ss1.toml",
    ]
    assert sorted(r["left_out"]) == [
        ".manifest.json",
        "_draw/",
        "_lidar/",
        "la_test.acrmg.kml.bak-20261204",
        "ss1/build/",
        "ss1/ss1.pacenotes.~draft.json",
        "ss1/stage_ir/",
    ]
    assert len(r["files"]) == 5 and r["bytes"] > 0
    assert not (tmp_path / "out.zip.part").exists()


def test_the_author_stays_unless_left_out(tmp_path):
    p = _project(tmp_path)
    with zipfile.ZipFile(pack_project(p, tmp_path / "with.zip")["path"]) as z:
        assert tomllib.loads(z.read("la_test/la_test.acrmg").decode())["author"]["email"] == AUTHOR["email"]
    with zipfile.ZipFile(pack_project(p, tmp_path / "without.zip", author=False)["path"]) as z:
        project = z.read("la_test/la_test.acrmg").decode()
        stage = z.read("la_test/ss1/ss1.toml").decode()
    assert "someone" not in project.lower() and "author" not in tomllib.loads(project)
    assert "someone" not in stage.lower()
    src = tomllib.loads(stage)["source"]
    assert src == {"file": "x.kml"} and tomllib.loads(project)["location"]["id"] == "la_test"
    # the project on disk keeps them
    assert stage_mod.read_location_author(p)["email"] == AUTHOR["email"]
    assert "author_email" in (p / "ss1" / "ss1.toml").read_text(encoding="utf-8")


def test_a_folder_that_is_not_a_project(tmp_path):
    with pytest.raises(ValueError, match="not a project"):
        pack_project(tmp_path, tmp_path / "x.zip")
