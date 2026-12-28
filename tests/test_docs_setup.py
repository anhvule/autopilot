"""pr lifecycle 07: `inspect` suggests docs rules, `bootstrap` writes the agreed ones, `doctor` checks them."""
import json
import tomllib
import unittest

from support import Repo
from test_docs_pass import ASKED, MALFORMED, WAIVER, Run, body
from test_harness import PR_BODY

ROW = "docs watch rules"


class Setup(unittest.TestCase):
    def setUp(self):
        self.open()

    def open(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    @property
    def path(self):
        return self.r.main / ".harness" / "config.toml"

    def add(self, files, push=True):
        """Commit these files on the base: a dict of path to text, or paths alone."""
        for rel, text in (files if isinstance(files, dict) else dict.fromkeys(files, "x\n")).items():
            (self.r.main / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.r.main / rel).write_text(text)
        self.r.sh("git", "add", "-A", *files)
        self.r.sh("git", "commit", "-q", "-m", "files")
        if push:
            self.r.sh("git", "push", "-q", "origin", "main")

    def bootstrap(self, *sets):
        return self.r.h("bootstrap", "--policy", "solo", *(("--set", *sets) if sets else ()))

    def written(self, *sets):
        code, out = self.bootstrap(*sets)
        self.assertEqual(code, 0, out)
        return tomllib.loads(self.path.read_text())

    def configure(self, docs):
        """A repo `doctor` passes, with this text at the end of its config."""
        self.written()
        self.path.write_text(self.path.read_text() + docs)

    def doctor(self):
        code, out = self.r.h("doctor")
        self.assertNotIn("Traceback", out)
        rows = [line.split(" — ")[0] for line in out.splitlines() if line.startswith(("PASS ", "FAIL "))]
        said = [line for line in out.splitlines() if ROW in line]
        return code, "\n".join(said), rows


class Suggested(Setup):
    def suggests(self, files, rules):
        self.open()
        self.add(files)
        code, out = self.r.h("inspect")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["docs_watch"], rules, files)
        if rules:  # each one passes the check it would meet
            self.written(*(f"docs.watch.{glob}={doc}" for glob, doc in rules.items()))
            self.assertEqual(self.doctor()[:2], (0, f"PASS {ROW}"))

    def test_an_openapi_file_with_a_doc_about_the_api(self):
        self.suggests(["api/openapi.yaml", "docs/api.md"], {"api/openapi.yaml": "docs/api.md"})
        self.suggests(["swagger.json", "API.md"], {"swagger.json": "API.md"})
        self.suggests(["docs/openapi.v2.yml", "docs/api/README.md"], {"docs/openapi.v2.yml": "docs/api/README.md"})
        self.suggests(["svc/openapi.yaml", "svc/api-reference.md"], {"svc/openapi.yaml": "svc/api-reference.md"})

    def test_a_schema_folder_with_a_doc_about_the_schema(self):
        self.suggests(["schema/user.sql", "docs/schema.md"], {"schema/**": "docs/schema.md"})
        self.suggests(["src/schemas/user.ts", "docs/database-schema.md"], {"src/schemas/**": "docs/database-schema.md"})

    def test_a_cli_folder_with_a_doc_about_the_cli_or_its_commands(self):
        self.suggests(["bin/tool", "docs/cli.md"], {"bin/**": "docs/cli.md"})
        self.suggests(["cli/main.py", "docs/commands.md"], {"cli/**": "docs/commands.md"})

    def test_a_readme_with_a_heading_about_it(self):
        for heading, path, glob in (("## API", "openapi.yaml", "openapi.yaml"), ("## Commands", "bin/tool", "bin/**"),
                                    ("### Command-line usage", "cli/main.py", "cli/**"),
                                    ("## The database schema", "schema/a.sql", "schema/**")):
            self.suggests({path: "x\n", "README.md": f"# Demo\n\n{heading}\n\ntext\n"}, {glob: "README.md"})

    def test_a_doc_of_its_own_comes_before_a_readme_heading(self):
        self.suggests({"bin/tool": "x\n", "docs/cli.md": "x\n", "README.md": "## CLI\n"}, {"bin/**": "docs/cli.md"})

    def test_a_suggestion_never_covers_a_doc(self):
        self.suggests(["schema/a.sql", "schema/deep/b.sql", "schema/README.md"], {"schema/**/*.sql": "schema/README.md"})
        self.suggests(["bin/tool", "bin/notes.md", "docs/cli.md"], {"bin/tool": "docs/cli.md"})
        self.suggests(["cli/usage.md", "docs/cli.md"], {})

    def test_no_clear_doc_gives_none(self):
        for near in (["api/openapi.yaml", "bin/tool", "schema/a.sql"],  # README.md is there, and says nothing of them
                     ["openapi.yaml", "docs/capital.md", "docs/api-roadmap.md", "docs/adr/api.md"],
                     ["bin/tool", "docs/client.md", "docs/schema.md"],
                     ["openapi.yaml", "docs/api.md", "API.md"]):  # two: only the owner can say which
            self.suggests(near, {})
        for text in ("The API is good.\n", "## API keys\n", "```sh\n# API\n```\n", "<!--\n## API\n-->\n"):
            self.suggests({"openapi.yaml": "x\n", "README.md": text}, {})

    def test_what_is_no_public_surface_gives_none(self):
        self.suggests(["openapitools.json", "openapi-generator.yaml", "docs/openapi.md", "tests/openapi.yaml",
                       "src/openapi.py", "binary/tool", "lib/schema.py", "docs/api.md", "docs/cli.md",
                       "docs/schema.md"], {})

    def test_only_what_the_base_has_is_suggested(self):
        self.add(["bin/tool", "docs/cli.md"], push=False)
        self.assertEqual(json.loads(self.r.h("inspect")[1])["docs_watch"], {})

    def test_a_repo_with_no_commit_still_gets_its_facts(self):
        empty = self.r.main.parent / "empty"
        self.r.sh("git", "init", "-q", "-b", "main", str(empty))
        code, out = self.r.h("inspect", cwd=empty)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["docs_watch"], {})


