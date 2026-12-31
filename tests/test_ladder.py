"""Bug reproduction 04: more ways to reproduce, the costly ones behind an owner question, and a bisect."""
import json
import shlex
import sys
import unittest
from pathlib import Path

import test_recording
from support import remembered
from test_investigate import BUG, DIAGNOSIS, FIXED, REPRO, TEST_GREET, Investigation

PASSES = "python3 -c \"print('Ran 1 tests')\""
# A check that fails only under one condition of the crash events.
TEST_LOCALE = """\
import os
import unittest

import greet


class Locale(unittest.TestCase):
    def test_german(self):
        if os.environ.get("APP_LOCALE") == "de":
            self.assertEqual(greet.greet(), "hi")

    def test_is_text(self):
        self.assertIsInstance(greet.greet(), str)
"""
IN_GERMAN = "APP_LOCALE=de python3 -m unittest test_locale"
IN_ENGLISH = "python3 -m unittest test_locale"
# A check that fails on its third run: a crash that only comes now and then.
NOW_AND_THEN = """\
import pathlib
import sys

seen = pathlib.Path(sys.argv[1])
n = int(seen.read_text()) if seen.exists() else 0
seen.write_text(str(n + 1))
print("Ran 1 tests")
sys.exit(1 if n + 1 == 3 else 0)
"""
CANNOT = DIAGNOSIS.replace("Verdict: fix", "Verdict: cannot-reproduce") + "\n## Tried\n- Read the release notes (inputs.md)\n"


class Ladder(Investigation):
    """Phase 0 of an investigate run, with checks written in ROOT and nothing fixed."""

    @remembered
    def ready(self):
        self.start()
        self.r.write("test_greet.py", TEST_GREET)
        self.r.write("test_locale.py", TEST_LOCALE)

    def configure(self, investigate):
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write(f"\n[investigate]\n{investigate}\n")

    def attempt(self, rung, what="", *extra, cmd=PASSES):
        """`harness try`. `attempt`, because `try` is a word of the language."""
        return self.r.h("try", "ABC-1", rung, *([what] if what else []), *(("--cmd", cmd) if cmd else ()), *extra)

    def skip(self, rung, why="nothing of that kind here"):
        return self.attempt(rung, "", "--skip", why, cmd="")

    def rows(self):
        path = self.r.run_dir / "verify" / "tries.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def ran(self):
        """The tries that were run, skipped ones included."""
        return [(row["rung"], row["result"]) for row in self.rows() if "rung" in row]

    def allow(self, words="yes, go on"):
        code, out = self.r.owner("clear", words)
        self.assertEqual(code, 0, out)

    def result(self):
        return json.loads((self.r.run_dir / "result.json").read_text())

    def gate(self):
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        return self.result()

    def cheap_rungs(self):
        """The three rungs that need no owner, each tried or skipped, and nothing reproduced."""
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting")[0], 0)
        self.assertEqual(self.skip("conditions")[0], 0)
        self.assertEqual(self.skip("sanitizers")[0], 0)

    def flaky(self):
        script = self.r.main.parent / "now_and_then.py"
        script.write_text(NOW_AND_THEN)
        return f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} {shlex.quote(str(script.with_suffix('.seen')))}"


