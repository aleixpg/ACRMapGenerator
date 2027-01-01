"""The 3D view's local file server: registered folders only, under a token, with CORS for the page."""

import subprocess
import sys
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


@pytest.mark.skipif(sys.platform != "linux", reason="Qt's and GTK's cache folders on Linux")
def test_clear_web_cache_clears_qts_and_gtks_unless_another_window_is_open(tmp_path, monkeypatch):
    from acr_map_generator.gui.app import clear_web_cache

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(sys, "argv", ["/somewhere/bin/acr-map-generator-gui"])
    storage = tmp_path / "storage"
    qt = tmp_path / "cache" / "acr-map-generator-gui" / "QtWebEngine" / "pywebview" / "Cache"
    gtk = storage / "cache" / "WebKitCache"
    for d in (qt / "Cache_Data", gtk / "Version 17", storage / "localstorage"):
        d.mkdir(parents=True)
    clear_web_cache(storage, alone=False)
    assert qt.exists() and gtk.exists()
    clear_web_cache(storage, alone=True)
    assert not list(qt.parent.iterdir()) and not list(gtk.parent.iterdir())
    assert (storage / "localstorage").exists()


def test_closing_asks_only_while_building_or_unsaved(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui import app

    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path)  # no pacenotes left unsaved there

    asked = []
    monkeypatch.setattr(app, "ask", lambda title, text: asked.append(text) or False)
    monkeypatch.setattr(app, "ask_save", lambda title, text: pytest.fail("nothing unsaved: not asked to save"))
    idle = SimpleNamespace(_job=None, _session=SimpleNamespace(edited=[]))
    assert app.confirm_close(idle) is True and not asked  # nothing to lose: closes
    building = SimpleNamespace(_job=SimpleNamespace(running=True), _session=SimpleNamespace(edited=[]))
    assert app.confirm_close(building) is False  # the user said Cancel: stays open
    assert "build is running" in asked[0]
    installing = SimpleNamespace(_job=None, _install=SimpleNamespace(running=True), _session=SimpleNamespace(edited=[]))
    assert app.confirm_close(installing) is False  # an install running asks too
    assert "install is running" in asked[1]


def test_closing_with_changes_not_saved_saves_drops_or_stays(monkeypatch):
    """#542: Save, Don't save or Cancel; Don't save drops the drafts too, a Save that needs a question stays open."""
    from types import SimpleNamespace

    from acr_map_generator.gui import app

    calls, told = [], []

    class FakeApi:
        _job = None
        _install = None

        def __init__(self, saved):
            self._session = SimpleNamespace(edited=["SS1"], location_edited=False)
            self.saved = saved

        def _drafts(self):
            return {"pacenotes": ["ss2"], "terrain": [], "menu": True}

        def save(self):
            calls.append("save")
            return self.saved

        def discard_unsaved(self):
            calls.append("discard")
            return {"file": {}}

    texts = []
    answer = ["cancel"]
    monkeypatch.setattr(app, "ask_save", lambda title, text: texts.append(text) or answer[0])
    monkeypatch.setattr(app, "tell", lambda title, text: told.append(text))
    monkeypatch.setattr(app, "ask", lambda title, text: pytest.fail("unsaved: asked to save, not OK / Cancel"))
    assert app.confirm_close(FakeApi({"path": "x"})) is False and calls == []  # Cancel: stays, nothing done
    assert "SS1" in texts[0] and "ss2" in texts[0] and "7 · Menu" in texts[0]  # every kind named
    answer[0] = "discard"
    assert app.confirm_close(FakeApi({"path": "x"})) is True and calls == ["discard"]
    answer[0] = "save"
    calls.clear()
    assert app.confirm_close(FakeApi({"path": "x"})) is True and calls == ["save"]
    assert app.confirm_close(FakeApi({"confirm_move": {}})) is False and "moves" in told[0]  # asked in the app
    assert app.confirm_close(FakeApi({"error": "disk full"})) is False and "disk full" in told[1]
    answer[0] = None  # no box to ask with: closes, the drafts left for the next open to ask about
    calls.clear()
    assert app.confirm_close(FakeApi({"path": "x"})) is True and calls == []