class Written(Setup):
    def test_nothing_is_written_unasked(self):
        self.add(["bin/tool", "docs/cli.md"])
        self.r.h("inspect")
        self.assertNotIn("docs", self.written())

    def test_a_rule_is_written_kept_by_a_rerun_and_removed(self):
        rules = {"api/**/*.v1.yaml": "docs/api.md", "bin/*": "README.md"}
        sets = [f"docs.watch.{glob}={doc}" for glob, doc in rules.items()]
        self.assertEqual(self.written(*sets)["docs"], {"watch": rules})
        self.assertEqual(self.written()["docs"], {"watch": rules})
        self.assertEqual(self.written("docs.watch.cli/**=docs/cli.md")["docs"]["watch"],
                         {**rules, "cli/**": "docs/cli.md"})
        self.assertEqual(self.written("docs.watch.cli/**=", "docs.watch.bin/*=")["docs"]["watch"],
                         {"api/**/*.v1.yaml": "docs/api.md"})

    def test_removing_a_rule_that_is_not_there_adds_no_section(self):
        self.assertNotIn("docs", self.written("docs.watch.bin/*="))

    def test_any_other_docs_key_is_refused_and_nothing_is_written(self):
        before = self.path.read_text()
        for wrong in ("docs.wach.bin/*=README.md", "docs.watch=README.md", "docs.watch.=README.md", "docs.other=",
                      "docs.watcher.x=README.md"):
            code, out = self.bootstrap(wrong)
            self.assertEqual(code, 2, f"{wrong}\n{out}")
            self.assertIn("docs.watch.<glob>=<doc path>", out, wrong)
            self.assertEqual(self.path.read_text(), before, wrong)

    def test_a_malformed_table_is_refused_and_not_overwritten(self):
        self.path.write_text(self.path.read_text() + '\n[docs]\nwatch = "*.py"\n')
        before = self.path.read_text()
        for value in ("GUIDE.md", ""):
            code, out = self.bootstrap(f"docs.watch.bin/*={value}")
            self.assertEqual(code, 2, out)
            self.assertIn(MALFORMED, out)
            self.assertEqual(self.path.read_text(), before)


