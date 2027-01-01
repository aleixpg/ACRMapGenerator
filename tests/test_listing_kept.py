"""How long a provider's list of point cloud files is kept (core/copc.py)."""

import json
import os
import time

import pytest

from acr_map_generator.core import copc
from acr_map_generator.sources.pointcloud import ign_lidarhd_copc as ign

BOX = (700000.0, 6400000.0, 701000.0, 6401000.0)
ERROR = b"<ExceptionReport>busy</ExceptionReport>"


def _list(*names):
    feats = [{"properties": {"coordonnees_nw": n, "url_npl": f"https://example.invalid/{n}"}} for n in names]
    return json.dumps({"features": feats}).encode()


@pytest.fixture
def ask(monkeypatch, tmp_path):
    """ask(answer) -> the names of the tiles, the server answering so (None: not at all); ask.count: its requests."""

    class Answer:
        def __init__(self, content):
            self.status_code, self.content = 200, content

    monkeypatch.setattr(copc.time, "sleep", lambda s: None)
    monkeypatch.setattr(ign, "_reader", copc.Reader())

    def go(answer):
        def get(*a, **k):
            go.count += 1
            if answer is None:
                raise copc.requests.ConnectionError("offline")
            return Answer(answer)

        monkeypatch.setattr(copc.requests, "get", get)
        return [t["name"] for t in ign.IgnLidarHDPointCloud().tiles(BOX, tmp_path)]

    go.count = 0
    return go


def _age(folder, days):
    (f,) = folder.glob("*.bin")
    os.utime(f, (time.time() - days * 86400,) * 2)


def test_an_empty_or_unreadable_list_is_not_kept(ask, tmp_path):
    with pytest.raises(RuntimeError, match="cannot be read"):
        ask(ERROR)
    assert ask(_list()) == [] and list(tmp_path.iterdir()) == []
    assert ask(_list("a")) == ["a"]
    assert ask(None) == ["a"] and ask.count == 3  # kept: not asked for again


@pytest.mark.parametrize("kept", [ERROR, b"", _list()])
def test_one_an_older_app_kept_is_asked_for_again(ask, tmp_path, kept):
    ask(_list("a"))
    (f,) = tmp_path.glob("*.bin")
    f.write_bytes(kept)
    assert ask(_list("b")) == ["b"] and f.read_bytes() == _list("b")


def test_a_list_is_asked_for_again_after_a_while(ask, tmp_path):
    ask(_list("a"))
    _age(tmp_path, copc.KEPT_DAYS + 1)
    for no_answer in (None, ERROR, _list()):  # the kept one serves
        assert ask(no_answer) == ["a"]
    assert ask(_list("a", "b")) == ["a", "b"] and ask(None) == ["a", "b"]


def test_points_are_kept_for_good(monkeypatch, tmp_path):
    url = "https://example.invalid/a.copc.laz"
    copc._put(copc._path(tmp_path, url, (0, 4)), b"data")
    _age(tmp_path, 1000)
    monkeypatch.setattr(copc.requests, "get", None)
    assert copc.Reader().get(url, tmp_path, (0, 4)) == b"data"
