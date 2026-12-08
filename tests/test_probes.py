"""Incident investigation 05: Probes with redaction and a budget."""
import json
import shlex
import sys
import unittest

from test_investigate import CONTRACT, DIAGNOSIS, HANDOFF, INTENT, PR_BODY, Investigation

# A fake probe: it "holds its own key" and carelessly echoes it, plus other secret-shaped values.
# Key-shaped fakes are assembled here, so secret scanners do not read this file as holding keys.
STRIPE = "sk_live_" + "0123456789abcdef"
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
GITHUB = "ghp_" + "0123456789abcdefghijABCDEFGHIJ"
PEM = "MIIEvQIBADANBgkq" + "hkiG9w0BAQEFAASCBKcwggSj"
FAKE = """\
import sys

print("2026-12-01T10:00:00Z ERROR greet returned HI for request " + sys.argv[1])
print("Authorization: Bearer abc123tokenvalue")
print("api_key=<STRIPE>")
print('{"password": "hunter2hunter2", "user": "u1"}')
print("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlc2ln")
print("db postgres://app:pa55w0rdpa55@db.internal:5432/prod")
print("aws <AWS> gh <GITHUB>")
print("env key plainenvsecretvalue file key filesecretvalue99")
print("-----BEGIN PRIVATE KEY-----")
print("<PEM>")
print("-----END PRIVATE KEY-----")
print("warn: token=stderrtoken12345", file=sys.stderr)
"""
for _name, _value in (("STRIPE", STRIPE), ("AWS", AWS), ("GITHUB", GITHUB), ("PEM", PEM)):
    FAKE = FAKE.replace(f"<{_name}>", _value)
SECRETS = ("abc123tokenvalue", STRIPE, "hunter2hunter2", "c2lnbmF0dXJlc2ln",
           "pa55w0rdpa55", AWS, GITHUB, "plainenvsecretvalue",
           "filesecretvalue99", PEM, "stderrtoken12345")
RAW_LINE = "2026-12-01T10:00:00Z ERROR greet returned HI for request"


class Probed(Investigation):
    def configure(self, probes=None, investigate=""):
        script = self.r.main.parent / "fake_probe.py"
        script.write_text(FAKE)
        command = probes or f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} {{query}}"
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write(f"\n[probes]\nlogs = {json.dumps(command)}\n")
            if investigate:
                f.write(f"\n[investigate]\n{investigate}\n")
        self.r.env["PROBE_API_KEY"] = "plainenvsecretvalue"
        (self.r.main / ".env").write_text("LOGS_KEY=filesecretvalue99\n")

    def probe(self, query="status 500", name="logs"):
        return self.r.h("probe", "ABC-1", name, query)

    def evidence(self):
        return sorted((self.r.run_dir / "evidence").glob("*-logs.txt"))

    def journal(self):
        return (self.r.run_dir / "journal.md").read_text()


class Calls(Probed):
    def test_output_is_saved_scrubbed_journaled_and_counted(self):
        self.configure()
        self.start()
        code, out = self.probe()
        self.assertEqual(code, 0, out)
        self.assertIn("evidence/1-logs.txt", out)
        saved = self.evidence()[0].read_text()
        self.assertIn(f"{RAW_LINE} status 500", saved)
        self.assertIn("***", saved)
        for secret in SECRETS:
            self.assertNotIn(secret, out)
            for path in self.r.run_dir.rglob("*"):
                if path.is_file():
                    self.assertNotIn(secret, path.read_text(errors="replace"), path)
        self.assertIn("probe logs", self.journal())
        self.assertEqual(self.state("probe_calls"), "1")
        self.assertGreater(int(self.state("probe_tokens")), 0)
        self.assertEqual(self.probe()[0], 0)
        self.assertEqual([p.name for p in self.evidence()], ["1-logs.txt", "2-logs.txt"])

    def test_a_secret_in_the_query_is_not_journaled(self):
        self.configure()
        self.start()
        self.assertEqual(self.probe("token=querysecret12345")[0], 0)
        self.assertNotIn("querysecret12345", self.journal() + self.evidence()[0].read_text())

    def test_the_query_is_one_argument_never_shell(self):
        self.configure()
        self.start()
        marker = self.r.main / "pwned"
        self.assertEqual(self.probe(f"x; touch {marker}")[0], 0)
        self.assertFalse(marker.exists())

    def test_a_failing_probe_still_counts(self):
        self.configure(probes="python3 -c 'raise SystemExit(4)' {query}")
        self.start()
        code, out = self.probe()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.state("probe_calls"), "1")

    def test_usage_errors(self):
        self.configure()
        self.start()
        for args, words in ((("status", "nope"), "unknown probe `nope`"),
                            (("-K /etc/passwd", "logs"), "start with `-`")):
            code, out = self.probe(*args)
            self.assertEqual(code, 2, out)
            self.assertIn(words, out)
        self.assertEqual(self.evidence(), [])

    def test_a_command_without_a_query_slot_is_refused(self):
        self.configure(probes="echo hello")
        self.start()
        code, out = self.probe()
        self.assertEqual(code, 2, out)
        self.assertIn("{query}", out)

    def test_only_in_phase_zero(self):
        self.configure()
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        code, out = self.probe()
        self.assertEqual(code, 1, out)
        self.assertIn("phase 0", out)


