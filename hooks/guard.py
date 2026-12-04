#!/usr/bin/env python3
"""PreToolUse guard for the harness plugin. Exit 2 blocks the tool call; stderr tells the agent why.

- secrets: refuse to read secret files, in every repo (scripts copy or source them instead).
- shell, draft-only and main-tree rules: only in harness repos (a `.harness/config.toml`, or run folders).
- tap guard: in a harness repo whose app moves value, a UI tap that reaches a value-moving control (or one the
  guard cannot resolve to a label) is refused unless a [tx] proof is armed. One arming allows one
  value-moving tap, then the guard clears it. The 15-minute limit is only a ceiling. PostToolUse caches
  elementRef → label from every UI-driver response, so the guard reads the most recent live UI tree.
  On an iOS run it also records each simulator screenshot with that snapshot's labels in the capture log.
- shell taps: during an iOS run, Bash that invokes axe, `idb ui`, cliclick, or an osascript click is refused.
  The UI driver is the only way to tap. eval, a variable as the command word, and bash -c or sh -c are refused too.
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
    import subprocess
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
    INDIRECT_SHELL_MSG = ("indirect shell commands are refused during an iOS run. "
                          "eval, a variable as the command word, and bash -c or sh -c can hide a tap.")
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


    def snapshot_labels(response) -> list[str] | None:
        """Labels of elements in a UI snapshot, or None when this response has none.

        None leaves the previous snapshot in place. An element with a nested frame
        still counts: a flat `{...}` scan drops it.
        """
        found: list[str] = []

        def walk(node) -> None:
            if isinstance(node, dict):
                ref = node.get("ref") if isinstance(node.get("ref"), str) else node.get("elementRef")
                if isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
                    found.append(str(node.get("label") or ""))
                for child in node.values():
                    walk(child)
            elif isinstance(node, list):
                for child in node:
                    walk(child)
            elif isinstance(node, str):
                text = node.strip()
                if text[:1] in "[{":
                    try:
                        walk(json.loads(text))
                    except json.JSONDecodeError:
                        return

        walk(response)
        if found:
            return found
        refs = parse_refs(response)
        if not refs:
            return None
        return [el.get("label", "") for el in refs.values()]


    def value_runs(main_dir: Path | None) -> list[dict]:
        if not main_dir or not harness.load_config(main_dir).get("app", {}).get("moves_value"):
            return []
        return harness.active_runs(main_dir)


    def ref_cache(main_dir: Path, run: dict) -> Path:
        return main_dir / "task" / run["ticket"] / "verify" / "ui-refs.json"


    def is_value(el: dict, words: list[str]) -> bool:
        label, ident = el.get("label", "").lower(), re.sub(r"[\s_-]", "", el.get("identifier", "").lower())
        return any(re.search(rf"\b{re.escape(w)}\b", label) or w.replace(" ", "") in ident for w in words)


    _IMAGE_PATH = re.compile(
        r"(?<![\w./])((?:/|\.{1,2}/)[^\s'\"`<>]+?\.(?:png|jpe?g|gif|mp4|mov))", re.I)

    def active_ios_runs(main: Path | None) -> list[dict]:
        if not main or harness.load_config(main).get("adapter", {}).get("name") != "ios":
            return []
        return harness.active_runs(main)

    def image_paths(response) -> list[str]:
        """Screenshot files named by a UI-driver response: a screenshotPath field, or a path in its text."""
        found = []

        def add(raw) -> None:
            if isinstance(raw, str) and raw and raw not in found:
                found.append(raw)

        def walk(node, key=None) -> None:
            if isinstance(node, str):
                if key == "screenshotPath":
                    add(node)
                for match in _IMAGE_PATH.finditer(node):
                    add(match.group(1))
            elif isinstance(node, dict):
                for child_key, child in node.items():
                    walk(child, child_key)
            elif isinstance(node, list):
                for child in node:
                    walk(child)

        walk(response)
        return found

    def post_tool(event: dict, main_dir: Path | None) -> None:
        tool = event.get("tool_name", "")
        if not UI_TOOLS.match(tool):
            return
        response = event.get("tool_response")
        runs = value_runs(main_dir)
        ios_runs = active_ios_runs(main_dir)
        refs = parse_refs(response) if (runs or ios_runs) else {}
        for run in runs if refs else []:
            path = ref_cache(main_dir, run)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(refs))
        leaf = tool.rsplit("__", 1)[-1]
        # Only a snapshot_ui that actually names elements replaces the stored labels.
        # An empty or unrelated tool response must not wipe a secret screen.
        if ios_runs and leaf == "snapshot_ui":
            labels = snapshot_labels(response)
            if labels is not None:
                for run in ios_runs:
                    ios.write_snapshot_labels(main_dir, run["ticket"], labels)
        if not ios_runs or leaf != "screenshot":
            return
        cwd = Path(event.get("cwd") or ".")
        fresh = snapshot_labels(response)
        for run in ios_runs:
            labels = fresh if fresh is not None else ios.read_snapshot_labels(main_dir, run["ticket"])
            if labels is None:
                continue
            for raw in image_paths(response):
                image = Path(raw)
                if not image.is_absolute():
                    image = cwd / image
                ios.record_capture(main_dir, run["ticket"], image, labels)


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


    def _command_basename(token: str) -> str:
        return _basename(token).lstrip("\\")


    def _starts_expansion(text: str, i: int) -> bool:
        """True when text[i] begins a parameter expansion ($X, ${X}, $1, $@), not $(...)."""
        if i >= len(text) or text[i] != "$" or i + 1 >= len(text):
            return False
        nxt = text[i + 1]
        return nxt == "{" or nxt in "@*#?!-" or nxt.isdigit() or nxt.isalpha() or nxt == "_"


    def _shell_tokens(segment: str) -> list[tuple[str, bool]]:
        """Words as the shell splits them, and whether each word expands a parameter.

        Quote characters are removed. A backslash keeps the next character literal, so
        a leading backslash on `$cmd` is the command named `$cmd` and does not expand.
        A word expands when an unquoted or double-quoted part of it holds a parameter
        expansion. Single quotes do not expand, which is how '$cmd' stays a literal command word.
        """
        tokens: list[tuple[str, bool]] = []
        buf: list[str] = []
        expands = False
        quote = None
        i = 0
        while i < len(segment):
            c = segment[i]
            if quote == "'":
                if c == "'":
                    quote = None
                else:
                    buf.append(c)
                i += 1
                continue
            if quote == '"':
                if c == '"':
                    quote = None
                elif c == "\\" and i + 1 < len(segment) and segment[i + 1] in "$`\"\\":
                    buf.append(segment[i + 1])
                    i += 2
                    continue
                else:
                    if c == "$":
                        expands = expands or _starts_expansion(segment, i)
                    buf.append(c)
                i += 1
                continue
            if c == "\\" and i + 1 < len(segment):
                buf.append(segment[i + 1])
                i += 2
                continue
            if c in "'\"":
                quote = c
                i += 1
                continue
            if c.isspace():
                if buf:
                    tokens.append(("".join(buf), expands))
                    buf, expands = [], False
                i += 1
                continue
            if c == "$":
                expands = expands or _starts_expansion(segment, i)
            buf.append(c)
            i += 1
        if buf:
            tokens.append(("".join(buf), expands))
        return tokens


    def _has_c_flag(args: list[str]) -> bool:
        """True when bash/sh is reading a command string: -c, or a short cluster that contains c."""
        for tok in args:
            if tok == "--":
                return False
            if tok.startswith("--"):
                continue
            body = tok.split("=", 1)[0]
            if body == "-c" or (body.startswith("-") and "c" in body[1:]):
                return True
        return False


    def _indirect_words(words: list[tuple[str, bool]]) -> bool:
        """True when this already-unwrapped command uses eval, a variable command word, or bash/sh -c."""
        if not words:
            return False
        text, expands = words[0]
        name = _command_basename(text)
        if expands or name == "eval":
            return True
        if name in ("bash", "sh") and _has_c_flag([word for word, _exp in words[1:]]):
            return True
        if name != "builtin":
            return False
        rest = list(words[1:])
        while rest and rest[0][0].startswith("-"):
            rest = rest[1:]
        if not rest:
            return False
        plain = [word for word, _exp in rest]
        peeled = _peel_wrappers(list(plain))
        if not peeled:
            return False
        dropped = len(plain) - len(peeled)
        if plain[dropped:] != list(peeled):
            return True
        return _indirect_words(rest[dropped:])


    def command_is_indirect(segment: str) -> bool:
        """True when this simple command hides its real command behind indirection."""
        words = _shell_tokens(segment)
        if not words:
            return False
        plain = [word for word, _exp in words]
        peeled = _peel_wrappers(list(plain))
        if not peeled:
            return False
        dropped = len(plain) - len(peeled)
        if plain[dropped:] != list(peeled):
            return True
        return _indirect_words(words[dropped:])


    def shell_is_indirect(cmd: str) -> bool:
        return any(command_is_indirect(part) for part in split_commands(cmd))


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


    # Interpreter one-liners. Basenames, so /usr/bin/python is the same door as python.
    # python3.12 and node20 are the same interpreters as python3 and node.
    _GIT_OPT_ARG = {"-C", "-c", "--git-dir", "--work-tree"}
    _GIT_VALUE_OPT = {"-S", "-G", "--grep"}
    _NESTED_SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "ash"}
    _VCS_DIRS = {".git", ".svn", ".hg", ".bzr", ".jj", ".sl"}
    # A path-like piece: .env, src/id_rsa, server.pem. The leading boundary keeps this off
    # ordinary words. A colon (HEAD:.env) is a boundary, so the path is its own piece.
    _PATH_PIECE = re.compile(
        r"(?:^|[^A-Za-z0-9_])(?P<p>/?(?:\.[A-Za-z0-9_-]+|[A-Za-z0-9_-]+)(?:[./](?:\.[A-Za-z0-9_-]+|[A-Za-z0-9_-]+))*)"
    )

    def mentioned_secret(text: str, extra: list[str]) -> str | None:
        """Filename of a secret path written in text, or None."""
        for match in _PATH_PIECE.finditer(text):
            piece = match.group("p")
            if is_secret(piece, extra):
                return Path(piece).name
        return None

    def shell_path(tok: str) -> str:
        """The path bash would open. Quote stripping already happened in tokenize.

        `\\.env` is `.env`. `$'.env'` and `$".env"` both survive tokenize as `$.env`.
        `$FILE` stays a variable: the guard cannot see a path that was never written out.
        """
        if "\\" in tok:
            tok = re.sub(r"\\(.)", r"\1", tok)
        if len(tok) > 1 and tok.startswith("$") and not tok.startswith("${") and not tok.startswith("$("):
            rest = tok[1:]
            if rest[:1] in (".", "/") or "/" in rest:
                return rest
        return tok

    def _first_operand(tokens: list[str]) -> str | None:
        for tok in tokens[1:]:
            if tok != "--" and not tok.startswith("-"):
                return tok
        return None

    def source_secret(tokens: list[str], extra: list[str]) -> str | None:
        """`source FILE` or `. FILE` when FILE is secret. The operand is the file, not a word inside it."""
        if not tokens or tokens[0] not in ("source", "."):
            return None
        operand = _first_operand(tokens)
        if not operand:
            return None
        path = shell_path(operand)
        if is_secret(path, extra):
            return path
        return None

    def redirect_secret(tokens: list[str], extra: list[str]) -> str | None:
        """`< file` and `2<file`. `<<` heredocs and `<<<` here-strings are not file reads."""
        for i, tok in enumerate(tokens):
            match = re.fullmatch(r"[0-9]*<(?P<path>.*)", tok)
            if not match:
                continue
            path = match.group("path")
            if path.startswith("<"):
                continue
            if not path and i + 1 < len(tokens):
                path = tokens[i + 1]
            if not path:
                continue
            path = shell_path(path)
            if is_secret(path, extra):
                return path
        return None

    def _interp_flag(name: str) -> str | None:
        base = _basename(name)
        if re.fullmatch(r"python\d*(?:\.\d+)?", base):
            return "-c"
        if base in {"node", "ruby", "perl"} or re.fullmatch(r"node\d+(?:\.\d+)?", base):
            return "-e"
        return None

    def interpreter_secret(tokens: list[str], extra: list[str]) -> str | None:
        if not tokens:
            return None
        flag = _interp_flag(tokens[0])
        if not flag:
            return None
        for i, tok in enumerate(tokens[1:], 1):
            if tok == flag:
                return mentioned_secret(" ".join(tokens[i + 1:]), extra)
            # `python -c'open(".env")'` tokenizes as one word, `-c` glued to the program.
            if tok.startswith(flag) and not tok.startswith("--"):
                return mentioned_secret(tok[len(flag):] + " " + " ".join(tokens[i + 1:]), extra)
        return None

    def nested_script(tokens: list[str]) -> str | None:
        """The script argument of `bash -c` / `sh -c`, so a nested source is still a source."""
        if not tokens or _basename(tokens[0]) not in _NESTED_SHELLS:
            return None
        for i, tok in enumerate(tokens[1:], 1):
            if tok == "-c":
                return " ".join(tokens[i + 1:])
            if tok.startswith("-c") and not tok.startswith("--"):
                return tok[2:] + " " + " ".join(tokens[i + 1:])
        return None

    def _git_args(tokens: list[str]) -> list[str]:
        """Drop git's leading options (`-C dir`, `--no-pager`) so the next word is the subcommand."""
        args = tokens[1:]
        while args and args[0].startswith("-"):
            opt = args[0].split("=", 1)[0]
            if opt == "--":
                break
            if opt in _GIT_OPT_ARG and "=" not in args[0]:
                args = args[2:]
            else:
                args = args[1:]
        return args

    def git_history_secret(tokens: list[str], extra: list[str]) -> str | None:
        """git show, diff, log -p/--patch, and cat-file when they name a secret path."""
        if not tokens or _basename(tokens[0]) != "git":
            return None
        args = _git_args(tokens)
        if not args:
            return None
        sub, rest = args[0], args[1:]
        if sub == "log" and "-p" not in rest and "--patch" not in rest:
            return None
        if sub not in ("show", "diff", "log", "cat-file"):
            return None
        i = 0
        while i < len(rest):
            tok = rest[i]
            # `-S .env` searches for the string. It does not read the file `.env`.
            if tok in _GIT_VALUE_OPT:
                i += 2
                continue
            if tok.startswith("--grep=") or (tok.startswith("-S") and tok != "-S") or (
                    tok.startswith("-G") and tok != "-G" and not tok.startswith("--")):
                i += 1
                continue
            if tok == "--" or tok.startswith("-"):
                i += 1
                continue
            path = shell_path(tok)
            if is_secret(path, extra):
                return Path(path).name
            if ":" in path:
                tail = shell_path(path.rsplit(":", 1)[1])
                if tail and is_secret(tail, extra):
                    return Path(tail).name
            i += 1
        return None

    def secret_shell(cmd: str, extra: list[str], depth: int = 0) -> str | None:
        """A secret file one of the shell forms above would read, or None."""
        if depth > 3:
            return None
        for segment in split_commands(cmd):
            tokens = _peel_wrappers(tokenize(segment))
            if not tokens:
                continue
            script = nested_script(tokens)
            if script:
                hit = secret_shell(script, extra, depth + 1)
                if hit:
                    return hit
            hit = source_secret(tokens, extra)
            if hit:
                return f"`source {hit}` would load {Path(hit).name}, a secret file. Scripts source it without printing values."
            hit = redirect_secret(tokens, extra)
            if hit:
                return f"`< {hit}` would read {Path(hit).name}, a secret file. Do not redirect a secret file into a command."
            hit = interpreter_secret(tokens, extra)
            if hit:
                return f"`{tokens[0]}` would read {hit}, a secret file. Do not open secrets from an interpreter one-liner."
            hit = git_history_secret(tokens, extra)
            if hit:
                return f"`git` would show {hit}, a secret file. Do not read a secret path from git history."
        return None

    def _split_globs(raw: str) -> list[str]:
        """Comma-separated glob pieces. A comma inside `{pem,key}` stays in the piece."""
        pieces = []
        for word in raw.split():
            buf, depth = [], 0
            for ch in word:
                if ch == "{":
                    depth += 1
                elif ch == "}" and depth:
                    depth -= 1
                if ch == "," and depth == 0:
                    pieces.append("".join(buf))
                    buf = []
                    continue
                buf.append(ch)
            if buf:
                pieces.append("".join(buf))
        return [piece for piece in pieces if piece]

    def _expand_braces(pat: str) -> list[str]:
        match = re.search(r"\{([^{}]*)\}", pat)
        if not match:
            return [pat]
        out = []
        for alt in match.group(1).split(","):
            out.extend(_expand_braces(pat[:match.start()] + alt.strip() + pat[match.end():]))
        return out

    def _glob_covers(rel: str, pattern: str) -> bool:
        rel = rel.replace("\\", "/")
        name = Path(rel).name
        for piece in _split_globs(pattern):
            for pat in _expand_braces(piece):
                pats = [pat]
                if pat.startswith("**/"):
                    pats.append(pat[3:])
                if any(fnmatch.fnmatch(rel, item) or fnmatch.fnmatch(name, item) for item in pats):
                    return True
        return False

    def _git_visible(directory: Path) -> list[str] | None:
        """Paths git does not ignore, relative to directory. None when directory is not a work tree."""
        proc = subprocess.run(
            ["git", "-C", str(directory), "ls-files", "-z", "-c", "-o", "--exclude-standard"],
            capture_output=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return None
        return [part.decode("utf-8", "surrogateescape") for part in proc.stdout.split(b"\0") if part]

    def _walk_visible(directory: Path) -> tuple[list[str], bool]:
        """Files under directory, hidden ones included. The bool is true when the walk stopped early.

        VCS directories are skipped. Grep excludes them, and a `.git` object must not look like a secret file.
        """
        found = []
        for dirpath, dirnames, filenames in os.walk(directory):
            dirnames[:] = [name for name in dirnames if name not in _VCS_DIRS]
            base = Path(dirpath)
            for name in filenames:
                found.append(name if base == directory else str((base / name).relative_to(directory)))
                if len(found) >= 20000:
                    return found, True
        return found, False

    def grep_folder_secret(inp: dict, cwd: str, extra: list[str]) -> str | None:
        """A secret file a folder Grep would search, or None.

        Claude Code's Grep skips gitignored files. Hidden files still count: an unignored `.env`
        is a secret the folder rule exists to catch. An explicit path to a secret file is refused
        by the path check above this one.
        """
        raw = inp.get("path")
        folder = Path(raw) if raw else Path(cwd)
        if not folder.is_absolute():
            folder = Path(cwd) / folder
        try:
            folder = folder.resolve()
        except OSError:
            return None
        if not folder.is_dir():
            return None
        rels = _git_visible(folder)
        truncated = False
        if rels is None:
            rels, truncated = _walk_visible(folder)
        glob = inp.get("glob") or ""
        for rel in rels:
            if glob and not _glob_covers(rel, glob):
                continue
            if is_secret(rel, extra):
                return Path(rel).name
        if truncated:
            block(f"{folder} is too large to prove it holds no searchable secret file, so Grep is refused.")
        return None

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
        if tool == "Grep":
            hit = grep_folder_secret(inp, cwd, extra)
            if hit:
                block(f"{hit} is a secret file: Grep of this folder would search it. Never read a secret file.")
        if tool == "Bash":
            cmd = inp.get("command", "")
            for m in re.finditer(rf"(^|[\s;&|(]){READERS}\b([^;&|]*)", cmd):
                for tok in m.group(3).split():
                    if not tok.startswith("-") and is_secret(tok.strip("'\""), extra):
                        block(f"`{m.group(2)} {tok}` would print a secret file. The harness copies secrets by script; do not read them from the shell.")
            why = secret_shell(cmd, extra)
            if why:
                block(why)

        if not main_dir:
            return

        if tool == "Bash":
            cmd = inp.get("command", "")
            if in_ios_run(cwd, main_dir):
                if shell_is_indirect(cmd):
                    block(INDIRECT_SHELL_MSG)
                if shell_invokes_tap(cmd):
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
