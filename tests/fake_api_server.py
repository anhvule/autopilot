#!/usr/bin/env python3
"""Minimal HTTP bind-and-wait server for API adapter selftests. Not used in production."""
from __future__ import annotations

import argparse
import signal
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class _Handler(BaseHTTPRequestHandler):
    echo_auth = False
    require_auth = False
    openapi_body = b""
    openapi_path = "/openapi.json"

    def do_GET(self):  # noqa: N802
        auth = self.headers.get("Authorization", "")
        if self.require_auth and not auth:
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"unauthorized")
            return
        if self.path.split("?", 1)[0] == self.openapi_path and self.openapi_body:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(self.openapi_body)
            return
        self.send_response(200)
        self.end_headers()
        if self.echo_auth:
            self.wfile.write(auth.encode() or b"ok")
        else:
            self.wfile.write(b"ok")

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
    args = p.parse_args()
    _Handler.echo_auth = args.echo_auth
    _Handler.require_auth = args.require_auth
    _Handler.openapi_path = args.openapi_path
    if args.openapi_file:
        _Handler.openapi_body = Path(args.openapi_file).read_bytes()
    server = HTTPServer(("127.0.0.1", args.port), _Handler)
    print(f"ready port={args.port}", flush=True)
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True
        server.shutdown()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while not stop:
        server.handle_request()
    return 0


if __name__ == "__main__":
    sys.exit(main())
