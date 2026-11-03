#!/usr/bin/env python3
"""PreToolUse guard for the harness plugin. Exit 2 blocks the tool call; stderr tells the agent why.

- secrets: refuse to read secret files, in every repo (scripts copy or source them instead).
- shell, draft-only and main-tree rules: only in harness repos (a `.harness/config.toml`, or run folders).
"""
from __future__ import annotations

import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "build" / "scripts"))
import harness  # noqa: E402

SECRET_GLOBS = [".env", ".env.*", ".dev.vars", ".dev.vars.*", "*.pem", "*.key", "*.p12", "*.pfx",
                "*.keystore", "*.jks", "id_rsa*", "id_ed25519*", "*.secrets", "secrets.*"]
SECRET_OK = {".env.example", ".env.sample", ".env.template", ".dev.vars.example"}
READERS = r"(cat|less|more|head|tail|bat|grep|rg|ag|sed|awk|strings|xxd|od|base64|jq|yq|diff|open|code|vi|vim|nano)"

SHELL_RULES = [
    (r"(^|[\s;&|(])(ba|z|da|k)?sh\s+-c\b",
     "inline `sh -c` prompts even in bypass mode and stalls unattended runs: write a script file and run it"),
    (r"(^|[\s;&|(])rm\s+[^;&|]*\$\{?\w",
     "`rm` with a variable path prompts and can delete the wrong tree: use a literal path, or `harness.py cleanup`"),
    (r"(^|[\s;&|(])find\s+(/|~)(\s|$)",
     "`find /` or `find ~` triggers macOS privacy prompts: search inside the repo"),
    (r"(^|[\s;&|(])git\s+(-C\s+\S+\s+)?add\s+(-A|--all|-u|\.)(\s|$)",
     "stage explicit paths (`git add <file>...`), never everything"),
    (r"(^|[\s;&|(])git\s+(-C\s+\S+\s+)?commit\b[^;&|]*\s-(?!-)[a-zA-Z]*a[a-zA-Z]*(\s|$)",
     "`git commit -a` stages everything: stage explicit paths first"),
]

DRAFT_RULES = [
    (r"\bgh\s+pr\s+ready\b", "delivery stops at a draft PR: the owner marks it ready"),
    (r"\bgh\s+pr\s+merge\b", "delivery stops at a draft PR: the owner merges"),
    (r"\bgh\s+pr\s+(edit|create)\b[^;&|]*--(add-)?reviewer", "the owner requests reviewers"),
    (r"\bgh\s+pr\s+review\b[^;&|]*--approve", "the author never approves its own work"),
]


def block(msg: str) -> None:
    print(f"harness guard: {msg}", file=sys.stderr)
    sys.exit(2)


def is_secret(path: str, extra: list[str]) -> bool:
    name = Path(path).name
    if name in SECRET_OK:
        return False
    return any(fnmatch.fnmatch(name, g) for g in SECRET_GLOBS + extra)


def harness_main(cwd: str) -> Path | None:
    try:
        main = harness.main_root(Path(cwd))
    except harness.Usage:
        return None
    if (main / ".harness" / "config.toml").exists() or any((main / "task").glob("*/state.yaml")):
        return main
    return None


def check_force_push(cmd: str) -> None:
    for push in re.findall(r"\bgit\s+(?:-C\s+\S+\s+)?push\b[^;&|]*", cmd):
        tokens = push.split()
        lease = [t for t in tokens if t.startswith("--force-with-lease")]
        plain = [t for t in tokens if t in ("--force", "-f") or (t.startswith("+") and len(t) > 1)]
        if plain:
            block("plain force-push is never allowed: use --force-with-lease=<ref>:<expected-oid> after an owner-asked rebase")
        if lease and not all(re.fullmatch(r"--force-with-lease=[^:\s]+:[0-9a-f]{7,40}", t) for t in lease):
            block("force-with-lease must pin the expected oid: --force-with-lease=<ref>:<expected-oid>")


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    tool, inp = event.get("tool_name", ""), event.get("tool_input", {}) or {}
    cwd = event.get("cwd") or "."
    main_dir = harness_main(cwd)
    extra = []
    if main_dir:
        extra = list(harness.load_config(main_dir).get("secrets", {}).get("patterns", []))

    # secrets, everywhere
    paths = [inp.get(k) for k in ("file_path", "notebook_path", "path") if inp.get(k)]
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob"):
        for p in paths + ([inp["glob"]] if inp.get("glob") else []):
            if is_secret(p, extra):
                block(f"{p} is a secret file: never read or edit it. Scripts copy or source it without printing values.")
    if tool == "Bash":
        cmd = inp.get("command", "")
        for m in re.finditer(rf"(^|[\s;&|(]){READERS}\b([^;&|]*)", cmd):
            for tok in m.group(3).split():
                if not tok.startswith("-") and is_secret(tok.strip("'\""), extra):
                    block(f"`{m.group(2)} {tok}` would print a secret file: copy it (`cp`) or source it inside a script instead")

    if not main_dir:
        return

    if tool == "Bash":
        cmd = inp.get("command", "")
        for pattern, msg in SHELL_RULES + DRAFT_RULES:
            if re.search(pattern, cmd):
                block(msg)
        check_force_push(cmd)

    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") and paths:
        target = Path(paths[0])
        if not target.is_absolute():
            target = Path(cwd) / target
        target = target.resolve()
        allowed = [main_dir / ".worktrees", main_dir / "task", main_dir / ".harness"]
        if target.is_relative_to(main_dir) and not any(target.is_relative_to(a) for a in allowed):
            runs = harness.active_runs(main_dir)
            if runs:
                roots = ", ".join(f"{r.get('ticket')} → {r.get('worktree')}" for r in runs)
                block(f"{target} is in the MAIN checkout while a run is active ({roots}). "
                      "Edit the same path under the run's worktree ROOT.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # a broken guard must never wedge the session
        print(f"harness guard error (allowed): {e}", file=sys.stderr)
        sys.exit(0)
