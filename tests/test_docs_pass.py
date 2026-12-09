"""pr lifecycle 06 and 07: public docs move with the code, and setting that up is checked."""
import json
import tomllib
import unittest

from support import Repo
from test_stale_base import Moved

RULE = '\n[docs]\nwatch = { "*.py" = "GUIDE.md" }\n'


class DocsGate(Moved):
    def configure(self, extra=RULE):
        path = self.r.main / ".harness" / "config.toml"
        path.write_text(path.read_text() + extra)
        self.r.sh("git", "commit", "-qam", "docs rule")
        self.r.sh("git", "push", "-q", "origin", "main")

    def test_a_watched_change_without_its_doc_fails_until_waived_with_a_reason(self):
        self.configure()
        self.delivered()
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("`*.py` changed (greet.py) but GUIDE.md did not", out)
        self.notes("Docs: none needed —")
        self.assertEqual(self.done()[0], 1)
        for unfilled in ("Docs: none needed --", "Docs: none needed — <reason>"):
            self.notes(unfilled)
            self.assertEqual(self.done()[0], 1, unfilled)
        self.notes("Docs: none needed — internal helper")
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_changing_the_doc_passes(self):
        self.configure()
        self.start()
        self.r.write("GUIDE.md", "greet\n")
        head = self.r.commit("GUIDE.md")
        self.r.h("lane", "ABC-1")
        self.deliver(head)
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_files_merged_in_from_the_base_do_not_count(self):
        self.configure('\n[docs]\nwatch = { "theirs.txt" = "GUIDE.md" }\n')
        self.delivered()
        self.move_base("theirs.txt")
        self.assertEqual(self.r.h("sync", "ABC-1")[0], 0)
        self.deliver(self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"))
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_no_section_adds_no_gate(self):
        self.delivered()
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertNotIn("docs moved", out)


class DocsSetup(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def add(self, *paths):
        for rel in paths:
            (self.r.main / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.r.main / rel).write_text("x\n")
        self.r.sh("git", "add", *paths)
        self.r.sh("git", "commit", "-qm", "files")
        self.r.sh("git", "push", "-q", "origin", "main")

    def bootstrap(self, *sets):
        code, out = self.r.h("bootstrap", "--policy", "solo", *(("--set", *sets) if sets else ()))
        self.assertEqual(code, 0, out)
        return tomllib.loads((self.r.main / ".harness" / "config.toml").read_text())

    def test_inspect_suggests_rules_and_writes_nothing(self):
        self.add("api/openapi.yaml", "docs/api.md", "bin/tool")
        facts = json.loads(self.r.h("inspect")[1])
        self.assertEqual(facts["docs_watch"], {"api/openapi.yaml": "docs/api.md", "bin/**": "README.md"})
        self.assertNotIn("docs", self.bootstrap())

    def test_an_agreed_rule_survives_a_rerun_and_passes_doctor(self):
        self.add("api/openapi.yaml", "docs/api.md")
        rule = {"api/openapi.yaml": "docs/api.md"}
        self.assertEqual(self.bootstrap("docs.watch.api/openapi.yaml=docs/api.md")["docs"]["watch"], rule)
        self.assertEqual(self.bootstrap()["docs"]["watch"], rule)
        out = self.r.h("doctor")[1]
        self.assertIn("PASS docs watch rules", out)
        self.assertEqual(self.bootstrap("docs.watch.api/openapi.yaml=")["docs"]["watch"], {})

    def test_doctor_names_a_dead_glob_and_a_missing_doc(self):
        self.bootstrap("docs.watch.nowhere/**=GONE.md")
        code, out = self.r.h("doctor")
        self.assertEqual(code, 1, out)
        self.assertIn("glob `nowhere/**` matches no file at base", out)
        self.assertIn("doc `GONE.md` does not exist at base", out)

    def test_no_section_has_no_doctor_check(self):
        self.bootstrap()
        code, out = self.r.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertNotIn("docs watch", out)


if __name__ == "__main__":
    unittest.main()
