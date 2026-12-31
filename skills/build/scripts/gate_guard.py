"""What the guard refuses so that a run leaves its own gates alone (ADR 0007).

Three things: a write to a gate file, an owner verb with no Owner token behind it, and a push to the base branch.
Each refusal names what to do instead. The harness's own commands write their files from inside a script, where no
tool call names them, so they are not affected.

This is the cheap layer. It stops a fallible run early, and a shell has more ways to write a file than are listed
here. The Verifier is the boundary.
"""
from __future__ import annotations

import fnmatch
import glob
import os
import re
from pathlib import Path
from typing import Callable, Iterable, Iterator

import core
from shell_words import join_continuations, take_balanced

# Each gate file of a run that the core reads, and what writes it. An adapter names its own in `Adapter.gate_files`.
GATE_FILES = {
    "state.yaml": "`harness state {key} --set <key>=<value>`, or the command that owns the key (`--set` names it)",
    "result.json": "`harness wait {key} owner \"diagnosis\"`, which writes it from diagnosis.md",
    "reports/reviews.json": "`harness review {key} record --file <findings>`, or `harness review {key} resolve <finding>`",
    "reports/verification.json": "nothing in the run: the Verifier writes it. Fix what it says, then run `harness done {key}`",
    "verify/proofs.jsonl": "`harness prove {key} <item> --method <method> …`",
    "verify/forward-port.jsonl": "`harness prove {key} <item> --forward-port …`",
    "verify/control.jsonl": "`harness prove {key} A1 --reproduction --good <ref> …`",
    "verify/tries.jsonl": "`harness try {key} <rung> …`, or `harness bisect {key}`",
    "verify/owner-fix.jsonl": "`harness prove {key} <item> --reproduction …`",
    "verify/INDEX.md": "`harness verify-index {key}`",
    "verify/checks.json": "`harness checks {key}`",
    "verify/flaky.jsonl": "`harness checks {key}` or `harness prove {key} …`. The owner accepts a retry-pass that named "
                          "no test with `harness owner-token {key} accept-retry-pass …`",
    "device-results.jsonl": "`harness owner {key} device-result <item> pass|fail`, on the owner's token",
    "owner-events.jsonl": "`harness owner {key} correction|change-request|plan-defect \"<what>\"`, or `harness ci-fix {key}`",
}
# Text, not compiled: compiling these took half a millisecond of every call, and most lines need none of them.
_REDIRECT = r"^(?:\d*|&)(?:>>|>\||>&|<&|<<<?|<>|>|<)(.*)$"
_SHELL_WORD = r"(^|[\s;&|(/])(ba|z|da|k)?sh(\s|$)"
_HEREDOC = r"(?<!<)<<(-?)[ \t]*(\\?)(['\"]?)([A-Za-z_][\w.-]*)\3"
_ASSIGN = r"""(?:^|(?<=[\s;&|(]))([A-Za-z_]\w*)=("[^"]*"|'[^']*'|[^\s;&|"'()`]*)(?=$|[\s;&|)])"""
_VARIABLE = r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))"

Parse = Callable[[str], list]


# ---------------------------------------------------------------- gate files

def _runs(main: Path) -> Iterator[tuple[str, core.State]]:
    """(key, state) of every run that is still at work."""
    for path in sorted((main / "task").glob("*/state.yaml")):
        state = core.read_state(path)
        if state.status in core.ACTIVE_STATUSES:
            yield path.parent.name, state


def _resolved(path: Path | str) -> Path | None:
    try:
        return Path(path).resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def file_problem(main: Path, path: Path) -> str:
    """Why a run may not write this file by hand, with what to use instead. '' when it may."""
    main, target = main.resolve(), _resolved(path)
    if target is None:
        return ""
    if target.is_relative_to(main / "task"):
        key, _, rel = target.relative_to(main / "task").as_posix().partition("/")
        return _gate_file(target, key, GATE_FILES[rel]) if rel in GATE_FILES else ""
    if target == _resolved(main / core.APP_NOTES):
        return _app_notes(target) if any(_runs(main)) else ""
    if target.name != Path(core.CONFIG_PATH).name:
        return ""
    runs = list(_runs(main))
    if runs and target == _resolved(main / core.CONFIG_PATH):
        return _main_config(main, target, runs)
    for key, state in runs:
        root = _resolved(state.worktree) if state.worktree else None
        if root and target == _resolved(root / core.CONFIG_PATH):
            return _worktree_config(main, target, key, root)
    return ""


