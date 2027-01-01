"""The status, its full fixture and the list for the programs that read it say the same keys (roci-pack-contract 01).

A program outside this repo copies `status-json-full.json` and reads `docs/status-for-programs.md` for what is new.
"""
import contextlib
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import PLUGIN

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot as ap  # noqa: E402

FULL = PLUGIN / "tests" / "fixtures" / "status-json-full.json"
V1 = PLUGIN / "tests" / "fixtures" / "status-json-v1.json"  # what the oldest supported reader sees
DOC = PLUGIN / "docs" / "status-for-programs.md"
LINE = re.compile(r"^- `([^`]+)` \((\d+)\.(\d+)\.(\d+)\): \S", re.M)
V1_BLOCK = "\n## Version 1\n"
GROWN = ("the status has a key the fixture does not: add it to status-json-full.json and to "
         "docs/status-for-programs.md")

DIAGNOSIS = """# Diagnosis
Deployed: 1111111111111111111111111111111111111111
Verdict: fix

## Cause
- greet() drops the name
"""
PORT = "forward-port conflict in greet.py: nothing to port, or bring it to main?"
QUESTION = """
## Q1
status: OPEN
blocking: true
asked: 2026-12-29T10:00:00+00:00 (work)
context: Which release branch does the fix go to?
options: release/1.4 / release/1.5
earlier: release/1.4
said: task/IOS-19/clarify.md Q1: "release/1.4"
answer:
"""


def key_paths(value, at: str = "") -> set[str]:
    """Every key with the keys it is under, as in `tickets[].question.mark`."""
    if isinstance(value, list):
        return set().union(*(key_paths(item, f"{at}[]") for item in value))
    if isinstance(value, dict):
        return set().union(*({under} | key_paths(item, under) for name, item in value.items()
                             for under in [f"{at}.{name}" if at else name]))
    return set()