class Scrubbing(Probed):
    def test_an_author_is_not_a_secret(self):
        self.configure(probes="echo author=Ada-Lovelace {query}")
        self.start()
        self.assertEqual(self.probe()[0], 0)
        self.assertIn("author=Ada-Lovelace", self.evidence()[0].read_text())

    def test_a_secret_file_the_worktree_copies_is_blanked(self):
        self.configure(probes="echo saw nestedsecretvalue {query}")
        (self.r.main / "api").mkdir()
        (self.r.main / "api" / ".dev.vars").write_text("K=nestedsecretvalue\n")
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('\n[worktree]\ncopy = ["api/.dev.vars"]\n')
        self.start()
        self.assertEqual(self.probe()[0], 0)
        self.assertNotIn("nestedsecretvalue", self.evidence()[0].read_text())

    def test_a_probe_name_is_a_plain_word(self):
        self.configure()
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('"../out" = "echo {query}"\n')
        self.start()
        code, out = self.probe(name="../out")
        self.assertEqual(code, 2, out)


class Cap(Probed):
    def test_the_call_over_the_cap_ends_phase_zero_as_cannot_reproduce(self):
        self.configure(investigate="max_probes = 2")
        self.start()
        self.diagnose()
        self.assertEqual(self.probe()[0], 0)
        code, out = self.probe()
        self.assertEqual(code, 0, out)
        self.assertIn("last probe", out)
        code, out = self.probe()
        self.assertEqual(code, 3, out)
        self.assertIn("probe cap", out)
        self.assertIn("tell the owner", out.lower())
        self.assertEqual(len(self.evidence()), 2)
        text = (self.r.run_dir / "diagnosis.md").read_text()
        self.assertIn("Verdict: cannot-reproduce", text)
        self.assertNotIn("Verdict: fix", text)
        self.assertIn("greet() returns upper case", text)  # the Diagnosis so far
        self.assertIn("## Probe cap", text)
        self.assertIn("probe cap", self.journal())
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("probe cap", out)

    def test_a_cap_with_no_diagnosis_yet_writes_one_that_checks(self):
        self.configure(investigate="max_probes = 1")
        self.start()
        self.probe()
        self.assertEqual(self.probe()[0], 3)
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("cannot-reproduce", out)

    def test_the_verdict_cannot_be_changed_back_until_a_redirect(self):
        self.configure(investigate="max_probes = 1")
        self.start()
        self.probe()
        self.probe()
        self.diagnose()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("probe cap", out)
        self.assertEqual(self.owner("redirect", "look at the quote service")[0], 0)
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.probe()[0], 0)
        self.assertEqual([p.name for p in self.evidence()], ["1-logs.txt", "2-logs.txt"])

    def test_the_token_budget_truncates_and_caps(self):
        self.configure(investigate="token_budget = 10")
        self.start()
        code, out = self.probe()
        self.assertEqual(code, 0, out)
        self.assertIn("truncated", self.evidence()[0].read_text())
        code, out = self.probe()
        self.assertEqual(code, 3, out)
        self.assertIn("token", out)

    def test_defaults(self):
        self.configure()
        self.start()
        out = self.probe()[1]
        self.assertIn("1/15 probes", out)
        self.assertIn("/150000 tokens", out)

    def test_the_handoff_says_the_cap_was_hit(self):
        self.configure(investigate="max_probes = 1")
        self.start()
        self.probe()
        self.probe()
        self.cold_read()
        self.assertEqual(self.owner("stop", "enough")[0], 0)
        handoff = HANDOFF + "\n## Evidence so far\n- The logs show an upper-case greeting.\n"
        (self.r.run_dir / "handoff.md").write_text(handoff)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("probe cap", out)
        (self.r.run_dir / "handoff.md").write_text(handoff + "- The probe cap was hit.\n")
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)


