#!/usr/bin/env python3
"""Mock HTTP backend for `mock:<scenario>` proofs. Stdlib only; started by `harness.py ios mock start <T> <scenario>`.

A scenario pack is `.harness/mock/<scenario>/routes.json`:

    {"GET /v1/quote": {"status": 200, "body_file": "quote.json"},
     "POST /v1/orders": {"status": 422, "body": {"code": "AMOUNT_TOO_LOW"}, "delay_ms": 300},
     "GET /v1/assets/*": {"status": 200, "body": []}}

Keys are `METHOD /path` with `*` globs; the query string is ignored. Unmatched requests get 501 and are
logged with `matched: null`, so a proof can show exactly what the app called.
"""
import argparse
import fnmatch
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    pack = Path(a.pack)
    routes = json.loads((pack / "routes.json").read_text())
    log = Path(a.log)

    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            path = urlsplit(self.path).path
            key = f"{self.command} {path}"
            match = next((k for k in routes if k == key), None) or \
                next((k for k in routes if fnmatch.fnmatchcase(key, k)), None)
            length = int(self.headers.get("Content-Length") or 0)
            body_in = self.rfile.read(length).decode(errors="replace") if length else ""
            if match:
                spec = routes[match]
                time.sleep(spec.get("delay_ms", 0) / 1000)
                status = spec.get("status", 200)
                body = (pack / spec["body_file"]).read_bytes() if "body_file" in spec \
                    else json.dumps(spec.get("body", {})).encode()
                headers = {"Content-Type": "application/json", **spec.get("headers", {})}
            else:
                status, headers = 501, {"Content-Type": "application/json"}
                body = json.dumps({"error": "no mock route", "route": key}).encode()
            # Before the answer: a client that has its answer may read the log at once.
            with log.open("a") as f:
                f.write(json.dumps({"at": time.time(), "route": key, "matched": match, "status": status,
                                    "request_body": body_in[:2000]}) + "\n")
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

        def log_message(self, *args):
            pass

    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
