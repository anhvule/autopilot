"""The config the owner approved: what the Verifier checks a Team repo with (ADR 0007).

A Team repo commits no config, and the main checkout's copy is a file every run can edit. So the owner approves
one, from outside any run, and it is kept signed in the Verification store. The main checkout's file is only
compared with it.
"""
from __future__ import annotations

import difflib
from pathlib import Path

import core
import session
import verification

COMMAND = "harness approve-config"
WHERE = "the copy the owner approved"


def shown(line: str) -> str:
    """The line with control characters spelled out: a run could write some that hide text on the owner's screen."""
    return "".join(ch if ch.isprintable() or ch == "\t" else ascii(ch)[1:-1] for ch in line)


def changes(before: str, after: str, name: str) -> list[str]:
    """What the owner is shown: the difference between the approved text and this one, safe to print."""
    diff = difflib.unified_diff(before.splitlines(), after.splitlines(),
                                "approved before" if before else "nothing approved yet", name, lineterm="")
    return list(map(shown, diff))


def approved(main: Path) -> dict | None:
    """The approved config over the defaults, or None when there is no copy that can be trusted."""
    text = verification.approved_config(main)
    return core.parse_config(text, WHERE) if text else None


def missing(main: Path) -> str:
    """Why there is no approved config to use, or ''."""
    if verification.approved_config(main):
        return ""
    path = verification.config_path(main)
    return (f"the approved copy of {core.CONFIG_PATH} does not match its keyed hash ({path})" if path.exists()
            else f"no copy of {core.CONFIG_PATH} is approved")


def differs(main: Path) -> list[str]:
    """How the main checkout's config differs from the approved copy, as diff lines. Empty when it does not."""
    path = main / core.CONFIG_PATH
    try:
        text = path.read_text()
    except (OSError, ValueError) as e:
        return [f"{path} cannot be read: {type(e).__name__}"]
    before = verification.approved_config(main)
    # A change in line endings alone gives no diff lines.
    return [] if text == before else changes(before, text, str(path)) or ["only the line endings differ"]


def warning(main: Path, cfg: dict) -> str:
    """What `bootstrap` and `doctor` say about the approval, or ''. A repo that commits its config needs none."""
    if cfg["repo"].get("policy") == "solo" or not (main / core.CONFIG_PATH).exists():
        return ""
    if core.git_run(main, "ls-files", "--error-unmatch", "--", core.CONFIG_PATH).returncode == 0:
        return ""
    why = missing(main) or (f"the approved copy is behind {core.CONFIG_PATH}" if differs(main) else "")
    return f"{why}: the owner runs `{COMMAND}` from their own terminal" if why else ""


def cmd_approve_config(_a) -> int:
    """The owner's yes to the main checkout's config, kept where the Verifier reads it."""
    main = core.main_root()
    inside = session.inside_any_run(main)
    if inside:
        raise core.Fail(f"a run cannot approve the config it is checked with: {inside}. Run `{COMMAND}` from your own "
                        "terminal")
    path = main / core.CONFIG_PATH
    try:
        text = path.read_text()
    except (OSError, ValueError) as e:
        raise core.Usage(f"cannot read the config {path}: {e}")
    if not text.strip():
        raise core.Usage(f"the config {path} is empty")
    core.parse_config(text, str(path))  # one that cannot be used is never approved
    before = verification.approved_config(main)
    if text == before:
        print(f"APPROVED already: {path} is the copy the Verifier uses")
        return 0
    if verification.config_path(main).exists() and not before:
        print(f"WARN {missing(main)}: everything below counts as new")
    print("\n".join(changes(before, text, str(path)) or ["only the line endings differ"]))
    print(f"APPROVED the config as it is above → {verification.approve_config(main, text)}")
    return 0


def register(sub) -> None:
    s = sub.add_parser("approve-config", help="outside any run: approve the main checkout's config as the one the "
                                              "Verifier uses when the base has none committed (a Team repo)")
    s.set_defaults(fn=cmd_approve_config)
