import json
import os
import subprocess
import re
import sys
import unittest
from pathlib import Path

from support import CONTRACT, HARNESS, PLUGIN, REPO_REALITY, Repo, remembered

INTENT = """\
# ABC-1 intent

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [static] README mentions greet
"""

PR_BODY = """\
## What
Adds greet().

## Proof
- A1 unit — test passes
- A2 static — README line

## Notes
None.
"""

PASSING_TEST = "python3 -c \"print('Ran 1 tests')\""

HANDOFF = """\
# ABC-1 handoff

## Needs you
Nothing needs you from this run. It is claimed done, not yet verified.

## Decided for you
- Kept the greeting lowercase.
"""


class LifecycleBase(unittest.TestCase):
    """Helpers only: a started run and a full delivery."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    @remembered
    def start(self):
        code, out = self.r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.r.write("greet.py", 'def greet():\n    return "hi"\n')
        self.r.write("README.md", "demo\nSee greet.\n")
        code, out = self.r.h("lane", "ABC-1")
        self.assertEqual(code, 0, out)
        return self.r.commit("greet.py", "README.md")

    @remembered
    def deliver(self, head, body: str = ""):
        """Everything `done` needs. `head` None: the test has recorded its own reviews."""
        r = self.r
        if head:
            self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "pr-body.md").write_text(body or PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(HANDOFF)



class PrBodyFile(LifecycleBase):
    @remembered
    def ready(self):
        r = self.r
        head = self.start()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)

    def test_a_pass_the_index_does_not_hold_is_refused(self):
        r = self.r
        self.ready()
        body = r.run_dir / "pr-body.md"

        def pr(line):
            body.write_text(PR_BODY.replace("- A2 static — README line", line))
            return r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))

        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "not-verified",
                             "--note", "the build strips it")[0], 0)
        code, out = pr("- A2 static — PASS")
        self.assertEqual(code, 1, out)
        self.assertIn("shows A2 as PASS; the index holds it as not verified: the build strips it", out)
        self.assertNotIn("shows A1", out)
        self.assertEqual(pr("- A2 static — not verified: the build strips it")[0], 0)

        # `done` reads the body on the PR again, so a later edit is caught too.
        state = json.loads(r.gh_state.read_text())
        state["body"] = state["body"].replace("not verified: the build strips it", "PASS")
        r.gh_state.write_text(json.dumps(state))
        self.assertIn("shows A2 as PASS", r.h("done", "ABC-1")[1])

    def test_relative_body_file_reaches_gh_as_an_absolute_path(self):
        r = self.r
        self.ready()
        (r.main / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", "pr-body.md")
        self.assertEqual(code, 0, out)
        created = json.loads(r.gh_state.read_text())["bodyFile"]
        self.assertTrue(os.path.isabs(created), created)
        self.assertEqual(Path(created).resolve(), (r.main / "pr-body.md").resolve())
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", "pr-body.md")
        self.assertEqual(code, 0, out)
        self.assertIn("PR UPDATED", out)
        self.assertTrue(os.path.isabs(json.loads(r.gh_state.read_text())["bodyFile"]))

    def test_missing_body_file_fails_before_any_push(self):
        r = self.r
        self.ready()
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", "nope.md")
        self.assertNotEqual(code, 0, out)
        self.assertIn("nope.md", out)
        self.assertFalse(r.gh_state.exists())
        pushed = subprocess.run(["git", "branch", "--list"], cwd=r.origin, capture_output=True, text=True).stdout
        self.assertNotIn("abc-1", pushed.lower())


class Lifecycle(LifecycleBase):
    def test_a_run_folder_with_an_answer_from_linear_loads_and_finishes(self):
        r = self.r
        head = self.start()
        (r.run_dir / "clarify.md").write_text(
            "# ABC-1 clarify\n\n## Q1\n```yaml\nid: Q1\nstatus: ANSWERED\nblocking: true\ncontext: which unit?\noptions: A cents / B dollars\n"
            "answer: B dollars\nsource: linear\nanswered: 2026-12-01T10:00:00+00:00\nanswered_by: owner\n```\n")
        code, out = r.h("clarify", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("answer=B dollars", out)
        self.deliver(head)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_full_quick_run_reaches_done_and_cleans_up(self):
        r = self.r
        head = self.start()
        self.assertIn("LANE quick", r.h("lane", "ABC-1")[1])
        self.assertEqual(r.h("done", "ABC-1")[0], 1)
        self.deliver(head)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("status: claimed-done", r.h("state", "ABC-1")[1])
        # resume is idempotent
        self.assertIn("RESUME ABC-1", r.h("init", "ABC-1")[1])
        # cleanup waits for the merge
        self.assertEqual(r.h("cleanup", "ABC-1")[0], 1)
        gh = json.loads(r.gh_state.read_text())
        r.gh_state.write_text(json.dumps({**gh, "state": "MERGED"}))
        code, out = r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse(r.root.exists())
        self.assertTrue((r.main / "task" / "_archive" / "ABC-1" / "state.yaml").exists())

    def test_new_commit_after_verify_invalidates_proofs_and_review(self):
        r = self.r
        head = self.start()
        r.h("lane", "ABC-1")
        self.deliver(head)
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        r.commit("greet.py")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1)
        self.assertIn("no proof on build", out)
        self.assertIn("no code review covers HEAD", out)
        self.assertIn("checks ran on", out)

    def test_committing_the_proven_tree_keeps_the_proof(self):
        """A proof on a dirty tree still counts after those exact changes are committed."""
        r = self.r
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.write("README.md", "demo\nSee greet.\n")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.sh("git", "-C", str(r.root), "diff", "--cached", "--name-only"), "")
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        head = r.commit("greet.py", "README.md")
        tree = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD^{tree}")
        checks = json.loads((r.run_dir / "verify" / "checks.json").read_text())
        # Generic adapter adds no extra inputs: the recorded build is the tree itself.
        self.assertEqual(checks["build"], tree)
        self.assertNotEqual(checks["build"], head)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting",
                        "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS every item proven", out)
        self.assertIn("PASS checks on final tree", out)

    def test_head_stamped_proof_reads_as_stale(self):
        """Run folders recorded against HEAD, before fingerprints, are not reused."""
        r = self.r
        head = self.start()
        self.deliver(head)
        checks_path = r.run_dir / "verify" / "checks.json"
        checks = json.loads(checks_path.read_text())
        checks["build"] = head
        checks_path.write_text(json.dumps(checks))
        proofs_path = r.run_dir / "verify" / "proofs.jsonl"
        rows = []
        for line in proofs_path.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            row["build"] = head
            rows.append(json.dumps(row))
        proofs_path.write_text("\n".join(rows) + "\n")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)
        self.assertIn("checks ran on", out)

    def test_open_p2_blocks_until_resolved_and_a_review_check_raises_p3(self):
        r = self.r
        head = self.start()
        f = [{"severity": "P2", "file": "greet.py", "line": 1, "summary": "x"},
             {"severity": "P3", "file": "greet.py", "line": 2, "summary": "y", "check": "RC-1"}]
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, f))
        self.assertIn("REVIEW CHECK raised to P2: R1-F2", out)
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["review_check_raises"], 1)
        self.assertNotIn("lesson_floor_raises", card)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 1)
        r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "fixed")
        self.assertEqual(r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected")[0], 2)
        r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected", "--reason", "intentional",
            "--note", "intended")
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 0)

    def test_review_of_an_old_head_is_refused(self):
        r = self.r
        old = self.start()
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", old))
        self.assertEqual(code, 1)
        self.assertIn("re-review HEAD", out)

    def test_full_lane_needs_plan_code_and_fresh_reviews(self):
        r = self.r
        head = self.start()
        r.h("lane", "ABC-1", "--escalate", "found a second module")
        r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1)
        self.assertIn("full lane needs a plan review", out)
        self.assertIn("full lane needs a code review", out)

    def test_relabeled_proof_is_refused_and_not_verified_needs_a_reason(self):
        r = self.r
        self.start()
        code, out = r.h("prove", "ABC-1", "A1", "--method", "static", "--result", "pass")
        self.assertEqual(code, 1)
        self.assertIn("relabel", out)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--result", "not-verified")[0], 2)

    def test_not_verified_item_must_be_named_in_handoff(self):
        r = self.r
        self.start()
        r.h("prove", "ABC-1", "A1", "--method", "unit", "--result", "not-verified", "--note", "no runner")
        r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "README.md:1")
        self.assertEqual(r.h("verify-index", "ABC-1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1)
        self.assertIn("A1 is not verified", out)

    def test_main_checkout_edit_trips_the_wire(self):
        r = self.r
        self.start()
        (r.main / "stray.txt").write_text("oops")
        code, out = r.h("tripwire", "ABC-1", "check")
        self.assertEqual(code, 1)
        self.assertIn("stray.txt", out)

    def test_pr_body_without_proof_lines_is_refused(self):
        r = self.r
        self.start()
        (r.run_dir / "pr-body.md").write_text("## What\nx\n## Proof\n- A1 ok\n## Notes\n")
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 1)
        self.assertIn("no line for A2", out)


class Rules(unittest.TestCase):
    def test_zero_tests_ran_is_a_failure(self):
        r = Repo(tests_ran=0)
        self.addCleanup(r.close)
        r.h("init", "ABC-1")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1)
        self.assertIn("0 tests ran", out)

    def test_consequence_words_force_full_lane(self):
        r = Repo(contract=CONTRACT_PAYMENT)
        self.addCleanup(r.close)
        r.h("init", "ABC-1")
        out = r.h("lane", "ABC-1")[1]
        self.assertIn("LANE full", out)
        self.assertIn("value-transfer", out)

    def test_touches_comma_list_and_separate_words_choose_the_same_lane(self):
        r = Repo()
        self.addCleanup(r.close)
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        code_comma, out_comma = r.h("lane", "ABC-1", "--touches", "ui,migration")
        code_words, out_words = r.h("lane", "ABC-1", "--touches", "ui", "migration")
        self.assertEqual(code_comma, 0, out_comma)
        self.assertEqual(code_words, 0, out_words)

        def lane_line(out):
            return next(line for line in out.splitlines() if line.startswith("LANE "))

        self.assertEqual(lane_line(out_comma), "LANE full · touches migration")
        self.assertEqual(lane_line(out_words), "LANE full · touches migration")

    def test_open_contract_forces_full_lane(self):
        r = Repo(contract=CONTRACT_PAYMENT.replace("payment", "greeting").replace("none", "which copy?"))
        self.addCleanup(r.close)
        r.h("init", "ABC-1")
        self.assertIn("## Open is not 'none'", r.h("lane", "ABC-1")[1])

    def test_invented_or_missing_ticket_is_refused(self):
        r = Repo()
        self.addCleanup(r.close)
        self.assertEqual(r.h("init", "my-feature")[0], 2)
        self.assertEqual(r.h("init", "ABC-9")[0], 2)  # no contract
        self.assertEqual(r.h("init", "--adhoc", "tidy-logs")[0], 0)

    def test_unattended_blocking_question_parks_and_waits(self):
        r = Repo()
        self.addCleanup(r.close)
        r.h("init", "ABC-1", "--unattended")
        code, out = r.h("clarify", "ABC-1", "ask", "--blocking", "--context", "which unit?", "--options", "A cents / B dollars")
        self.assertEqual(code, 3)
        self.assertIn("WAITING-HUB ABC-1 Q1", out)
        self.assertIn("waiting: clarify", r.h("state", "ABC-1")[1])
        self.assertEqual(r.h("clarify", "ABC-1", "status")[0], 3)
        clar = r.run_dir / "clarify.md"
        clar.write_text(clar.read_text().replace("status: OPEN", "status: ANSWERED"))
        self.assertEqual(r.h("clarify", "ABC-1", "status")[0], 0)
        # non-blocking needs an assumption
        self.assertEqual(r.h("clarify", "ABC-1", "ask", "--context", "c", "--options", "o")[0], 2)

    def test_handoff_shape_rules(self):
        r = Repo()
        self.addCleanup(r.close)
        r.h("init", "ABC-1")
        (r.run_dir / "intent.md").write_text(INTENT)
        bad = "## Needs you\n- please confirm my recommendation on rounding\n## Decided for you\n- Should we round?\n"
        (r.run_dir / "handoff.md").write_text(bad)
        out = r.h("handoff-check", "ABC-1")[1]
        self.assertIn("without a", out)
        self.assertIn("statements, not questions", out)


OLD_NOTHING = "Nothing needs you. Good to ship."
NEW_NOTHING = "Nothing needs you from this run. It is claimed done, not yet verified."
OLD_HANDOFF = HANDOFF.replace(NEW_NOTHING, OLD_NOTHING)


class ClosingSentence(LifecycleBase):
    """With no open item the handoff says what the run may say: a claim, not yet a Verification."""

    def hand_off(self, text):
        (self.r.run_dir / "handoff.md").write_text(text)
        return self.r.h("handoff-check", "ABC-1")

    def test_a_run_that_has_not_claimed_needs_the_new_sentence(self):
        self.deliver(self.start())
        self.assertEqual(self.hand_off(HANDOFF)[0], 0)
        code, out = self.hand_off(OLD_HANDOFF)
        self.assertEqual(code, 1, out)
        self.assertIn(f"exactly '{NEW_NOTHING}'", out)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL handoff shape", out)
        self.assertIn(f"exactly '{NEW_NOTHING}'", self.hand_off(HANDOFF.replace(NEW_NOTHING, ""))[1])

    def test_a_run_claimed_before_the_change_keeps_its_old_sentence(self):
        self.deliver(self.start())
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        code, out = self.hand_off(OLD_HANDOFF)
        self.assertEqual(code, 0, out)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        # A run from before claims has only `delivered`.
        self.r.force_state(status="delivered", claimed="", delivered="2026-12-01T10:00:00")
        self.assertEqual(self.hand_off(OLD_HANDOFF)[0], 0)
        # Taken back, it has to claim again, and then with the new sentence.
        self.r.force_state(status="work", claimed="", delivered="")
        self.assertEqual(self.hand_off(OLD_HANDOFF)[0], 1)

    def test_neither_sentence_sits_beside_items(self):
        self.deliver(self.start())
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        item = "- [risk] The rounding differs from the web app. Recommended: keep it."
        for sentence in (OLD_NOTHING, NEW_NOTHING):
            with self.subTest(sentence=sentence):
                out = self.hand_off(HANDOFF.replace(NEW_NOTHING, f"{sentence}\n{item}"))[1]
                self.assertIn("cannot sit beside items", out)

    def test_an_item_the_harness_adds_replaces_either_sentence(self):
        sys.path.insert(0, str(HARNESS.parent))
        import core
        for text in (OLD_HANDOFF, HANDOFF):
            with self.subTest(text=text):
                got = core.insert_needs(text, "- [risk] TEST_FAIL 3 in a row.", "TEST_FAIL")
                self.assertIn("## Needs you\n- [risk] TEST_FAIL 3 in a row.\n", got)
                self.assertNotIn("Nothing needs you", got)

    def test_only_the_check_for_old_runs_knows_the_old_words(self):
        """No program or instruction of this plugin says it, so none can send it."""
        root = Path(__file__).resolve().parents[1]
        files = [f for sub in ("skills", "agents", "hooks", "autopilot", "tower") for f in (root / sub).rglob("*")
                 if f.suffix in {".py", ".md", ".sh", ".json", ".toml"} and "selftest" not in f.name]
        said = [f"{f.relative_to(root)}: {line.strip()}" for f in files
                for line in f.read_text().splitlines() if "good to ship" in line.lower()]
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("skills/build/scripts/core.py: "), said)


class WatcherAndLock(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def test_state_json_has_a_stable_shape(self):
        r = self.r
        r.h("init", "ABC-1")
        code, out = r.h("state", "ABC-1", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"status": "intake", "waiting": "", "waiting_reason": "",
                                           "pr": "", "done": False})
        r.h("wait", "ABC-1", "owner", "pick a colour")
        s = json.loads(r.h("state", "ABC-1", "--json")[1])
        self.assertEqual((s["waiting"], s["waiting_reason"]), ("owner", "pick a colour"))
        r.force_state(status="delivered", pr="https://x/1")
        s = json.loads(r.h("state", "ABC-1", "--json")[1])
        self.assertEqual((s["done"], s["pr"]), (True, "https://x/1"))

    def test_state_set_refuses_a_script_owned_key_and_names_its_command(self):
        r = self.r
        r.h("init", "ABC-1")
        before = (r.run_dir / "state.yaml").read_text()
        for pair, command in (("status=claimed-done", "harness done ABC-1"), ("delivered=x", "harness verify ABC-1"),
                              ("lane=quick", "harness lane ABC-1"),
                              ("review_extra=1", "harness owner ABC-1 another-round"),
                              ("review_cap_head=", "harness review ABC-1 record"),
                              ("waiting=", "harness wait ABC-1"), ("waiting_cap=", "harness wait ABC-1"),
                              ("gate=go", "harness owner ABC-1 go"), ("base_sha=abc", "harness init ABC-1"),
                              ("forward_port_picked=abc", "harness forward-port ABC-1"),
                              ("blocked_item_A1=", "harness prove ABC-1"),
                              ("blocked_test=", "harness checks ABC-1 --retry-blocked"),
                              ("known_red_test=abc", "harness checks ABC-1 --baseline"),
                              ("fail_TEST_FAIL=0", "harness checks ABC-1")):
            code, out = r.h("state", "ABC-1", "--set", pair)
            self.assertEqual(code, 1, (pair, out))
            self.assertIn("script-owned", out)
            self.assertIn(command, out)
        # One owned key refuses the whole call, and a line break or a space cannot hide one.
        self.assertEqual(r.h("state", "ABC-1", "--set", "mine=1", "status=delivered")[0], 1)
        for pair in ("mine=1\nstatus: delivered", "mine=1\rstatus: delivered", " status=delivered", "a: b\nstatus=x"):
            self.assertEqual(r.h("state", "ABC-1", "--set", pair)[0], 2, pair)
        self.assertEqual((r.run_dir / "state.yaml").read_text(), before)

    def test_state_set_still_sets_other_keys(self):
        r = self.r
        r.h("init", "ABC-1")
        self.assertEqual(r.h("state", "ABC-1", "--set", "unattended=true", "mine=a=b")[0], 0)
        self.assertEqual(r.h("state", "ABC-1", "--get", "mine")[1].strip(), "a=b")
        self.assertEqual(r.h("state", "ABC-1", "--get", "unattended")[1].strip(), "true")

    def test_every_key_init_and_the_gates_write_is_owned_or_listed(self):
        """A key a command starts writing must be owned, or be named as one a run may set."""
        r = self.r
        r.h("init", "ABC-1")
        r.h("lane", "ABC-1")
        r.h("wait", "ABC-1", "owner", "why")
        sys.path.insert(0, str(HARNESS.parent))
        import core
        free = {key for key in core.read_flat(r.run_dir / "state.yaml") if not core.owning_command(key)}
        self.assertEqual(free, {"unattended"})

    def test_init_refuses_while_another_init_holds_the_lock(self):
        import fcntl
        r = self.r
        r.run_dir.mkdir(parents=True)
        with (r.run_dir / ".lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("one live run per ticket", out)
        self.assertFalse(r.root.exists())

    def test_two_inits_racing_start_one_run(self):
        import subprocess
        import sys
        from support import HARNESS
        r = self.r
        procs = [subprocess.Popen([sys.executable, str(HARNESS), "init", "ABC-1"], cwd=r.main, env=r.env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
        outs = [p.communicate()[0] for p in procs]
        self.assertEqual(sum(o.startswith("NEW ABC-1") for o in outs), 1, outs)
        self.assertEqual(sum("worktree" in o and "fatal" in o for o in outs), 0, outs)
        self.assertTrue(r.root.exists())


CONTRACT_PAYMENT = """# ABC-1 — Pay
## Goal
Users send a payment to a friend.
## Acceptance
1. send works
## Open
none

