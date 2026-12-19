"""Healthcare — Real-Time Healthcare Operations Management System entrypoint."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from backend.server import create_server


def main() -> None:
    env_port = os.environ.get("PORT")
    default_host = "0.0.0.0" if (env_port or os.environ.get("RENDER")) else "127.0.0.1"
    default_port = int(env_port) if env_port else 8080

    parser = argparse.ArgumentParser(
        description="Run the Healthcare Real-Time Operations Management Platform."
    )
    parser.add_argument("--host", default=default_host, help=f"Host address (default: {default_host})")
    parser.add_argument("--port", type=int, default=default_port, help=f"Port number (default: {default_port})")
    parser.add_argument("--db", type=Path, default=None, help="Optional SQLite database file path")
    parser.add_argument("--open", action="store_true", help="Open browser automatically on start")
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port, db_path=args.db)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"
    print(f"Healthcare Real-Time Operations Platform running at {url}")
    print("Press Ctrl+C to stop the server.")

    if args.open:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Healthcare server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
