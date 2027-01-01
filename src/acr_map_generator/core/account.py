"""The author's or player's account on ACRMG Hub: the login in the system's browser, and what the hub's server is asked
with it. ACR Map Generator and ACRMG Hub each have their own login (`client`).

The app never sees a password (RFC 8252, PKCE): it listens on a free port of this PC, opens the hub's login page, and
the browser comes back to that port with a code, which the server changes for a token when the app also gives the secret
the login began with. The token goes to the server's own address alone, never to a redirect, a message or the log, and
is kept in the app data folder, on Windows encrypted for the Windows user."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

from . import paths

SITE, API = "https://hub.acrmg.com", "https://api.acrmg.com"
SITE_VARIABLE, API_VARIABLE = "ACRMG_SITE_ADDRESS", "ACRMG_API_ADDRESS"  # this PC's own alone, to try a server
CLIENTS = {"acrmg": ("ACRMG", "acr-map-generator"), "acrmg-hub": ("ACRMG-Hub", "acrmg-hub")}  # name, package
KEY_STATES = ("active", "former", "revoked")
WAIT = 600  # seconds for the login in the browser: when it fails there, nothing comes back
TIMEOUT = (10, 30)
MAX_ANSWER = 32 << 20  # a pack.json is one of the answers
CODE = re.compile(r"[A-Za-z0-9._~-]{1,512}")
TOKEN = re.compile(r"acrmg_[A-Za-z0-9._~-]{1,512}")


class AccountError(RuntimeError):
    """code: "offline", "answer" (not one this app understands), "browser" (none opened), "login_needed", or the
    server's own: "bad_code", "bad_name", "login_again", "too_many", ..."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _address(variable: str, default: str) -> str:
    a = (os.environ.get(variable) or "").rstrip("/")
    u = urlsplit(a)
    return a if u.scheme == "http" and u.hostname == "127.0.0.1" else default


def site() -> str:
    return _address(SITE_VARIABLE, SITE)


def api() -> str:
    return _address(API_VARIABLE, API)


# --- the token, kept ---


def _dpapi(data: bytes, call: str) -> bytes:
    """Windows' own encryption for the user logged in to it (CryptProtectData, CryptUnprotectData). OSError: refused."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    f = getattr(crypt32, call)
    p = ctypes.POINTER(Blob)
    f.argtypes = [p, ctypes.c_void_p, p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, p]
    f.restype = wintypes.BOOL
    buffer = ctypes.create_string_buffer(data, len(data))
    given, made = Blob(len(data), ctypes.addressof(buffer)), Blob()
    if not f(given, None, None, None, None, 1, made):  # 1: CRYPTPROTECT_UI_FORBIDDEN
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        kernel32.LocalFree(made.data)


def _path(client: str) -> Path:
    if client not in CLIENTS:
        raise ValueError(f"no such client: {client!r}")
    return paths.app_data_dir() / f"{client}.login"


def _load(client: str) -> dict | None:
    """{"api", "token", "account"} of the login kept, None without one: also when it was made by another Windows user or
    with another server."""
    try:
        data = _path(client).read_bytes()
        d = json.loads(_dpapi(data, "CryptUnprotectData") if sys.platform == "win32" else data)
        return d if d["api"] == api() and TOKEN.fullmatch(d["token"]) and _account(d["account"]) else None
    except (OSError, ValueError, KeyError, TypeError, AccountError):
        return None


def _save(client: str, token: str, account: dict) -> None:
    data = json.dumps({"api": api(), "token": token, "account": account}).encode("utf-8")
    if sys.platform == "win32":
        data = _dpapi(data, "CryptProtectData")
    path = _path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(data)
    os.replace(part, path)


def _forget(client: str, token: str) -> None:
    """This token's login goes from this PC; one made since stays."""
    own = _load(client)
    if own and own["token"] == token:
        _path(client).unlink(missing_ok=True)


def _account(d) -> dict:
    """{"id", "handle", "name": None when none is set} of an answer."""
    d = d if isinstance(d, dict) else {}
    number, handle, name = d.get("id"), d.get("handle"), d.get("name")
    if type(number) is not int or not isinstance(handle, str) or not handle or not isinstance(name, str | None):
        raise AccountError("answer", "the hub's answer is not one this app understands")
    return {"id": number, "handle": handle[:100], "name": name[:100] if name else None}


def account(client: str) -> dict | None:
    """Who is logged in, as last known, without asking the server; None: nobody."""
    own = _load(client)
    return _account(own["account"]) if own else None


# --- the server ---


def _agent(client: str) -> str:
    """What the app calls itself, "ACRMG/0.13.0": the server's guard refuses a library's own name."""
    name, package = CLIENTS[client]
    try:
        return f"{name}/{metadata.version(package)}"
    except metadata.PackageNotFoundError:  # a source tree that is not installed
        return f"{name}/0"


class _Bearer(requests.auth.AuthBase):
    """The token's header, set here so that a .netrc of the user never takes its place."""

    def __init__(self, token: str | None):
        self.token = token

    def __call__(self, r):
        if self.token:
            r.headers["Authorization"] = f"Bearer {self.token}"
        return r