class EveryKey(unittest.TestCase):
    """Fake state in which the status says all it can. A key that needs another state gets that state here too."""
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"HARNESS_HOME": str(root / "home")})
        env.start()
        self.addCleanup(env.stop)
        self.repo = root / "ios"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (ap.home() / "requests").mkdir(parents=True)
        (ap.home() / "config.toml").write_text(f'owner = "me"\n[repos.ios]\npath = "{self.repo}"\n'
                                                  "[day]\ntoken_ceiling = 5_000_000\n")

    def run_of(self, tid: str, **state) -> Path:
        """A run folder with this state."""
        folder = self.repo / "task" / tid
        folder.mkdir(parents=True)
        if state.get("waiting"):
            state["waiting_since"] = "2026-12-29T10:00:00+00:00"
        (folder / "state.yaml").write_text("".join(
            f"{name}: {value}\n" for name, value in {"ticket": tid, "status": "work", **state}.items()))
        return folder

    def investigation(self, tid: str, **state) -> None:
        (self.run_of(tid, kind="investigate", **state) / "diagnosis.md").write_text(DIAGNOSIS)
        ap.diagnosis.write_result(ap.core.Run(tid, self.repo))

    def status(self) -> dict:
        tickets = {
            "IOS-10": {"status": "claimed"},
            "IOS-11": {"status": "dispatched"},
            "IOS-12": {"status": "running", "detail": "IOS-12 not verified https://x/12: sent back to the run",
                       "pr": "https://x/12",
                       "says": ap.standing.not_verified("IOS-12", {"problems": ["V1-F1 P1 open"], "reviews": [
                           {"findings": [{"id": "V1-F1", "severity": "P1", "status": "open"}]}]}, "", sent_back=True)},
            "IOS-13": {"status": "running", "detail": "IOS-13 running"},
            "IOS-14": {"status": "blocked", "detail": "IOS-14 needs you: pick a colour", "title": "Add a greeting",
                       "pr": "https://x/14", "usage": {"tokens": 1200000, "seconds": 5400},
                       "extended": {"tokens": 1600000, "hours": 6},
                       "warned": {"tokens": 1600000, "from": "extended", "kind": ""}},
            "IOS-15": {"status": "blocked", "detail": "IOS-15 needs you: TEST_FAIL 3 in a row. Last evidence: boom"},
            "IOS-16": {"status": "blocked",
                       "detail": "IOS-16 needs you: Q1: Which release branch does the fix go to?"},
            "IOS-17": {"status": "blocked", "detail": f"IOS-17 needs you: {PORT}"},
            "IOS-18": {"status": "blocked", "detail": "IOS-18 needs you: diagnosis"},
            "IOS-19": {"status": "running", "detail": "IOS-19 running"},
            "IOS-20": {"status": "delivered", "detail": "IOS-20 delivered https://x/20", "pr": "https://x/20"},
            "IOS-21": {"status": "delivered", "detail": "IOS-21 delivered · Verdict not-code", "verdict": "not-code"},
            "IOS-22": {"status": "cleaning", "detail": "IOS-22 merged: cleaning up", "pr": "https://x/22"},
            "IOS-23": {"status": "cleaned", "detail": "IOS-23 cleaned", "pr": "https://x/23"},
            "IOS-24": {"status": "failed", "detail": "IOS-24 failed at dispatch: tmux down"},
            "IOS-25": {"status": "lost", "detail": "IOS-25 lost: agent gone before a PR"},
            "IOS-26": {"status": "adopted"},
            "IOS-27": {"status": "blocked", "detail": "IOS-27 needs you: run cap: tokens · 1,010,000 of 1,000,000 tokens",
                       "usage": {"tokens": 1010000, "seconds": 7200}, "capped": {"tokens": 1000000},
                       "capped_from": {"tokens": "kind"}},
        }
        self.run_of("IOS-13")
        note = ap.verifier.verification.folder(self.repo, "IOS-13") / ap.verifier.AT_WORK
        note.parent.mkdir(parents=True)
        ap.session.note_process(note)
        self.run_of("IOS-14", waiting="owner", waiting_reason="pick a colour")
        self.run_of("IOS-15", waiting="owner", waiting_reason="TEST_FAIL 3 in a row. Last evidence: boom",
                    waiting_cap="TEST_FAIL")
        (self.run_of("IOS-16", waiting="owner", waiting_reason="Q1: Which release branch does the fix go to?")
         / "clarify.md").write_text(QUESTION)
        self.run_of("IOS-17", waiting="owner", waiting_reason=PORT, forward_port_conflict="2" * 40)
        self.run_of("IOS-27", waiting="owner", waiting_reason="run cap: tokens")
        self.investigation("IOS-18", waiting="owner", waiting_reason="diagnosis")
        self.investigation("IOS-19", gate="go")
        for tid in ("IOS-31", "IOS-32"):
            (ap.home() / "requests" / tid).write_text("2026-12-29T23:40:00+08:00")
        (ap.home() / "ledger.json").write_text(json.dumps({
            "tickets": {tid: {"repo": "ios", **rec} for tid, rec in tickets.items()},
            "refusals": {"IOS-30": ["no-repo"]}, "requests": {"IOS-31": "repo-cap-ios"},
            "day_use": {"counted": {}, "days": {dt.date.today().isoformat(): {
                "runs": 4800000, "reviews": 300000, "uncounted": ["IOS-13"], "waiting": ["IOS-33"]}}}}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ap.main(["status", "--json"]), 0)
        return json.loads(out.getvalue())

    def test_every_key_of_the_status_is_in_the_full_fixture(self):
        found, full = self.status(), json.loads(FULL.read_text())
        self.assertEqual(sorted(key_paths(found) - key_paths(full)), [], GROWN)
        self.assertEqual(sorted(key_paths(full) - key_paths(found)), [], "the fixture has a key the status does not")
        states = {ticket["status"] for ticket in full["tickets"]}
        self.assertEqual(states, ap.LIVE | ap.OVER | {"delivered", "adopted"}, "the fixture has a ticket in each state")


class TheList(unittest.TestCase):
    """`docs/status-for-programs.md` has one line for each key of the full fixture, and no other."""

    def test_every_key_of_the_full_fixture_has_a_line_and_none_is_gone(self):
        full, old = (key_paths(json.loads(path.read_text())) for path in (FULL, V1))
        self.assertEqual(sorted(old - full), [], "a key of version 1 is gone from status-json-full.json: a reader needs it")
        doc = DOC.read_text()
        lines = [(name, tuple(map(int, version))) for name, *version in LINE.findall(doc)]
        named = [name for name, _ in lines]
        self.assertEqual(sorted(full - set(named)), [], "a key of status-json-full.json has no line in docs/status-for-programs.md")
        self.assertEqual(sorted(set(named) - full), [], "docs/status-for-programs.md names a key that is gone")
        self.assertEqual(len(named), len(set(named)), "a key has two lines")
        versions = [version for _, version in lines]
        self.assertEqual(versions, sorted(versions, reverse=True), "the newest key comes first")
        self.assertEqual({found[0] for found in LINE.findall(doc.partition(V1_BLOCK)[2])}, old,
                         "the block of version 1 has the keys of status-json-v1.json")


if __name__ == "__main__":
    unittest.main()
