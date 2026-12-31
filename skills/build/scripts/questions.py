"""A blocking question of a run Autopilot started, as the owner is shown it, and what they said about it before.

`core.ask_next` makes it an owner wait. `autopilot status --json` shows it, and `owner_token` applies the answer.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator

import core

TYPED = ("session", "jira", "telegram", "linear")  # a `source` somebody typed. An Owner token's answer has another one
HANDED = "Evidence handed over at the start:"  # in inputs.md: what follows may be anybody's words


def asked(r: core.Run) -> dict:
    """The question this run waits on the owner with, or {}."""
    s = r.state()
    return next((q for q in core.open_questions(r) if s.waiting == "owner" and s.waiting_reason == core.question_wait(q)), {})


def find(r: core.Run, qid: str) -> dict:
    return next((q for q in core.parse_clarify(core.clarify_path(r)) if q["id"] == qid), {})


def mark(q: dict) -> str:
    """Names this question with these choices, not answered yet: an answer given to it settles no other."""
    said = [q.get(name, "") for name in ("id", "asked", "context", "options", "earlier", "said", "status", "answer")]
    return hashlib.sha256("\0".join(said).encode()).hexdigest()[:12]


def choices(q: dict) -> list[dict]:
    """What the owner can choose, their own earlier answer first. A single option is a description, and no choice."""
    parts = [part.strip() for part in re.split(r"\s+/\s+|\s*\|\s*|;\s+", q.get("options", "")) if part.strip()]
    earlier = q.get("earlier", "")
    first = [{"text": earlier, "owner_said": q.get("said", "")}] if earlier else []
    return first + [{"text": part} for part in parts if part != earlier and len(parts) > 1]


# ---------------------------------------------------------------- what the owner said before

def owner_lines(r: core.Run) -> Iterator[tuple[str, str, str]]:
    """(where, their words, the question they answer or '') in the run folders of this repo, the newest run first."""
    top = r.main / "task"
    folders = [path for path in (*top.glob("*"), *top.glob("_archive/*")) if path.is_dir()]
    for folder in sorted(folders, key=lambda path: (-path.stat().st_mtime, path.name)):
        at = folder.relative_to(r.main).as_posix()
        try:
            answers = core.parse_clarify(folder / "clarify.md")
        except (OSError, ValueError):  # a damaged file of an older run stops no question of this one
            answers = []
        for q in reversed(answers):
            if q.get("status") == "ANSWERED" and _is_theirs(r, folder.name, q):
                yield f"{at}/clarify.md {q['id']}", q.get("answer", ""), q.get("context", "")
        inputs = folder / "inputs.md"
        for n, line in enumerate(inputs.read_text(errors="replace").splitlines() if inputs.is_file() else (), 1):
            if line.startswith(HANDED):
                break
            if line.strip() and not line.startswith("#"):
                yield f"{at}/inputs.md:{n}", line, ""


def _is_theirs(r: core.Run, key: str, q: dict) -> bool:
    """An older version let a run of Autopilot close its own question as the owner, so there only a token's answer counts."""
    key = re.sub(r"-\d{14}$", "", key)  # what `cleanup` adds to the name of a second archive
    by_hand = core.autopilot_status(r.main, key) in ("", "adopted")
    return q.get("answered_by", "").lower() == "owner" and (by_hand or q.get("source") not in TYPED)


def names(text: str, words: str) -> bool:
    """Whether these words are in the text, whole: `release/1.4` is not in `release/1.42`."""
    return bool(words) and re.search(rf"(?<![\w./-]){re.escape(words)}(?![\w/-]|\.\w)", " ".join(text.split())) is not None


def quoted(where: str, text: str) -> str:
    return f'{where}: "{" ".join(text.split())}"'


def cite(r: core.Run, words: str, where: str) -> tuple[str, str]:
    """The earlier answer a run gives with its question, once the owner's words are found there."""
    words = " ".join(words.split())
    for at, text, _ in owner_lines(r):
        if at == where and names(text, words):
            return words, quoted(at, text)
    raise core.Fail(f"the owner did not say {words!r} at {where}: --said is a line of an inputs.md, as in "
                    "`task/<T>/inputs.md:6`, or an answer of theirs, as in `task/<T>/clarify.md Q1`")