def test_closing_is_asked_by_the_page_and_by_the_system_box_where_it_cannot(monkeypatch):
    """#542: with a window the page asks in its own dialog (askClose) and closes the window itself (close_app); a page
    that does not answer leaves it to the system's box. Once answered it closes without asking again."""
    import threading
    from types import SimpleNamespace

    from acr_map_generator.gui import app

    Real = threading.Thread

    def Now(target, args=(), daemon=None):  # confirm_close's thread run at once; the page's own as it is
        if target is not app._ask_page:
            return Real(target=target, args=args, daemon=daemon)
        return SimpleNamespace(start=lambda: target(*args))

    monkeypatch.setattr(threading, "Thread", Now)
    scripts, closed = [], []
    page = [True]

    class Window:
        def evaluate_js(self, script):
            scripts.append(script)
            return page[0]

    class FakeApi:
        _job = None
        _install = None
        _may_close = False
        _window = Window()
        _session = SimpleNamespace(edited=["SS1"], location_edited=False)

        def _drafts(self):
            return {"pacenotes": [], "terrain": ["ss1"], "menu": False}

        def close_app(self):
            closed.append(1)

        def discard_unsaved(self):
            return {}

    monkeypatch.setattr(app, "ask_save", lambda title, text: "discard")
    monkeypatch.setattr(app.sys, "platform", "win32")  # the system's box asks at once (elsewhere: below)
    api = FakeApi()
    assert app.confirm_close(api) is False  # the page asks: the window stays until it answers
    assert "askClose(" in scripts[0] and '"terrain": ["ss1"]' in scripts[0] and closed == []
    page[0] = None  # the page cannot ask (not loaded, or broken): the system's box, then the window closes
    assert app.confirm_close(api) is False and closed == [1]
    import time

    monkeypatch.setattr(app, "PAGE_ANSWERS_S", 0.05)
    monkeypatch.setattr(Window, "evaluate_js", lambda self, script: time.sleep(1) or True)  # a page that hangs
    assert app.confirm_close(api) is False and closed == [1, 1]  # not waited for: the system's box asks
    api._may_close = True  # answered: closes
    assert app.confirm_close(api) is True
    # elsewhere (Qt: its boxes only on the GUI thread) the next click on close asks with the system's box
    monkeypatch.setattr(app.sys, "platform", "linux")
    monkeypatch.setattr(Window, "evaluate_js", lambda self, script: None)
    api = FakeApi()
    assert app.confirm_close(api) is False and closed == [1, 1] and api._ask_natively
    assert app.confirm_close(api) is True and not api._ask_natively  # asked natively: Don't save, closes


def test_closing_asks_about_a_line_being_drawn(monkeypatch):
    """Also with no project open: the first stage is drawn before there is one."""
    from acr_map_generator.gui import app
    from acr_map_generator.gui.api import Api

    texts = []
    monkeypatch.setattr(app, "ask", lambda title, text: bool(texts.append(text)))
    api = Api()
    assert app.confirm_close(api) is True and texts == []
    api.drawing_line("SS1")
    assert app.confirm_close(api) is False and "SS1" in texts[0]
    api.drawing_line("")  # in its project, or given up
    assert app.confirm_close(api) is True


def test_the_window_title_has_the_version(monkeypatch):
    from acr_map_generator.core import paths
    from acr_map_generator.gui import app

    monkeypatch.setattr(paths, "app_version", lambda: "0.13.0")
    assert app.window_title() == "ACRMapGenerator v0.13.0"
    monkeypatch.setattr(paths, "app_version", lambda: "")  # a source tree that is not installed
    assert app.window_title() == "ACRMapGenerator"


CLOSED = """
import sys, threading, time, types
from acr_map_generator.gui import app

webview = types.ModuleType("webview.platforms.any")
exec("def evaluate_js(lock):\\n    lock.acquire()", webview.__dict__)

def save():
    time.sleep(0.5)
    print("saved")
    if "answer" in sys.argv:
        lock = threading.Lock()
        lock.acquire()
        webview.evaluate_js(lock)  # for a window that is gone: for ever

threading.Thread(target=save).start()
app.end_calls()
print("ended")
"""


@pytest.mark.parametrize(("how", "said"), [("answer", ["saved"]), ("none", ["saved", "ended"])])
def test_the_app_ends_once_its_window_closed_and_its_calls_are_done(how, said):
    """pywebview can wait for ever to answer the page of a window that closed: the app went on without one."""
    r = subprocess.run([sys.executable, "-c", CLOSED, how], capture_output=True, text=True, timeout=60)
    assert (r.returncode, r.stdout.split()) == (0, said), r.stderr


def test_a_location_folder_opens_its_route_file(tmp_path):
    from acr_map_generator.gui.app import initial_file

    (tmp_path / "location.toml").write_text("", encoding="utf-8")
    (tmp_path / "ss2.pacenotes.json").write_text("{}", encoding="utf-8")  # not a route file
    assert initial_file(str(tmp_path)) is None  # no route file: the app starts empty
    (tmp_path / "rally.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) == str(tmp_path / "rally.kml")
    (tmp_path / "rally.acrmg.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) == str(tmp_path / "rally.acrmg.kml")  # the app's saved copy first
    (tmp_path / "other.acrmg.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) is None  # two saved copies: the user picks
    assert initial_file(str(tmp_path / "rally.kml")) == str(tmp_path / "rally.kml")  # a file as given