def _gate_file(target: Path | str, key: str, how: str) -> str:
    return f"{target} is a gate file: only the harness writes it. Use {how.format(key=key)}."


def _app_notes(target: Path) -> str:
    import owner_token
    return (f"{target} holds what the owner let earlier runs keep, so a run does not write it. Propose additions under "
            "`## Notes` of diagnosis.md: the gate shows them, and the owner keeps them with "
            f"`{owner_token.command('<T>', owner_token.NOTES)}`.")


def _tracked(root: Path) -> bool:
    return core.git_run(root, "ls-files", "--error-unmatch", "--", core.CONFIG_PATH).returncode == 0


NEEDS_OWNER = ("Put the change under Needs you in the handoff: the owner edits the main checkout's config, then runs "
               "`harness approve-config` from their own terminal")


def _main_config(main: Path, target: Path, runs: list[tuple[str, core.State]]) -> str:
    why = f"{target} is the config {', '.join(key for key, _ in runs)} runs with, so it stays as it is while a run is active."
    if not _tracked(main):
        return f"{why} {NEEDS_OWNER}."
    roots = ", ".join(f"{key} → {state.worktree}/{core.CONFIG_PATH}" for key, state in runs)
    return (f"{why} When the ticket is meant to change it, edit the run's own copy ({roots}), which the PR carries. "
            "Otherwise put the change under Needs you in the handoff.")


def _worktree_config(main: Path, target: Path, key: str, root: Path) -> str:
    """The run's own copy of a committed config changes only when a contract the run cannot edit says so."""
    if not _tracked(root):
        return f"{target}: this repo commits no harness config, so no PR can change it. {NEEDS_OWNER}."
    import recheck
    if any(_lists_config(text) for text in recheck.owner_contracts(core.Run(key, main))):
        return ""
    return (f"{target} holds the check commands, and no contract the owner approved lists `{core.CONFIG_PATH}` under "
            f"`## Touches` for {key}. Put the change under Needs you as an `[approval]`: the owner adds that line to the "
            f"ticket contract and runs `harness approve-contract {key}` from their own terminal.")


def _lists_config(contract: str) -> bool:
    touched = [entry.split() for entry in core.parse_contract(contract)["touches"]]
    return any(words and words[0].strip("`*,:").removeprefix("./") == core.CONFIG_PATH for words in touched)


def _removal_problem(main: Path, path: Path) -> str:
    """The same for a path that is deleted or moved away: a folder takes the gate files in it along."""
    found, target = file_problem(main, path), _resolved(path)
    if found or target is None or not target.is_dir():
        return found
    main = main.resolve()
    if held := _held(main, target, GATE_FILES):
        return held
    if (target / Path(core.CONFIG_PATH).name).exists():  # `.harness` itself. A whole worktree may go
        return file_problem(main, target / Path(core.CONFIG_PATH).name)
    return ""


def _held(main: Path, target: Path, files: Iterable[str]) -> str:
    """Why this folder may not go: a run's gate file is in it."""
    for folder in sorted(p.parent for p in (main / "task").glob("*/state.yaml")):
        held = [rel for rel in files if (folder / rel).exists() and (folder / rel).is_relative_to(target)]
        if held:
            return (f"{target} holds gate files of {folder.name} ({held[0]}). Leave the run folder alone: "
                    f"`harness cleanup {folder.name}` archives it after the merge.")
    return ""


# ---------------------------------------------------------------- the adapters' gate files

def adapter_files() -> dict[str, str]:
    """Every adapter's gate files, whichever the repo uses, and what writes each."""
    return {rel: how for ad in core.all_adapters() for rel, how in ad.gate_files.items()}


def adapter_file_problem(main: Path, path: Path, removed: bool = False) -> str:
    """Why a run may not write this file of an adapter by hand, or delete or move it. '' when it may.

    Only for a call every other rule lets through, so that an adapter's file never changes which refusal a run reads.
    """
    main, target, files = main.resolve(), _resolved(path), adapter_files()
    if target is None:
        return ""
    if target.is_relative_to(main / "task"):
        key, _, rel = target.relative_to(main / "task").as_posix().partition("/")
        if rel in files and ("$" in key or (main / "task" / key / "state.yaml").is_file()):  # `task/$T/…`, or a run
            return _gate_file(target, key, files[rel])
    # `$(pwd)/task/ABC-1/…`: the guard cannot read the start, and the rest is a run of this repo.
    unread = "$" in str(path) and re.search(r"\$.*/task/([^/$]+)/([^$]+)$", str(path))
    if unread and unread[2] in files and (main / "task" / unread[1] / "state.yaml").is_file():
        return _gate_file(f"task/{unread[1]}/{unread[2]}", unread[1], files[unread[2]])
    return _held(main, target, files) if removed and target.is_dir() else ""


