"""The dashboard on this computer: a small web server that only this computer can reach.

It serves the dashboard pages (``site/``), the recorded laps (the recordings folder, as ``/data/``) and
an ``index.json`` that is built from those recordings whenever they have changed, so a lap shows up in
the dashboard after a page reload. Nothing is uploaded anywhere.

Safety: it listens on 127.0.0.1 only, answers only requests addressed to 127.0.0.1 / localhost (which
stops a web page from another site reaching it through a rebound name), serves nothing outside the
dashboard and recordings folders, and gives out only ``.json`` files from the recordings.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit

from recorder.lapindex import build

log = logging.getLogger("recorder.dashboard")

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
PORT_TRIES = 20  # the next free port is used when the wanted one is taken

# Not left to the operating system: Windows can map .js to text/plain, which browsers refuse as a script.
_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
    ".woff2": "font/woff2", ".woff": "font/woff", ".txt": "text/plain; charset=utf-8",
}


def default_site_dir() -> Path:
    """The dashboard pages: the repository's site/ folder."""
    return Path(__file__).resolve().parents[1] / "site"


class LiveIndex:
    """index.json for a recordings folder, rebuilt only when a recorded file was added or changed."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._lock = threading.Lock()
        self._signature: object = None
        self._body = b""
        self._logged: set[str] = set()

    def _scan(self) -> tuple:
        files = [p for p in self._data_dir.glob("practice/**/*.json")]
        stats = []
        for p in files:
            try:
                st = p.stat()
                stats.append((str(p), st.st_mtime_ns, st.st_size))
            except OSError:  # removed while scanning
                pass
        return tuple(sorted(stats))

    def body(self) -> bytes:
        with self._lock:
            signature = self._scan()
            if signature != self._signature:
                problems: list[str] = []
                index = build(self._data_dir, prefix="data", problems=problems)
                for text in problems:
                    if text not in self._logged:  # say it once, not on every reload
                        self._logged.add(text)
                        log.warning("dashboard: skipped a file: %s", text)
                self._body = json.dumps(index, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                self._signature = signature
            return self._body


def _inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def make_handler(site_dir: Path, data_dir: Path, index: LiveIndex, allowed_hosts: set[str]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ACRecorderDashboard"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args) -> None:  # requests are not worth a log line each
            log.debug("dashboard: " + fmt, *args)

        def _send(self, status: HTTPStatus, body: bytes, ctype: str, *, cache: str = "no-cache") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _not_found(self) -> None:
            self._send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8")

        def _file(self, path: Path) -> None:
            try:
                body = path.read_bytes()
            except OSError:
                return self._not_found()
            ctype = _TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(HTTPStatus.OK, body, ctype)

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            host = (self.headers.get("Host") or "").lower()
            if host not in allowed_hosts:
                return self._send(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain; charset=utf-8")
            path = unquote(urlsplit(self.path).path)
            if "\x00" in path or "\\" in path:
                return self._not_found()
            if path == "/index.json":
                try:
                    return self._send(HTTPStatus.OK, index.body(), _TYPES[".json"], cache="no-store")
                except Exception:
                    log.exception("dashboard: could not build index.json")
                    return self._send(HTTPStatus.INTERNAL_SERVER_ERROR, b"Could not read the recordings",
                                      "text/plain; charset=utf-8")
            if path.startswith("/data/"):
                target = data_dir / path[len("/data/"):]
                if target.suffix.lower() == ".json" and target.is_file() and _inside(data_dir, target):
                    return self._file(target)
                return self._not_found()
            target = site_dir / ("index.html" if path == "/" else path.lstrip("/"))
            if target.is_file() and _inside(site_dir, target):
                return self._file(target)
            self._not_found()

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows this flag would let a second program take over a busy port


class DashboardServer:
    """Start with ``start()`` (False if it could not listen), stop with ``stop()``."""

    def __init__(self, site_dir: Path, data_dir: Path, port: int = DEFAULT_PORT) -> None:
        self._site_dir, self._data_dir, self._port = Path(site_dir), Path(data_dir), port
        self._server: Optional[_Server] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def url(self) -> Optional[str]:
        return f"http://localhost:{self._server.server_address[1]}/" if self._server else None

    def start(self) -> bool:
        if not (self._site_dir / "index.html").is_file():
            log.warning("dashboard not started: %s has no index.html", self._site_dir)
            return False
        ports = [0] if self._port == 0 else range(self._port, min(self._port + PORT_TRIES, 65536))
        for port in ports:
            try:
                server = _Server((HOST, port), BaseHTTPRequestHandler)
            except OSError:
                continue
            number = server.server_address[1]
            hosts = {f"127.0.0.1:{number}", f"localhost:{number}"}
            server.RequestHandlerClass = make_handler(self._site_dir, self._data_dir, LiveIndex(self._data_dir), hosts)
            self._server = server
            self._thread = threading.Thread(target=server.serve_forever, name="dashboard", daemon=True)
            self._thread.start()
            log.info("dashboard at %s (recordings: %s)", self.url, self._data_dir)
            return True
        log.warning("dashboard not started: no free port from %s", self._port)
        return False

    def stop(self) -> None:
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