""" + REPO_REALITY

COUNT_CMD = "python3 -c \"print(open('suite.txt').read())\""
REMOVAL = "1: the greeting test guarded a contract this change replaces"


class TestCountGate(unittest.TestCase):
    """Gap-closure 08: done refuses a lower test count unless the contract declares it."""

    def open_repo(self, removed_lines=()):
        contract = CONTRACT
        if removed_lines:
            contract = CONTRACT.rstrip() + "\n\n## Removed tests\n" + "\n".join(removed_lines) + "\n"
        r = Repo(contract=contract, test_cmd=COUNT_CMD, files={"suite.txt": "Ran 3 tests\n"})
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        return r

    def ship(self, r, count=None, handoff_lines=(), extra=None):
        if count is not None:
            r.write("suite.txt", f"Ran {count} tests\n")
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.write("README.md", "demo\nSee greet.\n")
        paths = ["greet.py", "README.md"]
        if count is not None:
            paths.append("suite.txt")
        for rel, text in (extra or {}).items():
            r.write(rel, text)
            paths.append(rel)
        head = r.commit(*paths)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(
            r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "README.md:1")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        decided = ["- Kept the greeting lowercase.", *(f"- {line}" for line in handoff_lines)]
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n## Decided for you\n"
            + "\n".join(decided) + "\n")
        return head

    def test_fewer_tests_than_base_undeclared_fails_and_shows_both_counts(self):
        r = self.open_repo()
        self.ship(r, count=2)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test count", out)
        self.assertIn("test count 2 is below base 3", out)
        self.assertFalse((r.main / ".worktrees" / "_count-base-ABC-1").exists())

    def test_declared_count_smaller_than_the_drop_fails(self):
        r = self.open_repo((f"- {REMOVAL}",))
        self.ship(r, count=1, handoff_lines=(REMOVAL,))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test count", out)
        self.assertIn("test count 1 is below base 3", out)
        self.assertIn("declared removal covers 1", out)

    def test_fewer_tests_declared_with_a_reason_and_listed_in_the_handoff_passes(self):
        r = self.open_repo((f"- {REMOVAL}",))
        self.ship(r, count=2, handoff_lines=(REMOVAL,))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test count", out)
        self.assertNotIn("is below base", out)

    def test_declared_removal_without_a_reason_fails(self):
        r = self.open_repo(("- 1",))
        self.ship(r, count=2, handoff_lines=("1",))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test count", out)
        self.assertIn("removed tests declared without a reason: 1", out)

    def test_declared_removal_omitted_from_the_handoff_fails(self):
        r = self.open_repo((f"- {REMOVAL}",))
        self.ship(r, count=2)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(f"declared test removal missing from handoff: {REMOVAL}", out)

    def test_same_test_count_passes(self):
        r = self.open_repo()
        self.ship(r)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test count", out)

    def test_more_tests_passes(self):
        r = self.open_repo()
        self.ship(r, count=4)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test count", out)

    def test_base_output_with_no_count_does_not_pass(self):
        r = Repo(contract=CONTRACT, test_cmd="python3 -c \"print(open('count.py').read())\"")
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        self.ship(r, extra={"count.py": "Ran 3 tests\n"})
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test count", out)
        self.assertIn("adapter cannot count tests", out)
        self.assertNotIn("PASS test count", out)
        self.assertNotIn("is below base", out)

    def test_base_count_runs_typecheck_before_tests(self):
        typecheck = "python3 -c \"open('.built','w').write('ok')\""
        test = "python3 -c \"open('.built').read(); print('Ran 3 tests')\""
        r = Repo(contract=CONTRACT, test_cmd=test, files={".gitignore": ".built\n"})
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[commands]\n", "[commands]\ntypecheck = " + json.dumps(typecheck) + "\n", 1))
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        self.ship(r)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test count", out)

    def test_failed_base_command_that_prints_zero_does_not_pass(self):
        r = Repo(
            contract=CONTRACT,
            test_cmd="python3 count.py",
            files={"count.py": "print('Ran 0 tests')\nraise SystemExit(1)\n"},
        )
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        self.ship(r, extra={"count.py": "print('Ran 3 tests')\n"})
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("adapter cannot count tests", out)
        self.assertNotIn("PASS test count", out)

    def test_declared_removal_when_the_count_did_not_drop_warns(self):
        r = self.open_repo((f"- {REMOVAL}",))
        self.ship(r, handoff_lines=(REMOVAL,))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test count", out)
        self.assertIn(f"WARN declared test removal but count did not drop: {REMOVAL}", out)

    def test_adapter_that_cannot_count_does_not_pass(self):
        r = self.open_repo()
        cfg = r.main / ".harness" / "config.toml"
        text = re.sub(r"(?m)^tests_ran_regex = .*$", 'tests_ran_regex = ""', cfg.read_text())
        self.assertNotIn("Ran (", text)
        cfg.write_text(text)
        self.ship(r)
        self.assertEqual(r.h("tripwire", "ABC-1", "snapshot")[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test count", out)
        self.assertIn("adapter cannot count tests", out)
        self.assertNotIn("PASS test count", out)

    def test_build_skill_rules_state_i6_and_i7(self):
        rules = (PLUGIN / "skills" / "build" / "SKILL.md").read_text().split("## Route", 1)[0].lower()
        self.assertIn("i6", rules)
        self.assertIn("never weaken, skip or delete a test to get green", rules)
        self.assertIn("i7", rules)
        self.assertIn("never fabricate a result, proof or output", rules)

    def test_ticket_contract_documents_removed_tests(self):
        text = (PLUGIN / "skills" / "build" / "references" / "ticket-contract.md").read_text()
        self.assertIn("## Removed tests", text)
        self.assertIn("without a reason", text)
        self.assertIn(REMOVAL, text)


def contract_of(n: int, waivers: str = "") -> str:
    items = "\n".join(f"{i}. item {i} holds" for i in range(1, n + 1))
    extra = f"\n## Waivers\n{waivers.strip()}\n" if waivers else ""
    return (f"# ABC-1 — Greeting\nRepo: demo · Size: S\n\n## Goal\nUsers see a greeting.\n\n"
            f"## Acceptance\n{items}\n{extra}\n## Open\nnone\n\n{REPO_REALITY}")


def intent_of(lines: list[str], areas: str | None = "none") -> str:
    header = "" if areas is None else f"Risk areas: {areas}\n\n"
    return f"# ABC-1 intent\n\n{header}## Acceptance\n" + "\n".join(lines) + "\n"


NONE_INTENT = """\
# ABC-1 intent

