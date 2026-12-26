#!/usr/bin/env python3
"""SessionEnd hook: stop API servers owned by the ending Claude session only.

Ledger bindings survive so a resume can reclaim the same port. No-op outside API
harness repos. Exits 0, or 2 when the harness itself cannot load, so the owner sees why
servers were left running. Never exits 1 (ADR 0004).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_PLUGIN = Path(__file__).resolve().parents[1]


def _event() -> dict:
    try:
        event = json.load(sys.stdin)
    except Exception:
        return {}
    return event if isinstance(event, dict) else {}


def _main_dir(cwd: str, harness) -> Path | None:
    try:
        main = harness.main_root(Path(cwd) if cwd else Path.cwd())
    except harness.Usage:
        return None
    if (main / ".harness" / "config.toml").exists() or any((main / "task").glob("*/state.yaml")):
        return main
    return None


def main() -> int:
    sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
    try:
        import harness
        from adapters import api
    except (Exception, SystemExit) as e:  # harness.py itself ends with SystemExit when a sibling fails
        print(f"api session-end: the harness cannot load, so no server was stopped: {e}", file=sys.stderr)
        return 2
    event = _event()
    cwd = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "."
    main = _main_dir(str(cwd), harness)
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
