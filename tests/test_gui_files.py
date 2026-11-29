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
