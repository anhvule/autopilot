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
HIDDEN = (". The body has that line, but in an HTML comment or below a `<!--` that nothing closes. One quoted in code "
          "counts too: put the line above it")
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


def visible(body: str) -> str:
    """The body without its HTML comments, closed or not.

    `<!--` quoted in code counts as one too. Telling them apart takes GitHub's own parser, and each mistake would
    count a waiver the owner cannot see. This way the mistakes only refuse one, and the refusal says why.
    """
    return re.sub(r"(?s)<!--.*?(?:-->|\Z)", "", body)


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
            hint = HIDDEN if waived(core.sections(body).get("notes", ""), doc) else ""
            out.append(f"`{glob}` changed ({', '.join(hits[:3])}) but {doc} was not updated: update it, or add "
                       f"`{WAIVER.format(doc=doc)}` under the PR's `## Notes`{hint}")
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
