"""Docs pass: public docs move with the code, for a repo that says which docs those are.

`[docs] watch` maps a code glob to a doc path. A change to a file the glob matches needs that doc changed too, or a
line under the PR's `## Notes` saying why not. `harness pr` and `done` ask it of the run's HEAD with the run's config.
The Verifier asks it of the PR head with the config on the base, which no run edits.

`harness inspect` suggests rules (`suggest`), and `doctor` checks the ones there are (`config_problems`).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import core
import risk

WAIVER = "Docs: none needed for {doc} — <reason>"
MALFORMED = '[docs] watch must be a table of "<code glob>" = "<doc path>"'


def watch(cfg: dict):
    """`[docs] watch` as written, for `problems` to check. {} when there is nothing to ask."""
    return cfg.get("docs", {}).get("watch", {})


def malformed(rules) -> bool:
    return not isinstance(rules, dict) or not all(isinstance(doc, str) and doc for doc in rules.values())


def split(glob: str, doc: str, paths: list[str]) -> tuple[list[str], list[str]]:
    """The paths that are the doc, and those the glob watches. The doc itself is never watched code."""
    own = [path for path in paths if path.lower() == doc.lower()]  # a glob ignores case too
    return own, [path for path in paths if path not in own and risk.glob_match(path, glob)]


# ---------------------------------------------------------------- what the PR's reader sees

_FENCE = re.compile(r"(`{3,})[^`]*$|(~{3,})")
_LEAD = re.compile(r"[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t>]+)*")            # indent, quote and list markers
_PLAIN_LEAD = re.compile(r" {0,3}(?:(?:[-*+]|\d{1,9}[.)]) {1,4})?")  # where a fence is one for certain
_RAW_HTML = re.compile(r"(?i)<(?:pre|script|style|textarea)\b")      # a blank line does not end these
_INLINE = re.compile(r"\\[\\`<]|`+|<!--")
_COMMENT = re.compile("<!--")
CODE, PARAGRAPH, REST = 0, 1, 2  # is code honored; or not until a blank line; or not in the rest of the body


def visible(body: str) -> str:
    """The body without its HTML comments, closed or not. `<!--` in a code span or a fence is text.

    This is no Markdown parser. Where it cannot be sure what is code (a span over two lines, HTML, a fence deep in a
    list), it takes `<!--` for a comment: a waiver is then refused, never counted while the owner cannot see it.
    """
    out, hidden, unsure, fence = [], False, CODE, None
    for line in body.replace("\r\n", "\n").split("\n"):
        text, indent = line.strip(), len(line) - len(line.lstrip(" "))
        if fence:
            mark, width = fence
            closes = len(text) >= len(mark) and set(text) == {mark[0]}
            if (closes and indent != width) or (text and indent < width):  # not plain where this fence ends
                fence, unsure = None, REST
            else:
                fence = None if closes else fence
                out.append(line + "\n")
                continue
        if not text and unsure == PARAGRAPH:
            unsure = CODE
        lead = _LEAD.match(line)[0]
        rest = line[len(lead):]
        if rest.startswith("<") and not rest.startswith("<!--"):
            unsure = max(unsure, REST if _RAW_HTML.match(rest) else PARAGRAPH)
        opened = _FENCE.match(rest)
        if opened and (hidden or unsure or not _PLAIN_LEAD.fullmatch(lead)):
            unsure = REST
        elif opened:
            fence = (opened[1] or opened[2], len(lead))
            out.append(line + "\n")
            continue
        at, literal = 0, bool(unsure)
        while True:
            if hidden:
                end = line.find("-->", at)
                if end < 0:
                    break
                hidden, literal, at = False, True, end + 3
                if "`" in line[at:]:
                    unsure = max(unsure, PARAGRAPH)
            found = (_COMMENT if literal else _INLINE).search(line, at)
            if not found:
                out.append(line[at:] + "\n")
                break
            end = found.end()
            if found[0] == "<!--":
                out.append(line[at:found.start()])
                hidden, at = True, end
                continue
            if found[0][0] == "`":
                closing = re.compile(rf"(?<!`){found[0]}(?!`)").search(line, end)
                if closing:
                    end = closing.end()
                else:
                    literal, unsure = True, max(unsure, PARAGRAPH)
            out.append(line[at:end])
            at = end
    return "".join(out)


# ---------------------------------------------------------------- the gate

def waived(notes: str, doc: str) -> bool:
    """A line for this doc with a reason in it: words, and not the `<reason>` still to be filled in."""
    line = rf"(?m)^[ \t]*(?:[-*+][ \t]+)?Docs: none needed for {re.escape(doc)}(?:[ \t]*[—–]|[ \t]+-)(.*)$"
    return any(re.search(r"[^\W_]", reason.replace("<reason>", "")) for reason in re.findall(line, notes))


def problems(cfg: dict, root: Path, head: str, changed: list[str], body: str) -> list[str]:
    """What the PR `body` lacks for the `changed` files of `head`, a commit that `root` can read."""
    rules = watch(cfg)
    if malformed(rules):
        return [MALFORMED]
    notes, out = core.sections(visible(body)).get("notes", ""), []
    for glob, doc in rules.items():
        own, hits = split(glob, doc, changed)
        updated = any(core.git_run(root, "cat-file", "-e", f"{head}:{path}").returncode == 0 for path in own)
        if hits and not updated and not waived(notes, doc):
            out.append(f"`{glob}` changed ({', '.join(hits[:3])}) but {doc} was not updated: update it, or add "
                       f"`{WAIVER.format(doc=doc)}` under the PR's `## Notes`")
    return out


def run_problems(r: core.Run, body: str) -> list[str]:
    """The run's side. Changed files are from the merge base, so a `sync` brings in none."""
    if watch(r.config) == {}:
        return []
    return problems(r.config, r.root, "HEAD", core.changed_files(r), body)


