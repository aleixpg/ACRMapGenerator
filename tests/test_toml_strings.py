"""Names with control characters in the files written by hand: written, read, changed and written again."""

import shutil
import tomllib

import pytest
from conftest import EXAMPLE

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.process.route_import import replace_blocks, route_block, set_keys, source_block
from acr_map_generator.session import Session

ALL = "".join(map(chr, range(0x20))) + '\x7f\x85\u2028\u2029 "q" \\ é 🏁'


@pytest.mark.parametrize("name", ["a\nb", "a\tb", "a\x7fb", "a\x1bb", "a\u2028[b]\u2028c", ALL])
def test_a_name_comes_back_as_it_was(name):
    text = stage_mod.location_text({"id": "x", "name": name, "country": "FR"}, {"name": name, "url": name})
    text = replace_blocks(
        text, {"project": stage_mod.project_block(name, name), "source": source_block(name, name, "")}
    )
    for _ in range(2):  # changed, and back
        text = set_keys(text, "location", {"name": "other"})
        assert tomllib.loads(text)["location"]["name"] == "other"
        text = set_keys(text, "location", {"name": name})
    got = tomllib.loads(text)
    assert got["location"]["name"] == got["author"]["name"] == got["project"]["description"] == name
    assert got["source"]["file"] == name and got["location"]["country"] == "FR"


def test_a_comment_has_no_control_characters():
    text = route_block([], "", "TarmacSmooth", "a\nb", [], ["line \x7f\x07 1"])
    assert tomllib.loads(text)["route"]["surface"] == "TarmacSmooth"


def test_a_description_of_several_lines_is_saved_again_and_again():
    p = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(p / "la_fauge.acrmg")
    for description in ("Two\nlines\tand a tab", "Two\n[other]\nlines"):
        s.edit_location(description=description)
        file = s.save()
        assert stage_mod.read_project_meta(p)["description"] == description
        s = Session(file)
        assert s.location_description == description