def _ask(
    client: str, method: str, path: str, token: str | None = None, body: dict | None = None, wait: float = TIMEOUT[1]
) -> dict:
    """The server's answer, {} for one without a body; wait: seconds for it. No redirect is followed: the token would go with it."""
    try:
        with requests.request(
            method,
            f"{api()}/api/v1/{path}",
            json=body,
            auth=_Bearer(token),
            headers={"User-Agent": _agent(client)},
            timeout=(TIMEOUT[0], wait),
            allow_redirects=False,
            stream=True,
        ) as r:
            raw, status = b"", r.status_code
            for part in r.iter_content(1 << 16):
                raw += part
                if len(raw) > MAX_ANSWER:
                    raise AccountError("answer", "the hub's answer is too long")
    except requests.RequestException as e:
        raise AccountError("offline", f"the hub does not answer ({type(e).__name__})") from None
    if status == 204:
        return {}
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        d = None
    if status not in (200, 201):
        e = d.get("error") if isinstance(d, dict) else None
        e = e if isinstance(e, dict) else {}
        code = "offline" if status >= 500 else str(e.get("code") or "answer")
        raise AccountError(code, str(e.get("message") or f"the hub answered {status}")[:300])
    if not isinstance(d, dict):
        raise AccountError("answer", "the hub's answer is not one this app understands")
    return d


def ask(client: str, method: str, path: str, body: dict | None = None, wait: float = TIMEOUT[1]) -> dict:
    """What only one logged in may ask. A login the server no longer knows is forgotten: "login_needed"."""
    own = _load(client)
    if not own:
        raise AccountError("login_needed", "nobody is logged in")
    try:
        return _ask(client, method, path, own["token"], body, wait)
    except AccountError as e:
        if e.code == "login_needed":
            _forget(client, own["token"])
        raise


def refresh(client: str) -> dict:
    """The account as the server has it now, kept."""
    own, d = _load(client), ask(client, "GET", "me")
    got = _account(d)
    now = _load(client)
    if own and now and now["token"] == own["token"] and now["account"] != got:
        _save(client, own["token"], got)
    return got


def rename(client: str, name: str) -> dict:
    """The name shown, "" for none (the handle alone is shown then); the account."""
    ask(client, "PATCH", "me", {"name": name.strip()})
    return refresh(client)


def _end(client: str, token: str) -> None:
    """The login of this token ended on the server."""
    for c in _ask(client, "GET", "me", token).get("connections") or []:
        if isinstance(c, dict) and c.get("this") is True and type(c.get("id")) is int:
            _ask(client, "DELETE", f"me/connections/{c['id']}", token)
            return
    raise AccountError("answer", "the hub does not name this login")


def logout(client: str) -> bool:
    """Off this PC whatever the server says; False when it could not be told (the login then ends unused, in 90 days)."""
    own = _load(client)
    _path(client).unlink(missing_ok=True)
    if not own:
        return True
    try:
        _end(client, own["token"])
    except AccountError as e:
        return e.code == "login_needed"
    return True


def delete(client: str) -> None:
    """The account deleted on the server, and its packs taken off the hub. "login_again": the login is older than ten
    minutes."""
    own = _load(client)
    ask(client, "DELETE", "me")
    if own:
        _forget(client, own["token"])


# --- its signature keys and packs ---


def _items(client: str, path: str) -> list[dict]:
    items = ask(client, "GET", path).get("items")
    if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
        raise AccountError("answer", "the hub's answer is not one this app understands")
    return items


def keys(client: str) -> list[dict]:
    """The account's signature keys: [{"public_key", "fingerprint", "state", "created_at"}]."""
    items = _items(client, "me/keys")
    if not all(isinstance(x.get("public_key"), str) and x.get("state") in KEY_STATES for x in items):
        raise AccountError("answer", "the hub's answer is not one this app understands")
    return items


def packs(client: str) -> list[dict]:
    """The packs the account put on the hub, those taken off too."""
    return _items(client, "me/packs")


def register_key() -> None:
    """The author's key made the account's (signing.PasswordNeeded: unlock it first). Only soon after the login:
    "login_again"."""
    from . import signing

    own = account("acrmg")
    if not own:
        raise AccountError("login_needed", "nobody is logged in")
    ask("acrmg", "POST", "me/keys", signing.sign_account(SITE, own["handle"]))


def end_key(public_key: str, state: str) -> None:
    """A key of the account "former" (lost) or "revoked" (stolen), for good."""
    ask("acrmg", "PATCH", "me/keys", {"public_key": public_key, "state": state})


