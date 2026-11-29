"""The 3D view's local file server: registered folders only, under a token, with CORS for the page."""

import urllib.error
import urllib.request

import pytest

from acr_map_generator.gui.files import FileServer


def test_serves_registered_files_only(tmp_path):
    (tmp_path / "ir").mkdir()
    (tmp_path / "ir" / "stage.json").write_text("{}", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    fs = FileServer()
    try:
        base = fs.url(tmp_path / "ir")
        assert base.startswith("http://127.0.0.1:") and base.endswith("/")
        with urllib.request.urlopen(base + "stage.json") as r:
            assert r.read() == b"{}"
            assert r.headers["Access-Control-Allow-Origin"] == "*"
        assert fs.url(tmp_path / "ir") == base  # one token per folder
        for bad in (base + "../secret.txt", base + "..%2Fsecret.txt", base.rsplit("/", 2)[0] + "/nope/stage.json"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(bad)
        assert fs.file_url(tmp_path / "ir" / "stage.json") == base + "stage.json"
    finally:
        fs.close()


def test_clear_web_cache_keeps_settings(tmp_path):
    from acr_map_generator.gui.app import clear_web_cache

    d = tmp_path / "EBWebView" / "Default"
    for name in ("Cache", "Code Cache", "Local Storage"):
        (d / name).mkdir(parents=True)
        (d / name / "f").write_text("x", encoding="utf-8")
    clear_web_cache(tmp_path)
    assert not (d / "Cache").exists() and not (d / "Code Cache").exists()
    assert (d / "Local Storage" / "f").exists()
    clear_web_cache(tmp_path / "missing")  # no folder yet: nothing to do