# ---------------------------------------------------------------- setting it up

def config_problems(cfg: dict, files: list[str]) -> list[str]:
    """What in `[docs]` would switch the rule off without a word, or never pass. `files` are the paths at base."""
    out, rules = [f"unknown key `{key}` under [docs]" for key in cfg.get("docs", {}) if key != "watch"], watch(cfg)
    if malformed(rules):
        return [*out, MALFORMED]
    for glob, doc in rules.items():
        own, hits = split(glob, doc, files)
        if not hits:
            itself = any(risk.glob_match(path, glob) for path in own)
            out.append(f"glob `{glob}` matches no file at base" + (" but its own doc" if itself else ""))
        if not own:
            out.append(f"doc `{doc}` does not exist at base (write it as `git ls-files` prints it)")
    return out


API = {"api", "apis", "openapi", "swagger", "endpoint", "endpoints"}
SCHEMA = {"schema", "schemas"}
CLI = {"cli", "bin", "command", "commands"}
# Words that do not change what a name or a heading is about. Any other word does: "API keys", "api-roadmap".
NEUTRAL = {"the", "a", "and", "of", "public", "http", "rest", "graphql", "json", "database", "db", "line", "interface",
           "reference", "docs", "doc", "documentation", "guide", "usage", "overview", "options", "flags"}
OPENAPI = re.compile(r"(?i)(?:openapi|swagger)(?:[._-]?(?:v?\d+|api|spec|public|bundled?))*\.(?:ya?ml|json)")
SURFACE = re.compile(r"(?i)((?:src/)?(?:(schemas?)|bin|cli))/")
NOT_PUBLIC = {"test", "tests", "__tests__", "fixtures", "testdata", "mocks", "example", "examples", "sample", "samples",
              "vendor", "third_party", "node_modules"}


def about(text: str, topic: set[str]) -> bool:
    words = [word for word in re.findall(r"[^\W_]+", text.lower()) if not re.fullmatch(r"v?\d+", word)]
    return any(word in topic for word in words) and all(word in topic or word in NEUTRAL for word in words)


def is_doc(path: str) -> bool:
    name = PurePosixPath(path.lower())
    return name.suffix in (".md", ".mdx", ".markdown", ".rst", ".adoc") or name.stem == "readme"


def doc_about(topic: set[str], folder: str, docs: list[str], read: Callable[[str], str]) -> str:
    """The one doc about this topic in the root, `docs/` or the code's own folder. '' when none is, or two are.

    Its name says so, or its folder's name for a README or an index. Without such a doc, a README's heading does.
    """
    named, headed = [], []
    for path in docs:
        name, parent = PurePosixPath(path), PurePosixPath(path).parent
        front = name.stem.lower() in ("readme", "index")
        near = str(parent).lower() in (".", "docs", "doc", folder.lower())
        if about(parent.name if front else name.stem, topic) and (near or front and str(parent.parent) in ("docs", "doc")):
            named.append(path)
        elif near and name.stem.lower() == "readme":
            text = re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,}).*?(?:^ {0,3}\1|\Z)", "", visible(read(path)))  # `# …` in a script
            if any(about(heading, topic) for heading in re.findall(r"(?m)^ {0,3}#{1,6}[ \t]+(.+)$", text)):
                headed.append(path)
    found = named or headed
    return found[0] if len(found) == 1 else ""


def suggest(files: list[str], read: Callable[[str], str]) -> dict[str, str]:
    """Rules worth offering: glob to doc, only where a doc is clearly about that code. `read` gives a file's text."""
    docs = list(filter(is_doc, files))
    surfaces: dict[str, tuple[set[str], str]] = {}  # glob: what a doc for it is about, and the code's folder
    for path in files:
        folders = PurePosixPath(path).parts[:-1]
        if is_doc(path) or any(part.lower() in NOT_PUBLIC or part.startswith(".") for part in folders):
            continue
        name, surface = PurePosixPath(path), SURFACE.match(path)
        if OPENAPI.fullmatch(name.name):
            surfaces[path] = (API, str(name.parent))
        elif surface and not name.name.startswith("."):
            folder = surface[1]
            if any(doc.startswith(f"{folder}/") for doc in docs):  # watch the code beside it
                glob = f"{folder}/**/*{name.suffix}" if name.suffix else path
            else:
                glob = f"{folder}/**"
            surfaces[glob] = (SCHEMA if surface[2] else CLI, folder)
    rules = {glob: doc_about(topic, folder, docs, read) for glob, (topic, folder) in surfaces.items()}
    return {glob: doc for glob, doc in rules.items()
            if doc and not any(risk.glob_match(path, glob) for path in docs)
            and not config_problems({"docs": {"watch": {glob: doc}}}, files)}
