#!/usr/bin/env python3
"""SessionEnd hook: stop API servers owned by the ending Claude session only.

Ledger bindings survive so a resume can reclaim the same port. No-op outside API
harness repos. Always exits 0 — a broken hook must never wedge SessionEnd.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
import harness  # noqa: E402
from adapters import api  # noqa: E402


def _event() -> dict:
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def _main_dir(cwd: str) -> Path | None:
    try:
        main = harness.main_root(Path(cwd) if cwd else Path.cwd())
    except harness.Usage:
        return None
    if (main / ".harness" / "config.toml").exists() or any((main / "task").glob("*/state.yaml")):
        return main
    return None


def main() -> int:
    event = _event()
    cwd = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "."
    main = _main_dir(str(cwd))
    if not main:
        return 0
    try:
        cfg = harness.load_config(main)
    except Exception:
        return 0
    if cfg.get("adapter", {}).get("name") != "api":
        return 0
    session = (
        (event.get("session_id") or "").strip()
        or api.owner_session()
    )
    if not session:
        return 0
    # Ensure cwd-based main_root resolves the harness repo for shutdown/gc.
    os.chdir(main)
    try:
        lines = api.shutdown_session(main, session, harness)
        if lines:
            print("\n".join(lines))
    except Exception as e:
        print(f"api session-end error (ignored): {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"api session-end error (ignored): {e}", file=sys.stderr)
        raise SystemExit(0)
