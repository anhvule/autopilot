#!/usr/bin/env python3
"""PreToolUse guard for the harness plugin. Exit 2 blocks the tool call; stderr tells the agent why.

- secrets: refuse to read secret files, in every repo (scripts copy or source them instead).
- shell, draft-only and main-tree rules: only in harness repos (a `.harness/config.toml`, or run folders).
- tap guard: in a harness repo whose app moves value, a UI tap that reaches a value-moving control (or one the
  guard cannot resolve to a label) is refused unless a [tx] proof is armed. One arming allows one
  value-moving tap, then the guard clears it. The 15-minute limit is only a ceiling. Confirm, Approve,
  and `[ios] approve_words` count as value-moving. PostToolUse caches each UI snapshot. mobilebuildmcp 2.7.1
  sends a compact capture with no frames: while that lists a value-moving control, every tap is refused.
  When an elements array carries a frame for every element, the tap's centre is hit-tested against elements
  drawn later and landing on a value-moving control is refused without consuming the arming. A snapshot
  older than 60 seconds, or one that does not list every element, refuses the tap.
  On an iOS run the guard also records each simulator screenshot with that snapshot's labels.
- shell taps: during an iOS run, Bash that invokes axe, `idb ui`, cliclick, or an osascript click is refused.
  The UI driver is the only way to tap. eval, a variable as the command word, and bash -c or sh -c are refused too.
  `harness ios type --text-env … --env-file …` may name a secret file, and `harness ios type --otp`
  may run as that whole command. Assigning `HARNESS_AXE` on either swaps the program that receives the
  secret and is refused. Any other shell use of axe or `idb ui` stays refused.
- draft only: marking a PR ready, merging it or changing its base is the owner's, through `gh pr`, `gh api`,
  GraphQL, curl to GitHub, or a GitHub MCP tool. A write whose request the guard cannot read is refused.
- gate files: the state file, review records, Proof rows, the checks result and the rest of `gate_guard.GATE_FILES`
  are refused to Edit, Write and the common shell writes. So is the main checkout's config while a run is active, and
  the run's own copy unless a contract the owner approved lists it. `gate_guard.py` holds this and the next two rules.
- owner verbs: `owner-token` and the approvals are refused. A verb that needs an Owner token is refused until one waits.
- base branch: while a run is active, a `git push` straight to its base is refused.
- phase 0: while an investigate run has not had the owner's go, raw network and production clients, production
  MCP tools, WebFetch and the probe scripts themselves are refused. `harness probe` is the way out.
- Tower free-text: when HARNESS_TOWER=1 or cwd has `.tower-session`, refuse every write and outbound action.
- Tower Slack Send (M4): Slack write tools stay refused unless `.tower-slack-send` (or HARNESS_TOWER_SLACK_SEND=1) is armed by an owner Send tap.
- stale plugin: when this checkout is not on main or is behind the last-fetched origin/main, warn once per session. Exit stays 0. The warning is a JSON systemMessage plus additionalContext, because stderr from an exit-0 hook is not shown. A blocked call carries the same line on stderr instead.

Outside a harness repo most calls have nothing to check. `fast_path.py` answers those before any of the above loads.

Any failure of this guard, imports included, refuses the call (exit 2). Never exit 1. ADR 0004.
"""
from __future__ import annotations


