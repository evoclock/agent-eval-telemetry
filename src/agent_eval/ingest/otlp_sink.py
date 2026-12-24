"""Minimal loopback OTLP HTTP/JSON sink (~15 MB RAM, zero external dependencies).

Accepts POST /v1/traces, /v1/logs, and /v1/metrics and appends each JSON payload as one
line into <out_dir>/<signal>.jsonl. Designed for Claude Code or Copilot CLI OTLP http/json
export on 8 GB RAM machines where Docker/Langfuse is impractical.
"""

from __future__ import annotations

import gzip
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


SIGNAL_FILES = {
    "/v1/traces": "traces.jsonl",
    "/v1/logs": "logs.jsonl",
    "/v1/metrics": "metrics.jsonl",
}


def make_handler(out_dir: Path) -> type[BaseHTTPRequestHandler]:
    out_dir.mkdir(parents=True, exist_ok=True)

    class OTLPHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            target_file = SIGNAL_FILES.get(self.path.split("?", 1)[0])
            if not target_file:
                self.send_response(404)
                self.end_headers()
                return

            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            if self.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)

            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self.send_response(400)
                self.end_headers()
                return

            dest = out_dir / target_file
            with dest.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, separators=(",", ":")) + "\n")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

    return OTLPHandler


def create_server(out_dir: Path | str, host: str = "127.0.0.1", port: int = 4318) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("OTLP sink must bind only to loopback (127.0.0.1 or localhost).")
    return ThreadingHTTPServer((host, port), make_handler(Path(out_dir)))