class Doctor(Setup):
    def fails(self, docs, *said, files=()):
        self.open()
        if files:
            self.add(files)
        self.configure(docs)
        code, line, _rows = self.doctor()
        self.assertEqual(code, 1, line)
        self.assertTrue(line.startswith(f"FAIL {ROW} — "), line)
        for text in said:
            self.assertIn(text, line)
        return line

    def test_a_glob_that_matches_no_file(self):
        line = self.fails('\n[docs]\nwatch = { "nowhere/**" = "README.md", "tickets/*" = "README.md" }\n',
                          "glob `nowhere/**` matches no file at base")
        self.assertNotIn("tickets", line)
        self.assertNotIn("README.md", line)

    def test_a_glob_that_matches_only_its_own_doc_never_asks(self):
        self.fails('\n[docs]\nwatch = { "README.md" = "README.md" }\n', "glob `README.md` matches no file at base")

    def test_a_doc_that_does_not_exist(self):
        line = self.fails('\n[docs]\nwatch = { "tickets/*" = "GONE.md" }\n', "doc `GONE.md` does not exist at base")
        self.assertNotIn("glob", line)

    def test_a_doc_path_git_does_not_write_that_way(self):
        for doc in ("./docs/api.md", "docs/../docs/api.md", "docs", "/docs/api.md"):
            self.fails(f'\n[docs]\nwatch = {{ "tickets/*" = "{doc}" }}\n', f"doc `{doc}` does not exist at base",
                       files=["docs/api.md"])

    def test_an_unknown_key(self):
        self.fails('\n[docs]\nwach = { "tickets/*" = "README.md" }\n', "unknown key `wach`")
        line = self.fails('\n[docs]\nwatch = { "tickets/*" = "README.md" }\nmode = 1\nWatch = 2\n',
                          "unknown key `mode`", "unknown key `Watch`")
        self.assertNotIn("glob", line)

    def test_a_malformed_table(self):
        for watch in ('"*.py"', "[]", '{ "*.py" = 1 }', '{ "*.py" = "" }'):
            self.fails(f"\n[docs]\nwatch = {watch}\n", MALFORMED)

    def test_every_problem_is_named_at_once(self):
        self.fails('\n[docs]\nwach = 1\nwatch = { "a/*" = "A.md", "b/*" = "B.md" }\n',
                   "`wach`", "`a/*`", "`A.md`", "`b/*`", "`B.md`")

    def test_good_rules_pass_without_regard_to_case(self):
        self.configure('\n[docs]\nwatch = { "TICKETS/*.md" = "readme.md" }\n')
        self.assertEqual(self.doctor()[:2], (0, f"PASS {ROW}"))

    def test_files_are_those_of_the_remote_base_not_of_the_checkout(self):
        self.add(["bin/tool"], push=False)
        self.configure('\n[docs]\nwatch = { "bin/*" = "README.md" }\n')
        self.assertIn("glob `bin/*` matches no file at base", self.doctor()[1])
        self.r.sh("git", "push", "-q", "origin", "main")
        self.r.sh("git", "rm", "-q", "bin/tool")
        self.assertEqual(self.doctor()[1], f"PASS {ROW}")

    def test_the_local_base_is_read_when_the_remote_one_is_not_here(self):
        self.add(["bin/tool"], push=False)
        self.configure('\n[docs]\nwatch = { "bin/*" = "README.md" }\n')
        self.r.sh("git", "update-ref", "-d", "refs/remotes/origin/main")
        self.assertEqual(self.doctor()[1], f"PASS {ROW}")

    def test_no_section_or_an_empty_one_keeps_the_rows_as_they_were(self):
        self.configure("")
        code, line, rows = self.doctor()
        self.assertEqual((code, line), (0, ""))
        self.path.write_text(self.path.read_text() + "\n[docs]\n")
        self.assertEqual(self.doctor(), (0, "", rows))


