#!/usr/bin/env python3
"""Minimal HTTP bind-and-wait server for API adapter selftests. Not used in production."""
from __future__ import annotations

import argparse
import signal
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args):
        return


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--ready", type=str, default="")
    args = p.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), _Handler)
    if args.ready:
        Path(args.ready).write_text(f"{args.port}\n")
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
