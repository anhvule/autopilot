import json
import re
import unittest

from support import CONTRACT, PLUGIN, Repo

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
Nothing needs you. Good to ship.

## Decided for you
- Kept the greeting lowercase.
"""


class LifecycleBase(unittest.TestCase):
    """Helpers only: a started run and a full delivery."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def start(self):
        code, out = self.r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.r.write("greet.py", 'def greet():\n    return "hi"\n')
        self.r.write("README.md", "demo\nSee greet.\n")
        return self.r.commit("greet.py", "README.md")

    def deliver(self, head):
        r = self.r
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:2")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(HANDOFF)



class Lifecycle(LifecycleBase):
    def test_full_quick_run_reaches_done_and_cleans_up(self):
        r = self.r
        head = self.start()
        self.assertIn("LANE quick", r.h("lane", "ABC-1")[1])
        self.assertEqual(r.h("done", "ABC-1")[0], 1)
        self.deliver(head)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("status: delivered", r.h("state", "ABC-1")[1])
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
        (r.run_dir / "intent.md").write_text(INTENT)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.write("README.md", "demo\nSee greet.\n")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.sh("git", "-C", str(r.root), "diff", "--cached", "--name-only"), "")
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:2")[0], 0)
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

    def test_open_p2_blocks_until_resolved_and_lesson_floor_raises_p3(self):
        r = self.r
        head = self.start()
        f = [{"severity": "P2", "file": "greet.py", "line": 1, "summary": "x"},
             {"severity": "P3", "file": "greet.py", "line": 2, "summary": "y", "check": "RC-1"}]
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, f))
        self.assertIn("LESSON FLOOR raised to P2: R1-F2", out)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 1)
        r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "fixed")
        self.assertEqual(r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected")[0], 2)
        r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected", "--note", "intended")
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
        r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "README.md:2")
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
        r.h("state", "ABC-1", "--set", "status=delivered", "pr=https://x/1")
        s = json.loads(r.h("state", "ABC-1", "--json")[1])
        self.assertEqual((s["done"], s["pr"]), (True, "https://x/1"))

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
"""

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
            r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "README.md:2")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        decided = ["- Kept the greeting lowercase.", *(f"- {line}" for line in handoff_lines)]
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you. Good to ship.\n\n## Decided for you\n"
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
            f"## Acceptance\n{items}\n{extra}\n## Open\nnone\n")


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
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you. Good to ship.\n\n"
            "## Decided for you\n- A2 stays not verified until a phone is around.\n")
        code, out = r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("WAIVED", out)
        self.assertIn("A2", out)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you. Good to ship.\n\n"
            '## Decided for you\n- A2 WAIVED: owner said "no phone this week".\n')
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
                             "--note", "README.md:2")[0], 0)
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
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you. Good to ship.\n\n"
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


if __name__ == "__main__":
    unittest.main()