def _run(raw: bytes = b"") -> None:
    import fcntl
    import fnmatch
    import json
    import os
    import re
    import sys
    import time
    from pathlib import Path

    _PLUGIN = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
    sys.path.insert(0, str(_PLUGIN / "tower"))
    import core  # noqa: E402
    import gate_guard  # noqa: E402
    import probes  # noqa: E402
    import adapters  # noqa: E402
    adapters.load_all()  # one that cannot load would take its rules with it: raises, so exit 2 (ADR 0004)
    from adapters import ios  # noqa: E402  (its rules are still in this file; ticket 21's second PR moves them)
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
    TYPE_LITERAL_MSG = ("`harness ios type` must be the whole command: `--text-env VAR --env-file PATH` "
                        "with a literal path, or `--otp` alone. A substitution, another flag, "
                        "or a second command can read the secret.")
    VALUE_TAP_MSG = ("'{label}' looks value-moving. Only a [tx] proof may tap it: "
                     "`harness.py ios tx arm <T> A<n> --account <test account>`, on a test account only.")
    SNAPSHOT_MAX_AGE = 60
    STALE_SNAPSHOT_MSG = ("the UI snapshot is older than 60 seconds. "
                          "Take snapshot_ui again before tapping.")
    NO_FRAME_MSG = ("the UI snapshot has no frames, so the guard cannot see what the tap would hit. "
                    "Take snapshot_ui again.")
    VISIBLE_VALUE_MSG = ("'{name}' is value-moving and this snapshot has no frames, "
                         "so the guard cannot tell what a tap would hit. The tap is refused.")
    INCOMPLETE_MSG = ("the UI snapshot does not list every element, so a value control may be hidden. "
                      "The tap is refused.")
    COVERED_TAP_MSG = ("'{label}' is covered by '{cover}', which looks value-moving. "
                       "The tap would hit that control, so it is refused.")
    CACHE_MSG = "ui-refs.json is the guard's snapshot cache. Leave it alone."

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
        if core.active_runs(main_dir):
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


    pending_plugin_warning = [""]

    def block(msg: str) -> None:
        prefix = ""
        if pending_plugin_warning[0]:
            prefix = pending_plugin_warning[0] + "\n"
            pending_plugin_warning[0] = ""
        print(f"{prefix}harness guard: {msg}", file=sys.stderr)
        sys.exit(2)

    def emit_plugin_warning(event_name: str) -> None:
        line = pending_plugin_warning[0]
        if not line:
            return
        pending_plugin_warning[0] = ""
        name = event_name if event_name in ("PreToolUse", "PostToolUse") else "PreToolUse"
        print(json.dumps({
            "systemMessage": line,
            "hookSpecificOutput": {
                "hookEventName": name,
                "additionalContext": line,
            },
        }))


    def is_secret(path: str, extra: list[str]) -> bool:
        return core.is_secret(path, extra)


    def harness_main(cwd: str) -> Path | None:
        try:
            main = core.main_root(Path(cwd))
        except core.Usage:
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


    def _frame(x, y, w, h) -> dict | None:
        try:
            x, y, w, h = float(x), float(y), float(w), float(h)
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0 or x != x or y != y or w != w or h != h:
            return None
        return {"x": x, "y": y, "width": w, "height": h}

    def _frame_of(node: dict) -> dict | None:
        raw = node.get("frame")
        if isinstance(raw, dict):
            return _frame(raw.get("x"), raw.get("y"), raw.get("width", raw.get("w")), raw.get("height", raw.get("h")))
        return None

    def _element(ref: str, label: str, identifier: str, value: str, frame) -> dict:
        return {"ref": ref, "label": label or "", "identifier": identifier or "",
                "value": value or "", "frame": frame}

    def _ref_of(node: dict) -> str | None:
        # Action hints carry elementRef and no frame. They are not elements.
        if "action" in node and "frame" not in node and "role" not in node and "ref" not in node:
            return None
        ref = node.get("ref") if isinstance(node.get("ref"), str) else None
        if ref is None and isinstance(node.get("elementRef"), str):
            ref = node["elementRef"]
        if isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
            return ref
        return None

    def snapshot_record(response) -> dict | None:
        """Elements from a UI snapshot, or None when the response names none.

        mobilebuildmcp 2.7.1's MCP capture is compact: `targets`, `scroll` and `text`
        are `ref|action|role|label|value|id` rows, and `count` is how many elements the
        screen really has. That capture has no frames. An `elements` array with a frame
        on every element is draw order (later drawn on top) and is hit-tested. Compact
        row order is not draw order, so it never supplies the hit-test.
        """
        arrays: list[list[dict]] = []
        compact: list[dict] = []
        compact_at: dict[str, int] = {}
        counts: list[int] = []
        pipe_row = re.compile(r"^(e\d+)\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|(.*)$")

        def add_compact(ref: str, label: str, identifier: str, value: str, frame) -> None:
            if ref in compact_at:
                el = compact[compact_at[ref]]
                if el["frame"] is None and frame is not None:
                    el["frame"] = frame
                if not el["label"] and label:
                    el["label"] = label
                if not el["identifier"] and identifier:
                    el["identifier"] = identifier
                if not el["value"] and value:
                    el["value"] = value
                return
            compact_at[ref] = len(compact)
            compact.append(_element(ref, label, identifier, value, frame))

        def take_array(items: list) -> None:
            parsed = []
            for node in items:
                if not isinstance(node, dict):
                    return
                ref = _ref_of(node)
                if ref is None:
                    return
                label = node.get("label") if isinstance(node.get("label"), str) else ""
                ident = node.get("identifier") if isinstance(node.get("identifier"), str) else ""
                value = node.get("value") if isinstance(node.get("value"), str) else ""
                parsed.append(_element(ref, label, ident, value, _frame_of(node)))
            if parsed:
                arrays.append(parsed)

        def from_line(line: str) -> bool:
            pipe = pipe_row.match(line.strip())
            if pipe:
                add_compact(pipe.group(1), pipe.group(4), pipe.group(6).strip(), pipe.group(5).strip(), None)
                return True
            m = re.match(r"^\W*(e\d+)\b(.*)$", line.strip())
            if not m:
                return False
            rest = m.group(2)
            quoted = re.findall(r'"([^"]*)"', rest)
            ident = re.search(r"\bid(?:entifier)?[=:]\s*(\S+)", rest)
            bracket = re.search(
                r"\[(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\]",
                rest)
            frame = _frame(*bracket.groups()) if bracket else None
            add_compact(m.group(1), " ".join(quoted), ident.group(1) if ident else "", "", frame)
            return True

        def from_text(text: str) -> None:
            stripped = text.strip()
            if stripped[:1] in "[{":
                try:
                    walk(json.loads(stripped))
                    return
                except json.JSONDecodeError:
                    pass
            for line in text.splitlines():
                from_line(line)

        def walk(node) -> None:
            if isinstance(node, dict):
                if isinstance(node.get("count"), int):
                    counts.append(node["count"])
                elems = node.get("elements")
                if isinstance(elems, list) and elems:
                    take_array(elems)
                for key in ("targets", "scroll", "text"):
                    rows = node.get(key)
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, str):
                                from_line(row)
                for child in node.values():
                    walk(child)
            elif isinstance(node, list):
                for child in node:
                    walk(child)
            elif isinstance(node, str):
                from_text(node.replace('\\"', '"'))

        walk(response)
        if arrays:
            framed_arrays = [items for items in arrays if all(item["frame"] for item in items)]
            elements = max(framed_arrays or arrays, key=len)
        elif compact:
            elements = compact
        else:
            return None
        framed = all(item["frame"] for item in elements)
        complete = not counts or max(counts) <= len(elements)
        return {"elements": elements, "framed": framed, "complete": complete}

    def read_snapshot(path: Path) -> dict | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
            return None
        elements = [el for el in data["elements"] if isinstance(el, dict) and isinstance(el.get("ref"), str)]
        if not elements:
            return None
        if isinstance(data.get("framed"), bool):
            framed = data["framed"]
        else:
            framed = all(_frame_of(el) for el in elements)
        complete = data["complete"] if isinstance(data.get("complete"), bool) else True
        return {"at": data.get("at"), "elements": elements, "framed": framed, "complete": complete}

    def centre(frame: dict) -> tuple[float, float]:
        return frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2

    def contains(frame: dict, x: float, y: float) -> bool:
        return frame["x"] <= x <= frame["x"] + frame["width"] and frame["y"] <= y <= frame["y"] + frame["height"]

    def el_name(el: dict) -> str:
        return el.get("label") or el.get("value") or el.get("identifier") or "control"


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
        record = snapshot_record(response)
        if not record:
            return None
        return [el.get("label", "") for el in record["elements"]]


    def value_runs(main_dir: Path | None) -> list[dict]:
        if not main_dir or not core.load_config(main_dir).get("app", {}).get("moves_value"):
            return []
        return core.active_runs(main_dir)


    def ref_cache(main_dir: Path, run: dict) -> Path:
        return main_dir / "task" / run["ticket"] / "verify" / "ui-refs.json"


    def is_value(el: dict, words: list[str]) -> bool:
        label = el.get("label", "").lower()
        value = el.get("value", "").lower() if isinstance(el.get("value"), str) else ""
        ident = re.sub(r"[\s_-]", "", (el.get("identifier") or "").lower())

        def word_in(text: str) -> bool:
            return any(re.search(rf"\b{re.escape(w.lower())}\b", text) for w in words)

        return word_in(label) or word_in(value) or any(w.lower().replace(" ", "") in ident for w in words if w)


    _IMAGE_PATH = re.compile(
        r"(?<![\w./])((?:/|\.{1,2}/)[^\s'\"`<>]+?\.(?:png|jpe?g|gif|mp4|mov))", re.I)

    def active_ios_runs(main: Path | None) -> list[dict]:
        if not main or core.load_config(main).get("adapter", {}).get("name") != "ios":
            return []
        return core.active_runs(main)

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
        leaf = tool.rsplit("__", 1)[-1]
        # A snapshot replaces the cached screen. A tap ack that merely names one ref does not,
        # or a later tap would be judged against a screen that no longer shows the covers.
        # Only a snapshot replaces the cached screen. A tap result must not, or the next
        # tap is judged against a screen that no longer shows the covers.
        if runs and leaf in ("snapshot_ui", "wait_for_ui"):
            record = snapshot_record(response)
            if record:
                payload = json.dumps({"at": time.time(), **record})
                for run in runs:
                    path = ref_cache(main_dir, run)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(payload)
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
        if not main_dir or core.load_config(main_dir).get("adapter", {}).get("name") != "ios":
            return False
        if not core.active_runs(main_dir):
            return False
        here, main = Path(cwd).resolve(), main_dir.resolve()
        return here == main or here.is_relative_to(main)


    def split_commands(cmd: str) -> list[str]:
        """Simple commands split on unquoted newlines, ; & | && ||, and backticks.

        A newline inside a quoted heredoc is still a split. A line that is only `axe` or
        `eval` is refused, including when it was meant as the body of `bash <<EOF`.
        """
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


    def _is_python(token: str) -> bool:
        return re.fullmatch(r"python\d*(?:\.\d+)?", _basename(token)) is not None


    def is_ios_type_command(cmd: str) -> bool:
        """Exactly one `harness ios type` shape, and nothing else.

        The seed shape is `--text-env VAR --env-file PATH`. The OTP shape is `--otp`
        alone. A leading `python` / `python3` is the way the harness is launched.
        A second command, a reader, or any other flag is not this carve-out.
        """
        # A `$`, backtick, or process substitution is not a literal path. The shell would
        # expand it before the script reads the file, and the value can land in an error.
        # `env -S` hides a second command, and assigning HARNESS_AXE swaps the program
        # that receives the secret on stdin.
        if any(mark in cmd for mark in ("$", "`", "<(", ">(")):
            return False
        if re.search(r"(?:^|[\s;|&])HARNESS_AXE=", cmd):
            return False
        if env_split_scripts(cmd):
            return False
        parts = [part for part in split_commands(cmd) if part.strip()]
        if len(parts) != 1:
            return False
        tokens = _peel_wrappers(tokenize(parts[0]))
        if not tokens:
            return False
        if _is_python(tokens[0]):
            tokens = tokens[1:]
        if not tokens or _basename(tokens[0]) not in ("harness", "harness.py"):
            return False
        rest = tokens[1:]
        if len(rest) < 2 or rest[0] != "ios" or rest[1] != "type":
            return False
        env_var = env_file = None
        saw_otp = False
        positionals = []
        i = 2
        while i < len(rest):
            tok = rest[i]
            if tok == "--otp":
                saw_otp = True
                i += 1
                continue
            if tok in ("--text-env", "--env-file"):
                if i + 1 >= len(rest) or rest[i + 1].startswith("-"):
                    return False
                if tok == "--text-env":
                    env_var = rest[i + 1]
                else:
                    env_file = rest[i + 1]
                i += 2
                continue
            if tok.startswith("-"):
                return False
            positionals.append(tok)
            i += 1
        if len(positionals) > 1:
            return False
        if saw_otp:
            return not env_var and not env_file
        return bool(env_var) and bool(env_file)


    def _starts_expansion(text: str, i: int) -> bool:
        """True when text[i] begins a parameter expansion ($X, ${X}, $1, $@), not $(...)."""
        if i >= len(text) or text[i] != "$" or i + 1 >= len(text):
            return False
        nxt = text[i + 1]
        return nxt == "{" or nxt in "@*#?!-" or nxt.isdigit() or nxt.isalpha() or nxt == "_"


    def _ansi_c_decode(raw: str) -> str:
        """Decode the body of $'...'. Unknown escapes keep the escaped character."""
        out: list[str] = []
        i = 0
        simple = {"\\": "\\", "'": "'", '"': '"', "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b",
                  "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "?": "?"}
        while i < len(raw):
            if raw[i] != "\\" or i + 1 >= len(raw):
                out.append(raw[i])
                i += 1
                continue
            nxt = raw[i + 1]
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
                continue
            if nxt in "01234567":
                j, octal = i + 1, ""
                while j < len(raw) and len(octal) < 3 and raw[j] in "01234567":
                    octal += raw[j]
                    j += 1
                out.append(chr(int(octal, 8)))
                i = j
                continue
            if nxt == "x":
                j, hexd = i + 2, ""
                while j < len(raw) and len(hexd) < 2 and raw[j] in "0123456789abcdefABCDEF":
                    hexd += raw[j]
                    j += 1
                out.append(chr(int(hexd, 16)) if hexd else "x")
                i = j if hexd else i + 2
                continue
            if nxt in "uU":
                width = 4 if nxt == "u" else 8
                hexd = raw[i + 2:i + 2 + width]
                if len(hexd) == width and all(ch in "0123456789abcdefABCDEF" for ch in hexd):
                    out.append(chr(int(hexd, 16)))
                    i += 2 + width
                    continue
            out.append(nxt)
            i += 2
        return "".join(out)


    def _read_ansi(segment: str, i: int) -> tuple[str, int]:
        """i is the first character inside $'...'. Return the decoded text and the index after the closer."""
        raw: list[str] = []
        while i < len(segment):
            if segment[i] == "\\" and i + 1 < len(segment):
                raw.append(segment[i])
                raw.append(segment[i + 1])
                i += 2
                continue
            if segment[i] == "'":
                return _ansi_c_decode("".join(raw)), i + 1
            raw.append(segment[i])
            i += 1
        return _ansi_c_decode("".join(raw)), i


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
            if c == "$" and i + 1 < len(segment) and segment[i + 1] == "'":
                decoded, i = _read_ansi(segment, i + 2)
                buf.append(decoded)
                continue
            if c == "$" and i + 1 < len(segment) and segment[i + 1] == '"':
                quote = '"'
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


    _INTRODUCERS = {"{", "if", "elif", "while", "until", "then", "else", "do"}
    _CLOSERS = {"}", ")", "fi", "done", "esac"}
    _PREFIXES = {"!", "time", "coproc"}
    _REDIR = re.compile(
        r"^(?P<op>(?:[0-9]*|&)?(?:&>>|>>|<<<?|>&|<&|>\||<>|[<>]))(?P<rest>.*)$"
    )
    _FUNC_HEADER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\(\)\{?(.*)$")


    def _has_c_flag(args: list[str]) -> bool:
        """True when a shell is reading a command string: -c, or a short cluster that contains c."""
        for tok in args:
            if tok == "--":
                return False
            if tok.startswith("--"):
                continue
            body = tok.split("=", 1)[0]
            if body == "-c" or (body.startswith("-") and "c" in body[1:]):
                return True
        return False


    def _redir_info(text: str) -> tuple[bool, bool]:
        """(is redirection, next word is the target)."""
        match = _REDIR.match(text)
        if not match:
            return False, False
        return True, match.group("rest") == ""


    def _join_continuations(cmd: str) -> str:
        """Delete unquoted and double-quoted backslash-newline, the way bash does before parsing."""
        out: list[str] = []
        quote = None
        i = 0
        while i < len(cmd):
            c = cmd[i]
            if quote == "'":
                out.append(c)
                if c == "'":
                    quote = None
                i += 1
                continue
            if c == "\\" and i + 1 < len(cmd) and cmd[i + 1] == "\n":
                i += 2
                continue
            if quote == '"':
                if c == '"':
                    quote = None
                out.append(c)
                i += 1
                continue
            if c in "'\"":
                quote = c
                out.append(c)
                i += 1
                continue
            out.append(c)
            i += 1
        return "".join(out)


    def _split_marked(cmd: str) -> list[tuple[str, bool]]:
        """Same cuts as split_commands. The bool is true when a single | preceded the segment."""
        parts: list[tuple[str, bool]] = []
        buf: list[str] = []
        quote = None
        after_pipe = False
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
                if c in ('"', "`"):
                    if c == "`":
                        parts.append(("".join(buf), after_pipe))
                        buf = []
                        after_pipe = False
                    else:
                        buf.append(c)
                        quote = None
                    i += 1
                    continue
                buf.append(c)
                i += 1
                continue
            if c in "'\"":
                quote = c
                buf.append(c)
                i += 1
                continue
            if c == "`" or c in "\n;|&":
                parts.append(("".join(buf), after_pipe))
                buf = []
                doubled = c in "&|" and i + 1 < len(cmd) and cmd[i + 1] == c
                after_pipe = c == "|" and not doubled
                i += 2 if doubled else 1
                continue
            buf.append(c)
            i += 1
        parts.append(("".join(buf), after_pipe))
        return parts


    def _strip_comment(words: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
        for i, (text, _exp) in enumerate(words):
            if text.startswith("#"):
                return words[:i]
        return words


    def _take_balanced(segment: str, i: int) -> tuple[str, int]:
        """i is just after the opening '('. Return the body and the index after the closer."""
        start, depth, quote = i, 1, None
        while i < len(segment) and depth:
            c = segment[i]
            if quote == "'":
                if c == "'":
                    quote = None
                i += 1
                continue
            if quote == '"':
                if c == "\\" and i + 1 < len(segment):
                    i += 2
                    continue
                if c == '"':
                    quote = None
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                    if depth == 0:
                        return segment[start:i], i + 1
                i += 1
                continue
            if c == "\\" and i + 1 < len(segment):
                i += 2
                continue
            if c in "'\"":
                quote = c
                i += 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return segment[start:i], i + 1
            i += 1
        return segment[start:], i


    def _command_subs(segment: str) -> list[str]:
        """Bodies of unquoted or double-quoted $(...), <(...), and >(...)."""
        found: list[str] = []
        quote = None
        i = 0
        while i < len(segment):
            c = segment[i]
            if quote == "'":
                if c == "'":
                    quote = None
                i += 1
                continue
            if quote == '"':
                if c == "\\" and i + 1 < len(segment):
                    i += 2
                    continue
                if c == '"':
                    quote = None
                    i += 1
                    continue
                if c == "$" and i + 1 < len(segment) and segment[i + 1] == "(":
                    body, i = _take_balanced(segment, i + 2)
                    found.append(body)
                    continue
                i += 1
                continue
            if c == "\\" and i + 1 < len(segment):
                i += 2
                continue
            if c in "'\"":
                quote = c
                i += 1
                continue
            if i + 1 < len(segment) and segment[i + 1] == "(" and (c == "$" or c in "<>"):
                body, i = _take_balanced(segment, i + 2)
                found.append(body)
                continue
            i += 1
        return found


    def _drop_one_wrapper(words: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
        name = _basename(words[0][0])
        takes = _WRAPPER_ARGS.get(name, set())
        i = 1
        while i < len(words):
            tok = words[i][0]
            if tok == "--":
                i += 1
                break
            if tok.startswith("-"):
                flag = tok.split("=", 1)[0]
                if flag in takes and "=" not in tok:
                    i += 2
                else:
                    i += 1
                continue
            break
        return words[i:]


    def _parse_env(words: list[tuple[str, bool]]) -> tuple[list[str], list[tuple[str, bool]]]:
        """env's -S / --split-string operands, and the words of the command env actually runs."""
        scripts: list[str] = []
        i = 1
        while i < len(words):
            tok = words[i][0]
            if tok == "--":
                return scripts, words[i + 1:]
            if _ASSIGN.match(tok):
                i += 1
                continue
            if tok in ("-S", "--split-string") and i + 1 < len(words):
                scripts.append(words[i + 1][0])
                i += 2
                continue
            if tok.startswith("--split-string="):
                scripts.append(tok.split("=", 1)[1])
                i += 1
                continue
            if tok.startswith("-"):
                flag = tok.split("=", 1)[0]
                if flag in ("-u", "--unset", "-C", "--chdir") and "=" not in tok:
                    i += 2
                else:
                    i += 1
                continue
            return scripts, words[i:]
        return scripts, []


    def _peel_to_command(words: list[tuple[str, bool]]) -> tuple[list[str], list[tuple[str, bool]]]:
        """Leading assignments and wrappers. env -S scripts are returned instead of discarded."""
        scripts: list[str] = []
        for _ in range(30):
            if not words:
                return scripts, words
            text = words[0][0]
            name = _basename(text)
            if _ASSIGN.match(text) and name not in _WRAPPERS:
                words = words[1:]
                continue
            if name == "env":
                found, words = _parse_env(words)
                scripts.extend(found)
                continue
            if name not in _WRAPPERS:
                return scripts, words
            words = _drop_one_wrapper(words)
        return scripts, words


    def _command_indexes(words: list[tuple[str, bool]]) -> list[int]:
        """Indexes of words that bash would execute, after prefixes, redirections, and keywords."""
        indexes: list[int] = []
        i, expect = 0, True
        while i < len(words):
            text = words[i][0]
            if expect:
                while text.startswith("("):
                    text = text[1:]
                if text != words[i][0]:
                    words[i] = (text, words[i][1])
                header = _FUNC_HEADER.match(text)
                if header:
                    if header.group(1):
                        words[i] = (header.group(1), words[i][1])
                        text = header.group(1)
                    else:
                        i += 1
                        continue
            if not text or text in _CLOSERS:
                i += 1
                expect = True
                continue
            redir, needs_target = _redir_info(text)
            if redir:
                i += 2 if needs_target and i + 1 < len(words) else 1
                continue
            if expect and text in _PREFIXES:
                if text == "time" and i + 1 < len(words) and words[i + 1][0] == "-p":
                    i += 2
                else:
                    i += 1
                continue
            if expect and text in _INTRODUCERS:
                i += 1
                continue
            if expect:
                indexes.append(i)
                expect = False
            i += 1
        return indexes


    def _has_script_operand(words: list[tuple[str, bool]], idx: int) -> bool:
        i = idx + 1
        while i < len(words):
            text = words[i][0]
            if text == "--":
                return i + 1 < len(words)
            redir, needs_target = _redir_info(text)
            if redir:
                i += 2 if needs_target and i + 1 < len(words) else 1
                continue
            if text.startswith("-"):
                i += 1
                continue
            return True
        return False


    def _stdin_script(words: list[tuple[str, bool]]) -> bool:
        return any(text.startswith("<<") for text, _exp in words)


    def _skip_flags(words: list[tuple[str, bool]], i: int, takes: set[str]) -> int:
        while i < len(words) and words[i][0].startswith("-"):
            tok = words[i][0]
            flag = tok.split("=", 1)[0]
            if flag in takes and "=" not in tok:
                i += 2
            else:
                i += 1
        return i


    def _timeout_command_index(words: list[tuple[str, bool]], idx: int) -> int | None:
        i = _skip_flags(words, idx + 1, {"-k", "-s", "--signal", "--kill-after"})
        if i < len(words):
            i += 1  # the duration
        return i if i < len(words) else None


    def _stdbuf_command_index(words: list[tuple[str, bool]], idx: int) -> int | None:
        i = _skip_flags(words, idx + 1, {"-i", "-o", "-e", "--input", "--output", "--error"})
        return i if i < len(words) else None


    def _xargs_command_index(words: list[tuple[str, bool]], idx: int) -> int | None:
        i = _skip_flags(words, idx + 1, {"-I", "-i", "-L", "-n", "-P", "-s", "-a", "-E", "-d", "-J"})
        return i if i < len(words) else None


    def _find_exec_indirect(words: list[tuple[str, bool]], depth: int) -> bool:
        i = 0
        while i < len(words):
            if words[i][0] in ("-exec", "-execdir", "-ok", "-okdir") and i + 1 < len(words):
                start = i + 1
                end = start
                while end < len(words) and words[end][0] not in (";", "+", "\\;", "\\+"):
                    end += 1
                if start < len(words) and _at_command(words, start, False, depth):
                    return True
                i = end
            i += 1
        return False


    def _at_command(words: list[tuple[str, bool]], idx: int, after_pipe: bool, depth: int) -> bool:
        if idx >= len(words):
            return False
        text, expands = words[idx]
        name = _basename(text)
        if expands or name == "eval" or "$(" in text or text.startswith("<(") or text.startswith(">("):
            return True
        if name == "builtin":
            rest = list(words[idx + 1:])
            while rest and rest[0][0].startswith("-"):
                rest = rest[1:]
            scripts, rest = _peel_to_command(rest)
            if any(command_is_indirect(script, depth=depth + 1) for script in scripts):
                return True
            return bool(rest) and _at_command(rest, 0, False, depth)
        if name in _NESTED_SHELLS:
            if _has_c_flag([word for word, _exp in words[idx + 1:]]):
                return True
            if not _has_script_operand(words, idx) and (after_pipe or _stdin_script(words)):
                return True
            return False
        if name == "timeout":
            inner = _timeout_command_index(words, idx)
            return inner is not None and _at_command(words, inner, False, depth)
        if name == "stdbuf":
            inner = _stdbuf_command_index(words, idx)
            return inner is not None and _at_command(words, inner, False, depth)
        if name == "xargs":
            inner = _xargs_command_index(words, idx)
            return inner is not None and _at_command(words, inner, False, depth)
        if name == "find":
            return _find_exec_indirect(words, depth)
        return False


    def command_is_indirect(segment: str, after_pipe: bool = False, depth: int = 0) -> bool:
        """True when this simple command hides its real command behind indirection."""
        if depth > 4:
            return True
        if any(command_is_indirect(body, depth=depth + 1) for body in _command_subs(segment)):
            return True
        words = _strip_comment(_shell_tokens(segment))
        scripts, words = _peel_to_command(words)
        if any(command_is_indirect(script, depth=depth + 1) for script in scripts):
            return True
        if not words:
            return False
        return any(_at_command(words, idx, after_pipe, depth) for idx in _command_indexes(words))


    def shell_is_indirect(cmd: str) -> bool:
        joined = _join_continuations(cmd)
        return any(command_is_indirect(part, piped) for part, piped in _split_marked(joined))


    def env_split_scripts(cmd: str) -> list[str]:
        """Scripts env -S / --split-string would execute. The wrapper peel otherwise drops them."""
        scripts: list[str] = []
        for part, _piped in _split_marked(_join_continuations(cmd)):
            found, _rest = _peel_to_command(_strip_comment(_shell_tokens(part)))
            scripts.extend(found)
        return scripts


    # GraphQL mutations that mark a PR ready, merge it, or move its base branch.
    PR_MUTATIONS = re.compile(r"\b(markPullRequestReadyForReview|mergePullRequest|enablePullRequestAutoMerge"
                              r"|enqueuePullRequest|mergeBranch|updateRefs?)\b")
    OWNER_PR = ("{what}: delivery stops at a draft PR. The owner marks it ready, merges it and picks its base.")
    UNREAD_PR = ("this GitHub write takes its {what} from somewhere the guard cannot read, so it could merge a PR or mark "
                 "it ready. Write it inline, or name a file by its full path.")
    GH_API_FLAGS = {"-X": "method", "--method": "method", "-f": "field", "--raw-field": "field", "-F": "field",
                    "--field": "field", "--input": "input", "-H": "", "--header": "", "-q": "", "--jq": "",
                    "-t": "", "--template": "", "--hostname": "", "--cache": "", "-p": "", "--preview": ""}
    CURL_FLAGS = {"-X": "method", "--request": "method", "-d": "data", "--data": "data", "--data-raw": "raw",
                  "--data-binary": "data", "--data-ascii": "data", "--data-urlencode": "data", "--json": "data",
                  "-T": "input", "--upload-file": "input", "-H": "", "--header": "", "-o": "", "--output": "",
                  "-u": "", "--user": "", "-w": "", "--write-out": "", "-A": "", "-e": "", "-m": "", "--max-time": ""}

    def simple_commands(cmd: str, depth: int = 0) -> list[list[str]]:
        """The words of every command `cmd` would run, inside substitutions and `sh -c` included."""
        out: list[list[str]] = []
        if depth > 4:
            return out
        for part, _piped in _split_marked(_join_continuations(cmd)):
            for body in _command_subs(part):
                out += simple_commands(body, depth + 1)
            scripts, words = _peel_to_command(_strip_comment(_shell_tokens(part)))
            for script in scripts:
                out += simple_commands(script, depth + 1)
            for idx in _command_indexes(words):
                while idx is not None:
                    inner = {"timeout": _timeout_command_index, "stdbuf": _stdbuf_command_index,
                             "xargs": _xargs_command_index}.get(_basename(words[idx][0]))
                    if not inner:
                        break
                    idx = inner(words, idx)
                if idx is None:
                    continue
                tokens = [word for word, _exp in words[idx:]]
                script = nested_script(tokens)
                if script:
                    out += simple_commands(script, depth + 1)
                out.append(tokens)
        return out

    def parse_flags(args: list[str], known: dict[str, str]) -> tuple[list[str], list[tuple[str, str]]]:
        """(positional words, (kind, value) for each flag that takes a value)."""
        words, found, i = [], [], 0
        while i < len(args):
            arg = args[i]
            i += 1
            if not arg.startswith("-") or arg == "-":
                words.append(arg)
                continue
            flag, eq, value = arg.partition("=")
            if not arg.startswith("--") and arg[:2] in known and len(arg) > 2:
                flag, eq, value = arg[:2], "=", arg[2:].removeprefix("=")
            if flag in known:
                if not eq:
                    value = args[i] if i < len(args) else ""
                    i += 1
                found.append((known[flag], value))
        return words, found

    def github_request(tokens: list[str], cmd: str, cwd: str) -> tuple[str, str, str, str] | None:
        """(method, path, request text, what could not be read) of a raw GitHub call, or None."""
        name = _basename(tokens[0])
        if name == "gh":
            words, found = parse_flags(tokens[1:], {**GH_API_FLAGS, "-R": "", "--repo": ""})
            if words[:1] != ["api"]:
                return None
            target = words[1] if len(words) > 1 else ""
        elif name in URL_CLIENTS:
            words, found = parse_flags(tokens[1:], CURL_FLAGS)
            target = next((w for w in words if re.search(r"(?i)\bapi\.github\.com|/api/(v3|graphql)\b", w)), "")
            if not target:
                return None
        else:
            return None
        method = next((value.upper() for kind, value in reversed(found) if kind == "method"), "")
        method = method or next((w for w in words if w in ("PUT", "PATCH", "POST", "DELETE")), "")  # httpie
        text, unread = [], ""

        def take(source: str) -> None:
            nonlocal unread
            if source in ("-", "/dev/stdin"):
                if "<<" in cmd:
                    text.append(cmd)
                else:
                    unread = "body"
                return
            path = Path(source).expanduser()
            path = path if path.is_absolute() else Path(cwd) / path
            try:
                text.append(path.read_text(errors="replace"))
            except (OSError, ValueError):
                unread = "body"

        for kind, value in found:
            if kind == "input":
                take(value)
            elif kind == "field":
                key, _, given = value.partition("=")
                if given.startswith("@"):
                    text.append(f"{key}=")
                    take(given[1:])
                else:
                    text.append(value)
                    if key == "query" and "{" not in given:
                        unread = "query"
            elif kind == "data" and value.startswith("@"):
                take(value[1:])
            elif kind in ("data", "raw"):
                text.append(value)
                if re.fullmatch(r"\$.*|", value):
                    unread = "body"
        if not method:
            method = "POST" if any(kind in ("field", "input", "data", "raw") for kind, _ in found) else "GET"
        path = re.sub(r"(?i)^(https?://)?[^/]*github[^/]*/(api/v3/|api/(?=graphql))?", "", target)
        path = path.split("?", 1)[0].split("#", 1)[0].strip("/")
        if re.fullmatch(r"\$\{?\w+\}?|\$\(.*|", path):
            unread = "address"
        return method, path, "\n".join(text), unread

    def check_pr_actions(cmd: str, cwd: str) -> None:
        """The owner's PR actions by a route the `gh pr` patterns do not name."""
        for tokens in simple_commands(cmd):
            if _basename(tokens[0]) == "gh":
                words, _ = parse_flags(tokens[1:], {"-R": "", "--repo": ""})
                if words[:2] in (["pr", "ready"], ["pr", "merge"]):
                    block(OWNER_PR.format(what=f"`gh pr {words[1]}`"))
                if words[:2] == ["pr", "edit"] and any(re.match(r"-B|--base(=|$)", t) for t in tokens):
                    block(OWNER_PR.format(what="`gh pr edit --base`"))
                if words[:1] == ["alias"] and re.search(r"\bpr\s+(ready|merge)\b|\bapi\b", " ".join(tokens)):
                    block(OWNER_PR.format(what="a `gh` alias that hides a PR action"))
            asked = github_request(tokens, cmd, cwd)
            if not asked:
                continue
            method, path, text, unread = asked
            if path == "graphql":
                hit = PR_MUTATIONS.search(text)
                if hit or ("updatePullRequest" in text and "baseRefName" in text):
                    block(OWNER_PR.format(what=f"GraphQL `{hit.group(1) if hit else 'updatePullRequest'}`"))
                if unread:
                    block(UNREAD_PR.format(what=unread))
                continue
            if method in ("GET", "HEAD"):
                continue
            if re.search(r"(^|/)pulls/[^/]+/(ccr/)?(merge|auto_merge|ready_for_review)$|(^|/)merges$|(^|/)git/refs/heads/", path):
                block(OWNER_PR.format(what=f"`{method} {path}`"))
            if unread == "address":
                block(UNREAD_PR.format(what=unread))
            if re.search(r"(^|/)pulls/[^/]+$", path):
                if unread:
                    block(UNREAD_PR.format(what=unread))
                if re.search(r"""(?m)^(base|draft)=|["'\\](base|draft)["'\\]+\s*:""", text):
                    block(OWNER_PR.format(what=f"`{method} {path}` with a new base or draft state"))
        if re.search(r"api\.github\.com|/graphql\b", cmd) and (hit := PR_MUTATIONS.search(cmd)):
            block(OWNER_PR.format(what=f"GraphQL `{hit.group(1)}`"))

    def pr_tool_guard(tool: str, inp: dict) -> None:
        """The same actions through a GitHub MCP server."""
        name = tool.rsplit("__", 1)[-1].lower() if tool.startswith("mcp__") else ""
        if re.search(r"merge_pull_request|merge_pr$|(enable|set).*auto_?merge|enqueue_pull|mark.*ready", name):
            block(OWNER_PR.format(what=f"`{tool}`"))
        if re.search(r"(update|edit)_(pull_request|pr)$", name) and (inp.get("draft") is False or inp.get("base")):
            block(OWNER_PR.format(what=f"`{tool}` with a new base or draft state"))


    PHASE0_MSG = ("{what} is refused in phase 0 of an investigate run: production is read only through "
                  "`harness.py probe <T> <name> \"<query>\"`, which scrubs and records it.")
    # Clients whose whole job is to reach another machine or a hosted service.
    REMOTE_CLIENTS = {"curl", "wget", "http", "https", "xh", "curlie", "grpcurl", "websocat", "ssh", "scp",
                      "sftp", "nc", "ncat", "netcat", "socat", "telnet", "psql", "pg_dump", "mysql",
                      "mysqldump", "mongosh", "mongo", "redis-cli", "kubectl", "helm", "aws", "gcloud",
                      "bq", "gsutil", "az", "heroku", "fly", "flyctl", "vercel", "netlify", "wrangler",
                      "supabase", "firebase", "railway", "doctl", "sentry-cli", "datadog", "logcli", "stern"}
    URL_CLIENTS = {"curl", "wget", "http", "https", "xh", "curlie"}
    LOCAL_URL = re.compile(r"(?i)^(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?(?:[/?#]|$)")
    # Where a client sends the request, or what it reads the request from, could be anywhere.
    REDIRECTING = re.compile(r"^(?:-K|-x|--config|--proxy|--resolve|--connect-to|--next|--input-file)")
    VALUE_FLAGS = {"-o", "--output", "-H", "--header", "-d", "--data", "-w", "--write-out", "-X", "--request"}
    NETWORK_CODE = re.compile(r"https?://(?!localhost|127\.0\.0\.1)|urllib|http\.client|\brequests\b|\bsocket\b"
                              r"|\bfetch\(|net/http|require\(['\"](?:node:)?https?['\"]\)")
    # Matched against the server's name, not the tool's.
    PRODUCTION_SERVER = re.compile(
        r"(?i)sentry|datadog|grafana|newrelic|honeycomb|splunk|logtail|pagerduty|cloudwatch|aws"
        r"|gcp|azure|supabase|cloudflare|vercel|netlify|heroku|firebase|posthog|amplitude|mixpanel|pendo"
        r"|intercom|postgres|mysql|mongo|redis|snowflake|bigquery|kubernetes|stripe|chrome|browser"
        r"|computer-use")

    def phase0_runs(main_dir: Path | None) -> list[dict]:
        return [run for run in core.active_runs(main_dir) if probes.in_phase0(run)] if main_dir else []

    def probe_scripts(main_dir: Path) -> set[str]:
        """File names of the declared probe scripts: run directly, their output is not scrubbed."""
        names = set()
        for template in (core.load_config(main_dir).get("probes") or {}).values():
            tokens = [word for word, _exp in _peel_to_command(_shell_tokens(str(template)))[1]]
            if tokens and (_basename(tokens[0]) in _NESTED_SHELLS or _interp_flag(tokens[0])):
                tokens = [_first_operand(tokens) or ""]
            # A bare program (`logcli {query}`) is a client; only a script of the repo or machine is named here.
            if tokens and ("/" in tokens[0] or re.search(r"\.(sh|py|js|mjs|ts|rb|pl)$", tokens[0])):
                names.add(_basename(tokens[0]))
        return names

    def local_only(name: str, args: list[str]) -> bool:
        local, value = False, False
        for arg in args:
            if REDIRECTING.match(arg) or "$" in arg or (name == "wget" and arg == "-i"):
                return False
            if value or arg in VALUE_FLAGS:
                value = not value
                continue
            if LOCAL_URL.match(arg):
                local = True
            elif "://" in arg or re.match(r"(?i)^(?:[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}|\d+(?:\.\d+){3})(?::\d+)?(?:/|$)", arg):
                return False
        return local

    def raw_call(cmd: str, scripts: set[str], depth: int = 0) -> str | None:
        """The program in `cmd` that would reach production directly, or None."""
        if depth > 4:
            return "a deeply nested command"
        if "/dev/tcp/" in cmd or "/dev/udp/" in cmd:
            return "/dev/tcp"
        for part, _piped in _split_marked(_join_continuations(cmd)):
            for body in _command_subs(part):
                hit = raw_call(body, scripts, depth + 1)
                if hit:
                    return hit
            env_scripts, words = _peel_to_command(_strip_comment(_shell_tokens(part)))
            for script in env_scripts:
                hit = raw_call(script, scripts, depth + 1)
                if hit:
                    return hit
            for idx in _command_indexes(words):
                while idx is not None:
                    name = _basename(words[idx][0])
                    inner = {"timeout": _timeout_command_index, "stdbuf": _stdbuf_command_index,
                             "xargs": _xargs_command_index}.get(name)
                    if not inner:
                        break
                    idx = inner(words, idx)
                if idx is None:
                    continue
                tokens = [word for word, _exp in words[idx:]]
                script = nested_script(tokens)
                if script:
                    hit = raw_call(script, scripts, depth + 1)
                    if hit:
                        return hit
                if name in REMOTE_CLIENTS and not (name in URL_CLIENTS and local_only(name, tokens[1:])):
                    return name
                runner = name in _NESTED_SHELLS or name in ("source", ".") or _interp_flag(name)
                operand = _first_operand(tokens) if runner else None
                for target in (tokens[0], operand):
                    if target and _basename(target) in scripts:
                        return f"running the probe script {_basename(target)}"
                if (any(_basename(t) == "harness.py" for t in tokens[:2]) and "api" in tokens
                        and any("://" in t and not LOCAL_URL.match(t.split("=", 1)[-1]) for t in tokens)):
                    return "`harness api` against a remote server"
                flag = _interp_flag(name)
                if flag and any(t.startswith(flag) for t in tokens[1:]) and NETWORK_CODE.search(" ".join(tokens[1:])):
                    return f"a network call from {name}"
        return None

    def phase0_guard(tool: str, inp: dict, main_dir: Path | None) -> None:
        if not phase0_runs(main_dir):
            return
        what = None
        if tool == "Bash":
            what = raw_call(inp.get("command", ""), probe_scripts(main_dir))
        elif tool == "WebFetch" or (tool.startswith("mcp__") and PRODUCTION_SERVER.search(tool.split("__")[1])):
            what = tool
        if what:
            block(PHASE0_MSG.format(what=what))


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
            state = core.read_flat(path) if path.exists() else {}
            if not ios.tx_armed(state):
                return False
            item = state.get("tx_armed") or ""
            r = core.Run(ticket, main_dir)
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
        proc = core.git_run(directory, "ls-files", "-z", "-c", "-o", "--exclude-standard", text=False, timeout=10)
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
        snaps = []
        for run in runs:
            snap = read_snapshot(ref_cache(main_dir, run))
            if snap:
                snaps.append(snap)
        cfg = core.load_config(main_dir)
        words = list(ios.ios_cfg(cfg)["value_words"]) + ios.approval_words(cfg)
        value_hits = []
        for ref in refs:
            snap = None
            snap_at = None
            for candidate in snaps:
                if not any(el.get("ref") == ref for el in candidate["elements"]):
                    continue
                try:
                    at = float(candidate.get("at"))
                except (TypeError, ValueError):
                    at = float("-inf")
                if snap is None or at >= snap_at:
                    snap, snap_at = candidate, at
            if snap is None:
                block(f"unknown elementRef {ref}: take snapshot_ui first so the guard can read what it is.")
            try:
                age = time.time() - float(snap.get("at"))
            except (TypeError, ValueError):
                age = SNAPSHOT_MAX_AGE + 1
            if age > SNAPSHOT_MAX_AGE:
                block(STALE_SNAPSHOT_MSG)
            if not snap.get("complete", True):
                block(INCOMPLETE_MSG)
            elements = snap["elements"]
            idx, el = next((pair for pair in enumerate(elements) if pair[1].get("ref") == ref), (None, None))
            if idx is None or not isinstance(el, dict):
                block(f"unknown elementRef {ref}: take snapshot_ui first so the guard can read what it is.")
            if not snap.get("framed"):
                # Compact capture: no frames, so no hit-test. A listed value control
                # refuses every tap. A screen that lists none is safe.
                shown = next((item for item in elements if is_value(item, words)), None)
                if shown is not None:
                    block(VISIBLE_VALUE_MSG.format(name=el_name(shown)))
                continue
            frame = _frame_of(el)
            later = elements[idx + 1:]
            if frame is None or any(_frame_of(other) is None for other in later):
                block(NO_FRAME_MSG)
            x, y = centre(frame)
            # The last element drawn whose frame contains the point is the one the tap hits.
            cover = None
            for other in reversed(later):
                box = _frame_of(other)
                if box and contains(box, x, y):
                    cover = other
                    break
            if cover is not None and is_value(cover, words):
                block(COVERED_TAP_MSG.format(label=el_name(el), cover=el_name(cover)))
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
            event = json.loads(raw.decode("utf-8"))
        except ValueError:  # bad JSON, or bytes that are not UTF-8
            block("the hook event is not JSON, so this call cannot be checked and is refused.")
        if (not isinstance(event, dict) or not isinstance(event.get("tool_name"), str) or not event["tool_name"]
                or not isinstance(event.get("tool_input") or {}, dict)):
            block("the hook event names no tool and input this guard can read, so the call is refused.")
        tool, inp = event.get("tool_name", ""), event.get("tool_input", {}) or {}
        cwd = event.get("cwd") or "."
        try:
            import plugin_freshness
            pending_plugin_warning[0] = plugin_freshness.session_warning(str(event.get("session_id") or ""))
        except Exception:
            pending_plugin_warning[0] = ""  # the freshness warning never blocks a tool call
        hook_event = str(event.get("hook_event_name") or "PreToolUse")
        main_dir = harness_main(cwd)
        if main_dir:
            # An adapter that is unknown or cannot load would take its rules with it: raises, so exit 2.
            core.load_adapter(core.adapter_name(core.load_config(main_dir)))
        if event.get("hook_event_name") == "PostToolUse":
            post_tool(event, main_dir)
            emit_plugin_warning(hook_event)
            return
        tower_readonly_guard(tool, cwd)
        tap_guard(tool, inp, main_dir, cwd)
        remote_write_guard(tool, main_dir)
        phase0_guard(tool, inp, main_dir)
        extra = []
        if main_dir:
            extra = list(core.load_config(main_dir).get("secrets", {}).get("patterns", []))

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
            # The type command names the env file on purpose. It reads the file itself and
            # prints only the length. A compound command is not this carve-out, so `&& cat` still fails.
            allowed_type = bool(main_dir) and in_ios_run(cwd, main_dir) and is_ios_type_command(cmd)
            if not allowed_type:
                # `env -S 'cat -- .env'` hides the read in a string the wrapper peel would drop.
                for text in (cmd, *env_split_scripts(cmd)):
                    for m in re.finditer(rf"(^|[\s;&|(]){READERS}\b([^;&|]*)", text):
                        for tok in m.group(3).split():
                            if not tok.startswith("-") and is_secret(tok.strip("'\""), extra):
                                block(f"`{m.group(2)} {tok}` would print a secret file. The harness copies secrets by script; do not read them from the shell.")
                    why = secret_shell(text, extra)
                    if why:
                        block(why)

        if not main_dir:
            emit_plugin_warning(hook_event)
            return

        if tool == "Bash":
            cmd = inp.get("command", "")
            if "ui-refs.json" in cmd:
                block(CACHE_MSG)
            if in_ios_run(cwd, main_dir):
                if (re.search(r"\bios\s+type\b", cmd) and ("--env-file" in cmd or "--otp" in cmd)
                        and not is_ios_type_command(cmd)):
                    block(TYPE_LITERAL_MSG)
                if shell_is_indirect(cmd):
                    block(INDIRECT_SHELL_MSG)
                if shell_invokes_tap(cmd) or any(shell_invokes_tap(script) for script in env_split_scripts(cmd)):
                    block(SHELL_TAP_MSG)
            for pattern, msg in SHELL_RULES + DRAFT_RULES:
                if re.search(pattern, cmd):
                    block(msg)
            check_pr_actions(cmd, cwd)
            check_force_push(cmd)
            why = gate_guard.shell_problem(main_dir, cwd, cmd, simple_commands, _command_subs)
            if why:
                block(why)
        pr_tool_guard(tool, inp)

        if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") and paths:
            if any(Path(p).name == "ui-refs.json" for p in paths):
                block(CACHE_MSG)
            for p in paths:
                why = gate_guard.file_problem(main_dir, Path(cwd) / p)
                if why:
                    block(why)
            target = Path(paths[0])
            if not target.is_absolute():
                target = Path(cwd) / target
            target = target.resolve()
            allowed = [main_dir / ".worktrees", main_dir / "task", main_dir / ".harness"]
            if target.is_relative_to(main_dir) and not any(target.is_relative_to(a) for a in allowed):
                runs = core.active_runs(main_dir)
                if runs:
                    roots = ", ".join(f"{r.get('ticket')} → {r.get('worktree')}" for r in runs)
                    block(f"{target} is in the MAIN checkout while a run is active ({roots}). "
                          "Edit the same path under the run's worktree ROOT.")
        emit_plugin_warning(hook_event)


    main()


def _nothing_to_check(raw: bytes) -> bool:
    """True when the fast path is sure of it. Any doubt or failure there means the full guard answers."""
    import os
    import sys
    try:
        sys.path.append(os.path.dirname(os.path.realpath(__file__)))
        import fast_path
        return fast_path.nothing_to_check(raw)
    except Exception:
        return False


if __name__ == "__main__":
    try:
        import sys
        raw = sys.stdin.buffer.read()
        if not _nothing_to_check(raw):
            _run(raw)
    except SystemExit:
        raise
    except Exception as e:  # a broken guard must refuse, never look like a pass
        print(f"harness guard error: {e}", file=sys.stderr)
        sys.exit(2)
