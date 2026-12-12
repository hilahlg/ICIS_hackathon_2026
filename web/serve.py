"""Serve the web UI on http://127.0.0.1:8602 (this computer only).

    uv run python web/serve.py

Plain static files, no build step. Caching is off, so edits show up on reload.
"""

import functools
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# WEB_HOST=0.0.0.0 in Docker (docker-compose.yml still publishes it on 127.0.0.1 only).
HOST, PORT = os.environ.get("WEB_HOST", "127.0.0.1"), 8602


class NoCacheHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # keep the console quiet
        pass


if __name__ == "__main__":
    handler = functools.partial(NoCacheHandler, directory=str(Path(__file__).parent))
    print(f"Web UI: http://{HOST}:{PORT}  (close this window to stop)")
    ThreadingHTTPServer((HOST, PORT), handler).serve_forever()
