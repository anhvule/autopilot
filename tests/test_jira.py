"""A Jira issue read as a ticket, on a stand-in for Jira (jira-tracker 01)."""
import base64
import contextlib
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from fake_jira import (EMAIL, LOGIN, SITE, TOKEN, FakeJira, change, doc, heading, items, link, node, para, row, status,
                       text, user)
from support import PLUGIN

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot as ap  # noqa: E402
import core  # noqa: E402
import jira  # noqa: E402
import reality  # noqa: E402
import trigger  # noqa: E402

DASH = "\u2014"
NOTES = (para("Owner\u2019s notes"), items("bulletList", [para("agent: ready")], [para("repo: ios")]))
CONTRACT = doc(
    heading(2, "Goal"), para("Users see a greeting, as in ", text("the design", {"type": "link", "attrs": {"href": "https://x.example/d"}}), "."),
    heading(2, "Acceptance"),
    items("orderedList", [para("The screen says hello"), items("bulletList", [para("in English")], [para("in German")])],
          [para("It works offline")], order=1),
    heading(2, "Repo reality"),
    node("table", row("tableHeader", "Assumes", "Where"), row("tableCell", "Greeting screen", "App/Greeting.swift:12"),
         row("tableCell", "Phrase store", f"MISSING {DASH} prerequisite: IOS-9")),
    heading(3, "Example"), node("codeBlock", text("## not a heading\nlet a = 1"), language="swift"),
    *NOTES)
CONTRACT_TEXT = f"""# IOS-1 {DASH} Add a greeting

## Goal

Users see a greeting, as in [the design](https://x.example/d).

## Acceptance

1. The screen says hello
   - in English
   - in German
2. It works offline

## Repo reality

| Assumes | Where |
| --- | --- |
| Greeting screen | App/Greeting.swift:12 |
| Phrase store | MISSING {DASH} prerequisite: IOS-9 |

### Example

```swift
## not a heading
let a = 1
```
"""


