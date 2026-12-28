#!/usr/bin/env python3
"""SessionEnd hook: let the repo's adapter stop what the ending Claude session started.

Today that is the API adapter's servers. Their ledger bindings survive, so a resume can
reclaim the same port. No-op outside harness repos. Exits 0, or 2 when the harness itself cannot load, so the owner sees why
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


def _main_dir(cwd: str) -> Path | None:
    import core
    try:
        main = core.main_root(Path(cwd) if cwd else Path.cwd())
    except core.Usage:
        return None
    if (main / ".harness" / "config.toml").exists() or any((main / "task").glob("*/state.yaml")):
        return main
    return None


def main() -> int:
    sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
    try:
        import core
        adapters = {ad.name: ad for ad in core.all_adapters()}  # one that cannot load is said, not skipped (ADR 0004)
    except Exception as e:
        print(f"api session-end: the harness cannot load, so no server was stopped: {e}", file=sys.stderr)
        return 2
    event = _event()
    cwd = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "."
    main = _main_dir(str(cwd))
    if not main:
        return 0
    try:
        cfg = core.load_config(main)
    except Exception:
        return 0
    end = adapters[core.adapter_name(cfg)].session_end
    if not end:
        return 0
    try:
        lines = end(main, (event.get("session_id") or "").strip())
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
