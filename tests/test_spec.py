import http.server
import json
import threading
import unittest

from support import PLUGIN
from test_hub import HubCase

CHK1 = """# CHK-1 — Fee line on the quote screen
Repo: app · Size: S
Depends on: none · Flag: none · Merge: manual

## Goal
Users see the network fee before they confirm.

## Acceptance
1. The quote screen shows the fee in dollars
2. A quote error shows its error code

## Backend reality
| Needs | Served by | Status | Source |
|---|---|---|---|
| fee | api · GET /v1/quote | HAVE | api:src/quote.ts:10@abc1234 |

## Verify
| Item | Method |
|---|---|
| 1 | unit |
| 2 | unit |

## Decisions applied
- Fee in dollars → DECISIONS #1

## Touches
`App/Quote/QuoteView.swift`

## Out of scope
Editing the fee.

## Open
none

## Repo reality
| Assumes | Where |
| --- | --- |
| Greeting | README.md:1 |
"""

CHK2 = CHK1.replace("CHK-1 — Fee line on the quote screen", "CHK-2 — Fee tooltip") \
    .replace("Depends on: none", "Depends on: CHK-1").replace("QuoteView.swift", "FeeTooltip.swift")

WAVES = "# Waves\n\n## W1 — foundation\n- CHK-1\n\n## W2 — slices\n- CHK-2\n"


class SpecCase(HubCase):
    def setUp(self):
        super().setUp()
        self.add_product()
        self.hb("new", "quote-fees", "--kind", "spec", "show the network fee on quotes")
        self.d = self.hub / "tasks" / "quote-fees"
        for rel, text in {"brief.md": "# brief\n", "findings/synthesis.md": "# synthesis\n",
                          "PRD.md": "# PRD\n\n## Goal\nShow fees.\n", "tickets/README.md": WAVES,
                          "tickets/CHK-1.md": CHK1, "tickets/CHK-2.md": CHK2}.items():
            (self.d / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.d / rel).write_text(text)
        self.hb("decision", "quote-fees", "Fees show in dollars", "--source", "owner 2026-11-03")
        for t in ("CHK-1", "CHK-2"):
            self.cold(t)

    def cold(self, t, report="0 questions\n"):
        p = self.d / "coldread" / f"{t}.md"
        p.parent.mkdir(exist_ok=True)
        p.write_text(report)
        return self.hb("coldread", "quote-fees", t, "--file", str(p))

    def check(self):
        return self.hb("spec-check", "quote-fees")

    def mutate(self, t, old, new, recold=True):
        p = self.d / "tickets" / f"{t}.md"
        text = p.read_text()
        self.assertIn(old, text)
        p.write_text(text.replace(old, new))
        if recold:
            self.cold(t)