class Jira(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home, self.jira = Path(home.name), FakeJira()
        env = patch.dict(os.environ, {"HARNESS_HOME": home.name, "HARNESS_JIRA_TOKEN": TOKEN})
        env.start()
        self.addCleanup(env.stop)
        real = patch("keychain.secret", side_effect=AssertionError("a test read the real Keychain"))
        real.start()
        self.addCleanup(real.stop)
        web = patch("tracker.urllib.request.urlopen", self.jira.urlopen)
        web.start()
        self.addCleanup(web.stop)
        self.client = jira.Jira({"site": SITE, "email": EMAIL})

    def read(self, *changes, **fields):
        self.jira.add("IOS-1", *changes, **fields)
        return self.client.issue("IOS-1")


class Ticket(Jira):
    def test_it_has_every_field_the_ready_checks_read(self):
        t = self.read(description=CONTRACT)
        self.assertEqual({k: v for k, v in t.items() if k != "description"}, {
            "id": "IOS-1", "title": "Add a greeting", "assignee": "me", "state_type": "unstarted", "archived": False, "team": "IOS",
            "description_history": [{"at": "2026-12-01T09:00:00.000+00:00", "editor": "me"}], "blocked_by": []})
        self.assertEqual(trigger.check(t, "me", files=False), (True, "ok", {"agent": "ready", "repo": "ios"}))

    def test_the_status_category_is_the_state_type(self):
        for category, want in (("new", "unstarted"), ("indeterminate", "started"), ("done", "completed"), ("undefined", "undefined")):
            self.assertEqual(self.read(status=status(category))["state_type"], want)

    def test_an_issue_with_nobody_and_nothing_in_it(self):
        t = self.read(assignee=None, creator=None, description=None)
        self.assertEqual((t["assignee"], t["description"], t["description_history"][0]["editor"]), (None, "", ""))

    def test_a_moved_issue_has_its_new_key(self):
        self.jira.add("NEW-7")
        self.jira.issues["IOS-1"] = self.jira.issues["NEW-7"]
        real = self.jira.answer
        self.jira.answer = lambda req, code, body, headers=None: real(
            req, code, {**body, "key": "NEW-7"} if "fields" in body else body, headers)
        self.jira.changes["IOS-1"] = []
        self.assertEqual(self.client.issue("IOS-1")["id"], "NEW-7")

    def test_what_blocks_it(self):
        t = self.read(parent={"key": "IOS-100", "fields": {"status": status("indeterminate")}}, issuelinks=[
            link("IOS-9"), link("IOS-8", "indeterminate"), link("IOS-7", "done"),
            link("IOS-6", inward="relates to"), link("IOS-5", end="outwardIssue")])  # it blocks IOS-5
        self.assertEqual(t["blocked_by"], [{"id": "IOS-9", "state_type": "unstarted"}, {"id": "IOS-8", "state_type": "started"},
                                           {"id": "IOS-7", "state_type": "completed"}])


class History(Jira):
    MOVE = change("2026-12-05T09:00:00.000+0000", "mate", "status")

    def last(self, *changes, **fields):
        history = self.read(*changes, **fields)["description_history"]
        return sorted(history, key=lambda e: e["at"])[-1]["editor"]  # as the Owner's edit checker does

    def test_never_edited_means_the_creator(self):
        self.assertEqual(self.last(self.MOVE), "me")
        self.assertEqual(self.last(self.MOVE, creator=user("mate")), "mate")

    def test_the_last_edit_counts_whoever_made_it(self):
        mine, theirs = change("2026-12-02T09:00:00.000+0000", "me"), change("2026-12-03T09:00:00.000+0000", "mate")
        self.assertEqual(self.last(mine, self.MOVE, creator=user("mate")), "me")
        self.assertEqual(self.last(mine, theirs, self.MOVE), "mate")
        self.assertEqual(self.last(mine, change("2026-12-03T09:00:00.000+0000", None)), "")

    def test_a_change_beyond_the_first_page(self):
        mine, theirs = change("2026-12-02T09:00:00.000+0000", "me"), change("2026-12-06T09:00:00.000+0000", "mate")
        self.assertEqual(self.last(mine, *[self.MOVE] * 240, theirs, self.MOVE), "mate")
        self.assertEqual([q.get("startAt") for path, q in self.jira.asked if path.endswith("changelog")], ["0", "100", "200"])

    def test_a_page_that_leads_nowhere_is_an_error_and_not_the_whole_history(self):
        self.jira.add("IOS-1")
        real = self.jira.answer
        self.jira.answer = lambda req, code, body, headers=None: real(
            req, code, {**body, "isLast": False} if "isLast" in body else body, headers)
        with self.assertRaisesRegex(RuntimeError, "changelog of IOS-1"):
            self.client.issue("IOS-1")

    def test_another_field_with_that_name_is_no_edit_of_the_description(self):
        self.assertEqual(self.last(change("2026-12-02T09:00:00.000+0000", "mate"),
                                   change("2026-12-03T09:00:00.000+0000", "me", fieldId="customfield_10050")), "mate")

    def test_two_edits_around_a_clock_change_stay_in_order(self):
        self.assertEqual(self.last(change("2026-11-01T01:50:00.000-0400", "me"), change("2026-11-01T01:10:00.000-0500", "mate"),
                                   created="2026-10-01T09:00:00.000-0400"), "mate")

    def test_an_edit_made_while_the_issue_is_read_is_seen(self):
        """The text must never be newer than the history that says who wrote it."""
        self.jira.after_issue = lambda: self.jira.changes["IOS-1"].append(change("2026-12-08T09:00:00.000+0000", "mate"))
        self.assertEqual(self.last(description=CONTRACT), "mate")


class Failure(Jira):
    def fails(self, *says, client=None):
        with self.assertRaises(RuntimeError) as e:
            (client or self.client).issue("IOS-1")
        for words in says:
            self.assertIn(words, str(e.exception))
        for secret in (TOKEN, LOGIN, LOGIN.split()[1]):
            self.assertNotIn(secret, str(e.exception))

    def test_an_unknown_key_gives_none(self):
        self.assertIsNone(self.client.issue("IOS-404"))

    def test_a_key_is_one_part_of_the_path(self):
        self.jira.add("IOS-1")
        self.assertIsNone(self.client.issue("X/../IOS-1?a=b"))
        self.assertEqual(self.jira.asked[-1][0], "/rest/api/3/issue/X%2F..%2FIOS-1%3Fa%3Db")

    def test_the_error_says_what_jira_said(self):
        self.jira.answers = (400, {"errorMessages": ["The value is bad."], "errors": {"fields": "No such field."}})
        self.fails("400", "The value is bad.", "No such field.")
        self.jira.answers = (401, "Client must be authenticated to access this resource.")
        self.fails("401", "Client must be authenticated")
        self.jira.answers = (503, "<html>" + "x" * 5000)
        self.fails("503")

    def test_a_refused_login_is_no_unknown_key(self):
        """Jira may read an issue for nobody in particular, and then a refused token looks like a missing issue."""
        self.jira.answers = (404, {"errorMessages": ["Issue does not exist or you do not have permission to see it."]},
                             {"X-Seraph-LoginReason": "AUTHENTICATED_FAILED"})
        self.fails("refused the login")

    def test_jira_out_of_reach_says_so(self):
        for error in (urllib.error.URLError("no route"), TimeoutError("timed out"), ConnectionResetError("reset")):
            self.jira.fails = error
            self.fails("Jira cannot be reached", SITE)

    def test_an_answer_that_is_no_json_says_so(self):
        for body in ("<html>Log in</html>", "[]"):
            self.jira.answers = (200, body)
            self.fails("Jira", "JSON")

    def test_a_setting_that_is_missing_is_named_and_nothing_is_asked(self):
        self.fails("[jira] site", client=jira.Jira({"email": EMAIL}))
        self.fails("[jira] email", client=jira.Jira({"site": SITE}))
        self.fails("[jira] site", client=jira.Jira(SITE))  # `jira = "…"` and no table
        with patch.dict(os.environ), patch("keychain.secret", return_value="") as asked:
            del os.environ["HARNESS_JIRA_TOKEN"]
            self.fails("HARNESS_JIRA_TOKEN", "harness-jira", client=jira.Jira({"site": SITE, "email": EMAIL}))
        asked.assert_called_once_with("harness-jira")
        self.assertEqual(self.jira.asked, [])

    def test_a_change_that_jira_does_not_confirm_is_an_error(self):
        self.jira.add("IOS-1")
        real = self.jira.answer
        self.jira.answer = lambda req, code, body, headers=None: real(req, 200 if code == 204 else code, body, headers)
        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            self.client.mark_started("IOS-1")
        self.jira.answers = (404, {"errorMessages": ["Issue does not exist."], "errors": {}})
        with self.assertRaisesRegex(RuntimeError, "404: Issue does not exist."):
            self.client.post({}, "issue", "IOS-1", "transitions")

    def test_the_site_can_be_given_as_its_address(self):
        self.jira.add("IOS-1")
        self.assertEqual(jira.Jira({"site": f"https://{SITE}/", "email": EMAIL}).issue("IOS-1")["id"], "IOS-1")


class Text(unittest.TestCase):
    def same(self, want, *blocks): self.assertEqual(jira.text(doc(*blocks)), want)

    def test_a_table_without_a_header_row_keeps_every_row(self):
        self.same("|  |  |\n| --- | --- |\n| a | b |\n| c | d |",
                  node("table", row("tableCell", "a", "b"), row("tableCell", "c", "d")))
        self.assertEqual(reality.table_data(jira.text(doc(node("table", row("tableCell", "a", "b"))))), [["a", "b"]])

    def test_a_cell_is_one_line(self):
        cell = node("tableCell", para("one"), items("bulletList", [para("two")], [para("a|b")]))
        self.same("| h |  |\n| --- | --- |\n| one - two - a\\|b | x |", node(
            "table", node("tableRow", node("tableHeader", para("h"), colspan=2)), node("tableRow", cell, node("tableCell", para("x")))))

    def test_lists(self):
        self.same("3. a\n4. b", items("orderedList", [para("a")], [para("b")], order=3))
        self.same("- a\n  ```\n  x\n\n  y\n  ```",
                  items("bulletList", [para("a"), node("codeBlock", text("x\n\ny"))]))
        self.same("- [ ] a\n- [x] b\n  - [ ] c", node("taskList", node("taskItem", text("a"), state="TODO"), node(
            "taskItem", text("b"), state="DONE"), node("taskList", node("taskItem", text("c"), state="TODO"))))
        self.same("- a", node("decisionList", node("decisionItem", text("a"), state="DECIDED")))

    def test_a_code_block_that_holds_a_fence_gets_a_longer_one(self):
        self.same("````\n```\nx\n```\n````", node("codeBlock", text("```\nx\n```")))

    def test_marks(self):
        def to(href): return {"type": "link", "attrs": {"href": href}}
        self.same("`x` y ~~gone~~ [it](https://a.example)", para(
            text("x", "code"), " ", text("y", "strong"), " ", text("gone", "strike"), " ", text("it", to("https://a.example"))))
        # Jira makes a link of a file name by itself, and the contract's `file:line` has to stay one
        for words, href in (("App/run.py:12", "http://App/run.py:12"), ("https://a.example/", "https://a.example/")):
            self.same(words, para(text(words, to(href))))
            self.same(f"`{words}`", para(text(words, "code", to(href))))

    def test_what_stands_in_a_line(self):
        self.same("Hi @Mia, by 2026-12-30: DONE \U0001f600 https://a.example/1\nnext", para(
            "Hi ", node("mention", id="1", text="@Mia"), ", by ", node("date", timestamp="1798588800000"), ": ",
            node("status", text="DONE", color="green"), " ", node("emoji", shortName=":grin:", text="\U0001f600"), " ",
            node("inlineCard", url="https://a.example/1"), node("hardBreak"), "next"))

    def test_blocks_that_hold_others(self):
        self.same("> a\n>\n> b\n\n---\n\nMore\n\nc\n\nd", node("blockquote", para("a"), para("b")), node("rule"),
                  node("expand", para("c"), title="More"), node("panel", para("d"), panelType="info"))

    def test_a_kind_it_does_not_know_becomes_its_plain_text(self):
        self.same("a\n\nb c\n\nd\n\ne", node("newBox", para("a"), node("newLine", text("b "), node("newWord", text("c")))),
                  node("newCard", text="d"), para(node("newWord", text="e")))
        self.same("", node("newThing"), node("mediaSingle", node("media", id="1", type="file")))

    def test_an_odd_tree_is_no_error(self):
        for odd in (None, "", {}, {"type": "doc"}, {"type": "doc", "content": None}, doc({}), doc({"type": "text"}),
                    doc({"type": "heading"}), doc({"type": "table"}), doc({"type": "bulletList", "content": [{}]}),
                    doc({"type": "paragraph", "attrs": None, "content": [{"type": "text", "text": None, "marks": None}]})):
            self.assertIsInstance(jira.text(odd), str, odd)
        self.same("soon", para(node("date", timestamp="soon")))


class Notes(unittest.TestCase):
    def test_the_owners_notes_are_found_with_jiras_own_apostrophe(self):
        """Jira's editor turns ' into \u2019."""
        for mark in "'", "\u2019", "":
            body = f"## Goal\nHi\n\nOwner{mark}s notes\n\n- agent: ready\n"
            self.assertEqual(trigger.parse_notes(body), {"agent": "ready"}, mark)
            self.assertEqual(ap.contract_text({"id": "A-1", "title": "T", "description": body}), f"# A-1 {DASH} T\n\n## Goal\nHi\n")


    def test_a_code_block_before_the_notes_keeps_its_end(self):
        body = "## Goal\n```\nx\n```\n\nOwner's notes\n- agent: ready\n"
        self.assertEqual(ap.contract_text({"id": "A-1", "title": "T", "description": body}), f"# A-1 {DASH} T\n\n## Goal\n```\nx\n```\n")

    def test_a_rule_that_sets_the_notes_apart_goes_with_them(self):
        body = "## Goal\nHi\n\n---\n\nOwner's notes\n- agent: ready\n"
        self.assertEqual(ap.contract_text({"id": "A-1", "title": "T", "description": body}), f"# A-1 {DASH} T\n\n## Goal\nHi\n")


class Command(Jira):
    def ticket(self, key, config=f'[jira]\nsite = "{SITE}"\nemail = "{EMAIL}"\n'):
        path, dest = self.home / "autopilot" / "config.toml", self.home / "contract.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(config)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ap.main(["ticket", key, "--contract", str(dest)])
        for secret in (TOKEN, base64.b64encode(TOKEN.encode()).decode(), LOGIN.split()[1]):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue(), dest

    def test_a_jira_key_gives_a_contract_with_the_same_headings_and_rows(self):
        self.jira.add("IOS-1", description=CONTRACT)
        code, out, err, dest = self.ticket("ios-1")
        self.assertEqual((code, out.strip(), err), (0, str(dest), ""))
        self.assertEqual(dest.read_text(), CONTRACT_TEXT)
        self.assertEqual(core.parse_contract(dest.read_text())["acceptance"], ["The screen says hello", "It works offline"])
        self.assertEqual(reality.table_data(reality.section_body(dest.read_text(), "repo reality")),
                         [["Greeting screen", "App/Greeting.swift:12"], ["Phrase store", f"MISSING {DASH} prerequisite: IOS-9"]])

    def test_with_no_jira_in_the_config_it_names_what_is_missing_and_asks_nobody(self):
        """An old Linear key is no way around it."""
        with patch.dict(os.environ, {"LINEAR_API_KEY": "old"}), patch("keychain.secret", side_effect=AssertionError("asked")):
            code, out, err, dest = self.ticket("IOS-1", config='owner = "me"\n')
        self.assertEqual((code, out, dest.exists(), self.jira.asked), (1, "", False, []))
        self.assertIn("[jira] site in config.toml", err)

    def test_an_unknown_key_and_jira_out_of_reach_write_nothing(self):
        code, _, err, dest = self.ticket("IOS-404")
        self.assertEqual((code, err.strip(), dest.exists()), (1, "no Jira issue IOS-404", False))
        self.jira.fails = urllib.error.URLError("no route")
        code, _, err, dest = self.ticket("IOS-1")
        self.assertEqual((code, dest.exists()), (1, False))
        self.assertIn("Jira cannot be reached", err)


if __name__ == "__main__":
    unittest.main()
