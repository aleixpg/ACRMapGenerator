"""About's terms of use and licences (gui/web/TERMS.md, licences.json) are those of the app: scripts/make_licences.py."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "acr_map_generator" / "gui" / "web"
AGAIN = "run: uv run --extra gui python scripts/make_licences.py"


def _made():
    spec = importlib.util.spec_from_file_location("make_licences", ROOT / "scripts" / "make_licences.py")
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    return made


def _listed() -> list[dict]:
    return json.loads((WEB / "licences.json").read_text(encoding="utf-8"))


def test_the_terms_are_the_roots():
    assert (WEB / "TERMS.md").read_text(encoding="utf-8") == (ROOT / "TERMS.md").read_text(encoding="utf-8"), AGAIN


def test_what_is_in_the_repository_is_listed_as_it_is_now():
    made = _made()
    now = {
        n: "\n".join(made._text(folder / f) for f in files) for n, _, _, folder, files in made.OTHERS if n != "Python"
    }
    listed = {x["name"]: x["text"].replace(made.RULE, "\n") for x in _listed()}
    assert {n: listed.get(n) for n in now} == now, AGAIN
    vendored = {folder.name for _, _, _, folder, _ in made.OTHERS if folder.parent == made.VENDOR}
    assert vendored == {p.name for p in made.VENDOR.iterdir() if p.is_dir()}  # a new one needs its row in OTHERS


@pytest.mark.skipif(sys.platform != "win32", reason="the packages of the Windows app")
def test_every_package_is_listed_with_its_licence():
    pytest.importorskip("webview")  # the gui extra
    made, listed = _made(), _listed()
    names = {x["name"].lower().replace("_", "-") for x in listed}
    assert names == {n.lower() for n, *_ in made.OTHERS} | made.packages().keys(), AGAIN
    assert all(x["licence"] and x["url"].startswith("https://") for x in listed)
    assert [x["name"] for x in listed if not x["text"]] == ["proxy_tools"]  # its package has none
