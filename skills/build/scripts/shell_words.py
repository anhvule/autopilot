"""Reading a shell line: the commands in it, their words, and what runs a hidden one.

The guard and the adapters' guard rules share it. It loads no harness module and decides nothing.
"""
from __future__ import annotations

import re
from pathlib import Path

_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"sudo", "command", "env", "nice", "nohup", "exec"}
_WRAPPER_ARGS = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-T", "-D", "-R", "-U", "--user", "--group", "--host",
             "--prompt", "--chdir", "--role", "--type", "--close-from", "--command-timeout"},
    "nice": {"-n", "--adjustment"},
    "env": {"-u", "--unset", "-S", "--split-string", "-C", "--chdir"},
}
LOCAL_URL = re.compile(r"(?i)^(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?(?:[/?#]|$)")
NESTED_SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "ash"}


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


def basename(token: str) -> str:
    return Path(token).name.lower()


def peel_wrappers(tokens: list[str]) -> list[str]:
    """Drop leading assignments and sudo/env/nice/command/nohup/exec, flags included."""
    while tokens and (_ASSIGN.match(tokens[0]) or basename(tokens[0]) in _WRAPPERS):
        if basename(tokens[0]) not in _WRAPPERS:
            tokens = tokens[1:]
            continue
        name, i, takes = basename(tokens[0]), 1, _WRAPPER_ARGS.get(basename(tokens[0]), set())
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


def is_python(token: str) -> bool:
    return re.fullmatch(r"python\d*(?:\.\d+)?", basename(token)) is not None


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


def shell_tokens(segment: str) -> list[tuple[str, bool]]:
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


def join_continuations(cmd: str) -> str:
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


def split_marked(cmd: str) -> list[tuple[str, bool]]:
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


def strip_comment(words: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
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


def command_subs(segment: str) -> list[str]:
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
    name = basename(words[0][0])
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


def peel_to_command(words: list[tuple[str, bool]]) -> tuple[list[str], list[tuple[str, bool]]]:
    """Leading assignments and wrappers. env -S scripts are returned instead of discarded."""
    scripts: list[str] = []
    for _ in range(30):
        if not words:
            return scripts, words
        text = words[0][0]
        name = basename(text)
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


def command_indexes(words: list[tuple[str, bool]]) -> list[int]:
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
    name = basename(text)
    if expands or name == "eval" or "$(" in text or text.startswith("<(") or text.startswith(">("):
        return True
    if name == "builtin":
        rest = list(words[idx + 1:])
        while rest and rest[0][0].startswith("-"):
            rest = rest[1:]
        scripts, rest = peel_to_command(rest)
        if any(command_is_indirect(script, depth=depth + 1) for script in scripts):
            return True
        return bool(rest) and _at_command(rest, 0, False, depth)
    if name in NESTED_SHELLS:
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
    if any(command_is_indirect(body, depth=depth + 1) for body in command_subs(segment)):
        return True
    words = strip_comment(shell_tokens(segment))
    scripts, words = peel_to_command(words)
    if any(command_is_indirect(script, depth=depth + 1) for script in scripts):
        return True
    if not words:
        return False
    return any(_at_command(words, idx, after_pipe, depth) for idx in command_indexes(words))


def shell_is_indirect(cmd: str) -> bool:
    joined = join_continuations(cmd)
    return any(command_is_indirect(part, piped) for part, piped in split_marked(joined))


def env_split_scripts(cmd: str) -> list[str]:
    """Scripts env -S / --split-string would execute. The wrapper peel otherwise drops them."""
    scripts: list[str] = []
    for part, _piped in split_marked(join_continuations(cmd)):
        found, _rest = peel_to_command(strip_comment(shell_tokens(part)))
        scripts.extend(found)
    return scripts


def unwrapped_index(words: list[tuple[str, bool]], idx: int | None) -> int | None:
    """The command that `timeout`, `stdbuf` or `xargs` at `idx` runs, or `idx` itself. None when there is none."""
    while idx is not None:
        inner = {"timeout": _timeout_command_index, "stdbuf": _stdbuf_command_index,
                 "xargs": _xargs_command_index}.get(basename(words[idx][0]))
        if not inner:
            break
        idx = inner(words, idx)
    return idx


def simple_commands(cmd: str, depth: int = 0) -> list[list[str]]:
    """The words of every command `cmd` would run, inside substitutions and `sh -c` included."""
    out: list[list[str]] = []
    if depth > 4:
        return out
    for part, _piped in split_marked(join_continuations(cmd)):
        for body in command_subs(part):
            out += simple_commands(body, depth + 1)
        scripts, words = peel_to_command(strip_comment(shell_tokens(part)))
        for script in scripts:
            out += simple_commands(script, depth + 1)
        for idx in command_indexes(words):
            idx = unwrapped_index(words, idx)
            if idx is None:
                continue
            tokens = [word for word, _exp in words[idx:]]
            script = nested_script(tokens)
            if script:
                out += simple_commands(script, depth + 1)
            out.append(tokens)
    return out


def first_operand(tokens: list[str]) -> str | None:
    for tok in tokens[1:]:
        if tok != "--" and not tok.startswith("-"):
            return tok
    return None


def interpreter_flag(name: str) -> str | None:
    base = basename(name)
    if re.fullmatch(r"python\d*(?:\.\d+)?", base):
        return "-c"
    if base in {"node", "ruby", "perl"} or re.fullmatch(r"node\d+(?:\.\d+)?", base):
        return "-e"
    return None


def nested_script(tokens: list[str]) -> str | None:
    """The script argument of `bash -c` / `sh -c`, so a nested source is still a source."""
    if not tokens or basename(tokens[0]) not in NESTED_SHELLS:
        return None
    for i, tok in enumerate(tokens[1:], 1):
        if tok == "-c":
            return " ".join(tokens[i + 1:])
        if tok.startswith("-c") and not tok.startswith("--"):
            return tok[2:] + " " + " ".join(tokens[i + 1:])
    return None
