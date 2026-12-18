"""Multi-threaded HTTP server supporting REST API, SSE real-time stream, and static UI."""

from __future__ import annotations

import json
import mimetypes
import queue
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .db import init_db, utc_now_iso
from .events import EVENT_BUS
from .handlers import handle_api_request

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


class OpsRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, db_path: Path | None = None, **kwargs) -> None:
        self.db_path = db_path
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:
        # Keep console output concise and readable during demos/tests
        pass

    def _headers_dict(self) -> dict[str, str]:
        return {k.lower(): v for k, v in self.headers.items()}

    def _read_body(self) -> bytes:
        length_raw = self.headers.get("Content-Length")
        if not length_raw:
            return b""
        try:
            length = int(length_raw)
        except ValueError:
            return b""
        return self.rfile.read(length) if length > 0 else b""

    def _send_raw(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Session-Token")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/events":
            self._handle_sse()
            return
        if parsed.path.startswith("/api/"):
            status, hdrs, body = handle_api_request(
                "GET", self.path, b"", self._headers_dict(), db_path=self.db_path
            )
            self._send_raw(status, hdrs, body)
            return
        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        body = self._read_body()
        status, hdrs, resp = handle_api_request(
            "POST", self.path, body, self._headers_dict(), db_path=self.db_path
        )
        self._send_raw(status, hdrs, resp)

    def do_PUT(self) -> None:
        body = self._read_body()
        status, hdrs, resp = handle_api_request(
            "PUT", self.path, body, self._headers_dict(), db_path=self.db_path
        )
        self._send_raw(status, hdrs, resp)

    def do_DELETE(self) -> None:
        body = self._read_body()
        status, hdrs, resp = handle_api_request(
            "DELETE", self.path, body, self._headers_dict(), db_path=self.db_path
        )
        self._send_raw(status, hdrs, resp)

    def _handle_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        sub = EVENT_BUS.subscribe()
        try:
            hello = json.dumps({"event": "connected", "timestamp": utc_now_iso()})
            self.wfile.write(f"event: connected\ndata: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    msg = sub.get(timeout=15.0)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            EVENT_BUS.unsubscribe(sub)

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("", "/") else req_path.lstrip("/")
        candidate = (FRONTEND_DIR / rel).resolve()
        try:
            candidate.relative_to(FRONTEND_DIR.resolve())
        except ValueError:
            self._send_raw(403, {"Content-Type": "text/plain"}, b"Forbidden")
            return

        if not candidate.is_file():
            # SPA fallback to index.html for unknown non-asset paths
            if "." not in Path(rel).name:
                candidate = FRONTEND_DIR / "index.html"
            else:
                self._send_raw(404, {"Content-Type": "text/plain"}, b"Not Found")
                return

        ext = candidate.suffix.lower()
        mime = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        data = candidate.read_bytes()
        self._send_raw(200, {"Content-Type": mime, "Cache-Control": "no-cache"}, data)


class OpsHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def create_server(
    host: str = "127.0.0.1", port: int = 8080, db_path: Path | None = None
) -> OpsHTTPServer:
    init_db(db_path=db_path, seed_if_empty=True)
    handler_cls = partial(OpsRequestHandler, db_path=db_path)
    return OpsHTTPServer((host, port), handler_cls)