class NoTable(Setup):
    def test_a_section_that_is_no_table_is_a_usage_error_that_names_it_and_the_file(self):
        text = self.path.read_text()
        for name, wrong in (("docs", "docs = 1\n{}"), ("docs", "{}\n[[docs]]\nwatch = 1\n"),
                            ("docs", "docs = []\n{}"), ("probes", 'probes = ""\n{}'), ("mine", "{}\n[[mine]]\na = 1\nb = 2\n")):
            self.path.write_text(wrong.replace("{}", text))
            for command in (("doctor",), ("bootstrap", "--policy", "solo"), ("init", "ABC-1")):
                code, out = self.r.h(*command)
                self.assertEqual(code, 2, f"{wrong}\n{out}")
                self.assertNotIn("Traceback", out)
                self.assertIn(f"`{name}`", out)
                self.assertIn(str(self.path), out)


class Comments(Run):
    """`<!--` in code is text the owner reads. In a real comment it hides what follows, closed or not."""

    def ask(self, *lines, what=""):
        path = self.r.run_dir / "pr-body.md"
        path.write_text(body(*lines).replace("Adds greet().", what or "Adds greet()."))
        return self.r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(path))

    def test_one_quoted_in_code_hides_nothing(self):
        self.start()
        for quoted in ("Strips `<!--` from the body.", "Strips ``a ` <!--`` too.", "```html\n<!-- open\n```",
                       "~~~\n<!--\n```\n~~~", "- a list\n- ```\n  <!--\n  ```", "Text \\<!-- escaped.",
                       "<!-- real --> gone, then:\n\n`<!--`", "````\n```\n<!--\n````"):
            for lines, what in (((quoted, "", WAIVER), ""), ((WAIVER,), f"Adds greet().\n\n{quoted}\n")):
                code, out = self.ask(*lines, what=what)
                self.assertEqual(code, 0, f"{quoted}\n{out}")

    def test_a_windows_line_ending_changes_nothing(self):
        self.start()
        path = self.r.run_dir / "pr-body.md"
        text = body("```", "<!--", "```", "", WAIVER)
        self.ask()  # adds the Risk section to a body, which is kept below
        risk = path.read_text().split("## Risk")[1]
        path.write_bytes(f"{text}\n## Risk{risk}".replace("\n", "\r\n").encode())
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(path))
        self.assertEqual(code, 0, out)

    def test_a_real_comment_still_hides_the_waiver(self):
        self.start()
        for hidden in (("<!--", WAIVER, "-->"), ("<!--", WAIVER), ("Text <!-- a", WAIVER),
                       ("`code` <!--", WAIVER, "-->"),
                       ("A lone ` here <!-- and `", WAIVER, "-->"),       # the first two make the span: not sure, so hidden
                       ("\\`<!--\\`", WAIVER, "-->"),                      # escaped: no code
                       ("a ` tick", "<!-- ` -->", "<!--", WAIVER, "-->"),
                       ("one ` two", "three ` <!-- `", WAIVER, "-->"),     # the span ends on the second line
                       ("```", "code", "```", "<!--", WAIVER, "-->"),
                       ("- ```", "  code", "  ```", "<!--", WAIVER, "-->", "- ```", "  b", "  ```"),
                       ("- ```", "  code", "<!--", WAIVER, "-->", "  ```"),  # the list ended, and its fence with it
                       ("text", "", "    ```", "", "<!--", WAIVER, "-->", "", "    ```"),  # indented code, no fence
                       ("<div>", "`<!--`", WAIVER, "-->", "</div>"),       # no Markdown inside HTML
                       ("<!--", "```", "-->", "<!--", WAIVER, "-->", "```")):
            code, out = self.ask(*hidden)
            self.assertEqual(code, 1, f"{hidden}\n{out}")
            self.assertIn(ASKED, out, hidden)

    def test_one_opened_in_an_earlier_section_hides_it_too(self):
        self.start()
        for what in ("Adds greet(). <!--", "`a` <!-- b", "```\ncode\n```\n<!--"):
            code, out = self.ask(WAIVER, what=what)
            self.assertEqual(code, 1, f"{what}\n{out}")
            self.assertIn(ASKED, out, what)


if __name__ == "__main__":
    unittest.main()
