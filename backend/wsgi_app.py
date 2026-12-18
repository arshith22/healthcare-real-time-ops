"""PEP 3333 WSGI adapter for hosting Healthcare on PythonAnywhere and production WSGI servers."""

from __future__ import annotations

import json
import mimetypes
import threading
from http import HTTPStatus
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse

from .db import init_db, utc_now_iso
from .handlers import handle_api_request
from .server import FRONTEND_DIR, MIME_OVERRIDES


def _status_line(code: int) -> str:
    try:
        phrase = HTTPStatus(code).phrase
    except ValueError:
        phrase = "OK" if code < 400 else "Error"
    return f"{code} {phrase}"


def _extract_headers(environ: dict) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, val in environ.items():
        if key.startswith("HTTP_") and isinstance(val, str):
            headers[key[5:].replace("_", "-").lower()] = val
    if environ.get("CONTENT_TYPE"):
        headers["content-type"] = str(environ["CONTENT_TYPE"])
    if environ.get("CONTENT_LENGTH"):
        headers["content-length"] = str(environ["CONTENT_LENGTH"])
    return headers


def _read_request_body(environ: dict) -> bytes:
    raw_len = environ.get("CONTENT_LENGTH") or "0"
    try:
        length = int(raw_len)
    except ValueError:
        length = 0
    if length <= 0:
        return b""
    stream = environ.get("wsgi.input")
    return stream.read(length) if stream else b""


def _resolve_static_file(req_path: str) -> tuple[int, str, bytes]:
    rel = "index.html" if req_path in ("", "/") else req_path.lstrip("/")
    root_resolved = FRONTEND_DIR.resolve()
    candidate = (FRONTEND_DIR / rel).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return 403, "text/plain; charset=utf-8", b"Forbidden"

    if not candidate.is_file():
        if "." not in Path(rel).name:
            candidate = FRONTEND_DIR / "index.html"
        else:
            return 404, "text/plain; charset=utf-8", b"Not Found"

    ext = candidate.suffix.lower()
    mime = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
    return 200, mime, candidate.read_bytes()


def create_wsgi_app(db_path: Path | None = None) -> Callable[[dict, Callable], Iterable[bytes]]:
    """Build a WSGI `application(environ, start_response)` callable backed by SQLite."""
    init_lock = threading.Lock()
    initialized = False

    def _ensure_db() -> None:
        nonlocal initialized
        if initialized:
            return
        with init_lock:
            if not initialized:
                init_db(db_path)
                initialized = True

    def application(environ: dict, start_response: Callable) -> Iterable[bytes]:
        _ensure_db()
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path_info = str(environ.get("PATH_INFO", "/") or "/")
        query = str(environ.get("QUERY_STRING", "") or "")
        full_path = f"{path_info}?{query}" if query else path_info

        if method == "OPTIONS":
            start_response(
                _status_line(204),
                [
                    ("Access-Control-Allow-Origin", "*"),
                    ("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS"),
                    ("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Session-Token"),
                    ("Content-Length", "0"),
                ],
            )
            return [b""]

        if method == "GET" and path_info == "/api/events":
            # PythonAnywhere sync WSGI workers cannot hold infinite SSE streams open;
            # send an immediate heartbeat + retry hint so EventSource stays connected cleanly.
            payload = json.dumps({"event": "connected", "mode": "wsgi", "timestamp": utc_now_iso()})
            body = f"retry: 5000\nevent: connected\ndata: {payload}\n\n".encode("utf-8")
            start_response(
                _status_line(200),
                [
                    ("Content-Type", "text/event-stream; charset=utf-8"),
                    ("Cache-Control", "no-cache"),
                    ("Access-Control-Allow-Origin", "*"),
                    ("Content-Length", str(len(body))),
                ],
            )
            return [body]

        if path_info.startswith("/api/"):
            body = _read_request_body(environ)
            headers = _extract_headers(environ)
            status, hdrs, resp = handle_api_request(method, full_path, body, headers, db_path=db_path)
            out_headers = [(k, v) for k, v in hdrs.items()] + [
                ("Access-Control-Allow-Origin", "*"),
                ("Content-Length", str(len(resp))),
            ]
            start_response(_status_line(status), out_headers)
            return [b"" if method == "HEAD" else resp]

        status, mime, data = _resolve_static_file(urlparse(path_info).path)
        start_response(
            _status_line(status),
            [
                ("Content-Type", mime),
                ("Cache-Control", "no-cache"),
                ("Content-Length", str(len(data))),
            ],
        )
        return [b"" if method == "HEAD" else data]

    return application
