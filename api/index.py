"""Vercel Python Serverless Function entrypoint wrapping the Healthcare WSGI app."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import parse_qsl, urlencode

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wsgi import application as _base_application  # noqa: E402


def _unwrap_vercel_rewrite(environ: dict) -> dict:
    """Restore original PATH_INFO and QUERY_STRING when invoked via vercel.json rewrites."""
    raw_query = environ.get("QUERY_STRING", "")
    if "__path=" not in raw_query:
        return environ

    pairs = parse_qsl(raw_query, keep_blank_values=True)
    forwarded_path = None
    kept_pairs: list[tuple[str, str]] = []
    for k, v in pairs:
        if k == "__path" and forwarded_path is None:
            forwarded_path = "/" + v.lstrip("/")
        else:
            kept_pairs.append((k, v))

    if forwarded_path is None:
        return environ

    updated = dict(environ)
    updated["PATH_INFO"] = forwarded_path
    updated["QUERY_STRING"] = urlencode(kept_pairs)
    return updated


def create_vercel_app(base_app: Callable[[dict, Callable], Iterable[bytes]] | None = None) -> Callable[[dict, Callable], Iterable[bytes]]:
    """Build the WSGI callable expected by Vercel's @vercel/python runtime."""
    target = base_app or _base_application

    def handler_app(environ: dict, start_response: Callable) -> Iterable[bytes]:
        return target(_unwrap_vercel_rewrite(environ), start_response)

    return handler_app


app = create_vercel_app()
application = app