class WithinTheCaps(Ladder):
    def test_a_try_runs_the_check_on_the_deployed_ref_and_is_recorded(self):
        self.ready()
        code, out = self.attempt("steps", "open the greeting", cmd=IN_ENGLISH)
        self.assertEqual(code, 0, out)
        self.assertIn("TRY steps not reproduced", out)
        row = self.rows()[-1]
        self.assertEqual((row["rung"], row["what"], row["result"]), ("steps", "open the greeting", "not reproduced"))
        self.assertEqual(row["deployed"]["sha"], self.sha)
        self.assertIn("OK", Path(row["deployed"]["log"]).read_text())
        self.assertIn("try steps", (self.r.run_dir / "journal.md").read_text())
        self.assertEqual([p.name for p in (self.r.main / ".worktrees").iterdir() if p.name.startswith("_")], [])

    def test_a_condition_of_the_crash_events_reproduces_it_and_the_ladder_stops_there(self):
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting", cmd=IN_ENGLISH)[0], 0)
        code, out = self.attempt("conditions", "locale de_DE", cmd=IN_GERMAN)
        self.assertEqual(code, 0, out)
        self.assertIn("TRY conditions reproduced", out)
        self.assertIn("AssertionError: 'HI' != 'hi'", Path(self.rows()[-1]["deployed"]["log"]).read_text())
        for rung in ("conditions", "sanitizers"):
            code, out = self.attempt(rung, "once more", cmd=IN_GERMAN)
            self.assertEqual(code, 1, out)
            self.assertIn("reproduced", out)
            self.assertIn("locale de_DE", out)
        self.assertEqual(self.ran(), [("steps", "not reproduced"), ("conditions", "reproduced")])

    def test_a_sanitizer_run_counts_as_the_other_two_do(self):
        self.configure("max_probes = 3")
        self.ready()
        self.assertIn("1/3 probes and tries", self.attempt("steps", "open the greeting")[1])
        self.assertIn("2/3 probes and tries", self.attempt("conditions", "network off")[1])
        code, out = self.attempt("sanitizers", "address sanitizer", cmd=REPRO)
        self.assertEqual(code, 0, out)
        self.assertIn("TRY sanitizers reproduced", out)
        self.assertIn("3/3 probes and tries", out)
        self.assertEqual(self.state("probe_calls"), "3")
        self.assertGreater(int(self.state("probe_tokens")), 0)

    def test_the_try_over_the_cap_ends_phase_zero_as_cannot_reproduce(self):
        self.configure("max_probes = 2")
        self.ready()
        self.diagnose()
        self.assertEqual(self.attempt("steps", "open the greeting")[0], 0)
        self.assertEqual(self.attempt("conditions", "network off")[0], 0)
        code, out = self.attempt("conditions", "low memory", cmd=IN_GERMAN)
        self.assertEqual(code, 3, out)
        self.assertIn("probe cap", out)
        self.assertEqual(len(self.ran()), 2)  # the third did not run
        self.assertIn("Verdict: cannot-reproduce", (self.r.run_dir / "diagnosis.md").read_text())
        self.assertEqual(self.skip("sanitizers")[0], 3)

    def test_probes_and_tries_share_the_cap(self):
        self.configure("max_probes = 2")
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('\n[probes]\nlogs = "echo seen {query}"\n')
        self.ready()
        self.assertEqual(self.r.h("probe", "ABC-1", "logs", "status 500")[0], 0)
        self.assertIn("2/2 probes and tries", self.attempt("steps", "open the greeting")[1])
        self.assertEqual(self.attempt("conditions", "network off")[0], 3)
        self.assertEqual(self.r.h("probe", "ABC-1", "logs", "status 500")[0], 3)

    def test_the_output_of_a_try_counts_against_the_token_budget(self):
        self.configure("token_budget = 10")
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting", cmd=REPRO)[0], 0)
        self.assertEqual(self.attempt("set-aside", "that is the old greeting test", cmd="")[0], 0)
        code, out = self.attempt("conditions", "network off")
        self.assertEqual(code, 3, out)
        self.assertIn("token", out)

    def test_a_skipped_rung_costs_nothing_and_says_why(self):
        self.configure("max_probes = 1")
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting")[0], 0)
        code, out = self.skip("conditions", "the crash events name no condition")
        self.assertEqual(code, 0, out)
        self.assertIn("TRY conditions skipped", out)
        self.assertEqual(self.state("probe_calls"), "1")
        self.assertEqual(self.rows()[-1]["note"], "the crash events name no condition")

    def test_a_check_that_could_not_run_is_no_reproduction(self):
        self.ready()
        for cmd, method, words in (
                ("python3 -c \"print('Ran 1 tests'); raise ImportError('greet')\"", "unit", "could not load"),
                ("python3 -c 'pass'", "unit", "0 tests ran"), ("no-such-command-here", "api", "exit 127"),
                ("curl http://127.0.0.1:1/items(1)", "api", "could not run on")):
            with self.subTest(cmd=cmd):
                code, out = self.attempt("steps", "open the greeting", "--method", method, cmd=cmd)
                self.assertEqual(code, 1, out)
                self.assertIn("TRY steps could not run", out)
                self.assertIn(words, out)
        self.assertEqual({result for _, result in self.ran()}, {"could not run"})
        self.assertEqual(self.attempt("conditions", "network off")[0], 0)  # the ladder goes on


