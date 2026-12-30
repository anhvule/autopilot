"""The guard's rules. `check(raw)` answers one hook event; `guard.py` runs it and prints the answer.

A plain module: it imports the harness at the top, and holds nothing between two calls. What fails here is raised, and
`guard.py` turns it into a refusal (ADR 0004). The rules of one stack are in its adapter, as `Adapter.guard`.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

_PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PLUGIN / "skills" / "build" / "scripts"))
sys.path.insert(0, str(_PLUGIN / "tower"))
import adapters  # noqa: E402
import core  # noqa: E402
import gate_guard  # noqa: E402
import probes  # noqa: E402
from adapters.protocol import Call  # noqa: E402
from markers import TOWER_SESSION_MARKER, TOWER_SLACK_SEND_MARKER  # noqa: E402
from shell_words import (LOCAL_URL, NESTED_SHELLS, basename, command_indexes, command_subs, env_split_scripts,
                         first_operand, interpreter_flag, join_continuations, nested_script,
                         peel_to_command, peel_wrappers, shell_tokens, simple_commands,
                         split_commands, split_marked, strip_comment, tokenize,
                         unwrapped_index)  # noqa: E402

# Every one, whichever the repo uses. One that cannot load would take its rules with it, so that raises.
ADAPTERS = adapters.load_all()


class Refused(Exception):
    """The call is refused, and the text says why."""


class Answer(NamedTuple):
    refusal: str = ""
    warning: str = ""  # a stale plugin, said beside either answer
    event: str = "PreToolUse"


def block(msg: str) -> None:
    raise Refused(msg)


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
REMOTE_TOOL = re.compile(r"^mcp__.*(jira|atlassian|linear|slack).*$", re.I)  # Linear too: its server may still be connected
SLACK_TOOL = re.compile(r"^mcp__.*slack.*$", re.I)
READ_VERB = re.compile(r"(?i:(^|_)(get|list|search|read|fetch|find|query|view|download)(_|$))"
                       r"|^(get|list|search|read|fetch|find|query|view|download)[A-Z]")  # as in getJiraIssue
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
    name = basename(tokens[0])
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
        if basename(tokens[0]) == "gh":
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


def phase0_runs(main_dir: Path | None) -> list[core.State]:
    return [run for run in core.active_runs(main_dir) if probes.in_phase0(run)] if main_dir else []


def probe_scripts(main_dir: Path) -> set[str]:
    """File names of the declared probe scripts: run directly, their output is not scrubbed."""
    names = set()
    for template in (core.load_config(main_dir).get("probes") or {}).values():
        tokens = [word for word, _exp in peel_to_command(shell_tokens(str(template)))[1]]
        if tokens and (basename(tokens[0]) in NESTED_SHELLS or interpreter_flag(tokens[0])):
            tokens = [first_operand(tokens) or ""]
        # A bare program (`logcli {query}`) is a client; only a script of the repo or machine is named here.
        if tokens and ("/" in tokens[0] or re.search(r"\.(sh|py|js|mjs|ts|rb|pl)$", tokens[0])):
            names.add(basename(tokens[0]))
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
    for part, _piped in split_marked(join_continuations(cmd)):
        for body in command_subs(part):
            hit = raw_call(body, scripts, depth + 1)
            if hit:
                return hit
        env_scripts, words = peel_to_command(strip_comment(shell_tokens(part)))
        for script in env_scripts:
            hit = raw_call(script, scripts, depth + 1)
            if hit:
                return hit
        for idx in command_indexes(words):
            idx = unwrapped_index(words, idx)
            if idx is None:
                continue
            tokens = [word for word, _exp in words[idx:]]
            name = basename(tokens[0])
            script = nested_script(tokens)
            if script:
                hit = raw_call(script, scripts, depth + 1)
                if hit:
                    return hit
            if name in REMOTE_CLIENTS and not (name in URL_CLIENTS and local_only(name, tokens[1:])):
                return name
            runner = name in NESTED_SHELLS or name in ("source", ".") or interpreter_flag(name)
            operand = first_operand(tokens) if runner else None
            for target in (tokens[0], operand):
                if target and basename(target) in scripts:
                    return f"running the probe script {basename(target)}"
            for ad in ADAPTERS:
                hit = ad.guard.calls_out(tokens)
                if hit:
                    return hit
            flag = interpreter_flag(name)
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


# Interpreter one-liners. Basenames, so /usr/bin/python is the same door as python.
# python3.12 and node20 are the same interpreters as python3 and node.
_GIT_OPT_ARG = {"-C", "-c", "--git-dir", "--work-tree"}
_GIT_VALUE_OPT = {"-S", "-G", "--grep"}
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


def source_secret(tokens: list[str], extra: list[str]) -> str | None:
    """`source FILE` or `. FILE` when FILE is secret. The operand is the file, not a word inside it."""
    if not tokens or tokens[0] not in ("source", "."):
        return None
    operand = first_operand(tokens)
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


def interpreter_secret(tokens: list[str], extra: list[str]) -> str | None:
    if not tokens:
        return None
    flag = interpreter_flag(tokens[0])
    if not flag:
        return None
    for i, tok in enumerate(tokens[1:], 1):
        if tok == flag:
            return mentioned_secret(" ".join(tokens[i + 1:]), extra)
        # `python -c'open(".env")'` tokenizes as one word, `-c` glued to the program.
        if tok.startswith(flag) and not tok.startswith("--"):
            return mentioned_secret(tok[len(flag):] + " " + " ".join(tokens[i + 1:]), extra)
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
    if not tokens or basename(tokens[0]) != "git":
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
        tokens = peel_wrappers(tokenize(segment))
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


def check(raw: bytes) -> Answer:
    try:
        event = json.loads(raw.decode("utf-8"))
    except ValueError:  # bad JSON, or bytes that are not UTF-8
        return Answer("the hook event is not JSON, so this call cannot be checked and is refused.")
    if (not isinstance(event, dict) or not isinstance(event.get("tool_name"), str) or not event["tool_name"]
            or not isinstance(event.get("tool_input") or {}, dict)):
        return Answer("the hook event names no tool and input this guard can read, so the call is refused.")
    try:
        import plugin_freshness
        warning = plugin_freshness.session_warning(str(event.get("session_id") or ""))
    except Exception:
        warning = ""  # the freshness warning never blocks a tool call
    cwd = event.get("cwd") or "."
    main_dir = harness_main(cwd)
    # A config that names no adapter in the registry raises here.
    config = core.load_config(main_dir) if main_dir else {}
    call = Call(event["tool_name"], event.get("tool_input") or {}, cwd, main_dir, config, event)
    said = str(event.get("hook_event_name") or "PreToolUse")
    refusal = ""
    try:
        if said == "PostToolUse":
            for ad in ADAPTERS:
                ad.guard.after(call)
        else:
            check_call(call)
    except Refused as e:
        refusal = str(e)
    return Answer(refusal, warning, said if said == "PostToolUse" else "PreToolUse")


def block_first(problems: Iterable[str]) -> None:
    for why in problems:
        if why:
            block(why)


def check_call(call: Call) -> None:
    """Every rule, in the order that decides which refusal a call gets."""
    tool, inp, cwd, main_dir = call.tool, call.inp, call.cwd, call.main
    tower_readonly_guard(tool, cwd)
    block_first(ad.guard.tool(call) for ad in ADAPTERS)
    remote_write_guard(tool, main_dir)
    phase0_guard(tool, inp, main_dir)
    extra = list(call.config.get("secrets", {}).get("patterns", []))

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
        if not any(ad.guard.reads_secret_itself(call) for ad in ADAPTERS):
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
        return

    if tool == "Bash":
        cmd = inp.get("command", "")
        block_first(ad.guard.shell(call) for ad in ADAPTERS)
        for pattern, msg in SHELL_RULES + DRAFT_RULES:
            if re.search(pattern, cmd):
                block(msg)
        check_pr_actions(cmd, cwd)
        check_force_push(cmd)
        why = gate_guard.shell_problem(main_dir, cwd, cmd, simple_commands, command_subs)
        if why:
            block(why)
    pr_tool_guard(tool, inp)

    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") and paths:
        block_first(ad.guard.edit(call, p) for p in paths for ad in ADAPTERS)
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
                roots = ", ".join(f"{r.ticket} → {r.worktree}" for r in runs)
                block(f"{target} is in the MAIN checkout while a run is active ({roots}). "
                      "Edit the same path under the run's worktree ROOT.")
        block_first(gate_guard.adapter_file_problem(main_dir, Path(cwd) / p) for p in paths)
