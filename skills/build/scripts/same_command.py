"""Whether two Proof commands are the same command: do they select the same tests?

The command is split into its simple commands. The adapter's `selected_tests(words)` hook names the
tests each one runs; where it cannot, the words are compared without flags that only change output.
Steps that check nothing (`true`, `echo`, a pipe into `tee`) are dropped, so they make nothing distinct.
"""
from __future__ import annotations

import shlex

import core

NO_OPS = {"true", ":", "echo", "printf", "set"}
# Programs that only show or save what a pipe gives them.
FILTERS = {"tee", "cat", "head", "tail", "less", "xcbeautify", "xcpretty"}
OUTPUT_ONLY = {"--verbose", "--quiet", "--silent", "--no-color", "--color", "--no-progress", "--progress",
               "-quiet", "-verbose"}
XCODE_OUTPUT = {"-resultBundlePath", "-derivedDataPath", "-resultStreamPath"}
CURL_SHOWS = set("sSviN#")
CURL_WRITES = {"-o", "--output", "-w", "--write-out", "-D", "--dump-header", "--stderr", "--trace", "--trace-ascii"}
CURL_LONG = {"--show-error", "--include", "--no-buffer", "--progress-bar", "--no-progress-meter"}


def _tokens(cmd: str) -> list[str]:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return cmd.split()


def _links(cmd: str) -> list[tuple[str, list[str]]]:
    """(operator before it, words) for each simple command, without redirections and a trailing comment."""
    links, op, words = [], "", []
    tokens = _tokens(cmd)
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if token.startswith("#") and "\n" not in cmd:
            break
        if token and not set(token) - set("<>&|") and set(token) & set("<>"):
            if words and words[-1] in ("1", "2"):
                words.pop()
            if set(token) & {"<"}:
                words.append("<")  # what a command reads is part of what it does
            else:
                i += 1
        elif token and not set(token) - set("();&|"):
            links.append((op, words))
            op, words = token, []
        else:
            words.append(token)
    links.append((op, words))
    return [(op, words) for op, words in links if words]


def _curl(words: list[str]) -> list[str]:
    out, i = [words[0]], 1
    while i < len(words):
        word = words[i]
        i += 1
        if word in CURL_WRITES:
            i += 1
        elif word in CURL_LONG or word.split("=", 1)[0] in CURL_WRITES:
            continue
        elif word[:1] == "-" and word[1:2] != "-" and not set(word[1:]) - (CURL_SHOWS | set("fLkgG")):
            kept = "".join(sorted(set(word[1:]) - CURL_SHOWS))
            out += [f"-{letter}" for letter in kept]
        else:
            out.append(word)
    return out


def _plain(words: list[str]) -> tuple:
    """The words of a program no adapter knows, without output-only flags."""
    name = words[0].rsplit("/", 1)[-1]
    if name == "curl":
        words = _curl(words)
    kept, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif name == "xcodebuild" and word in XCODE_OUTPUT:
            skip = True
        elif word.split("=", 1)[0] not in OUTPUT_ONLY:
            kept.append(word)
    return ("words", *kept)


def selection(cmd: str, ad) -> tuple:
    """What a proof command selects. Equal selections are the same command."""
    reduce = getattr(ad, "selected_tests", None) or (lambda words: None)
    links = _links(cmd)
    real = [words for op, words in links
            if words[0] not in NO_OPS and not (op in ("|", "|&") and words[0] in FILTERS)]
    found = [reduce(words) or _plain(words) for words in real or [w for _, w in links]]
    if any(link[:2] == ("words", "cd") for link in found):  # the order says where each one runs
        return tuple(dict.fromkeys(found))
    return tuple(sorted(set(found)))


def checks_nothing(cmd: str) -> bool:
    """Whether every step of the command is one that cannot fail on what the item claims."""
    return all(words[0] in NO_OPS for _, words in _links(cmd))


def item_with_same_selection(r: core.Run, item: str, cmd: str, latest: tuple[dict, ...], ad) -> str:
    """The other item whose current proof on this build selects what `cmd` selects, or ""."""
    wanted = selection(cmd, ad)
    for rows in latest:
        for other, row in rows.items():
            if other != item and row.get("cmd") and selection(row["cmd"], ad) == wanted:
                return other
    return ""