def sign_again(pack: dict) -> None:
    """A pack of packs() signed with the author's key now, its old signature checked first: by the key the hub names, on
    the location it names."""
    from . import signing

    sha = pack.get("sha256")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise AccountError("answer", "the hub's answer is not one this app understands")
    d = ask("acrmg", "GET", f"me/packs/{sha}/signed")
    try:
        raw, sig = base64.b64decode(d["pack_json"], validate=True), d["pack_sig"].encode("utf-8")
        same = signing.check_pack(sig, raw) == pack["key"]["public_key"]
        same = same and json.loads(raw)["location"]["uid"] == pack["location"]["uid"]
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):  # SigningError is a ValueError
        same = False
    if not same:
        raise AccountError("not_signed", "the file the hub sent is not signed as it says")
    ask("acrmg", "PUT", f"me/packs/{sha}/signature", {"pack_sig": signing.sign_pack(raw).decode("ascii")})


# --- the login ---


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False  # a browser may hold a connection open that it never uses
    allow_reuse_address = False  # on Windows it would let another program listen on the same port

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):  # a connection broken off: not the user's concern
        pass


class Login:
    """One login, from the browser opened to the token kept. state: "waiting" (for the browser), "checking" (the code
    with the server), "done", "cancelled", "failed" (failed: an AccountError's code, or "late")."""

    def __init__(self, client: str, lang: str = "en", wait: float = WAIT):
        _path(client)  # a client there is
        self.client, self.lang, self.wait = client, lang, wait
        self.state, self.failed = "waiting", None
        self._state = secrets.token_urlsafe(32)
        self._verifier = secrets.token_urlsafe(48)
        self._answer: dict | None = None  # {"code"} or {"error"}, the first that came back
        self._lock, self._came = threading.Lock(), threading.Event()

    @property
    def running(self) -> bool:
        return self.state in ("waiting", "checking")

    def snapshot(self) -> dict:
        return {"state": self.state, "failed": self.failed}

    def start(self) -> Login:
        self._server = _Server(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def cancel(self) -> None:
        """Wait no longer; once the browser came back it is let finish."""
        self._take({"error": "access_denied"})

    def url(self) -> str:
        """The page to open."""
        digest = hashlib.sha256(self._verifier.encode("ascii")).digest()
        return f"{site()}/login?" + urlencode(
            {
                "client": self.client,
                "port": self._server.server_address[1],
                "state": self._state,
                "challenge": base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
                "lang": self.lang,
            }
        )

    def _take(self, answer: dict) -> bool:
        with self._lock:
            if self._answer is not None:
                return False
            self._answer = answer
        return True

    def _back(self, path: str) -> str | None:
        """What a request to the port is: the page to send the browser on to, None for one that is not our login's."""
        u = urlsplit(path)
        q = {k: v[0] for k, v in parse_qs(u.query).items() if len(v) == 1}
        if u.path != "/callback" or not secrets.compare_digest(q.get("state", "").encode(), self._state.encode()):
            return None
        done = {"client": self.client, "lang": self.lang}
        if q.get("error"):
            answer = {"error": q["error"]}
            done["error"] = "access_denied"
        elif CODE.fullmatch(q.get("code", "")):
            answer = {"code": q["code"]}
        else:
            return None
        return f"{site()}/login/done?{urlencode(done)}" if self._take(answer) else None

    def _handler(self):
        login = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self):  # noqa: N802 - http.server's name
                to = login._back(self.path)
                try:
                    self.send_response(303 if to else 404)
                    if to:
                        self.send_header("Location", to)
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                finally:
                    if to:  # also when the browser did not wait for its answer: the code is there
                        login._came.set()

            def log_message(self, *args):  # its line has the code
                pass

        return Handler

    def _run(self) -> None:
        try:
            try:
                opened = webbrowser.open(self.url())
            except Exception:
                opened = False
            if not opened:
                raise AccountError("browser", "no browser opened")
            self._wait()
            if "error" in self._answer:
                if self._answer["error"] != "access_denied":
                    raise AccountError("answer", "the hub refused the login")
                self.state = "cancelled"
                return
            self.state = "checking"
            self._exchange(self._answer["code"])
            self.state = "done"
        except AccountError as e:
            self.failed, self.state = e.code, "failed"
        except Exception as e:  # the folder cannot be written, ...
            print(f"login to ACRMG Hub: {type(e).__name__}", flush=True)
            self.failed, self.state = "answer", "failed"
        finally:
            self._server.shutdown()
            self._server.server_close()

    def _wait(self) -> None:
        """Until the browser came back (and has its answer), it was cancelled, or it is too late."""
        for _ in range(max(1, int(self.wait / 0.2))):
            if self._came.wait(0.2):
                return
            with self._lock:
                if self._answer == {"error": "access_denied"}:
                    return
        if self._take({"error": "late"}):
            raise AccountError("late", "nothing came back from the browser")
        self._came.wait(2)

    def _exchange(self, code: str) -> None:
        d = _ask(self.client, "POST", "token", None, {"code": code, "verifier": self._verifier})
        token = d.get("token")
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise AccountError("answer", "the hub's answer is not one this app understands")
        before = _load(self.client)
        _save(self.client, token, _account(d.get("account")))
        if before and before["token"] != token:  # logged in again: the login before it is not needed any more
            try:
                _end(self.client, before["token"])
            except AccountError:
                pass