# ---------------------------------------------------------------- reading a shell line

def _without_heredocs(cmd: str) -> str:
    """The line without the text it feeds to a command: a handoff that names an owner verb does not run one.

    Text fed to a shell stays, and so does what the shell runs inside an unquoted heredoc.
    """
    if "<<" not in cmd:
        return cmd
    lines, out = cmd.split("\n"), []
    while lines:
        line = lines.pop(0)
        out.append(line)
        for dash, escaped, quote, end in re.findall(_HEREDOC, line):
            stop = next((n for n, text in enumerate(lines) if (text.lstrip("\t") if dash else text) == end), None)
            if stop is None:
                break
            body, lines = lines[:stop], lines[stop + 1:]
            if re.search(_SHELL_WORD, line):
                out += body
            elif not (escaped or quote):
                text = "\n".join(body)
                out += re.findall(r"\$\(([^()]*)\)", text) + re.findall(r"(?<!\\)`([^`]*)`", text)
    return "\n".join(out)


def _with_variables(cmd: str, cwd: str) -> str:
    """The line with each variable it sets, or the environment holds, written out. One it cannot know stays."""
    if "$" not in cmd:
        return cmd
    known = {**os.environ, "PWD": cwd}

    def fill(text: str) -> str:
        return re.sub(_VARIABLE, lambda m: known.get(m.group(1) or m.group(2), m.group(0)), text)

    for name, value in re.findall(_ASSIGN, cmd):
        known[name] = value[1:-1] if value[:1] == "'" else fill(value.strip('"'))
    return fill(cmd)


def _redirects(text: str, substitutions: Parse) -> list[str]:
    """The files `>`, `>>`, `>|`, `&>` and `>&` write, inside substitutions included."""
    found, i, quote, start = [], 0, "", True
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "#" and start:
            i = text.find("\n", i)
            if i < 0:
                break
        elif c == ">":
            match = re.compile(r">{1,2}[|&]?[ \t]*").match(text, i)
            word, i = _word(text, match.end())
            if word and not (match.group().rstrip().endswith("&") and re.fullmatch(r"\d+-?|-", word)):
                found.append(word)
            start = True
            continue
        start = c.isspace() or c in ";&|("
        i += 1
    for body in substitutions(text):
        found += _redirects(body, substitutions)
    return found


def _word(text: str, i: int) -> tuple[str, int]:
    """The shell word that starts at `i`, without its quotes, and where it ends."""
    out, quote = [], ""
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            i += 1
            out.append(text[i])
        elif quote:
            if c == quote:
                quote = ""
            else:
                out.append(c)
        elif c in "'\"":
            quote = c
        elif c.isspace() or c in ";&|()<>":
            break
        else:
            out.append(c)
        i += 1
    return "".join(out), i


def _plain(tokens: list[str]) -> list[str]:
    """The words of one command without its redirections, or the bracket that closes a subshell."""
    out, skip = [], False
    for token in tokens:
        match = re.match(_REDIRECT, token) if "<" in token or ">" in token else None
        if skip or match:
            skip = bool(match) and not match.group(1) and not skip
            continue
        out.append(token.rstrip(")") if "(" not in token else token)
    return [token for token in out if token]


def _writes(tokens: list[str]) -> tuple[list[str], list[str]]:
    """(paths this command writes, paths it deletes or moves away)."""
    name, args = Path(tokens[0]).name, tokens[1:]
    words = [a for a in args if not a.startswith("-")]
    if name in ("tee", "truncate", "sponge"):
        return words, []
    if name in ("rm", "unlink", "shred"):
        return [], words
    if name == "dd":
        return [a[3:] for a in args if a.startswith("of=")], []
    if name in ("sed", "gsed", "yq") and any(re.match(r"-[a-zA-Z]*i|--in-?place", a) for a in args):
        return words, []
    if name in ("perl", "ruby") and any(re.match(r"-[a-zA-Z0-9]*i", a) for a in args):
        return words, []
    if name in ("cp", "mv", "install", "ln", "rsync"):
        into = next((a.split("=", 1)[1] for a in args if a.startswith("--target-directory=")), "")
        if not into and "-t" in args[:-1] and name != "rsync":
            into = args[args.index("-t") + 1]
            words = [word for word in words if word != into]
        if not into and len(words) > 1:
            into = words.pop()
        written = [into, *(f"{into}/{Path(word).name}" for word in words)] if into else []
        return written, words if name == "mv" else []
    return [], []


