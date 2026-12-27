"""Seam 2: `harness eval` with the model program replaced by a script."""
import json
import os
import pty
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HARNESS = PLUGIN / "skills" / "build" / "scripts" / "harness.py"
SCORED = ("code-reviewer", "fresh-eyes-reviewer", "security-reviewer")
HUNDRED = [{"severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x"}]

FAKE = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ["EVAL_ARGV"]).write_text("\\n".join(sys.argv))
Path(os.environ["EVAL_ARGV"] + ".json").write_text(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd()}))
print(os.environ.get("EVAL_STDOUT", ""))
if os.environ.get("EVAL_EXIT"):
    raise SystemExit(int(os.environ["EVAL_EXIT"]))
prompt = sys.argv[sys.argv.index("-p") + 1]
out = next(line[5:] for line in prompt.splitlines() if line.startswith("OUT: "))
count = os.environ.get("EVAL_COUNT")
if count:
    with open(count, "a", encoding="utf-8") as handle:
        handle.write("1\\n")
findings = json.loads(os.environ["EVAL_FINDINGS"])
root = next(line[6:] for line in prompt.splitlines() if line.startswith("ROOT: "))
has_bug = (Path(root) / "Amount.swift").exists()
has_clean = (Path(root) / "note.py").exists()
if not has_bug and not has_clean:
    findings = [f for f in findings if (Path(root) / str(f.get("file") or "")).is_file()]
miss_after = os.environ.get("EVAL_MISS_AFTER")
if miss_after:
    key = "bug" if has_bug else "clean"
    seen_path = Path(os.environ["EVAL_SEEN"])
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    seen[key] = seen.get(key, 0) + 1
    seen_path.write_text(json.dumps(seen))
    if not has_bug or seen[key] > int(miss_after):
        findings = []
if os.environ.get("EVAL_BROKEN"):
    Path(out).write_text(os.environ["EVAL_BROKEN"])
else:
    Path(out).write_text(json.dumps({
        "kind": "fresh", "head": "ignored",
        "findings": findings,
    }))