Risk areas: none

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [static] README mentions greet
"""

AUTH_INTENT = """\
# ABC-1 intent

Risk areas: auth

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [device, risk:auth] Sign-in works on a phone
"""

WAIVER_LINE = '- A2: "no phone this week"'


class RiskAreas(unittest.TestCase):
    """Harness-completion 06: risk areas, waivers, and the 2-6 item count."""

    def open(self, contract: str = CONTRACT):
        r = Repo(contract=contract)
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        return r

    def test_intent_without_a_risk_areas_line_fails(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(INTENT)
        code, out = r.h("intent", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("Risk areas:", out)

    def test_declared_area_with_no_tagged_item_fails_done(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            '- A1 [unit] greet() returns "hi"',
            "- A2 [static] README mentions greet",
        ], "auth"))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("auth: no item tagged risk:auth", out)

    def test_transactions_proven_only_by_sim_fails_done(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [sim, risk:transactions] Buying moves funds",
            '- A2 [unit] greet() returns "hi"',
        ], "transactions"))
        evidence = r.run_dir / "verify" / "buy.txt"
        evidence.write_text("sim dump\n")
        code, out = r.h("prove", "ABC-1", "A1", "--method", "sim", "--result", "pass",
                        "--evidence", str(evidence))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("transactions: needs a tx pass", out)
        self.assertIn("A1 is sim", out)

    def test_not_verified_risk_item_fails_done_without_a_waiver(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                             "--note", "no phone")[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("A2: a risk item not verified needs an owner waiver", out)
        self.assertIn("## Waivers", out)

    def test_waived_risk_item_passes_done_shown_as_waived(self):
        r = self.open(contract_of(2, WAIVER_LINE))
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                             "--note", "no phone")[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        a2 = next(line for line in out.splitlines() if line.startswith("| A2 "))
        self.assertIn("WAIVED", a2)
        self.assertNotIn("PASS", a2)

        passed = PR_BODY.replace("- A2 static — README line", "- A2 device — PASS")
        (r.run_dir / "pr-body.md").write_text(passed)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("WAIVED", out)
        self.assertIn("PASS", out)

        waived = PR_BODY.replace("- A2 static — README line", '- A2 device — WAIVED: "no phone this week"')
        (r.run_dir / "pr-body.md").write_text(waived)
        self.assertEqual(r.h("pr", "ABC-1", "--title", "ABC-1: greeting",
                             "--body-file", str(r.run_dir / "pr-body.md"))[0], 0)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n"
            "## Decided for you\n- A2 stays not verified until a phone is around.\n")
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("WAIVED", out)
        self.assertIn("A2", out)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n"
            '## Decided for you\n- A2 WAIVED: owner said "no phone this week".\n')
        exempt = r.run_dir / "reports" / "plan-exempt.json"
        exempt.write_text(json.dumps({
            "kind": "plan", "head": head, "findings": [],
            "exemptions": [{"item": "A2", "reason": "sign-in uses the device biometric"}],
        }))
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", str(exempt))[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS every item proven", out)

    def test_contract_with_1_or_7_items_fails_intent(self):
        for n in (1, 7):
            lines = [f"- A{i} [unit] item {i} holds" for i in range(1, n + 1)]
            r = self.open(contract_of(n))
            (r.run_dir / "intent.md").write_text(intent_of(lines, "none"))
            code, out = r.h("intent", "ABC-1")
            self.assertEqual(code, 1, out)
            self.assertIn(f"intent.md has {n} acceptance", out)
            self.assertIn(f"contract has {n} acceptance", out)
            self.assertIn("2-6", out)

    def test_risk_areas_none_with_no_risk_tags_passes(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(NONE_INTENT)
        code, out = r.h("intent", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("INTENT OK", out)
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        self.assertEqual(r.h("pr", "ABC-1", "--title", "ABC-1: greeting",
                             "--body-file", str(r.run_dir / "pr-body.md"))[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_unquoted_waiver_line_names_the_missing_quote(self):
        r = self.open(contract_of(2, "- A2: no phone this week"))
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                             "--note", "no phone")[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("A2: waiver under ## Waivers needs the owner's words in double quotes", out)

    def test_pass_inside_a_waiver_quote_is_not_the_status(self):
        quote = 'cannot PASS the wallet check'
        r = self.open(contract_of(2, f'- A2: "{quote}"'))
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                             "--note", "no phone")[0], 0)
        body = PR_BODY.replace("- A2 static — README line", f'- A2 device — WAIVED: "{quote}"')
        (r.run_dir / "pr-body.md").write_text(body)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n"
            "## Decided for you\n"
            f'- A2 WAIVED: "{quote}"\n'
            "- A2 PASS until a phone is around.\n")
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("PASS", out)
        self.assertIn("A2", out)

    def test_waiver_quote_may_name_another_item(self):
        r = self.open(contract_of(2, '- A2: "not A1; no phone this week"'))
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                             "--note", "no phone")[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        a2 = next(line for line in out.splitlines() if line.startswith("| A2 "))
        self.assertIn("WAIVED", a2)

    def test_bare_risk_tag_names_the_new_form(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [unit, risk] moving money",
            "- A2 [static] README mentions greet",
        ], "money"))
        code, out = r.h("intent", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("risk:<area>", out)

    def test_references_describe_risk_areas_and_waivers(self):
        run_files = (PLUGIN / "skills" / "build" / "references" / "run-files.md").read_text()
        contract = (PLUGIN / "skills" / "build" / "references" / "ticket-contract.md").read_text()
        self.assertIn("Risk areas:", run_files)
        self.assertIn("risk:<area>", run_files)
        self.assertIn("WAIVED", run_files)
        self.assertIn("## Waivers", contract)
        self.assertIn("WAIVED", contract)


def write_commands(repo, test, lint="", typecheck=""):
    lines = [
        "[repo]",
        'base = "main"',
        'branch_prefix = "harness/"',
        "",
        "[commands]",
        f"test = {json.dumps(test)}",
        'tests_ran_regex = "Ran (\\\\d+) tests"',
    ]
    if typecheck:
        lines.append(f"typecheck = {json.dumps(typecheck)}")
    if lint:
        lines.append(f"lint = {json.dumps(lint)}")
    (repo.main / ".harness" / "config.toml").write_text("\n".join(lines) + "\n")


class FailureClasses(unittest.TestCase):
    """Harness-completion 07: a class on every failed check, and a retry cap per class."""

    def open(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        (r.run_dir / "intent.md").write_text(NONE_INTENT)
        return r

    def test_third_test_failure_in_a_row_waits_on_the_owner(self):
        r = self.open()
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        for n in (1, 2):
            code, out = r.h("checks", "ABC-1")
            self.assertEqual(code, 1, out)
            self.assertIn(f"TEST_FAIL {n}", out)
            self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 3, out)
        self.assertIn("evidence-line", out)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting: owner", state)
        self.assertIn("fail_TEST_FAIL: 3", state)
        handoff = (r.run_dir / "handoff.md").read_text()
        self.assertIn("## Needs you", handoff)
        self.assertIn("evidence-line", handoff)
        self.assertIn("TEST_FAIL 3", handoff)

    def test_fail_pass_fail_does_not_reach_the_cap(self):
        r = self.open()
        r.write("mode_test.py", (
            "import sys\n"
            "from pathlib import Path\n"
            "mode = Path('mode.txt').read_text().strip()\n"
            "if mode == 'pass':\n"
            "    print('Ran 1 tests')\n"
            "    sys.exit(0)\n"
            "print('evidence-line')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, "python3 mode_test.py")
        r.write("mode.txt", "fail\n")
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertIn("fail_TEST_FAIL: 1", r.h("state", "ABC-1")[1])
        r.write("mode.txt", "pass\n")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("fail_TEST_FAIL: 0", r.h("state", "ABC-1")[1])
        r.write("mode.txt", "fail\n")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("fail_TEST_FAIL: 1", state)
        self.assertNotIn("waiting: owner", state)

    def test_lint_failures_never_stop_the_run(self):
        r = self.open()
        r.write("fail_lint.py", 'import sys\nprint("lint-broke")\nsys.exit(1)\n')
        write_commands(r, PASSING_TEST, lint="python3 fail_lint.py")
        for n in range(1, 6):
            code, out = r.h("checks", "ABC-1")
            self.assertEqual(code, 1, out)
            self.assertIn(f"LINT {n}", out)
            self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        self.assertIn("fail_LINT: 5", r.h("state", "ABC-1")[1])

    def test_env_flaky_retry_does_not_count_toward_the_cap(self):
        r = self.open()
        r.write("flake.py", (
            "import sys\n"
            "print('failure-class: ENV_FLAKY')\n"
            "print('network reset')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, "python3 flake.py")
        for _ in range(2):
            code, out = r.h("checks", "ABC-1")
            self.assertEqual(code, 1, out)
            self.assertIn("ENV_FLAKY", out)
            state = r.h("state", "ABC-1")[1]
            self.assertNotIn("waiting: owner", state)
            self.assertNotIn("fail_TEST_FAIL:", state)
            self.assertIn("fail_ENV_FLAKY: 0", state)
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("TEST_FAIL 1", out)
        self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])

    def test_adapter_hook_reclassifies_a_failure(self):
        r = self.open()
        r.write("broken_runtime.py", (
            "import sys\n"
            "print('failure-class: RUNTIME_BROKEN')\n"
            "print('server down')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, "python3 broken_runtime.py")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("RUNTIME_BROKEN", out)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("fail_RUNTIME_BROKEN: 1", state)
        self.assertNotIn("fail_TEST_FAIL:", state)

    def test_env_blocked_stops_that_step_and_other_steps_run(self):
        r = self.open()
        r.write("block_lint.py", (
            "import sys\n"
            "from pathlib import Path\n"
            "p = Path('lint_runs.txt')\n"
            "n = int(p.read_text()) if p.exists() else 0\n"
            "p.write_text(str(n + 1))\n"
            "print('failure-class: ENV_BLOCKED')\n"
            "print('disk is full')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, PASSING_TEST, lint="python3 block_lint.py")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCKED lint", out)
        self.assertIn("disk is full", out)
        self.assertIn("PASS test", out)
        self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        code, out = r.h("checks", "ABC-1")
        self.assertIn("PASS test", out)
        self.assertIn("disk is full", out)
        self.assertEqual((r.root / "lint_runs.txt").read_text(), "1")
        self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        # `--retry-blocked` runs it again: still blocked is recorded again, and a fixed cause passes.
        self.assertIn("BLOCKED lint", r.h("checks", "ABC-1", "--retry-blocked")[1])
        self.assertEqual((r.root / "lint_runs.txt").read_text(), "2")
        r.write("block_lint.py", "print('ok')\n")
        self.assertIn("BLOCKED lint", r.h("checks", "ABC-1")[1])
        self.assertIn("PASS lint", r.h("checks", "ABC-1", "--retry-blocked")[1])
        self.assertIn("PASS lint", r.h("checks", "ABC-1")[1])

    def test_unverifiable_command_is_not_verified_and_a_risk_item_needs_a_waiver(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [unit, risk:auth] sign-in rejects a bad code",
            "- A2 [static] README mentions greet",
        ], "auth"))
        cmd = 'python3 -c "import sys; print(\'failure-class: UNVERIFIABLE\'); print(\'no runner here\'); sys.exit(1)"'
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", cmd)
        self.assertEqual(code, 0, out)
        self.assertIn("PROOF A1 not-verified", out)
        self.assertIn("no runner here", out)
        self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("A1: a risk item not verified needs an owner waiver", out)
        self.assertEqual(r.owner("waive", "A1", "no runner in ci")[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        a1 = next(line for line in out.splitlines() if line.startswith("| A1 "))
        self.assertIn("WAIVED", a1)
        self.assertNotIn("PASS", a1)

    def test_build_failure_and_server_proof_use_their_step_class(self):
        r = self.open()
        r.write("fail_build.py", 'import sys\nprint("compile error")\nsys.exit(1)\n')
        write_commands(r, PASSING_TEST, typecheck="python3 fail_build.py")
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("BUILD_FAIL 1", out)
        self.assertIn("PASS test", out)
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [api] quote returns 422",
            "- A2 [static] README mentions greet",
        ], "none"))
        code, out = r.h("prove", "ABC-1", "A1", "--method", "api",
                        "--cmd", "python3 -c \"import sys; print('connection refused'); sys.exit(1)\"")
        self.assertEqual(code, 1, out)
        self.assertIn("RUNTIME_BROKEN 1", out)
        self.assertIn("PROOF A1 fail", out)

    def test_handoff_lists_each_class_with_its_count(self):
        r = self.open()
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        r.write("fail_lint.py", 'import sys\nprint("lint-broke")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py", lint="python3 fail_lint.py")
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("TEST_FAIL 1", out)
        self.assertIn("LINT 1", out)
        text = HANDOFF.replace(
            "## Decided for you\n- Kept the greeting lowercase.\n",
            "## Decided for you\n- Kept the greeting lowercase.\n- TEST_FAIL 1\n- LINT 1\n")
        (r.run_dir / "handoff.md").write_text(text)
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_known_red_does_not_reach_the_cap(self):
        red = "import sys\nprint('Ran 2 tests')\nprint('FAIL: test_legacy_rounding')\nsys.exit(1)\n"
        r = Repo(test_cmd="python3 red.py", files={"red.py": red})
        self.addCleanup(r.close)
        self.assertEqual(r.h("init", "abc-1")[0], 0)
        (r.run_dir / "intent.md").write_text(NONE_INTENT)
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertIn("fail_TEST_FAIL: 1", r.h("state", "ABC-1")[1])
        code, out = r.h("checks", "ABC-1", "--baseline")
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN-RED", out)
        self.assertNotIn("fail_TEST_FAIL: 1", r.h("state", "ABC-1")[1])
        for _ in range(3):
            code, out = r.h("checks", "ABC-1")
            self.assertNotEqual(code, 3, out)
            self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])
        self.assertNotIn("fail_TEST_FAIL: 3", r.h("state", "ABC-1")[1])

    def test_env_blocked_prove_does_not_run_again(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [unit] greet fails closed",
            "- A2 [unit] greet() returns hi",
        ], "none"))
        r.write("block_prove.py", (
            "import sys\n"
            "from pathlib import Path\n"
            "p = Path('prove_runs.txt')\n"
            "n = int(p.read_text()) if p.exists() else 0\n"
            "p.write_text(str(n + 1))\n"
            "print('failure-class: ENV_BLOCKED')\n"
            "print('port closed')\n"
            "sys.exit(1)\n"
        ))
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 block_prove.py")
        self.assertEqual(code, 1, out)
        self.assertIn("port closed", r.h("state", "ABC-1")[1])
        self.assertEqual((r.root / "prove_runs.txt").read_text(), "1")
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 block_prove.py")
        self.assertNotEqual(code, 0, out)
        self.assertIn("port closed", out)
        self.assertEqual((r.root / "prove_runs.txt").read_text(), "1")
        rows = [json.loads(line) for line in (r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines() if line.strip()]
        self.assertEqual(len([row for row in rows if row["item"] == "A1"]), 1)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 block_prove.py",
                             "--retry-blocked")[0], 1)
        self.assertEqual((r.root / "prove_runs.txt").read_text(), "2")
        code, out = r.h("prove", "ABC-1", "A2", "--method", "unit", "--cmd", PASSING_TEST)
        self.assertEqual(code, 0, out)
        self.assertIn("PROOF A2 pass", out)

    def test_env_flaky_free_retry_is_per_step(self):
        r = self.open()
        r.write("flake.py", (
            "import sys\n"
            "print('failure-class: ENV_FLAKY')\n"
            "print('network reset')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, "python3 flake.py", lint="python3 flake.py")
        for _ in range(2):
            code, out = r.h("checks", "ABC-1")
            self.assertEqual(code, 1, out)
            state = r.h("state", "ABC-1")[1]
            self.assertIn("fail_ENV_FLAKY: 0", state)
            self.assertNotIn("waiting: owner", state)

    def test_an_owner_wait_survives_a_later_pass(self):
        r = self.open()
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertEqual(r.h("checks", "ABC-1")[0], 3)
        self.assertEqual(r.owner("clear")[0], 0)
        code, out = r.h("wait", "ABC-1", "owner", "pick a colour for the empty state")
        self.assertEqual(code, 3, out)
        write_commands(r, PASSING_TEST)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting: owner", state)
        self.assertIn("pick a colour", state)

    def test_a_retry_cap_refuses_its_class_until_the_owner_answers(self):
        r = self.open()
        r.write("fail_test.py", 'import sys\nopen("ran.txt", "a").write("x")\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        for expected in (1, 1, 3):
            self.assertEqual(r.h("checks", "ABC-1")[0], expected)
        prove = ("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 fail_test.py")
        # A second wait must not wipe the cap it sits on.
        self.assertEqual(r.h("wait", "ABC-1", "owner", "something else")[0], 3)
        write_commands(r, PASSING_TEST)
        for args in (("checks", "ABC-1"), ("checks", "ABC-1", "--files", "greet.py"),
                     ("checks", "ABC-1", "--baseline"), prove):
            code, out = r.h(*args)
            self.assertEqual(code, 3, out)
            self.assertIn("Retry cap for TEST_FAIL: nothing ran", out)
        self.assertEqual((r.root / "ran.txt").read_text(), "xxx")
        self.assertIn("Retry cap for TEST_FAIL is open", r.h("done", "ABC-1")[1])
        self.assertEqual(r.owner("clear")[0], 0)
        # The answer buys one more try, not a new count.
        code, out = r.h(*prove)
        self.assertEqual(code, 3, out)
        self.assertIn("TEST_FAIL 4", out)
        self.assertEqual(r.owner("clear")[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertIn("PASS no owner wait open", r.h("done", "ABC-1")[1])

    def test_a_retry_cap_leaves_another_class_free_to_run(self):
        r = self.open()
        write_commands(r, PASSING_TEST)
        r.force_state(waiting="owner", waiting_reason="RUNTIME_BROKEN 3 in a row", waiting_cap="RUNTIME_BROKEN")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertIn("waiting: owner", r.h("state", "ABC-1")[1])

    def test_the_answer_removes_the_cap_needs_you_entry(self):
        r = self.open()
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertEqual(r.h("checks", "ABC-1")[0], 3)
        self.assertIn("evidence-line", (r.run_dir / "handoff.md").read_text())
        self.assertEqual(r.owner("clear")[0], 0)
        write_commands(r, PASSING_TEST)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        handoff = (r.run_dir / "handoff.md").read_text()
        self.assertNotIn("evidence-line", handoff)
        self.assertIn("Nothing needs you from this run. It is claimed done, not yet verified.", handoff)
        self.assertNotIn("waiting: owner", r.h("state", "ABC-1")[1])

    def test_a_pass_does_not_clear_a_different_class_cap(self):
        r = self.open()
        (r.run_dir / "intent.md").write_text(intent_of([
            "- A1 [api] quote returns 422",
            "- A2 [static] README mentions greet",
        ], "none"))
        fail = "python3 -c \"import sys; print('connection refused'); sys.exit(1)\""
        for _ in range(3):
            self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "api", "--cmd", fail)[0], 3 if _ == 2 else 1)
        self.assertIn("fail_RUNTIME_BROKEN: 3", r.h("state", "ABC-1")[1])
        r.write("fail_test.py", 'import sys\nprint("evidence-line")\nsys.exit(1)\n')
        write_commands(r, "python3 fail_test.py")
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        write_commands(r, PASSING_TEST)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting: owner", state)
        self.assertIn("fail_RUNTIME_BROKEN: 3", state)

    def test_api_adapter_honours_the_failure_class_line(self):
        r = self.open()
        r.write("flake.py", (
            "import sys\n"
            "print('failure-class: ENV_FLAKY')\n"
            "print('network reset')\n"
            "sys.exit(1)\n"
        ))
        write_commands(r, "python3 flake.py")
        path = r.main / ".harness" / "config.toml"
        path.write_text(path.read_text() + '\n[adapter]\nname = "api"\n')
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("ENV_FLAKY", out)
        self.assertNotIn("fail_TEST_FAIL:", r.h("state", "ABC-1")[1])

    def test_references_describe_failure_classes_and_caps(self):
        run_files = (PLUGIN / "skills" / "build" / "references" / "run-files.md").read_text()
        skill = (PLUGIN / "skills" / "build" / "SKILL.md").read_text()
        proving = (PLUGIN / "skills" / "build" / "references" / "proving.md").read_text()
        self.assertIn("failure class", run_files.lower())
        self.assertIn("TEST_FAIL", run_files)
        self.assertIn("ENV_FLAKY", run_files)
        self.assertIn("retry cap", skill.lower())
        self.assertIn("failure_class", proving)


class ClarifyAnswer(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        code, out = self.r.h(
            "clarify", "ABC-1", "ask", "--blocking",
            "--context", "which unit?", "--options", "A cents / B dollars",
        )
        self.assertEqual(code, 0, out)

    def test_answer_updates_clarify_and_status_shows_it_answered(self):
        r = self.r
        before = (r.run_dir / "journal.md").read_text().splitlines()
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        text = (r.run_dir / "clarify.md").read_text()
        self.assertIn("status: ANSWERED", text)
        self.assertIn("answer: B dollars", text)
        self.assertIn("source: session", text)
        self.assertIn("answered_by: owner", text)
        self.assertRegex(text, r"(?m)^answered: \d{4}-\d{2}-\d{2}T")
        added = (r.run_dir / "journal.md").read_text().splitlines()[len(before):]
        self.assertEqual(len(added), 1, added)
        self.assertIn("B dollars", added[0])
        self.assertIn("owner", added[0])
        self.assertIn("session", added[0])
        code, status = r.h("clarify", "ABC-1", "status")
        self.assertEqual(code, 0, status)
        self.assertIn("Q1 ANSWERED", status)
        self.assertIn("answer=B dollars", status)

    def test_an_unknown_question_exits_nonzero(self):
        r = self.r
        clarify = (r.run_dir / "clarify.md").read_text()
        journal = (r.run_dir / "journal.md").read_text()
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q9", "no such question",
            "--by", "owner", "--source", "session",
        )
        self.assertNotEqual(code, 0, out)
        self.assertIn("Q9", out)
        self.assertNotIn("invalid choice: 'answer'", out)
        self.assertEqual((r.run_dir / "clarify.md").read_text(), clarify)
        self.assertEqual((r.run_dir / "journal.md").read_text(), journal)

    def test_a_second_answer_needs_replace_and_the_journal_keeps_the_old_text(self):
        r = self.r
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        before = (r.run_dir / "clarify.md").read_text()
        journal = (r.run_dir / "journal.md").read_text()
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "A cents",
            "--by", "owner", "--source", "jira",
        )
        self.assertNotEqual(code, 0, out)
        self.assertEqual((r.run_dir / "clarify.md").read_text(), before)
        self.assertEqual((r.run_dir / "journal.md").read_text(), journal)
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "A cents",
            "--by", "owner", "--source", "jira", "--replace",
        )
        self.assertEqual(code, 0, out)
        text = (r.run_dir / "clarify.md").read_text()
        self.assertIn("answer: A cents", text)
        self.assertIn("source: jira", text)
        self.assertNotIn("answer: B dollars", text)
        last = (r.run_dir / "journal.md").read_text().strip().splitlines()[-1]
        self.assertIn("A cents", last)
        self.assertIn("B dollars", last)

    def test_source_is_session_jira_or_telegram(self):
        r = self.r
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars",
            "--by", "owner", "--source", "slack",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("invalid choice: 'slack'", out)
        self.assertIn("status: OPEN", (r.run_dir / "clarify.md").read_text())
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars",
            "--by", "owner", "--source", "telegram",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("source: telegram", (r.run_dir / "clarify.md").read_text())
        self.assertIn("--source session|jira|telegram", r.h("clarify", "ABC-1", "answer", "Q1", "x")[1])

    def test_the_old_source_linear_is_still_taken(self):
        """`run-files.md` and older run folders have it."""
        code, out = self.r.h("clarify", "ABC-1", "answer", "Q1", "B dollars", "--by", "owner", "--source", "linear")
        self.assertEqual(code, 0, out)
        self.assertIn("source: linear", (self.r.run_dir / "clarify.md").read_text())

    def test_answering_the_last_blocking_question_clears_the_wait(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("init", "ABC-1", "--unattended")
        self.assertEqual(code, 0, out)
        for context in ("which unit?", "which currency?"):
            code, out = r.h(
                "clarify", "ABC-1", "ask", "--blocking",
                "--context", context, "--options", "A / B",
            )
            self.assertEqual(code, 3, out)
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("waiting: clarify", r.h("state", "ABC-1")[1])
        self.assertEqual(r.h("clarify", "ABC-1", "status")[0], 3)
        before = (r.run_dir / "journal.md").read_text().splitlines()
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q2", "A usd",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        added = (r.run_dir / "journal.md").read_text().splitlines()[len(before):]
        self.assertEqual(len(added), 1, added)
        state = r.h("state", "ABC-1")[1]
        self.assertNotIn("waiting: clarify", state)
        self.assertRegex(state, r"(?m)^waiting: $")
        self.assertEqual(r.h("clarify", "ABC-1", "status")[0], 0)

    def test_a_remaining_question_keeps_the_wait_pointed_at_it(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("init", "ABC-1", "--unattended")
        self.assertEqual(code, 0, out)
        for context in ("which unit?", "which currency?"):
            code, out = r.h(
                "clarify", "ABC-1", "ask", "--blocking",
                "--context", context, "--options", "A / B",
            )
            self.assertEqual(code, 3, out)
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q2", "A usd",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting: clarify", state)
        self.assertIn("waiting_reason: Q1 ", state)
        self.assertNotIn("waiting_reason: Q2 ", state)

    def test_answering_a_different_question_leaves_the_wait_where_it_was(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("init", "ABC-1", "--unattended")
        self.assertEqual(code, 0, out)
        for context in ("which unit?", "which currency?"):
            code, out = r.h(
                "clarify", "ABC-1", "ask", "--blocking",
                "--context", context, "--options", "A / B",
            )
            self.assertEqual(code, 3, out)
        code, out = r.h(
            "clarify", "ABC-1", "ask", "--context", "rounding?",
            "--options", "A / B", "--assumed", "use A",
        )
        self.assertEqual(code, 0, out)
        parked = r.h("state", "ABC-1")[1]
        self.assertIn("waiting_reason: Q2 ", parked)
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q3", "use A",
            "--by", "owner", "--source", "session",
        )
        self.assertEqual(code, 0, out)
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting_reason: Q2 ", state)
        self.assertNotIn("waiting_reason: Q1 ", state)

    def test_a_line_break_is_refused_as_one_line_not_as_a_missing_argument(self):
        r = self.r
        before = (r.run_dir / "clarify.md").read_text()
        code, out = r.h(
            "clarify", "ABC-1", "answer", "Q1", "B dollars\nper the owner",
            "--by", "owner", "--source", "jira",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("one line", out)
        self.assertIn("join line breaks with spaces", out)
        self.assertNotIn('needs <Qn>', out)
        self.assertEqual((r.run_dir / "clarify.md").read_text(), before)

    def test_the_build_skill_says_to_use_the_command_never_a_hand_edit(self):
        skill = (PLUGIN / "skills" / "build" / "SKILL.md").read_text()
        questions = skill.split("5. **Questions.**", 1)[1].split("6. **Build**", 1)[0]
        self.assertIn(
            'harness clarify <T> answer <Qn> "<text>" --by owner --source session|jira|telegram',
            questions,
        )
        self.assertRegex(questions, r"(?i)never .{0,80}hand")
        self.assertIn("join line breaks with spaces", questions)


if __name__ == "__main__":
    unittest.main()
