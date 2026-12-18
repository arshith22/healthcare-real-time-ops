"""PEP 3333 WSGI entrypoint for PythonAnywhere and production WSGI deployments."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.wsgi_app import create_wsgi_app  # noqa: E402

application = create_wsgi_app()