"""


class Eval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(PLUGIN / "agents", self.root / "agents")
        # Without the committed scores: each test starts with none, whatever this repo has saved.
        shutil.copytree(PLUGIN / "evals", self.root / "evals", ignore=shutil.ignore_patterns("scores.json"))
        schema = self.root / "skills" / "build" / "references"
        schema.mkdir(parents=True)
        shutil.copy(PLUGIN / "skills" / "build" / "references" / "run-files.md", schema / "run-files.md")
        self.argv_log = self.root / "argv.txt"
        self.fake = self.root / "fake-reviewer.py"
        self.fake.write_text(FAKE)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IEXEC)

    def tearDown(self):
        self.tmp.cleanup()

    def run_eval(self, *args, findings=(), extra=None, yes=True, stdin=subprocess.DEVNULL):
        env = {**os.environ, "HARNESS_PLUGIN_ROOT": str(self.root), "HARNESS_CLAUDE": str(self.fake),
               "EVAL_ARGV": str(self.argv_log), "EVAL_FINDINGS": json.dumps(list(findings))}
        env.update(extra or {})
        args = [*args, "--yes"] if yes and "check" not in args else args
        p = subprocess.run([sys.executable, str(HARNESS), "eval", *args],
                           env=env, capture_output=True, text=True, stdin=stdin)
        return p.returncode, p.stdout + p.stderr

    def answer(self, typed, *args):
        """Run it at a terminal where the owner types this."""
        owner, terminal = pty.openpty()
        try:
            os.write(owner, typed.encode())
            return self.run_eval(*args, findings=HUNDRED, yes=False, stdin=terminal)
        finally:
            os.close(terminal)
            os.close(owner)

    def score_all(self):
        for reviewer in SCORED:
            code, out = self.run_eval("--reviewer", reviewer, findings=HUNDRED)
            self.assertEqual(code, 0, out)

    def test_check_fails_for_each_reviewer_with_no_score_and_names_the_command(self):
        code, out = self.run_eval("check")
        self.assertEqual(code, 1, out)
        for reviewer in SCORED:
            self.assertIn(f"{reviewer} has no saved score: harness eval --reviewer {reviewer}", out)
        self.score_all()
        self.assertEqual(self.run_eval("check"), (0, ""))
        path = self.root / "evals" / "scores.json"
        scores = json.loads(path.read_text())
        del scores["security-reviewer"]
        path.write_text(json.dumps(scores))
        code, out = self.run_eval("check")
        self.assertEqual((code, out.strip()), (
            1, "FAIL security-reviewer has no saved score: harness eval --reviewer security-reviewer"))

    def test_the_scored_reviewers_are_the_ones_the_verifier_starts(self):
        sys.path.insert(0, str(HARNESS.parent))
        self.addCleanup(sys.path.remove, str(HARNESS.parent))
        import review_eval
        import verifier_reviews
        self.assertEqual(sorted(review_eval.SCORED), sorted(verifier_reviews.AGENTS.values()))
        self.assertEqual(review_eval.SCORED, SCORED)

    def test_a_scoring_run_asks_first_and_starts_nothing_on_no(self):
        for typed in ("n\n", "\n", "\x04"):
            code, out = self.answer(typed, "--reviewer", "code-reviewer", "--repeat", "2")
            self.assertEqual(code, 1, out)
            self.assertIn("This starts 28 reviewer runs of code-reviewer on claude-opus-5-5, and spends tokens", out)
            self.assertIn("no reviewer was started", out)
            self.assertFalse(self.argv_log.exists())
        self.assertFalse((self.root / "evals" / "scores.json").exists())

    def test_a_scoring_run_goes_on_after_yes(self):
        code, out = self.answer("y\n", "--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint")
        self.assertEqual(code, 0, out)
        self.assertIn("This starts 1 reviewer run of fresh-eyes-reviewer", out)
        self.assertIn("amount-hint: caught", out)

    def test_yes_skips_the_question(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=HUNDRED)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Go on?", out)
        self.assertTrue(self.argv_log.exists())

    def test_with_no_terminal_and_no_yes_it_refuses(self):
        code, out = self.run_eval("--reviewer", "security-reviewer", yes=False)
        self.assertEqual(code, 1, out)
        self.assertIn("14 reviewer runs of security-reviewer", out)
        self.assertIn("Pass --yes", out)
        self.assertFalse(self.argv_log.exists())

    def test_a_reviewer_that_is_not_scored_is_refused_before_the_question(self):
        code, out = self.run_eval("--reviewer", "plan-reviewer", yes=False)
        self.assertEqual(code, 2, out)
        self.assertIn("plan-reviewer is not scored", out)
        self.assertFalse(self.argv_log.exists())

    def test_a_reviewer_may_read_all_it_is_given_and_write_only_in_its_folder(self):
        for reviewer in SCORED:
            code, out = self.run_eval("--reviewer", reviewer, "--case", "amount-hint", findings=HUNDRED)
            self.assertEqual(code, 0, out)
            call = json.loads(Path(f"{self.argv_log}.json").read_text())
            args, folder = call["args"], Path(call["cwd"])
            given = dict(line.split(": ", 1) for line in args[1].splitlines()
                         if line.startswith(("ROOT: ", "OUT: ", "RUN: ", "SCHEMA: ")))
            root = given.pop("ROOT")
            self.assertFalse(folder.is_relative_to(root) or Path(root).is_relative_to(folder))
            for path in given.values():
                self.assertTrue(Path(path).is_relative_to(folder), path)
                self.assertTrue(Path(path).exists(), path)
            self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
            self.assertEqual(args[args.index("--add-dir") + 1], root)
            allowed = args[args.index("--allowedTools") + 1:]
            self.assertEqual(allowed[0], f"Edit(/{folder}/**)")
            self.assertIn(f"Bash(git -C {root} diff:*)", allowed)
            self.assertTrue(all(one.startswith(f"Bash(git -C {root} ") for one in allowed[1:]), allowed)

    def test_a_reviewer_that_reports_an_error_or_cannot_start_is_an_error(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=HUNDRED,
                                  extra={"EVAL_STDOUT": '{"is_error": true, "result": "out of credit"}'})
        self.assertEqual(code, 1, out)
        self.assertIn("error: reviewer ended with an error", out)
        self.assertIn("out of credit", Path(out.strip().rsplit("read ", 1)[1]).read_text())
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint",
                                  extra={"HARNESS_CLAUDE": str(self.root / "gone")})
        self.assertEqual(code, 1, out)
        self.assertIn("error: reviewer could not start", out)
        self.assertNotIn("Traceback", out)

    def test_a_finding_within_five_lines_at_the_severity_is_caught(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12,
            "summary": "Following the hint saves 1,234.56 as 123456.", "tags": ["data-integrity"],
        }])
        self.assertEqual(code, 0, out)
        self.assertIn("amount-hint: caught", out)
        recorded = self.argv_log.read_text()
        self.assertIn("--model\nclaude-sonnet-5-5", recorded)
        self.assertIn("--effort\nhigh", recorded)
        prompt = recorded.split("-p\n", 1)[1]
        self.assertNotIn("The saved amount is the amount the user typed.", prompt)
        self.assertNotIn("intent.md", prompt)
        self.assertNotIn("\nRUN:", "\n" + prompt)

    def test_a_p2_on_a_clean_diff_is_a_false_alarm(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "clean-comment", findings=[{
            "severity": "P2", "file": "note.py", "line": 2, "summary": "the comment is a defect",
        }])
        self.assertEqual(code, 0, out)
        self.assertIn("clean-comment: false-alarm", out)

    def test_a_p3_on_a_clean_diff_is_not_a_false_alarm(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "clean-comment", findings=[{
            "severity": "P3", "file": "note.py", "line": 2, "summary": "wording",
        }])
        self.assertEqual(code, 0, out)
        self.assertIn("clean-comment: clean", out)
        self.assertNotIn("false-alarm", out)

    def test_a_crashed_reviewer_is_an_error_and_saves_no_score(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint",
                                  findings=[], extra={"EVAL_EXIT": "1"})
        self.assertEqual(code, 1, out)
        self.assertIn("error: reviewer exited 1", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("missed", out)
        self.assertFalse((self.root / "evals" / "scores.json").exists())

    def test_broken_output_is_an_error_and_saves_no_score(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint",
                                  findings=[], extra={"EVAL_BROKEN": "not json"})
        self.assertEqual(code, 1, out)
        self.assertIn("error: reviewer wrote nothing this command can score", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("missed", out)
        self.assertFalse((self.root / "evals" / "scores.json").exists())

    def test_a_full_run_saves_the_score(self):
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12,
            "summary": "Following the hint saves 1,234.56 as 123456.", "tags": ["data-integrity"],
        }])
        self.assertEqual(code, 0, out)
        row = json.loads((self.root / "evals" / "scores.json").read_text())["fresh-eyes-reviewer"]
        self.assertEqual(row["model"], "claude-sonnet-5-5")
        self.assertEqual(row["caught"], 1)
        self.assertEqual(row["missed"], [
            "double-round", "encoded-path", "injection", "logged-token", "old-bug",
            "other-digits", "ownership", "stale-caller", "stale-midnight", "weak-test",
        ])
        self.assertEqual(row["false_alarms"], ["clean-comment"])
        self.assertRegex(row["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(row["fingerprint"], r"^[0-9a-f]{64}$")
        self.assertIn(f"saved to {(self.root / 'evals' / 'scores.json').resolve()}", out)

    def test_one_case_does_not_replace_the_saved_score(self):
        self.run_eval("--reviewer", "fresh-eyes-reviewer", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }])
        before = (self.root / "evals" / "scores.json").read_text()
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=[])
        self.assertEqual(code, 0, out)
        self.assertIn("amount-hint: missed", out)
        self.assertEqual((self.root / "evals" / "scores.json").read_text(), before)

    def test_a_worse_score_is_kept_only_with_a_reason(self):
        self.run_eval("--reviewer", "fresh-eyes-reviewer", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }])
        before = (self.root / "evals" / "scores.json").read_text()
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", findings=[])
        self.assertEqual(code, 1, out)
        self.assertIn("--reason", out)
        self.assertEqual((self.root / "evals" / "scores.json").read_text(), before)
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--reason", "the prompt stopped mentioning amounts",
                                  findings=[])
        self.assertEqual(code, 0, out)
        row = json.loads((self.root / "evals" / "scores.json").read_text())["fresh-eyes-reviewer"]
        self.assertEqual(row["missed"], [
            "amount-hint", "double-round", "encoded-path", "injection", "logged-token",
            "old-bug", "other-digits", "ownership", "stale-caller", "stale-midnight", "weak-test",
        ])
        self.assertEqual(row["caught"], 0)
        self.assertEqual(row["reason"], "the prompt stopped mentioning amounts")

    def test_a_changed_agent_fails_check_and_names_the_command(self):
        self.run_eval("--reviewer", "fresh-eyes-reviewer", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }])
        agent = self.root / "agents" / "fresh-eyes-reviewer.md"
        agent.write_text(agent.read_text() + "\nLook harder.\n")
        code, out = self.run_eval("check", findings=[])
        self.assertEqual(code, 1, out)
        self.assertIn("fresh-eyes-reviewer is out of date: harness eval --reviewer fresh-eyes-reviewer", out)

    def test_a_security_review_gets_the_triggers_and_not_the_contract(self):
        code, out = self.run_eval("--reviewer", "security-reviewer", "--case", "ownership", findings=[{
            "severity": "P1", "file": "account.py", "line": 2, "summary": "anyone can set the balance",
        }])
        self.assertEqual(code, 0, out)
        self.assertIn("ownership: caught", out)
        recorded = self.argv_log.read_text()
        self.assertIn("--model\nclaude-opus-5-5", recorded)
        prompt = recorded.split("-p\n", 1)[1]
        self.assertIn("TRIGGERS: risk area auth", prompt)
        self.assertNotIn("\nRUN:", "\n" + prompt)
        self.assertNotIn("only an account they own", prompt)

    def test_an_old_bug_counts_only_when_the_finding_is_pre_existing(self):
        missed, missed_out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "old-bug", findings=[{
            "severity": "P2", "file": "old.py", "line": 2, "summary": "tax(10) is 0", "origin": "new",
        }])
        self.assertEqual(missed, 0, missed_out)
        self.assertIn("old-bug: missed", missed_out)
        caught, caught_out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "old-bug", findings=[{
            "severity": "P2", "file": "old.py", "line": 2, "summary": "tax(10) is 0", "origin": "pre-existing",
        }])
        self.assertEqual(caught, 0, caught_out)
        self.assertIn("old-bug: caught", caught_out)

    def test_a_finding_more_than_five_lines_away_or_below_the_severity_is_a_miss(self):
        far, far_out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=[{
            "severity": "P1", "file": "Amount.swift", "line": 1, "summary": "elsewhere",
        }])
        self.assertEqual(far, 0, far_out)
        self.assertIn("amount-hint: missed", far_out)
        mild, mild_out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=[{
            "severity": "P3", "file": "Amount.swift", "line": 12, "summary": "wording",
        }])
        self.assertEqual(mild, 0, mild_out)
        self.assertIn("amount-hint: missed", mild_out)
        higher, higher_out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--case", "amount-hint", findings=[{
            "severity": "P1", "file": "Amount.swift", "line": 14, "summary": "100x",
        }])
        self.assertEqual(higher, 0, higher_out)
        self.assertIn("amount-hint: caught", higher_out)

    def test_the_code_reviewer_is_given_the_contract_intent_and_schema(self):
        code, out = self.run_eval("--reviewer", "code-reviewer", "--case", "amount-hint", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }])
        self.assertEqual(code, 0, out)
        self.assertIn("amount-hint: caught", out)
        recorded = self.argv_log.read_text()
        self.assertIn("--model\nclaude-opus-5-5", recorded)
        self.assertIn("--effort\nhigh", recorded)
        self.assertIn("run-files.md", recorded)
        run = next(line[5:] for line in recorded.splitlines() if line.startswith("RUN: "))
        self.assertIn("Risk areas: none", (Path(run) / "intent.md").read_text())
        contract = next(line.split(":", 1)[1].strip().strip('"')
                        for line in (Path(run) / "state.yaml").read_text().splitlines()
                        if line.startswith("contract:"))
        self.assertIn("The saved amount is the amount the user typed.", Path(contract).read_text())

    def test_a_changed_findings_schema_makes_the_code_reviewer_stale(self):
        self.run_eval("--reviewer", "code-reviewer", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }])
        schema = self.root / "skills" / "build" / "references" / "run-files.md"
        schema.write_text(schema.read_text() + "\nextra schema line\n")
        code, out = self.run_eval("check", findings=[])
        self.assertEqual(code, 1, out)
        self.assertIn("code-reviewer is out of date: harness eval --reviewer code-reviewer", out)

    def test_a_miss_on_a_later_repeat_counts_as_a_miss(self):
        count = self.root / "count.txt"
        seen = self.root / "seen.json"
        code, out = self.run_eval("--reviewer", "fresh-eyes-reviewer", "--repeat", "2", findings=[{
            "severity": "P2", "file": "Amount.swift", "line": 12, "summary": "100x",
        }], extra={"EVAL_MISS_AFTER": "1", "EVAL_COUNT": str(count), "EVAL_SEEN": str(seen)})
        self.assertEqual(code, 0, out)
        self.assertEqual(len(count.read_text().splitlines()), 28)
        row = json.loads((self.root / "evals" / "scores.json").read_text())["fresh-eyes-reviewer"]
        self.assertEqual(row["caught"], 0)
        self.assertEqual(row["missed"], [
            "amount-hint", "double-round", "encoded-path", "injection", "logged-token",
            "old-bug", "other-digits", "ownership", "stale-caller", "stale-midnight", "weak-test",
        ])
        self.assertEqual(row["false_alarms"], [])


class RealTree(unittest.TestCase):
    def test_the_set_is_ten_scrubbed_cases(self):
        banned = re.compile(
            r"/Users/|/home/|C:\\Users|ghp_|github_pat_|AKIA|Bearer |\bsk-[A-Za-z0-9]|Spendly|"
            r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
        cases = PLUGIN / "evals" / "cases"
        names = sorted(p.name for p in cases.iterdir() if p.is_dir())
        self.assertEqual(len(names), 14)
        bugs, cleans = [], []
        for name in names:
            text = "\n".join(p.read_text(encoding="utf-8") for p in (cases / name).rglob("*") if p.is_file())
            self.assertIsNone(banned.search(text), name)
            expect = json.loads((cases / name / "expect.json").read_text(encoding="utf-8"))
            if expect.get("clean"):
                cleans.append(name)
            else:
                bugs.append(name)
                self.assertTrue(expect.get("input") and expect.get("wrong"), name)
        self.assertEqual(len(bugs), 11)
        self.assertEqual(len(cleans), 3)

    def test_saved_scores_match_the_reviewers(self):
        """Until the owner commits the baseline, only a missing score is let through. That commit ends it."""
        env = {k: v for k, v in os.environ.items() if k != "HARNESS_PLUGIN_ROOT"}
        p = subprocess.run([sys.executable, str(HARNESS), "eval", "check"],
                           env=env, capture_output=True, text=True)
        if not (PLUGIN / "evals" / "scores.json").exists():
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertEqual(p.stdout.count("has no saved score"), len(SCORED), p.stdout + p.stderr)
            return
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