class NoRawOutput(Probed):
    def test_pr_body_and_handoff_may_not_paste_probe_output(self):
        self.configure()
        self.to_gate()
        self.probe()
        self.assertEqual(self.owner("go")[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        body = self.r.run_dir / "pr-body.md"
        body.write_text(PR_BODY + f"\n> {RAW_LINE} status 500\n")
        code, out = self.r.h("pr", "ABC-1", "--title", "ABC-1: x", "--body-file", str(body))
        self.assertEqual(code, 1, out)
        self.assertIn("raw probe output", out)
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + f"- Saw: {RAW_LINE} status 500\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("raw probe output", out)
        long = "{" + ", ".join(f'"row{i}": "greeting HI"' for i in range(12)) + "}"
        (self.r.run_dir / "evidence" / "9-logs.txt").write_text(f"# harness probe logs\n{long}\n")
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + f"- Saw {long[10:150]}\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + "- The logs probe shows HI (evidence/1-logs.txt).\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 0, out)


class Guard(Probed):
    def refused(self, command, tool="Bash"):
        inp = {"command": command} if tool == "Bash" else command
        code, err = self.r.guard(tool, inp)
        return code == 2 and "phase 0" in err

    def test_raw_production_calls_are_refused_in_phase_zero(self):
        self.configure(probes="./scripts/logs.sh {query}")
        self.start()
        for command in ("curl https://api.example.com/errors",
                        "echo x && wget -qO- https://example.com",
                        "X=$(curl -s https://example.com)",
                        "timeout 5 curl example.com",
                        "bash -c 'curl https://example.com'",
                        "env FOO=1 ssh deploy@prod tail /var/log/app",
                        "psql postgres://prod/db -c 'select 1'",
                        "kubectl logs deploy/api",
                        "aws logs tail /app",
                        "curl http://localhost:8800 https://example.com",
                        "curl \"$URL\"",
                        "python3 -c 'import urllib.request as u; u.urlopen(\"https://example.com\")'",
                        "cat < /dev/tcp/example.com/80",
                        "curl http://localhost:8800 10.0.0.5:5432",
                        "wget -i urls.txt http://localhost:8800",
                        "python3 /x/harness.py api probe ABC-1 --base https://api.example.com GET /errors",
                        "./scripts/logs.sh 500",
                        "bash scripts/logs.sh 500"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command))
        for tool in ("mcp__sentry__get_issue", "mcp__plugin_x_datadog__query_logs",
                     "mcp__claude-in-chrome__navigate", "WebFetch"):
            with self.subTest(tool=tool):
                self.assertTrue(self.refused({}, tool=tool))

    def test_local_and_ordinary_commands_still_run(self):
        self.configure(probes="./scripts/logs.sh {query}")
        self.start()
        for command in ("curl -s http://localhost:8800/health",
                        "curl -s -o /dev/null http://127.0.0.1:8800/",
                        "git fetch origin",
                        "curl -i http://localhost:8800/health",
                        "curl -o out.json http://localhost:8800/",
                        "grep -rn 'curl https' .",
                        "cat scripts/logs.sh",
                        "python3 -c 'print(1)'",
                        "python3 /x/harness.py probe ABC-1 logs 'curl 500'"):
            with self.subTest(command=command):
                self.assertEqual(self.r.guard("Bash", {"command": command})[0], 0)

    def test_the_guard_lifts_after_go(self):
        self.configure()
        self.to_gate()
        self.assertTrue(self.refused("curl https://example.com"))
        self.assertEqual(self.owner("go")[0], 0)
        self.assertEqual(self.r.guard("Bash", {"command": "curl https://example.com"})[0], 0)

    def test_a_run_that_is_not_investigating_is_not_affected(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.assertEqual(self.r.guard("Bash", {"command": "curl https://example.com"})[0], 0)


if __name__ == "__main__":
    unittest.main()
