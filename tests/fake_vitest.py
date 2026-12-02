#!/usr/bin/env python3
"""Minimal vitest-shaped CLI for API e2e selftests. Not used in production.

Records argv + env to a marker file when FAKE_VITEST_MARKER is set, writes a
stub junit file when --outputFile is passed, and exits according to
FAKE_VITEST_EXIT (default 0). When FAKE_VITEST_FLAKE=1, prints a retry-pass
line so the harness can surface FLAKE-PASS.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    marker = os.environ.get("FAKE_VITEST_MARKER", "")
    if marker:
        Path(marker).write_text(json.dumps({
            "argv": argv,
            "cwd": os.getcwd(),
            "BASE_URL": os.environ.get("BASE_URL", ""),
            "API_BEARER_TOKEN": os.environ.get("API_BEARER_TOKEN", ""),
        }))
    out_file = None
    if "--outputFile" in argv:
        i = argv.index("--outputFile")
        if i + 1 < len(argv):
            out_file = Path(argv[i + 1])
    if out_file is not None:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(
            '<?xml version="1.0"?>\n<testsuites><testsuite name="e2e" tests="1"/></testsuites>\n'
        )
    # Echo bearer when present so selftests can assert harness redaction in api-e2e.log.
    token = os.environ.get("API_BEARER_TOKEN", "")
    if token:
        print(f"Authorization: Bearer {token}")
    if os.environ.get("FAKE_VITEST_FLAKE") == "1":
        print("✓ smoke path works (retry x1)")
        print("Tests 1 passed")
    else:
        print("✓ smoke path works")
        print("Tests 1 passed")
    try:
        return int(os.environ.get("FAKE_VITEST_EXIT", "0"))
    except ValueError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
