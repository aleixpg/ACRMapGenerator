"""Every self.<name> the GUI's Api uses is one it has: a method or attribute renamed or moved elsewhere (to the
Session) would otherwise fail only when the page calls that method, as an error in the app."""

import ast
import inspect

from acr_map_generator.gui import api as api_mod
from acr_map_generator.gui import common


def _class(module, name):
    tree = ast.parse(inspect.getsource(module))
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)


def test_every_name_the_api_uses_is_there():
    module = api_mod
    cls, base = _class(module, "Api"), _class(common, "AppApi")
    set_in_init = {
        t.attr
        for n in [*ast.walk(cls), *ast.walk(base)]
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self"
    }
    used = {
        (n.attr, n.lineno)
        for n in [*ast.walk(cls), *ast.walk(base)]
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"
    }
    missing = sorted((line, name) for name, line in used if name not in set_in_init and not hasattr(module.Api, name))
    assert not missing, f"Api uses names it does not have: {missing}"


def test_an_error_of_a_call_goes_to_the_log_for_a_bug_report(tmp_path, monkeypatch):
    # an error the page shows is in the Log (Copy, for an issue), a project open or not; no folders in it
    from acr_map_generator.gui.api import Api, _safe

    def deep():
        raise RuntimeError("reading the image failed")

    monkeypatch.setattr(Api, "broken", _safe(lambda self: deep()), raising=False)
    api = Api()
    assert api.broken() == {"error": "reading the image failed"}
    api.page_error("Error: reading the image failed")
    lines = api.log()["lines"]
    assert lines[0] == "error in <lambda>: RuntimeError: reading the image failed"
    assert any(x.startswith("  at test_api_names.py:") and x.endswith(" deep") for x in lines)
    assert lines[-1] == "[page] Error: reading the image failed"
    assert not any("\\" in x or "/" in x for x in lines)
    assert api.log()["lines"] == []  # read once
