"""The login to ACRMG Hub (core/account.py) against a made-up server on this PC, with a made-up browser."""

import base64
import hashlib
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from acr_map_generator.core import account
from acr_map_generator.gui import api as api_mod


class Hub:
    """The server's side: what it was sent, what it answers."""

    def __init__(self):
        self.seen, self.tokens, self.name, self.answer = [], {}, "김랠리", {}
        self.challenge = None  # of the login the browser opened

    def me(self, token):
        rows = [{"id": i, "client": "acrmg", "this": t == token} for t, i in self.tokens.items()]
        return {"id": 7, "handle": "kimrally", "name": self.name, "connections": rows}

    def reply(self, method, path, token, body):
        self.seen.append((method, path, token, body))
        if (method, path) in self.answer:
            return self.answer[method, path]
        if path == "token":
            made = base64.urlsafe_b64encode(hashlib.sha256(body["verifier"].encode()).digest()).decode().rstrip("=")
            if body["code"] != "good" or made != self.challenge:
                return 400, {"error": {"code": "bad_code", "message": "no"}}
            new = f"acrmg_{len(self.tokens) + 1:032d}"
            self.tokens[new] = len(self.tokens) + 1
            return 200, {"token": new, "account": {"id": 7, "handle": "kimrally", "name": self.name}}
        if token not in self.tokens:
            return 401, {"error": {"code": "login_needed", "message": "no"}}
        if method == "PATCH":
            self.name = body["name"] or None
        if method == "DELETE":
            gone = [t for t, i in self.tokens.items() if path in ("me", f"me/connections/{i}")]
            for t in gone:
                del self.tokens[t]
            return 204, None
        return 200, self.me(token)


