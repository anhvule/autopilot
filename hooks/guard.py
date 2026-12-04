#!/usr/bin/env python3
"""PreToolUse guard for the harness plugin. Exit 2 blocks the tool call; stderr tells the agent why.

- secrets: refuse to read secret files, in every repo (scripts copy or source them instead).
- shell, draft-only and main-tree rules: only in harness repos (a `.harness/config.toml`, or run folders).
- tap guard: in a harness repo whose app moves value, a UI tap that reaches a value-moving control (or one the
  guard cannot resolve to a label) is refused unless a [tx] proof is armed. One arming allows one
  value-moving tap, then the guard clears it. The 15-minute limit is only a ceiling. PostToolUse caches
  elementRef → label from every UI-driver response, so the guard reads the most recent live UI tree.
- shell taps: during an iOS run, Bash that invokes axe, `idb ui`, cliclick, or an osascript click is refused.
  The UI driver is the only way to tap.
- Tower free-text: when HARNESS_TOWER=1 or cwd has `.tower-session`, refuse every write and outbound action.
- Tower Slack Send (M4): Slack write tools stay refused unless `.tower-slack-send` (or HARNESS_TOWER_SLACK_SEND=1) is armed by an owner Send tap.

Any failure of this guard, imports included, refuses the call (exit 2). Never exit 1. ADR 0004.
"""
from __future__ import annotations