class InOrder(Ladder):
    def test_a_rung_waits_for_the_ones_below_it(self):
        self.ready()
        for rung in ("conditions", "sanitizers"):
            code, out = self.attempt(rung, "low memory")
            self.assertEqual(code, 1, out)
            self.assertIn("steps", out)
        self.assertEqual(self.attempt("steps", "open the greeting")[0], 0)
        code, out = self.attempt("sanitizers", "thread sanitizer")
        self.assertEqual(code, 1, out)
        self.assertIn("conditions", out)
        self.assertEqual(self.skip("conditions")[0], 0)
        self.assertEqual(self.attempt("sanitizers", "thread sanitizer")[0], 0)
        self.assertEqual(self.attempt("steps", "open it twice")[0], 0)  # a lower rung is never closed
        code, out = self.attempt("repeat", "open it 5 times", "--times", "5")
        self.assertEqual(code, 1, out)
        self.assertIn("test-only-code", out)
        self.assertEqual(self.state("waiting"), "")  # and the owner is not asked for it yet
        self.assertNotIn("repeat", [rung for rung, _ in self.ran()])

    def test_a_failure_that_is_not_the_incident_is_set_aside_and_the_ladder_goes_on(self):
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting", cmd=REPRO)[0], 0)
        self.assertEqual(self.attempt("conditions", "network off")[0], 1)
        code, out = self.attempt("set-aside", "it fails on a missing fixture, not on the greeting", cmd="")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.attempt("conditions", "network off")[0], 0)
        self.assertEqual(self.ran(), [("steps", "reproduced"), ("conditions", "not reproduced")])
        code, out = self.attempt("set-aside", "again", cmd="")
        self.assertEqual(code, 1, out)
        self.assertIn("nothing", out)

    def test_refusals(self):
        self.ready()
        for args, given, words in (
                (("steps",), {"cmd": ""}, "--cmd"), (("steps", "open it"), {"cmd": ""}, "--cmd"),
                (("steps", "", "--skip", ""), {"cmd": ""}, "--cmd"), (("steps",), {}, "what"),
                (("steps", "open it", "--skip", "why"), {}, "--skip"),
                (("steps", "open it", "--recorded"), {}, "--recorded"),
                (("steps", "open it", "--times", "3"), {}, "--times"),
                (("steps", "open it"), {"cmd": "curl localhost:{port}"}, "{port}"),
                (("steps", "open it", "--method", "static"), {}, "--method"),
                (("climb", "open it"), {}, "climb"), (("set-aside",), {"cmd": ""}, "why"),
                (("bisect", "the range"), {}, "bisect")):
            with self.subTest(args=args, given=given):
                code, out = self.attempt(*args, **given)
                self.assertEqual(code, 2, out)
                self.assertIn(words, out)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.state("probe_calls"), "")  # refused before anything was counted

    def test_only_in_phase_zero_of_an_investigate_run(self):
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        for args in (("try", "ABC-1", "steps", "open it", "--cmd", PASSES), ("bisect", "ABC-1")):
            code, out = self.r.h(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("phase 0", out)
        self.setUp()
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.assertEqual(self.attempt("steps", "open it")[0], 1)

    def test_only_the_harness_writes_the_tries(self):
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting")[0], 0)
        path = self.r.run_dir / "verify" / "tries.jsonl"
        code, said = self.r.guard("Write", {"file_path": str(path), "content": "{}"})
        self.assertEqual(code, 2, said)
        self.assertIn("harness try ABC-1", said)


class TheOwnerIsAsked(Ladder):
    def test_test_only_code_waits_on_the_owner_and_runs_once_on_their_yes(self):
        self.cheap_rungs()
        tried = len(self.ran())
        for _ in range(2):  # asking twice asks the same thing, and runs nothing
            code, out = self.attempt("test-only-code", "a hook that empties the cart", cmd=REPRO)
            self.assertEqual(code, 3, out)
            self.assertIn("WAITING-OWNER ABC-1", out)
        self.assertEqual(self.state("waiting"), "owner")
        reason = self.state("waiting_reason")
        self.assertIn("test-only code", reason)
        self.assertIn("a hook that empties the cart", reason)
        self.assertIn("not in the release", reason)  # the cost
        self.assertEqual(len(self.ran()), tried)
        self.allow()
        code, out = self.attempt("test-only-code", "a hook that empties the cart", cmd=REPRO)
        self.assertEqual(code, 0, out)
        self.assertIn("TRY test-only-code reproduced", out)
        self.assertEqual(self.state("probe_calls"), "1")  # their yes is the limit, not the cap
        self.assertEqual(self.attempt("set-aside", "another failure", cmd="")[0], 0)
        code, out = self.attempt("test-only-code", "a hook that empties the cart", cmd=REPRO)
        self.assertEqual(code, 3, out)  # one yes, one try

    def test_a_repeat_loop_names_its_runs_and_stops_at_the_first_failure(self):
        self.cheap_rungs()
        self.assertEqual(self.skip("test-only-code", "nothing to force")[0], 0)
        cmd = self.flaky()
        code, out = self.attempt("repeat", "open the greeting again and again", "--times", "5", cmd=cmd)
        self.assertEqual(code, 3, out)
        self.assertIn("a repeat loop", self.state("waiting_reason"))
        self.assertIn("5 runs", self.state("waiting_reason"))
        self.assertFalse(Path(shlex.split(cmd)[-1]).exists())  # nothing ran
        self.allow()
        code, out = self.attempt("repeat", "open the greeting again and again", "--times", "5", cmd=cmd)
        self.assertEqual(code, 0, out)
        self.assertIn("TRY repeat reproduced", out)
        self.assertIn("run 3 of 5", out)
        self.assertEqual(Path(shlex.split(cmd)[-1]).read_text(), "3")
        self.assertEqual(self.state("probe_calls"), "1")

    def test_a_loop_that_never_fails_ran_every_time(self):
        self.cheap_rungs()
        self.assertEqual(self.skip("test-only-code", "nothing to force")[0], 0)
        self.assertEqual(self.attempt("repeat", "open it", "--times", "4")[0], 3)
        self.allow()
        code, out = self.attempt("repeat", "open it", "--times", "4")
        self.assertEqual(code, 0, out)
        self.assertIn("TRY repeat not reproduced", out)
        self.assertIn("4 runs", out)

    def test_a_yes_is_for_the_cost_that_was_named(self):
        self.cheap_rungs()
        self.assertEqual(self.skip("test-only-code", "nothing to force")[0], 0)
        self.assertEqual(self.attempt("repeat", "open it", "--times", "4")[0], 3)
        self.allow()
        code, out = self.attempt("repeat", "open it", "--times", "400")
        self.assertEqual(code, 3, out)
        self.assertIn("400 runs", self.state("waiting_reason"))
        self.assertEqual([rung for rung, _ in self.ran()].count("repeat"), 0)
        for args in ((), ("--times", "0"), ("--times", "many")):
            code, out = self.attempt("repeat", "open it", *args)
            self.assertEqual(code, 2, out)
            self.assertIn("--times", out)

    def test_the_run_cannot_say_yes_itself(self):
        self.cheap_rungs()
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        reason = self.state("waiting_reason")
        code, out = self.r.h("wait", "ABC-1", "clear")
        self.assertNotEqual(code, 0, out)
        self.assertIn("Owner token", out)
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        # A wait on somebody else with the same words is nobody's yes.
        self.r.force_state(waiting="", waiting_reason="", waiting_since="")
        self.assertEqual(self.r.h("wait", "ABC-1", "clarify", reason)[0], 3)
        self.assertEqual(self.r.h("wait", "ABC-1", "clear")[0], 0)
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        self.assertEqual([rung for rung, _ in self.ran()].count("test-only-code"), 0)

    def test_asking_again_is_still_the_question_the_owner_answers(self):
        self.cheap_rungs()
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        code, out = self.r.token("clear", "yes")
        self.assertEqual(code, 0, out)
        self.assertIn("allow test-only code?", out)  # what they are shown before they answer
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        code, out = self.r.h("wait", "ABC-1", "clear")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 0)
        self.assertEqual(self.rows()[-2]["words"], "yes")

    def test_a_redirect_is_their_no(self):
        self.cheap_rungs()
        self.assertEqual(self.attempt("test-only-code", "a hook", cmd=REPRO)[0], 3)
        code, out = self.owner("redirect", "no test-only code: read the cart service first")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("waiting"), "")
        code, out = self.attempt("test-only-code", "a hook", cmd=REPRO)
        self.assertEqual(code, 1, out)  # the ladder starts again
        self.assertIn("steps", out)

    def test_a_diagnosis_made_with_test_only_code_says_so(self):
        self.cheap_rungs()
        self.assertEqual(self.attempt("test-only-code", "a hook that empties the cart", cmd=REPRO)[0], 3)
        self.allow()
        self.assertEqual(self.attempt("test-only-code", "a hook that empties the cart", cmd=REPRO)[0], 0)
        for name in ("test_greet.py", "test_locale.py"):
            (self.r.root / name).rename(self.r.run_dir / "evidence" / name)
        self.diagnose()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("test-only code", out)
        self.diagnose(DIAGNOSIS + "It fails only with test-only code that empties the cart (evidence/test_greet.py).\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)


class WhatWasTried(Ladder):
    def test_the_result_file_lists_what_was_tried(self):
        self.cheap_rungs()
        self.assertEqual(self.attempt("conditions", "locale de_DE", cmd=IN_ENGLISH)[0], 0)
        self.assertEqual(self.attempt("steps", "open it", cmd="python3 -c 'pass'")[0], 1)
        self.diagnose(CANNOT)
        found = self.gate()
        self.assertEqual(found["verdict"], "cannot-reproduce")
        self.assertEqual(found["tried"], [
            "steps: open the greeting: not reproduced",
            "conditions: skipped (nothing of that kind here)",
            "sanitizers: skipped (nothing of that kind here)",
            "conditions: locale de_DE: not reproduced",
            f"steps: open it: could not run (0 tests ran on the deployed ref {self.sha[:12]})",
            "Read the release notes (inputs.md)"])

    def test_a_try_at_an_open_gate_shows_there(self):
        self.cheap_rungs()
        self.diagnose(CANNOT)
        self.assertEqual(len(self.gate()["tried"]), 4)
        self.assertEqual(self.attempt("conditions", "locale de_DE", cmd=IN_GERMAN)[0], 0)
        self.assertEqual(self.result()["tried"][3], "conditions: locale de_DE: reproduced")
        self.assertEqual(self.attempt("set-aside", "not the greeting", cmd="")[0], 0)
        self.assertEqual(self.result()["tried"][4], "set aside: not the greeting")

    def test_a_loop_and_what_the_owner_allowed_are_listed(self):
        self.cheap_rungs()
        self.assertEqual(self.skip("test-only-code", "nothing to force")[0], 0)
        cmd = self.flaky()
        self.assertEqual(self.attempt("repeat", "open it", "--times", "5", cmd=cmd)[0], 3)
        self.allow("yes, five is fine")
        self.assertEqual(self.attempt("repeat", "open it", "--times", "5", cmd=cmd)[0], 0)
        self.diagnose()
        self.assertEqual(self.gate()["tried"][-2:], ["test-only-code: skipped (nothing to force)",
                                                    "repeat: open it: reproduced on run 3 of 5 (the owner allowed it)"])

    def test_a_redirect_starts_the_ladder_again(self):
        self.to_gate()
        self.r.write("test_greet.py", TEST_GREET)
        self.assertEqual(self.attempt("steps", "open the greeting", cmd=REPRO)[0], 0)
        self.assertEqual(len(self.result()["tried"]), 1)
        self.assertEqual(self.owner("redirect", "look at the web app")[0], 0)
        self.assertEqual(self.attempt("conditions", "network off")[0], 1)  # steps first, again
        self.assertEqual(self.attempt("steps", "open the web app")[0], 0)
        self.assertEqual(self.gate()["tried"], ["steps: open the web app: not reproduced"])

    def test_tries_on_another_deployed_ref_are_not_this_ones(self):
        self.ready()
        self.assertEqual(self.attempt("steps", "open the greeting", cmd=REPRO)[0], 0)
        self.r.sh("git", "commit", "-q", "--allow-empty", "-m", "next release")
        self.r.sh("git", "tag", "next")
        self.assertEqual(self.r.h("init", "ABC-1", "--deployed", "next")[0], 0)
        self.assertEqual(self.attempt("conditions", "network off")[0], 1)
        self.diagnose(CANNOT.replace("{sha}", self.r.sh("git", "rev-parse", "next")))
        self.assertEqual(self.gate()["tried"], ["Read the release notes (inputs.md)"])


class Recorded(test_recording.Recording):
    """On iOS a try is a session on the simulator, and the recording check says what it showed."""

    def attempt(self, rung, what):
        return self.r.h("try", "ABC-1", rung, what, "--recorded")

    def test_the_recording_check_decides_a_try_on_the_simulator(self):
        code, out = self.attempt("steps", "pay with an empty cart")
        self.assertEqual(code, 1, out)
        self.assertIn("ios record", out)
        self.compare(self.recorded(["Login.submit()", *test_recording.TOP]))
        code, out = self.attempt("steps", "pay with an empty cart")
        self.assertEqual(code, 0, out)
        self.assertIn("TRY steps not reproduced", out)
        self.assertIn("a different Incident", out)
        code, out = self.attempt("conditions", "low memory")
        self.assertEqual(code, 1, out)
        self.assertIn("recording-1", out)  # one recording, one try
        self.compare(self.recorded())
        code, out = self.attempt("conditions", "low memory")
        self.assertEqual(code, 0, out)
        self.assertIn("TRY conditions reproduced", out)
        rows = [json.loads(line) for line in (self.r.run_dir / "verify" / "tries.jsonl").read_text().splitlines()]
        self.assertEqual([row["deployed"]["recording"].rsplit("/", 1)[1] for row in rows],
                         ["recording-1.mov", "recording-2.mov"])
        self.assertEqual(self.state("probe_calls"), "2")


class Bisected(Ladder):
    """`good` has no bug. Six commits later `deployed` has it, since the third of them."""
    COMMITS = (("good", FIXED), ("one", ""), ("two", ""), ("bad", BUG), ("four", ""), ("five", ""), ("deployed", ""))

    def setUp(self):
        super().setUp()
        self.sha = self.history()
        self.good = self.rev("good")

    def rev(self, name):
        return self.r.sh("git", "rev-parse", name)

    @remembered
    def history(self):
        for n, (tag, greet) in enumerate(self.COMMITS):
            self.commit(tag, {"notes.txt": f"{n}\n", **({"greet.py": greet} if greet != "" else {})})
        self.r.sh("git", "push", "-q", "origin", "main")
        return self.r.sh("git", "rev-parse", "HEAD")

    def commit(self, tag, files):
        """One commit with a tag. A file whose text is None is taken away."""
        for rel, text in files.items():
            if text is None:
                (self.r.main / rel).unlink()
            else:
                (self.r.main / rel).write_text(text)
        self.r.sh("git", "add", "-A", *files)
        self.r.sh("git", "commit", "-q", "-m", tag)
        self.r.sh("git", "tag", "-f", tag)

    def side_branch(self, at, files):
        """`patched`: a commit on a branch that leaves main at `at`."""
        self.r.sh("git", "checkout", "-q", "-b", "side", at)
        self.commit("patched", files)
        self.r.sh("git", "checkout", "-q", "main")

    @remembered
    def proven(self, good="good"):
        """Phase 0, with the check red on the deployed ref and green on the control ref."""
        self.start()
        self.r.write("test_greet.py", TEST_GREET)
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--good", good, "--cmd", REPRO)
        self.assertEqual(code, 0, out)
        self.assertIn("A1 Reproduction pass", out)

    def bisect(self):
        return self.r.h("bisect", "ABC-1")

    def allowed(self):
        """Ask, and run it on the owner's yes."""
        code, out = self.bisect()
        self.assertEqual(code, 3, out)
        self.allow()
        code, out = self.bisect()
        self.assertEqual(code, 0, out)
        return out

    def last(self):
        return [row for row in self.rows() if row.get("rung") == "bisect"][-1]

    def built(self):
        return sorted(p.name for p in (self.r.run_dir / "verify").glob("A1-bisect-*.log"))


class Bisect(Bisected):
    def test_it_needs_a_check_that_tells_the_two_refs_apart(self):
        self.start()
        self.r.write("test_greet.py", TEST_GREET)
        code, out = self.bisect()
        self.assertEqual(code, 1, out)
        self.assertIn("--good", out)
        self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--good", "bad", "--cmd", REPRO)
        code, out = self.bisect()  # also present: nothing tells them apart
        self.assertEqual(code, 1, out)
        self.assertIn("--good", out)
        self.assertEqual(self.state("waiting"), "")

    def test_it_waits_on_the_owner_with_the_builds_named(self):
        self.proven()
        for _ in range(2):
            code, out = self.bisect()
            self.assertEqual(code, 3, out)
            self.assertIn("WAITING-OWNER ABC-1", out)
        reason = self.state("waiting_reason")
        self.assertIn("a bisect", reason)
        self.assertIn("up to 8 builds", reason)  # the default of [investigate] bisect_builds
        self.assertIn("6 commits", reason)
        self.assertIn(self.good[:12], reason)
        self.assertIn(self.sha[:12], reason)
        self.assertEqual(self.built(), [])

    def test_it_names_the_first_bad_commit(self):
        self.proven()
        out = self.allowed()
        bad = self.rev("bad")
        self.assertIn(f"BISECT first bad commit {bad[:12]}", out)
        self.assertIn("## Culprit", out)
        row = self.last()
        self.assertEqual((row["result"], row["bad"]), ("found", bad))
        self.assertLessEqual(len(row["steps"]), 3)
        self.assertEqual(len(self.built()), len(row["steps"]))
        self.assertEqual(self.state("probe_calls"), "")  # the owner's yes is its limit, not the Probe cap
        self.assertEqual([p.name for p in (self.r.main / ".worktrees").iterdir() if p.name.startswith("_")], [])
        (self.r.root / "test_greet.py").rename(self.r.run_dir / "evidence" / "test_greet.py")
        self.diagnose(DIAGNOSIS + "\n## Culprit\n- greet() was changed to upper case (greet.py:2)\n")
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.gate()["tried"], [f"bisect: first bad commit {bad[:12]}, after {len(row['steps'])} builds "
                                                "(the owner allowed it)"])
        self.assertEqual(self.bisect()[0], 3)  # one yes, one bisect

    def test_it_stops_at_bisect_builds_and_reports_the_range_left(self):
        self.configure("bisect_builds = 1")
        self.proven()
        self.assertEqual(self.bisect()[0], 3)
        self.assertIn("up to 1 build ", self.state("waiting_reason"))
        self.allow()
        code, out = self.bisect()
        self.assertEqual(code, 0, out)
        self.assertIn("BISECT stopped at 1 build:", out)
        row = self.last()
        self.assertEqual((row["result"], len(row["steps"]), len(self.built())), ("range left", 1, 1))
        self.assertGreater(row["left"], 1)
        self.assertIn(f"{row['left']} commits left", out)
        for sha in (row["bad"], *row["goods"]):
            self.assertIn(sha[:12], out)
        self.assertIn("git log", out)
        self.diagnose()
        self.assertIn(f"{row['left']} commits left", self.gate()["tried"][0])

    def test_the_next_one_goes_on_from_the_range_left(self):
        self.configure("bisect_builds = 1")
        self.proven()
        for _ in range(4):
            self.allowed()
            if self.last()["result"] == "found":
                break
        self.assertEqual((self.last()["result"], self.last()["bad"]), ("found", self.rev("bad")))
        shas = [step["sha"] for row in self.rows() if row.get("rung") == "bisect" for step in row["steps"]]
        self.assertEqual(len(shas), len(set(shas)))  # no commit was built twice
        self.assertLessEqual(len(shas), 3)

    def test_no_builds_is_no_bisect(self):
        self.configure("bisect_builds = 0")
        self.proven()
        code, out = self.bisect()
        self.assertEqual(code, 1, out)
        self.assertIn("bisect_builds", out)
        self.assertEqual(self.state("waiting"), "")

    def test_a_control_ref_on_another_branch_is_tried_where_it_left_main(self):
        self.side_branch("two", {"side.txt": "1\n"})
        self.proven(good="patched")
        self.assertEqual(self.bisect()[0], 3)
        self.assertIn("4 commits", self.state("waiting_reason"))
        self.allow()
        code, out = self.bisect()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.last()["result"], self.last()["bad"]), ("found", self.rev("bad")))
        self.assertEqual(self.last()["steps"][0], {"sha": self.rev("two"), "result": "passes"})

    def test_a_fix_that_only_the_control_refs_branch_has_is_not_bisected(self):
        self.side_branch("four", {"greet.py": FIXED})
        self.proven(good="patched")
        out = self.allowed()
        four = self.rev("four")
        self.assertIn("BISECT stopped", out)
        self.assertIn(f"already fails on {four[:12]}", out)
        self.assertEqual((self.last()["result"], self.last()["steps"]), ("older", [{"sha": four, "result": "fails"}]))
        self.diagnose()
        self.assertIn("older", self.gate()["tried"][0])


class Unbuildable(Bisected):
    """Between `good` and `deployed` there is one commit, and the check cannot run on it."""
    COMMITS = (("good", FIXED), ("broken", None), ("deployed", BUG))

    def test_a_commit_the_check_cannot_run_on_ends_it_with_the_range_left(self):
        self.proven()
        out = self.allowed()
        broken = self.rev("broken")
        self.assertIn("BISECT stopped", out)
        self.assertIn(f"could not run on {broken[:12]}", out)
        row = self.last()
        self.assertEqual((row["result"], row["left"], row["bad"], row["goods"]), ("range left", 2, self.sha, [self.good]))
        self.assertEqual(row["steps"], [{"sha": broken, "result": "could not run"}])


if __name__ == "__main__":
    unittest.main()