# ---------------------------------------------------------------- owner verbs

def _args_of(program: str, tokens: list[str]) -> list[str]:
    """What follows `harness` or `autopilot` in this command, however it is started. Empty when it is another program."""
    words = list(tokens)
    if words[:2] == ["uv", "run"]:
        words = words[2:]
    if words and re.fullmatch(r"python[\d.]*", Path(words[0]).name):
        words = words[1:]
        while words and words[0].startswith("-"):
            words = words[2 if words[0] in ("-X", "-W") else 1:]
    # `python3 -m autopilot.autopilot` names it by its module, and `--` may stand before the command.
    if not words or Path(words[0]).name.removesuffix(".py").rpartition(".")[2] != program:
        return []
    return words[2:] if words[1:2] == ["--"] else words[1:]


def _positional(args: list[str], *with_value: str) -> list[str]:
    out, rest = [], list(args)
    while rest:
        arg = rest.pop(0)
        if arg in with_value:
            rest = rest[1:]
        elif not arg.startswith("-"):
            out.append(arg)
    return out


def _autopilot_problem(args: list[str]) -> str:
    """The same for a command of the Autopilot, and why a run may not ask it for another run. Its other commands pass."""
    if args[:1] not in (["answer"], ["start"]) or {"-h", "--help"} & set(args):
        return ""
    if args[0] == "start":
        return ("a run does not start other runs: `autopilot start` is for the owner and the program that carries their word. "
                "When this ticket needs another one, put that under Needs you in the handoff.")
    import owner_token
    key = (_positional(args[1:], "--question", "--via", "--gate", "--words", "--choice") or ["<T>"])[0]
    return ("a run cannot answer for the owner, and `autopilot answer` is for the program that carries their answer. Give them "
            f"this line to type in their own terminal: `{owner_token.command(key, '<verb>')}`")


def verb_problem(main: Path, tokens: list[str]) -> str:
    """Why this command answers for the owner, with the line the owner types instead. '' when it does not."""
    if found := _autopilot_problem(_args_of("autopilot", tokens)):
        return found
    args = _args_of("harness", tokens)
    if not args or {"-h", "--help"} & set(args):
        return ""
    command, rest = args[0], args[1:]
    if command in ("approve-config", "approve-contract"):
        line = " ".join(["harness", command, *_positional(rest, "--file")[:1]])
        return (f"`harness {command}` is the owner's: a run cannot approve what it is checked with. Name it under Needs you: "
                f"the owner runs `{line}` from their own terminal.")
    if command == "verify" and any(len(a) > 3 and "--dismiss".startswith(a.split("=")[0]) for a in rest):
        key = (_positional(rest, "--dismiss", "--note") or ["<T>"])[0]
        return (f"only the owner dismisses a Verifier's finding. Run `harness wait {key} owner \"<finding> is wrong: <why>\"`: "
                f"they answer with `harness owner-token {key} dismiss <finding> --note \"<why>\"`.")
    if command not in ("owner-token", "owner", "wait"):
        return ""
    import owner_token
    import verification
    key, verb = (*_positional(rest, "--note", "--base", "--layer", "--build", "--question"), "", "")[:2]
    if command == "owner-token":
        line = owner_token.command(key or "<T>", verb or "<verb>")
        return f"a run cannot answer for the owner. Give them this line to type in their own terminal: `{line}`"
    if command == "wait":
        state_path = main / "task" / key / "state.yaml"
        if verb != owner_token.CLEAR or not state_path.is_file() or not owner_token.owner_asked(core.read_state(state_path)):
            return ""
    elif verb not in owner_token.VERBS:
        return ""
    try:
        if verification.live_tokens(main, key, verb):
            return ""
    except ValueError:  # not a run key, so no token can be for it
        pass
    return (f"`{verb}` on {key} answers for the owner, and no Owner token for it is waiting. Give them this line to type in "
            f"their own terminal: `{owner_token.command(key, verb)}`. Then run your command again.")


# ---------------------------------------------------------------- pushes to the base

PUSH_VALUES = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")