def _run() -> None:
    import fcntl
    import fnmatch
    import json
    import os
    import re
    import sys
    from pathlib import Path

    _PLUGIN = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
    sys.path.insert(0, str(_PLUGIN / "tower"))
    import harness  # noqa: E402
    from adapters import ios  # noqa: E402
    from markers import TOWER_SESSION_MARKER, TOWER_SLACK_SEND_MARKER  # noqa: E402

    TAP_TOOLS = re.compile(r"^mcp__.+__(tap|long_press|touch|batch)$")
    UI_TOOLS = re.compile(r"^mcp__.+__\w+$")
    _ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
    _WRAPPERS = {"sudo", "command", "env", "nice", "nohup", "exec"}
    _WRAPPER_ARGS = {
        "sudo": {"-u", "-g", "-h", "-p", "-C", "-T", "-D", "-R", "-U", "--user", "--group", "--host",
                 "--prompt", "--chdir", "--role", "--type", "--close-from", "--command-timeout"},
        "nice": {"-n", "--adjustment"},
        "env": {"-u", "--unset", "-S", "--split-string", "-C", "--chdir"},
    }
    SHELL_TAP_MSG = ("shell taps are refused during an iOS run. Use the UI driver, "
                     "not axe, idb ui, cliclick, or osascript clicks.")
    VALUE_TAP_MSG = ("'{label}' looks value-moving. Only a [tx] proof may tap it: "
                     "`harness.py ios tx arm <T> A<n> --account <test account>`, on a test account only.")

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


    REMOTE_TOOL = re.compile(r"^mcp__.*(linear|slack).*$", re.I)
    SLACK_TOOL = re.compile(r"^mcp__.*slack.*$", re.I)
    READ_VERB = re.compile(r"(^|_)(get|list|search|read|fetch|find|query|view|download)(_|$)", re.I)
    TOWER_WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}


    def remote_write_guard(tool: str, main_dir: Path | None) -> None:
        """Build rule 9 as code: inside a run, tracker and chat tools are read-only."""
        if not main_dir or not REMOTE_TOOL.match(tool) or READ_VERB.search(tool.rsplit("__", 1)[-1]):
            return
        if harness.active_runs(main_dir):
            block(f"{tool} writes to a tracker or chat: a run never does that. Put it in the handoff's Needs you, "
                  "or `harness.py clarify` it.")


    def is_tower_session(cwd: str) -> bool:
        """Tower free-text Sonnet sessions are marked by env and/or a cwd marker file."""
        if os.environ.get("HARNESS_TOWER") == "1":
            return True
        return (Path(cwd) / TOWER_SESSION_MARKER).exists()


    def is_tower_slack_send_armed(cwd: str) -> bool:
        """M4: owner Send tap arms a one-shot Slack write gate."""
        if os.environ.get("HARNESS_TOWER_SLACK_SEND") == "1":
            return True
        return (Path(cwd) / TOWER_SLACK_SEND_MARKER).exists()


    def is_slack_write_tool(tool: str) -> bool:
        return bool(SLACK_TOOL.match(tool) and not READ_VERB.search(tool.rsplit("__", 1)[-1]))


    def tower_readonly_guard(tool: str, cwd: str) -> None:
        """Q16: Tower free-text refuses every write and every outbound action.

        M4 exception: a Slack write tool is allowed only while the owner Send gate is armed.
        """
        if not is_tower_session(cwd):
            return
        if is_slack_write_tool(tool):
            if is_tower_slack_send_armed(cwd):
                return
            block("Tower Slack write refused without an owner Send tap")
        if tool in TOWER_WRITE_TOOLS:
            block(f"Tower free-text is read-only: {tool} writes are refused")
        if tool == "Bash":
            block("Tower free-text is read-only: shell (writes and outbound) is refused")
        if tool.startswith("mcp__") and not READ_VERB.search(tool.rsplit("__", 1)[-1]):
            block(f"Tower free-text is read-only: {tool} is an outbound action")


    def block(msg: str) -> None:
        print(f"harness guard: {msg}", file=sys.stderr)
        sys.exit(2)


    def is_secret(path: str, extra: list[str]) -> bool:
        return harness.is_secret(path, extra)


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


    def leaf_strings(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from leaf_strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from leaf_strings(v)


    def parse_refs(response) -> dict:
        """elementRef → {label, identifier} from a UI-driver response (JSON objects, or text lines)."""
        text = "\n".join(leaf_strings(response)).replace('\\"', '"')
        refs = {}
        for chunk in re.findall(r"\{[^{}]*\}", text):
            m = re.search(r'"?(?:elementRef|ref)"?\s*[:=]\s*"?(e\d+)\b', chunk)
            if m:
                label = re.search(r'"?label"?\s*[:=]\s*"([^"]*)"', chunk)
                ident = re.search(r'"?identifier"?\s*[:=]\s*"([^"]*)"', chunk)
                refs[m.group(1)] = {"label": label.group(1) if label else "", "identifier": ident.group(1) if ident else ""}
        if not refs:
            for line in text.splitlines():
                m = re.match(r"^\W*(e\d+)\b(.*)$", line.strip())
                if m:
                    quoted = re.findall(r'"([^"]+)"', m.group(2))
                    ident = re.search(r"\bid(?:entifier)?[=:]\s*(\S+)", m.group(2))
                    refs[m.group(1)] = {"label": " ".join(quoted), "identifier": ident.group(1) if ident else ""}
        return refs


    def value_runs(main_dir: Path | None) -> list[dict]:
        if not main_dir or not harness.load_config(main_dir).get("app", {}).get("moves_value"):
            return []
        return harness.active_runs(main_dir)


    def ref_cache(main_dir: Path, run: dict) -> Path:
        return main_dir / "task" / run["ticket"] / "verify" / "ui-refs.json"


    def is_value(el: dict, words: list[str]) -> bool:
        label, ident = el.get("label", "").lower(), re.sub(r"[\s_-]", "", el.get("identifier", "").lower())
        return any(re.search(rf"\b{re.escape(w)}\b", label) or w.replace(" ", "") in ident for w in words)


    def post_tool(event: dict, main_dir: Path | None) -> None:
        if not UI_TOOLS.match(event.get("tool_name", "")):
            return
        runs = value_runs(main_dir)
        refs = parse_refs(event.get("tool_response")) if runs else {}
        for run in runs if refs else []:
            path = ref_cache(main_dir, run)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(refs))


    def in_ios_run(cwd: str, main_dir: Path | None) -> bool:
        """True when cwd is inside a checkout that has an active iOS run."""
        if not main_dir or harness.load_config(main_dir).get("adapter", {}).get("name") != "ios":
            return False
        if not harness.active_runs(main_dir):
            return False
        here, main = Path(cwd).resolve(), main_dir.resolve()
        return here == main or here.is_relative_to(main)


    def split_commands(cmd: str) -> list[str]:
        """Simple commands split on unquoted newlines, ; & | && ||, and backticks."""
        parts, buf, quote = [], [], None
        i = 0
        while i < len(cmd):
            c = cmd[i]
            if quote == "'":
                buf.append(c)
                if c == "'":
                    quote = None
                i += 1
                continue
            if quote == '"':
                if c in ('"', '`'):
                    if c == '`':
                        parts.append("".join(buf))
                        buf = []
                    else:
                        buf.append(c)
                        quote = None
                    i += 1
                    continue
                buf.append(c)
                i += 1
                continue
            if c in ("'", '"'):
                quote = c
                buf.append(c)
                i += 1
                continue
            if c == '`' or c in "\n;|&":
                parts.append("".join(buf))
                buf = []
                if c in "&|" and i + 1 < len(cmd) and cmd[i + 1] == c:
                    i += 2
                else:
                    i += 1
                continue
            buf.append(c)
            i += 1
        parts.append("".join(buf))
        return parts


    def tokenize(segment: str) -> list[str]:
        tokens, buf, quote = [], [], None
        for c in segment:
            if quote:
                if c == quote:
                    quote = None
                else:
                    buf.append(c)
                continue
            if c in ("'", '"'):
                quote = c
                continue
            if c.isspace():
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                continue
            buf.append(c)
        if buf:
            tokens.append("".join(buf))
        return tokens


    def _basename(token: str) -> str:
        return Path(token).name.lower()


    def _peel_wrappers(tokens: list[str]) -> list[str]:
        """Drop leading assignments and sudo/env/nice/command/nohup/exec, flags included."""
        while tokens and (_ASSIGN.match(tokens[0]) or _basename(tokens[0]) in _WRAPPERS):
            if _basename(tokens[0]) not in _WRAPPERS:
                tokens = tokens[1:]
                continue
            name, i, takes = _basename(tokens[0]), 1, _WRAPPER_ARGS.get(_basename(tokens[0]), set())
            while i < len(tokens):
                tok = tokens[i]
                if tok == "--":
                    i += 1
                    break
                if name == "env" and _ASSIGN.match(tok):
                    i += 1
                    continue
                if tok.startswith("-"):
                    flag = tok.split("=", 1)[0]
                    if flag in takes and "=" not in tok:
                        i += 2
                    else:
                        i += 1
                    continue
                break
            tokens = tokens[i:]
        return tokens


    def _osascript_taps(tokens: list[str], depth: int) -> bool:
        source, i = [], 1
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("-e", "-l", "--language") and i + 1 < len(tokens):
                if tok == "-e":
                    source.append(tokens[i + 1])
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
            source.append(tok)
            i += 1
        text = "\n".join(source)
        for inner in re.findall(r"""do shell script\s+(?:"([^"]*)"|'([^']*)')""", text, re.I):
            script = inner[0] or inner[1]
            if command_invokes_tap(script, depth + 1):
                return True
        if re.search(r"\bAXPress\b", text):
            return True
        stripped = re.sub(r'"[^"]*"|\'[^\']*\'', '""', text)
        return bool(re.search(r"\bclick\b", stripped, re.I))


    def command_invokes_tap(segment: str, depth: int = 0) -> bool:
        """True when this simple command invokes axe, idb ui, cliclick, or an osascript click."""
        if depth > 3:
            return False
        tokens = _peel_wrappers(tokenize(segment))
        if not tokens:
            return False
        name = _basename(tokens[0])
        if name in ("axe", "cliclick"):
            return True
        if name == "idb" and any(t.lower() == "ui" for t in tokens[1:]):
            return True
        if name == "osascript" and _osascript_taps(tokens, depth):
            return True
        return False


    def shell_invokes_tap(cmd: str) -> bool:
        return any(command_invokes_tap(part) for part in split_commands(cmd))


    def choose_armed(runs: list[dict], cwd: str):
        """The one armed run this tap belongs to, or 'many' when that is ambiguous."""
        armed = [run for run in runs if ios.tx_armed(run)]
        if not armed:
            return None
        here = Path(cwd).resolve()
        matched = []
        for run in armed:
            wt = run.get("worktree") or ""
            if not wt:
                continue
            root = Path(wt).resolve()
            if here == root or here.is_relative_to(root):
                matched.append(run)
        if len(matched) == 1:
            return matched[0]
        if len(matched) > 1 or len(armed) > 1:
            return "many"
        return armed[0]


    def consume_tx(main_dir: Path, run: dict, label: str) -> bool:
        """Clear the arming under a lock. False when it was already gone."""
        ticket = run.get("ticket") or ""
        path = main_dir / "task" / ticket / "state.yaml"
        lock_path = path.with_name(".tx.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = harness.read_flat(path) if path.exists() else {}
            if not ios.tx_armed(state):
                return False
            item = state.get("tx_armed") or ""
            r = harness.Run(ticket, main_dir)
            r.set(tx_armed="", tx_armed_at="", tx_account="")
            r.journal("decided", f"tx tap consumed for {item}: {label}")
            return True


    def tap_guard(tool: str, inp: dict, main_dir: Path | None, cwd: str) -> None:
        runs = value_runs(main_dir)
        if not runs or not TAP_TOOLS.match(tool):
            return
        kind = tool.rsplit("__", 1)[-1]
        refs = [st.get("elementRef") for st in inp.get("steps", [])] if kind == "batch" else [inp.get("elementRef")]
        if kind == "touch" or not all(refs):
            block("this app moves value: raw coordinate touches are refused. Tap by elementRef from snapshot_ui, "
                  "so the guard can read the control's label.")
        cache = {}
        for run in runs:
            p = ref_cache(main_dir, run)
            if p.exists():
                cache.update(json.loads(p.read_text()))
        words = ios.ios_cfg(harness.load_config(main_dir))["value_words"]
        value_hits = []
        for ref in refs:
            el = cache.get(ref)
            if el is None:
                block(f"unknown elementRef {ref}: take snapshot_ui first so the guard can read what it is.")
            if is_value(el, words):
                value_hits.append(el)
        if not value_hits:
            return
        armed = choose_armed(runs, cwd)
        if not armed:
            block(VALUE_TAP_MSG.format(label=value_hits[0].get("label") or value_hits[0].get("identifier")))
        if armed == "many":
            block("more than one tx arming is active. Disarm the run you are not proving, then arm again.")
        if len(value_hits) > 1:
            block("one arming allows one value-moving tap. Split the batch and arm again for the next one.")
        el = value_hits[0]
        if not consume_tx(main_dir, armed, el.get("label") or el.get("identifier") or "value-moving control"):
            block(VALUE_TAP_MSG.format(label=el.get("label") or el.get("identifier")))


    def main() -> None:
        try:
            event = json.load(sys.stdin)
        except json.JSONDecodeError:
            return
        tool, inp = event.get("tool_name", ""), event.get("tool_input", {}) or {}
        cwd = event.get("cwd") or "."
        main_dir = harness_main(cwd)
        if event.get("hook_event_name") == "PostToolUse":
            post_tool(event, main_dir)
            return
        tower_readonly_guard(tool, cwd)
        tap_guard(tool, inp, main_dir, cwd)
        remote_write_guard(tool, main_dir)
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
                        block(f"`{m.group(2)} {tok}` would print a secret file. The harness copies secrets by script; do not read them from the shell.")

        if not main_dir:
            return

        if tool == "Bash":
            cmd = inp.get("command", "")
            if in_ios_run(cwd, main_dir) and shell_invokes_tap(cmd):
                block(SHELL_TAP_MSG)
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



    main()


if __name__ == "__main__":
    try:
        _run()
    except SystemExit:
        raise
    except Exception as e:  # a broken guard must refuse, never look like a pass
        import sys
        print(f"harness guard error: {e}", file=sys.stderr)
        sys.exit(2)