class SpecCheck(SpecCase):
    def test_a_complete_spec_is_ready(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("stage: READY", self.hb("state", "quote-fees")[1])

    def test_contract_rules(self):
        cases = [
            ("| 2 | unit |\n", "", "2 acceptance items but 1 Verify rows"),
            ("1. The quote screen shows the fee in dollars", "1. The user can buy with one tap", None),
            ("| 1 | unit |", "| 1 | sim on iPhone 17 Pro |", "pins a simulator"),
            ("Users see the network fee", "Users (ask @alice) see the network fee", "names a person"),
            ("## Open\nnone", "## Open\nwhich copy?", "must say 'none'"),
            ("| HAVE |", "| MISSING |", "MISSING without"),
            ("DECISIONS #1", "DECISIONS #9", "DECISIONS #9, which does not exist"),
            ("Repo: app", "Repo: web", "not a registered build repo"),
        ]
        for old, new, expect in cases:
            with self.subTest(expect=expect or "value-moving sim"):
                original = (self.d / "tickets" / "CHK-1.md").read_text()
                self.mutate("CHK-1", old, new)
                if expect is None:  # value-moving item proven by sim
                    self.mutate("CHK-1", "| 1 | unit |", "| 1 | sim |")
                    expect = "moves value but is proven by sim"
                code, out = self.check()
                self.assertEqual(code, 1)
                self.assertIn(expect, out)
                (self.d / "tickets" / "CHK-1.md").write_text(original)
                self.cold("CHK-1")

    def test_waves_dependencies_and_touches(self):
        (self.d / "tickets" / "README.md").write_text("## W1\n- CHK-1\n- CHK-2\n")
        out = self.check()[1]
        self.assertIn("depends on CHK-1, which is not in an earlier wave", out)
        self.mutate("CHK-2", "FeeTooltip.swift", "QuoteView.swift")
        self.assertIn("both touch App/Quote/QuoteView.swift", self.check()[1])
        (self.d / "tickets" / "README.md").write_text("## W1\n- CHK-1\n")
        self.assertIn("CHK-2 is in no wave", self.check()[1])

    def test_cold_read_is_pinned_to_the_contract(self):
        self.mutate("CHK-1", "Editing the fee.", "Editing or hiding the fee.", recold=False)
        self.assertIn("changed after its cold read", self.check()[1])
        code, out = self.cold("CHK-1", "1. Which unit when the fee is zero?\n2. What copy on error?\n")
        self.assertEqual(code, 1)
        self.assertIn("cold read raised 2 question(s)", self.check()[1])

    def test_security_section_when_money_or_auth(self):
        self.mutate("CHK-1", "Users see the network fee", "Users see the payment fee")
        self.assertIn("needs a `## Security` section", self.check()[1])
        (self.d / "PRD.md").write_text("# PRD\n\n## Security\nFees are read-only; no keys.\n")
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_auto_merge_tickets_carry_the_reviewer_safety(self):
        self.mutate("CHK-2", "Merge: manual", "Merge: auto")
        out = self.check()[1]
        for expect in ("default off", "Prod safety (flag off)", "mock-only"):
            self.assertIn(expect, out)
        self.mutate("CHK-2", "Flag: none", "Flag: fee-tooltip, default off")
        self.mutate("CHK-2", "2. A quote error shows its error code", "2. A quote error shows its error code\n"
                    "3. Prod safety (flag off): nothing renders")
        self.mutate("CHK-2", "| 2 | unit |", "| 2 | unit |\n| 3 | unit |")
        self.mutate("CHK-2", "## Out of scope", "mock-only — real proof owed by CHK-1\n\n## Out of scope")
        code, out = self.check()
        self.assertEqual(code, 0, out)


class Questions(SpecCase):
    def test_one_batch_answers_become_decisions(self):
        self.hb("question", "add", "quote-fees", "--title", "Zero fee", "--context", "fee can be 0",
                "--options", "A hide / B show $0.00", "--recommend", "B, matches web")
        self.assertIn("still OPEN", self.check()[1])
        batch = self.hb("question", "list", "quote-fees")[1]
        self.assertIn("1. **Zero fee** (P1)", batch)
        self.assertEqual(self.hb("question", "answer", "quote-fees", "P1", "--answer", "B")[0], 1)
        self.hb("question", "answer", "quote-fees", "P1", "--answer", "B", "--source", "owner 2026-11-03")
        self.assertIn("Zero fee: B", (self.d / "DECISIONS.md").read_text())
        self.assertEqual(self.check()[0], 0)

    def test_unattended_defaults_are_written_to_the_brief(self):
        self.hb("question", "add", "quote-fees", "--title", "Zero fee", "--context", "c", "--options", "A / B",
                "--recommend", "B")
        self.hb("question", "default", "quote-fees", "P1")
        self.assertIn("Assumed P1 Zero fee: B", (self.d / "brief.md").read_text())
        self.assertEqual(self.check()[0], 0)


class Handoff(SpecCase):
    def test_ticket_link_renames_everywhere_and_keeps_a_valid_cold_read(self):
        code, out = self.hb("ticket", "link", "quote-fees", "CHK-1", "APP-301")
        self.assertEqual(code, 0, out)
        self.assertIn("Depends on: APP-301", (self.d / "tickets" / "CHK-2.md").read_text())
        self.assertIn("- APP-301", (self.d / "tickets" / "README.md").read_text())
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_kickoffs_in_wave_order_and_build_reads_the_hub_contract(self):
        out = self.hb("kickoffs", "quote-fees")[1].splitlines()
        self.assertTrue(out[0].startswith("W1 app"))
        self.assertIn('/harness:build CHK-1 --hub quote-fees — title this session "CHK-1 · fee line on the quote"', out[0])
        code, out = self.product.h("init", "CHK-1", "--hub", "quote-fees")
        self.assertEqual(code, 0, out)
        self.assertIn(f"CONTRACT={self.d / 'tickets' / 'CHK-1.md'}", out)


class Evidence(SpecCase):
    def test_figma_shards_are_deterministic(self):
        xml = ('<document><canvas name="Checkout"><section id="1:1" name="Quote">'
               + "".join(f'<frame id="2:{i}" name="Quote {i}"/>' for i in range(10))
               + '</section><frame id="3:1" name="Stray"/></canvas></document>')
        meta = self.d / "figma" / "metadata.xml"
        meta.parent.mkdir(exist_ok=True)
        meta.write_text(xml)
        code, out = self.hb("figma-shards", "quote-fees", "--metadata", str(meta), "--max", "6")
        self.assertEqual(code, 0, out)
        shards = (self.d / "figma" / "shards.md").read_text()
        self.assertIn("| 1 | Quote (1) | 2:0 Quote 0", shards)
        self.assertIn("| 2 | Quote (2) |", shards)
        self.assertIn("Checkout loose (1) | 3:1 Stray", shards)

    def test_probe_is_get_only_with_keys_redacted(self):
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen["auth"] = self.headers.get("Authorization")
                body = json.dumps({"fee": "0.50", "session_token": "abc", "echo": "dev-key-123456"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        env = self.d / ".dev.vars"
        env.write_text("API_KEY=dev-key-123456\n")
        url = f"http://127.0.0.1:{srv.server_port}/v1/quote"
        code, out = self.hb("probe", "quote-fees", "quote", "--url", url, "--env-file", str(env),
                            "--header", "Authorization: Bearer ${API_KEY}")
        self.assertEqual(code, 0, out)
        self.assertEqual(seen["auth"], "Bearer dev-key-123456")
        saved = (self.d / "probes" / "quote.json").read_text()
        self.assertNotIn("dev-key-123456", saved)
        self.assertNotIn('"abc"', saved)
        self.assertIn("0.50", saved)
        self.assertEqual(self.hb("probe", "quote-fees", "x", "--url", "http://example.com/a")[0], 1)


BREAK_IT_TABLE = """# Break-it

| id | stance | finding | disposition | reason |
|---|---|---|---|---|
"""


class BreakIt(SpecCase):
    def write_break_it(self, rows):
        (self.d / "break-it.md").write_text(BREAK_IT_TABLE + "".join(rows))

    def test_no_break_it_record_is_ready_as_today(self):
        self.assertFalse((self.d / "break-it.md").exists())
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("SPEC READY", out)
        self.assertNotIn("break-it", out)

    def test_undecided_finding_refuses_ready(self):
        self.write_break_it(["| B1 | owner | Fee unit is not pinned |  |  |\n"])
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("SPEC NOT READY", out)
        self.assertIn("B1", out)
        self.assertIn("disposition is empty", out)
        self.assertNotIn("stage: READY", self.hb("state", "quote-fees")[1])

    def test_rejected_without_a_reason_refuses_ready(self):
        self.write_break_it([
            "| B2 | partner | 409 already returns a code | rejected |  |\n",
            "| B3 | owner | Timeout is already specified | rejected |    |\n",
        ])
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("B2", out)
        self.assertIn("B3", out)
        self.assertIn("rejected without a reason", out)

    def test_unknown_disposition_refuses_ready(self):
        self.write_break_it(["| B1 | owner | Fee unit is not pinned | later |  |\n"])
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("B1", out)
        self.assertIn("later", out)

    def test_file_without_a_findings_table_refuses_ready(self):
        (self.d / "break-it.md").write_text("# Break-it\n\nStill writing.\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("no findings table", out)

    def test_valid_dispositions_are_ready(self):
        self.write_break_it([
            "| B1 | owner | Fee unit is not pinned | fixed | Contract now says dollars |\n",
            "| B2 | partner | 409 already returns a code | rejected | Partner docs already specify the code |\n",
            "| B3 | owner | Who owns the timeout | asked |  |\n",
            "| B4 | partner | Retry policy lives in payments | handed |  |\n",
        ])
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("SPEC READY", out)
        self.assertIn("stage: READY", self.hb("state", "quote-fees")[1])

    def test_empty_findings_table_is_ready(self):
        self.write_break_it([])
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_one_ticket_check_still_sees_an_undecided_finding(self):
        self.write_break_it(["| B1 | owner | Fee unit is not pinned |  |  |\n"])
        code, out = self.hb("spec-check", "quote-fees", "--ticket", "CHK-1")
        self.assertEqual(code, 1, out)
        self.assertIn("B1", out)
        self.assertIn("disposition is empty", out)

    def test_a_pipe_inside_a_finding_refuses_ready(self):
        self.write_break_it(["| B1 | owner | unit is | fixed |  |  |\n"])
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("B1", out)
        self.assertIn("cells", out)

    def test_names_only_the_findings_that_are_still_open(self):
        self.write_break_it([
            "| B1 | owner | Fee unit is not pinned |  |  |\n",
            "| B2 | partner | 409 already returns a code | rejected |  |\n",
            "| B3 | owner | Copy is already decided | fixed |  |\n",
        ])
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("B1", out)
        self.assertIn("B2", out)
        self.assertNotIn("B3", out)


class BreakItAgent(unittest.TestCase):
    def test_one_critic_takes_the_stance_as_input(self):
        critics = sorted(p.name for p in (PLUGIN / "agents").glob("*critic*"))
        self.assertEqual(critics, ["critic.md"])
        text = (PLUGIN / "agents" / "critic.md").read_text()
        self.assertIn("name: critic", text)
        self.assertIn("model: claude-opus-5-5", text)
        self.assertIn("effort: high", text)
        self.assertIn("STANCE", text)
        for stance in ("owner", "partner"):
            self.assertIn(stance, text)

    def test_hub_skill_runs_the_critic_twice_into_break_it(self):
        spec = (PLUGIN / "skills" / "hub" / "references" / "spec.md").read_text()
        self.assertIn("## BREAK-IT", spec)
        section = spec.split("## BREAK-IT", 1)[1].split("\n## ", 1)[0]
        self.assertIn("harness:critic", section)
        self.assertIn("owner", section)
        self.assertIn("partner", section)
        self.assertIn("break-it.md", section)
        for word in ("fixed", "asked", "rejected", "handed"):
            self.assertIn(word, section)
        self.assertIn("| id | stance | finding | disposition | reason |", section)
        self.assertIn("break-it/<T>-owner.md", section)
        self.assertIn("break-it/<T>-partner.md", section)
        self.assertIn("appends", section)


if __name__ == "__main__":
    unittest.main()
