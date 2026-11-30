"""A small local web server for the page's 3D view: it serves the files of registered folders (a Stage IR, the
viewer's ground texture) to the window, which cannot read the disk itself. Only 127.0.0.1, only registered folders,
each under a random token."""

from __future__ import annotations

import mimetypes
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote


class FileServer:
    def __init__(self) -> None:
        self._roots: dict[str, Path] = {}
        self._server: ThreadingHTTPServer | None = None

    def url(self, folder: str | Path) -> str:
        """The base URL ("http://127.0.0.1:<port>/<token>/") under which folder's files are served."""
        folder = Path(folder).resolve()
        token = next((k for k, v in self._roots.items() if v == folder), None)
        if token is None:
            token = secrets.token_hex(8)
            self._roots[token] = folder
        if self._server is None:
            self._start()
        return f"http://127.0.0.1:{self._server.server_address[1]}/{token}/"

    def file_url(self, path: str | Path) -> str:
        path = Path(path)
        return self.url(path.parent) + path.name

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None

    def _start(self) -> None:
        roots = self._roots

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - the http.server name
                token, _, rest = unquote(self.path.split("?")[0]).lstrip("/").partition("/")
                root = roots.get(token)
                f = (root / rest).resolve() if root else None
                if f is None or not f.is_file() or root not in f.parents:
                    self.send_error(404)
                    return
                data = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args) -> None:  # quiet
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, name="acrmg-files", daemon=True).start()
