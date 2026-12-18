"""Healthcare — Real-Time Healthcare Operations Management System entrypoint."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from backend.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the Healthcare Real-Time Operations Management Platform."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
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