@pytest.fixture
def hub(monkeypatch):
    it = Hub()

    class Handler(BaseHTTPRequestHandler):
        def _any(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            assert self.headers["User-Agent"].startswith("ACRMG")  # a library's own name is refused
            token = (self.headers.get("Authorization") or "").removeprefix("Bearer ") or None
            status, d = it.reply(self.command, self.path.removeprefix("/api/v1/"), token, body)
            raw = d.encode() if isinstance(d, str) else b"" if d is None else json.dumps(d).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/api/v1/elsewhere")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _any  # noqa: N815

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    monkeypatch.setenv(account.API_VARIABLE, f"http://127.0.0.1:{server.server_address[1]}")
    yield it
    server.shutdown()
    server.server_close()


def browser(monkeypatch, hub, *requests_made, opens=True):
    """The system's browser: each request a dict of the callback's query, "state" the login's own unless given."""
    got = []

    def opened(url):
        assert url.startswith("https://hub.acrmg.com/login?")
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        hub.challenge = q["challenge"]
        got.append(q)

        def come_back():
            for r in requests_made:
                at = f"http://127.0.0.1:{q['port']}{r.get('path', '/callback')}"
                query = {"state": q["state"], **{k: v for k, v in r.items() if k != "path"}}
                got.append(requests.get(at, params=query, allow_redirects=False, timeout=5))

        threading.Thread(target=come_back, daemon=True).start()
        return opens

    monkeypatch.setattr(account.webbrowser, "open", opened)
    return got


def finish(login):
    end = time.monotonic() + 10
    while login.running and time.monotonic() < end:
        time.sleep(0.02)
    return login.snapshot()


def log_in(monkeypatch, hub, client="acrmg"):
    browser(monkeypatch, hub, {"code": "good"})
    assert finish(account.Login(client).start()) == {"state": "done", "failed": None}


def test_a_login_from_the_browser_to_the_token_kept(monkeypatch, hub, capfd):
    got = browser(monkeypatch, hub, {"code": "good"})
    login = account.Login("acrmg", "ko").start()
    assert finish(login)["state"] == "done"
    asked, back = got
    assert asked["client"] == "acrmg" and asked["lang"] == "ko" and len(asked["challenge"]) == 43
    assert 1024 <= int(asked["port"]) <= 65535 and 16 <= len(asked["state"]) <= 128
    assert 43 <= len(login._verifier) <= 128
    assert back.status_code == 303
    assert back.headers["Location"] == "https://hub.acrmg.com/login/done?client=acrmg&lang=ko"
    assert account.account("acrmg") == {"id": 7, "handle": "kimrally", "name": "김랠리"}
    assert account.account("acrmg-hub") is None  # each app has its own
    kept = account._path("acrmg").read_bytes()
    if sys.platform == "win32":
        assert b"acrmg_" not in kept
    out = "".join(capfd.readouterr())
    assert "good" not in out and "acrmg_0" not in out


def test_what_is_not_the_logins_own_is_ignored(monkeypatch, hub):
    strange = [
        {"state": "x" * 43, "code": "bad"},
        {"state": "é", "code": "bad"},
        {"path": "/", "code": "bad"},
        {"code": "a b"},
    ]
    got = browser(monkeypatch, hub, *strange, {"code": "good"})
    assert finish(account.Login("acrmg").start())["state"] == "done"
    assert [r.status_code for r in got[1:]] == [404] * 4 + [303]


def test_a_login_cancelled_in_the_browser_or_in_the_app(monkeypatch, hub):
    got = browser(monkeypatch, hub, {"error": "access_denied"})
    assert finish(account.Login("acrmg-hub").start())["state"] == "cancelled"
    time.sleep(0.2)
    assert got[1].headers["Location"].endswith("/login/done?client=acrmg-hub&lang=en&error=access_denied")
    browser(monkeypatch, hub)
    login = account.Login("acrmg").start()
    login.cancel()
    assert finish(login)["state"] == "cancelled"
    assert account.account("acrmg") is None and not hub.seen


@pytest.mark.parametrize(
    ("back", "how", "failed"),
    [([{"code": "wrong"}], {}, "bad_code"), ([], {"wait": 0.2}, "late"), ([], {"opens": False}, "browser")],
)
def test_a_login_that_fails(monkeypatch, hub, back, how, failed):
    browser(monkeypatch, hub, *back, opens=how.pop("opens", True))
    assert finish(account.Login("acrmg", **how).start()) == {"state": "failed", "failed": failed}
    assert account.account("acrmg") is None


def test_logging_in_again_ends_the_login_before(monkeypatch, hub):
    log_in(monkeypatch, hub)
    first = next(iter(hub.tokens))
    log_in(monkeypatch, hub)
    assert first not in hub.tokens and len(hub.tokens) == 1


def test_the_name_the_logout_and_the_deletion(monkeypatch, hub):
    log_in(monkeypatch, hub)
    assert account.rename("acrmg", " 새 이름 ")["name"] == "새 이름" == account.account("acrmg")["name"]
    assert account.rename("acrmg", "")["name"] is None
    assert account.logout("acrmg") and not hub.tokens and account.account("acrmg") is None
    log_in(monkeypatch, hub)
    hub.answer["DELETE", "me"] = 403, {"error": {"code": "login_again", "message": "old"}}
    a = api_mod.Api()
    assert a.account_delete()["failed"] == "login_again" and a.account_state()["account"]
    hub.answer.clear()
    assert a.account_delete() == {"account": None, "login": None, "deleted": True}


def test_a_login_the_server_no_longer_knows_is_forgotten(monkeypatch, hub):
    log_in(monkeypatch, hub)
    hub.answer["GET", "me"] = 502, None
    assert api_mod.Api().account_refresh()["failed"] == "offline" and account.account("acrmg")
    hub.answer.clear()
    hub.tokens.clear()
    assert api_mod.Api().account_refresh() == {"account": None, "login": None, "failed": "login_needed"}


def test_a_refusal_that_is_not_the_servers_own_keeps_the_login(monkeypatch, hub):
    log_in(monkeypatch, hub)
    hub.answer["GET", "me"] = 403, "error code: 1010"
    assert api_mod.Api().account_refresh()["failed"] == "answer" and account.account("acrmg")


def test_a_logout_the_server_is_not_told_of(monkeypatch, hub):
    log_in(monkeypatch, hub)
    hub.answer["GET", "me"] = 502, None
    assert api_mod.Api().account_logout() == {"account": None, "login": None, "told": False}


def test_the_token_goes_nowhere_else(monkeypatch, hub):
    log_in(monkeypatch, hub)
    hub.answer["GET", "me"] = 302, None
    with pytest.raises(account.AccountError):
        account.refresh("acrmg")
    assert hub.seen[-1][1] == "me"  # the redirect is not followed
    monkeypatch.setenv(account.API_VARIABLE, "http://192.0.2.1")  # not this PC: not taken
    assert account.api() == account.API
    assert account.account("acrmg") is None  # the login was with another server


def test_the_authors_key_registered_reported_and_the_packs_signed_again(monkeypatch, hub):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    from acr_map_generator.core import signing

    a = api_mod.Api()
    assert a.hub_key_state() == {"failed": "login_needed"}
    log_in(monkeypatch, hub)
    signing.ensure_key()
    first = signing.public_key()
    raw = json.dumps({"location": {"uid": "u1", "name": "Col"}}).encode()
    keys, sha = [], "a" * 64
    packs = [{"sha256": sha, "state": "listed", "revision": 2, "location": {"uid": "u1", "name": "Col"}}]
    packs[0]["key"] = {"public_key": first, "state": "active"}
    hub.answer["GET", "me/keys"] = 200, {"items": keys}
    hub.answer["GET", "me/packs"] = 200, {"items": packs}
    hub.answer["POST", "me/keys"] = 201, {}
    assert a.hub_key_state()["here"] is None

    keys.append({"public_key": first, "state": "active"})
    assert a.hub_key_register()["here"] == "active"
    sent = next(b for m, p, _, b in hub.seen if (m, p) == ("POST", "me/keys"))
    said = b"acrmg-hub-key-v1\nhttps://hub.acrmg.com\nkimrally\n"
    Ed25519PublicKey.from_public_bytes(base64.b64decode(sent["public_key"])).verify(
        base64.b64decode(sent["signature"]), said
    )

    old_sig = signing.sign_pack(raw).decode()
    hub.answer["PATCH", "me/keys"] = 200, {}
    keys[0]["state"] = packs[0]["key"]["state"] = "revoked"
    s = a.hub_key_end(None, "revoked")
    assert hub.seen[-3][3] == {"public_key": first, "state": "revoked"} and s["here"] == "revoked"
    assert s["again"] == [{"sha256": sha, "name": "Col", "revision": 2}]
    a.key_replace("")
    assert signing.public_key() != first and len(list(signing.key_path().parent.glob("author-*.pem"))) == 1

    signed = {"pack_json": base64.b64encode(raw).decode(), "pack_sig": old_sig}
    hub.answer["GET", f"me/packs/{sha}/signed"] = 200, signed
    hub.answer["PUT", f"me/packs/{sha}/signature"] = 204, None
    assert "failed" not in a.hub_sign_again()
    new = next(b["pack_sig"] for m, p, _, b in hub.seen if m == "PUT")
    assert signing.check_pack(new.encode(), raw) == signing.public_key()

    puts = sum(m == "PUT" for m, *_ in hub.seen)
    other = raw.replace(b"Col", b"Pas")  # not what the old key signed
    hub.answer["GET", f"me/packs/{sha}/signed"] = 200, signed | {"pack_json": base64.b64encode(other).decode()}
    assert a.hub_sign_again() == {"failed": "not_signed"}
    packs[0]["location"]["uid"] = "u2"  # signed, but another location than the hub says
    hub.answer["GET", f"me/packs/{sha}/signed"] = 200, signed
    assert a.hub_sign_again() == {"failed": "not_signed"}
    assert sum(m == "PUT" for m, *_ in hub.seen) == puts


@pytest.mark.parametrize("handle", ["a\nb", "", "a b", "é"])
def test_only_a_plain_account_name_is_signed(handle):
    from acr_map_generator.core import signing

    signing.ensure_key()
    with pytest.raises(signing.SigningError):
        signing.sign_account(account.SITE, handle)
