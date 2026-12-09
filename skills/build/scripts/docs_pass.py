"""Docs pass: public docs move with the code, for a repo that says which docs those are.

`[docs] watch` maps a code glob to a doc path. `*` stays inside one folder, `**` crosses folders.
`h` is the harness module.
"""
from __future__ import annotations

import re

# The reason must be words: not blank, not more punctuation, not an unfilled `<reason>`.
NONE_NEEDED = re.compile(r"(?m)^\W*Docs: none needed[ \t]*(?:—|-)[ \t]*[^\s<>—–.-]")


def watch(cfg: dict) -> dict:
    return cfg.get("docs", {}).get("watch") or {}


def matches(glob: str, path: str) -> bool:
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        else:
            out += "[^/]*" if glob[i] == "*" else "[^/]" if glob[i] == "?" else re.escape(glob[i])
            i += 1
    return re.fullmatch(out, path) is not None


def done_problems(h, r, body: str) -> list[str]:
    """`body` is the PR's. Changed files are from the merge base, so a `sync` brings in none."""
    if not isinstance(watch(r.config), dict):
        return config_problems(r.config, [])
    changed = h.changed_files(r)
    if NONE_NEEDED.search(h.sections(body).get("notes", "")):
        return []
    return [f"`{glob}` changed ({', '.join(hits[:3])}) but {doc} did not: update it, or write "
            "`Docs: none needed — <reason>` under the PR's `## Notes`"
            for glob, doc in watch(r.config).items()
            if (hits := [p for p in changed if matches(glob, p) and p != doc]) and not (doc in changed and (r.root / doc).is_file())]


def config_problems(cfg: dict, files: list[str]) -> list[str]:
    """What would silently switch the gate off. `files` are the paths at base."""
    section = watch(cfg)
    if not isinstance(section, dict):
        return ["[docs] watch must be a table of \"<code glob>\" = \"<doc path>\""]
    out = []
    for glob, doc in section.items():
        if not any(matches(glob, p) for p in files):
            out.append(f"[docs] watch glob `{glob}` matches no file at base")
        if doc not in files:
            out.append(f"[docs] watch doc `{doc}` does not exist at base")
    return out


def suggest(files: list[str]) -> dict:
    """Watch rules worth offering: a public surface that sits next to a doc about it."""
    docs = [f for f in files if f.lower().endswith(".md")]

    def doc_for(*words) -> str:
        named = [f for f in docs if f.startswith("docs/") and any(w in f.lower() for w in words)]
        return named[0] if named else "README.md" if "README.md" in docs else ""

    out = {}
    for f in files:
        if re.search(r"(?i)(^|/)(openapi|swagger)[^/]*\.(ya?ml|json)$", f) and doc_for("api"):
            out[f] = doc_for("api")
    for folder, words in (("schema", ("schema",)), ("schemas", ("schema",)), ("bin", ("cli", "command")),
                          ("cli", ("cli", "command")), ("src/cli", ("cli", "command"))):
        if any(f.startswith(f"{folder}/") and not f.endswith(".md") for f in files) and doc_for(*words):
            out[f"{folder}/**"] = doc_for(*words)
    return out