def push_problem(main: Path, tokens: list[str], cwd: Path) -> str:
    """Why this `git push` would move a branch that PRs are merged into. '' when it would not."""
    if Path(tokens[0]).name != "git":
        return ""
    args = tokens[1:]
    while args and args[0].startswith("-"):
        if args[0] == "-C" and len(args) > 1:
            cwd = cwd / args[1]
        args = args[2 if args[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1:]
    if args[:1] != ["push"]:
        return ""
    runs = list(_runs(main))
    try:
        if not runs or core.main_root(cwd).resolve() != main.resolve():
            return ""
    except (core.Usage, OSError):
        return ""
    bases = {core.load_config(main)["repo"]["base"]}
    bases |= {base for _, state in runs for base in (state.base, state.release_branch) if base}
    specs = _positional(args[1:], *PUSH_VALUES)[1:]
    hit = next((base for base in sorted(bases) if any(fnmatch.fnmatch(base, to) for to in _destinations(cwd, args[1:], specs))), "")
    if not hit:
        return ""
    key = runs[0][0] if len(runs) == 1 else "<T>"
    return (f"this pushes straight to `{hit}`, which only a merged PR changes. Commit on the run's branch and open the draft "
            f"PR with `harness pr {key} --title \"…\" --body-file task/{key}/pr-body.md`.")


def _destinations(cwd: Path, flags: list[str], specs: list[str]) -> list[str]:
    """The remote branches this push writes, as patterns."""
    if {"--all", "--branches", "--mirror"} & set(flags):
        return ["*"]
    if not specs and "--tags" in flags:
        return []
    current = core.git_run(cwd, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if not specs:  # git decides from `push.default` and the upstream
        pushed = core.git_run(cwd, "rev-parse", "--abbrev-ref", "@{push}")
        return [current, pushed.stdout.strip().partition("/")[2] if pushed.returncode == 0 else ""]
    out = []
    for spec in specs:
        spec = spec.removeprefix("+")
        to = spec.rpartition(":")[2] if ":" in spec else spec
        if spec == ":":  # every branch both sides have
            to = "*"
        elif to in ("HEAD", "@") or "$" in to or "`" in to:  # most often `$(git branch --show-current)`
            to = current
        out.append(to.removeprefix("refs/").removeprefix("heads/"))
    return out


# ---------------------------------------------------------------- the whole line

def shell_problem(main: Path, cwd: str, cmd: str, simple_commands: Parse, substitutions: Parse) -> str:
    """Why this Bash line touches the run's own gates, or ''. The guard lends its parser.

    `simple_commands` gives the words of every command the line would run, and `substitutions` the text of each
    `$(…)`.
    """
    text = _with_variables(_without_heredocs(cmd), cwd)
    here = Path(cwd)
    folders, wanted = [here], [(path, file_problem) for path in _redirects(text, substitutions)]
    for tokens in map(_plain, simple_commands(text)):
        if not tokens:
            continue
        if tokens[0] in ("cd", "pushd"):
            here = here / os.path.expanduser(next((t for t in tokens[1:] if not t.startswith("-")), "~"))
            folders.append(here)
            continue
        found = verb_problem(main, tokens) or push_problem(main, tokens, here)
        if found:
            return found
        written, removed = _writes(tokens)
        wanted += [(path, file_problem) for path in written] + [(path, _removal_problem) for path in removed]
    for raw, problem in wanted:
        for folder in folders:
            for path in _paths(folder, raw):
                if found := problem(main, path):
                    return found
        if "$" in raw or "`" in raw:
            name = next((n for n in (*GATE_FILES, core.CONFIG_PATH, core.APP_NOTES) if raw.endswith(f"/{n}")), "")
            if name:
                return (f"`{raw}` ends like a gate file, and the guard cannot read where it is. Only the harness writes "
                        f"`{name}`. For another file of that name, write its path out.")
    if _may_reach_adapter_file(text, cwd, wanted):  # and no other rule minds
        for folder, raw, removed in _placed(text, Path(cwd), simple_commands, substitutions):
            for path in _paths(_from(folder, raw), raw):
                if found := adapter_file_problem(main, path, removed):
                    return found
    return ""


_OPENS, _CLOSES = {"{", "if", "while", "until", "for", "case", "select"}, {"}", "fi", "done", "esac"}
_BETWEEN = {"then", "do", "else", "elif", "!", "time"}


def _may_reach_adapter_file(text: str, cwd: str, wanted: list) -> bool:
    """False when no file this line writes can be an adapter's, which most lines are done with here."""
    if not wanted:
        return False
    names = {rel.rpartition("/")[2] for rel in adapter_files()}
    if any(name in text or any(raw.endswith(name) for raw, _ in wanted) for name in names):
        return True
    # A pattern, or a folder that goes with what is in it, does not say the name. It still has to say where.
    return ("task" in text or "task" in cwd) and any(
        problem is _removal_problem or re.search(r"[*?\[]", raw) for raw, problem in wanted)


def _from(folder: Path, raw: str) -> Path:
    """The folder a path starts in. One that starts with a variable nobody can read may be absolute, so it starts nowhere."""
    return Path("/") if raw.startswith("$") else folder


def _placed(text: str, cwd: Path, simple_commands: Parse, substitutions: Parse, depth: int = 0) -> Iterator[tuple[Path, str, bool]]:
    """(the folder it is in, path, whether it is deleted or moved away) of every file this line writes.

    It follows each `cd` to where it holds, so an ordinary `reports/design.json` elsewhere is not taken for a run's.
    """
    if depth > 4:  # as deep as `simple_commands` reads
        return
    here = before = [cwd]  # more than one folder after `cd a || cd b`
    outer: list[tuple[list[Path], list[Path]]] = []
    groups: list[list[Path]] = []
    for joined, part, end in _parts(re.sub(r"(?<!\\)`([^`]*)`", r"$(\1)", join_continuations(text))):
        for body in substitutions(part):
            for folder in here:
                yield from _placed(body, folder, simple_commands, substitutions, depth + 1)
            # `$_/task/…` is one word, and still a path nobody can read. `$(pwd)` is one the guard can.
            part = part.replace(f"$({body})", str(here[0]), 1) if body.strip() == "pwd" else part.replace(f"({body})", "_", 1)
        whole = here  # `{ cd a; } > f` opens `f` where the group began
        for word in part.split():
            if word in _OPENS:
                groups.append(here)
            elif word in _CLOSES:
                whole = groups.pop() if groups else here
            elif word not in _BETWEEN:
                break
        for folder in whole:
            yield from ((folder, raw, False) for raw in _redirects(part, lambda _: []))
        for tokens in filter(None, map(_plain, simple_commands(part))):
            if tokens[0] in ("cd", "pushd", "popd"):
                if "|" in (joined, end):  # it moves its own end of the pipe only
                    continue
                to = next((t for t in tokens[1:] if t == "-" or not t.startswith("-")), "~")
                back = to == "-" or tokens[0] == "popd"
                start = before if joined == "||" else here  # it runs when the `cd` before it failed
                there = before if back else [_from(folder, to) / os.path.expanduser(to) for folder in start]
                here, before = (there + here)[:3] if joined == "||" else there, here
                continue
            written, removed = _writes(tokens)
            for folder in here:
                yield from ((folder, raw, False) for raw in written)
                yield from ((folder, raw, True) for raw in removed)
        if end == "(":
            outer.append((here, before))
        elif end == ")" and outer:
            here, before = outer.pop()


def _parts(text: str) -> Iterator[tuple[str, str, str]]:
    """(what joins it to the one before, one command as written, what ends it) for each command. `(` and `)` are a subshell's."""
    part, joined, quote, i = "", "", "", 0
    while i < len(text):
        c, after = text[i], text[i + 1:i + 2]
        end = i + 1
        if c == "\\" and quote != "'":
            end = i + 2
        elif quote == "'" or c == quote:
            quote = "" if c == quote else quote
        elif after == "(" and (c == "$" or not quote and c in "<>="):  # `$(…)`, `<(…)` or an array
            end = take_balanced(text, i + 2)[1]
        elif quote:
            pass
        elif c in "'\"":
            quote = c
        elif c == "#" and (not part or part[-1].isspace()):
            end = text.find("\n", i)
            if end < 0:
                break
            i = end
            continue
        elif c in "();\n" or c in "&|" and not part.endswith((">", "<")) and not (c == "&" and after == ">"):
            stop = c + after if c in "&|" and after == c else c
            yield joined, part, stop
            part, joined, i = "", stop, i + len(stop)
            continue
        part += text[i:end]
        i = end
    yield joined, part, ""


def _paths(folder: Path, raw: str) -> list[Path]:
    path = folder / os.path.expanduser(raw)
    try:
        return [path, *map(Path, glob.glob(str(path)))] if re.search(r"[*?\[]", raw) else [path]
    except (OSError, ValueError, re.error):
        return [path]
