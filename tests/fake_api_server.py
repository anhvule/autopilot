#!/usr/bin/env python3
"""Minimal HTTP bind-and-wait server for API adapter selftests. Not used in production."""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class _Handler(BaseHTTPRequestHandler):
    echo_auth = False
    require_auth = False
    openapi_body = b""
    openapi_path = "/openapi.json"
    openapi_fail = False
    ready_after = 0.0
    started_at = 0.0
    redirect_to = ""
    body_lines = 0
    missing = ""

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _unauthorized(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if self.require_auth and not auth:
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"unauthorized")
            return True
        return False

    def do_GET(self):  # noqa: N802
        if self._unauthorized():
            return
        auth = self.headers.get("Authorization", "")
        path = self.path.split("?", 1)[0]
        if self.missing and path == self.missing:
            self.send_response(404)
            self.end_headers()
            return
        if self.redirect_to and path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.redirect_to)
            self.end_headers()
            return
        if path == "/long" and self.body_lines > 0:
            body = ("\n".join(f"line-{i}" for i in range(self.body_lines)) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/shape":
            # Fixed JSON for probe --schema selftests.
            payload = {"ok": True, "id": 1, "name": "item"}
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/shape-text":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"not-json")
            return
        if path == self.openapi_path:
            if self.openapi_fail or (time.time() - self.started_at) < self.ready_after:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"not ready")
                return
            if self.openapi_body:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(self.openapi_body)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            return
        self.send_response(200)
        self.end_headers()
        if self.echo_auth:
            self.wfile.write(auth.encode() or b"ok")
        else:
            self.wfile.write(b"ok")

    def do_POST(self):  # noqa: N802
        """POST /items: 422 when body carries __harness_invalid (negative-validation selftests)."""
        if self._unauthorized():
            return
        path = self.path.split("?", 1)[0]
        raw = self._read_body()
        if path == "/items" and b"__harness_invalid" in raw:
            self.send_response(422)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"invalid"}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *_args):
        return


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--echo-auth", action="store_true",
                   help="echo Authorization header in the response body (selftests)")
    p.add_argument("--require-auth", action="store_true",
                   help="401 when Authorization is missing (selftests)")
    p.add_argument("--openapi-file", default="",
                   help="serve this file at --openapi-path (selftests)")
    p.add_argument("--openapi-path", default="/openapi.json")
    p.add_argument("--openapi-fail", action="store_true",
                   help="always 503 on the OpenAPI path (selftests)")
    p.add_argument("--ready-after", type=float, default=0.0,
                   help="seconds after start before OpenAPI returns 200 (selftests)")
    p.add_argument("--redirect", default="",
                   help="302 Location for GET /redirect (selftests; probe must not follow)")
    p.add_argument("--body-lines", type=int, default=0,
                   help="GET /long returns this many text lines (selftests)")
    p.add_argument("--missing", default="",
                   help="404 on GET of this path (selftests)")
    args = p.parse_args()
    _Handler.echo_auth = args.echo_auth
    _Handler.require_auth = args.require_auth
    _Handler.openapi_path = args.openapi_path
    _Handler.openapi_fail = args.openapi_fail
    _Handler.ready_after = args.ready_after
    _Handler.redirect_to = args.redirect
    _Handler.body_lines = args.body_lines
    _Handler.missing = args.missing
    _Handler.started_at = time.time()
    if args.openapi_file:
        _Handler.openapi_body = Path(args.openapi_file).read_bytes()
    server = HTTPServer(("127.0.0.1", args.port), _Handler)
    print(f"ready port={args.port}", flush=True)

    def _stop(*_):
        # Not `server.shutdown()`: it waits for a `serve_forever` that never ran, so the signal ended nothing.
        sys.exit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while True:
        server.handle_request()


if __name__ == "__main__":
    sys.exit(main())
