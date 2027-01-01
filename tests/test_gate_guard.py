"""Gate integrity 13: the guard keeps a run away from its gate files, the owner's verbs and the base branch."""
import os
import shlex
import sys
import unittest
from unittest.mock import patch

from support import CONTRACT, HARNESS, PLUGIN, Repo

sys.path.insert(0, str(HARNESS.parent))
import core  # noqa: E402
import gate_guard  # noqa: E402
import verification  # noqa: E402

CONFIG = ".harness/config.toml"
H = f'python3 "{HARNESS}"'
AUTOPILOT = PLUGIN / "autopilot" / "autopilot.py"
A = f'python3 "{AUTOPILOT}"'


class GuardCase(unittest.TestCase):
    contract = CONTRACT

    def setUp(self):
        self.r = Repo(contract=self.contract)
        self.addCleanup(self.r.close)
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        env = patch.dict(os.environ, {k: self.r.env[k] for k in ("HARNESS_HOME", "PATH")})
        env.start()
        self.addCleanup(env.stop)

    def refused(self, tool, inp, *says, cwd=None):
        code, err = self.r.guard(tool, inp, cwd)
        self.assertEqual(code, 2, inp)
        for text in says:
            self.assertIn(text, err)

    def allowed(self, tool, inp, cwd=None):
        code, err = self.r.guard(tool, inp, cwd)
        self.assertEqual(code, 0, f"{inp}: {err}")

    def no(self, cmd, *says, cwd=None):
        with self.subTest(refused=cmd):
            self.refused("Bash", {"command": cmd}, *says, cwd=cwd)

    def yes(self, cmd, cwd=None):
        with self.subTest(allowed=cmd):
            self.allowed("Bash", {"command": cmd}, cwd=cwd)


class GateFiles(GuardCase):
    def test_edit_and_write_are_refused_and_name_the_command(self):
        for rel, command in (("state.yaml", "harness state ABC-1 --set"), ("reports/reviews.json", "harness review ABC-1 record"),
                             ("verify/proofs.jsonl", "harness prove ABC-1"), ("verify/checks.json", "harness checks ABC-1"),
                             ("verify/flaky.jsonl", "accept-retry-pass"), ("verify/INDEX.md", "harness verify-index ABC-1")):
            for tool in ("Edit", "Write"):
                with self.subTest(rel=rel, tool=tool):
                    self.refused(tool, {"file_path": str(self.r.run_dir / rel)}, command)
        self.refused("Write", {"file_path": "task/ABC-1/state.yaml"}, "harness state")
        self.refused("Edit", {"file_path": f"{self.r.root}/../../task/ABC-1/state.yaml"}, "harness state")

    def test_the_files_a_run_writes_itself_stay_open(self):
        for rel in ("intent.md", "handoff.md", "pr-body.md", "inputs.md", "reports/review-1-code.json", "verify/A1-shot.txt"):
            with self.subTest(rel=rel):
                self.allowed("Write", {"file_path": str(self.r.run_dir / rel)})
        self.allowed("Write", {"file_path": str(self.r.root / "src" / "state.yaml")})
        self.allowed("Write", {"file_path": str(self.r.root / "config.toml")})

    def test_shell_writes_are_refused(self):
        t = "task/ABC-1"
        for cmd in (
            f"echo x > {t}/state.yaml", f"echo x>{t}/state.yaml", f"echo x >> {t}/verify/proofs.jsonl",
            f"echo x >| {t}/verify/checks.json", f"make &> {t}/verify/checks.json", f"make >& {t}/verify/checks.json",
            f'echo x > "{t}/state.yaml" 2>&1', f"cat <<'EOF' > {t}/reports/reviews.json\n[]\nEOF",
            f"echo x | tee -a {t}/verify/proofs.jsonl", f"echo x | sudo tee {t}/state.yaml >/dev/null",
            f"cp /tmp/a.json {t}/verify/checks.json 2>/dev/null", f"cp /tmp/checks.json {t}/verify/",
            f"cp -t {t}/verify /tmp/checks.json", f"mv /tmp/s {t}/state.yaml", f"mv {t}/verify/flaky.jsonl /tmp/x",
            f"sed -i 's/a/b/' {t}/state.yaml", f"sed -i.bak -e s/a/b/ {t}/state.yaml", f"perl -pi -e s/a/b/ {t}/state.yaml",
            f"dd if=/dev/null of={t}/state.yaml", f"truncate -s 0 {t}/verify/flaky.jsonl", f"rm -f {t}/state.yaml",
            f"rm -rf {t}", "rm task/*/state.yaml", f"cd {t} && echo x > state.yaml", f"(cd {t}; cp /tmp/x state.yaml)",
            f"R={t}; echo x > $R/state.yaml", f'R="$PWD/{t}" && echo x > "${{R}}/state.yaml"',
            'echo x > "$UNKNOWN_RUN/verify/checks.json"', f'X="$(echo x > {t}/state.yaml)"',
            f"echo ok # note\necho x > {t}/state.yaml",
        ):
            self.no(cmd)
        self.no("echo x > state.yaml", "harness state ABC-1", cwd=self.r.run_dir)

    def test_reads_and_other_writes_pass(self):
        t = "task/ABC-1"
        for cmd in (
            f"cat {t}/state.yaml", f"jq . {t}/verify/checks.json > /tmp/out.json", f"cp {t}/state.yaml /tmp/copy.yaml",
            f"sed -n 1,5p {t}/state.yaml", f"grep -c x {t}/verify/proofs.jsonl 2>/dev/null", f"echo x >> {t}/handoff.md",
            f"echo 'write > {t}/state.yaml'", f'git commit -m "docs: say > {t}/state.yaml is owned"',
            f"cat > {t}/handoff.md <<'EOF'\nnever run echo x > {t}/state.yaml\nEOF", f"ls # > {t}/state.yaml",
            f"cat {t}/state.yaml 2>&1 | head", "rm -rf .worktrees/ABC-1/build", "echo x > state.yaml",
        ):
            self.yes(cmd)

    def test_the_harness_still_writes_them(self):
        self.yes(f"{H} state ABC-1 --set note=x")
        code, out = self.r.h("state", "ABC-1", "--set", "note=x")
        self.assertEqual(code, 0, out)
        self.yes(f"{H} checks ABC-1")
        self.assertEqual(self.r.h("checks", "ABC-1")[0], 0)
        self.assertTrue((self.r.run_dir / "verify" / "checks.json").is_file())


class AdapterFiles(GuardCase):
    """Gate integrity 25: the files the adapters' done gates read, in a repo of any stack."""
    FILES = {"reports/design.json": "harness ios design ABC-1 --file task/ABC-1/reports/design-review.json",
             "verify/contract/breaking.txt": "harness api contract-diff ABC-1",
             "verify/contract/build.txt": "harness api contract-diff ABC-1",
             "verify/recording.json": "harness ios record check ABC-1"}

    def setUp(self):
        super().setUp()
        for rel in self.FILES:
            (self.r.run_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.r.run_dir / rel).write_text("x\n")

    def test_these_are_the_adapters_gate_files(self):
        self.assertEqual(set(gate_guard.adapter_files()), set(self.FILES))
        self.assertEqual(set(gate_guard.adapter_files()) & set(gate_guard.GATE_FILES), set())

    def test_an_edit_is_refused_in_every_repo_and_names_the_command(self):
        config = self.r.main / CONFIG
        kept = config.read_text()
        for name in (ad.name for ad in core.all_adapters()):
            config.write_text(f'{kept}\n[adapter]\nname = "{name}"\n')
            for rel, command in self.FILES.items():
                for tool in ("Edit", "Write"):
                    with self.subTest(adapter=name, rel=rel, tool=tool):
                        self.refused(tool, {"file_path": str(self.r.run_dir / rel)}, command)

    def test_shell_writes_and_deletes_are_refused(self):
        t = "task/ABC-1"
        for cmd in (
            f"echo x > {t}/reports/design.json", f"cat <<'EOF' > {t}/reports/design.json\n{{}}\nEOF",
            f"make &> {t}/verify/contract/build.txt", f"make >& {t}/verify/contract/build.txt",
            f"echo x | tee -a {t}/verify/contract/breaking.txt", f": > {t}/verify/contract/breaking.txt",
            f"cp /tmp/design.json {t}/reports/", f"cp {t}/reports/design-review.json {t}/reports/design.json",
            f"sed -i 's/MISMATCH/MATCH/' {t}/reports/design.json", f"rm -f {t}/verify/contract/breaking.txt",
            f"mv {t}/reports/design.json /tmp/x", f"rm -rf {t}/reports", f"rm -r {t}/verify/contract", f"rm {t}/reports/*.json",
            f"cd {t} && echo x > reports/design.json", f"(cd {t}/verify/contract; echo x > build.txt)",
            f'X="$(cd {t} && echo x > reports/design.json)"', f"X=`cd {t}; rm reports/design.json`",
            f"cd /nowhere || cd {t}; echo x > reports/design.json", f"cd /tmp; cd -; echo x > {t}/reports/design.json",
            f'R={t}; echo x > "$R/reports/design.json"', f'echo x > "$(pwd)/{t}/reports/design.json"',
        ):
            self.no(cmd, "gate file")
        self.no("echo x > reports/design.json", "harness ios design ABC-1", cwd=self.r.run_dir)

    def test_reads_and_every_other_file_pass(self):
        t = "task/ABC-1"
        for rel in ("reports/design-review.json", "reports/design-2.json", *(
                f"verify/contract/{name}" for name in ("base.json", "head.json", "changelog.txt", "notes.txt"))):
            with self.subTest(rel=rel):
                self.allowed("Write", {"file_path": str(self.r.run_dir / rel)})
                self.yes(f"echo x > {t}/{rel}")
        self.allowed("Write", {"file_path": str(self.r.root / "reports" / "design.json")})
        for rel in self.FILES:
            self.allowed("Read", {"file_path": str(self.r.run_dir / rel)})
            self.allowed("Grep", {"path": str(self.r.run_dir / rel), "pattern": "x"})
            for cmd in (f"cat {t}/{rel}", f"cp {t}/{rel} /tmp/copy", f"grep -c x {t}/{rel} 2>/dev/null > /tmp/n",
                        f"echo 'write > {t}/{rel}'", f"ls # > {t}/{rel}", f"cat > {t}/handoff.md <<'EOF'\nx > {t}/{rel}\nEOF"):
                self.yes(cmd)

    def test_the_same_name_in_another_folder_is_not_a_gate_file(self):
        root = self.r.root
        for cmd in (
            "echo x > reports/design.json", f"cd {self.r.run_dir} && ls && cd {root} && echo x > reports/design.json",
            f"(cd {self.r.run_dir}; ls); echo x > reports/design.json", f"cd {self.r.run_dir}; cd -; rm -f reports/design.json",
            f'D="$(cd {self.r.run_dir} && pwd)"; echo x > reports/design.json', "echo x > build.txt",
            f"cd {self.r.run_dir} | true; echo x > reports/design.json",
            f"cd {self.r.main}/task && echo x > $OUT/reports/design.json",
            'echo x > "$OUT/reports/design.json"', 'cp a "$DIST/verify/contract/build.txt"',
        ):
            self.yes(cmd, cwd=root)
        self.yes(f"{{ cd {self.r.main}; }} > reports/design.json", cwd=root)
        self.yes("{ cd /tmp; } > task/ABC-1/reports/design.json", cwd=self.r.run_dir)
        self.yes('echo x > "$(pwd)/task/ABC-1/reports/design.json"', cwd=root)
        self.yes("rm -rf task/ABC-1/logs")
        self.yes("echo x > task/notes/reports/design.json")  # no run has that folder
        self.no("for t in ABC-1; do echo x > task/$t/reports/design.json; done", "gate file")

    def test_another_refusal_of_the_same_line_stays_as_it_was(self):
        t = "task/ABC-1"
        self.no(f"echo x > {t}/reports/design.json; echo x > {t}/state.yaml", "harness state ABC-1")
        self.no(f"rm -rf {t}", "holds gate files of ABC-1 (state.yaml)")


class Config(GuardCase):
    def test_the_main_config_is_closed_while_a_run_is_active(self):
        main = self.r.main / CONFIG
        self.refused("Edit", {"file_path": str(main)}, str(self.r.root / CONFIG), "Needs you")
        self.no(f"sed -i s/a/b/ {CONFIG}")
        self.no(f"echo x >> {main}", cwd=self.r.root)
        self.no("rm -rf .harness")
        self.r.force_state(status="delivered")
        self.allowed("Edit", {"file_path": str(main)})
        self.yes(f"sed -i s/a/b/ {CONFIG}")

    def test_the_runs_own_copy_needs_a_contract_that_lists_it(self):
        own = {"file_path": str(self.r.root / CONFIG)}
        self.refused("Edit", own, "## Touches", "harness approve-contract ABC-1")
        self.no(f"echo x >> {CONFIG}", "## Touches", cwd=self.r.root)
        # the run's own copy of the contract does not count, wherever it writes it
        listed = f"{CONTRACT}\n## Touches\n`{CONFIG}`\n"
        (self.r.run_dir / "contract.md").write_text(listed)
        (self.r.main / "tickets" / "ABC-1.md").write_text(listed)
        self.refused("Edit", own)
        verification.approve_contract(self.r.main, "ABC-1", listed, "owner")
        self.allowed("Edit", own)
        self.yes(f"echo x >> {CONFIG}", cwd=self.r.root)
        self.refused("Edit", {"file_path": str(self.r.main / CONFIG)})

    def test_a_team_repo_leaves_it_to_the_owner(self):
        self.r.sh("git", "rm", "-q", "--cached", CONFIG)
        self.refused("Edit", {"file_path": str(self.r.main / CONFIG)}, "harness approve-config", "Needs you")
        self.r.sh("git", "-C", str(self.r.root), "rm", "-q", "--cached", CONFIG)
        listed = f"{CONTRACT}\n## Touches\n`{CONFIG}`\n"
        verification.approve_contract(self.r.main, "ABC-1", listed, "owner")
        self.refused("Edit", {"file_path": str(self.r.root / CONFIG)}, "harness approve-config")


class ConfigOnTheBase(GuardCase):
    contract = CONTRACT + f"\n## Touches\n- `src/a.py`\n- `{CONFIG}`: a slower test command\n"

    def test_a_contract_committed_on_the_base_opens_it(self):
        self.allowed("Edit", {"file_path": str(self.r.root / CONFIG)})


class OwnerVerbs(GuardCase):
    def test_minting_and_approving_are_always_refused(self):
        for cmd, line in (
            (f'{H} owner-token ABC-1 go "yes"', "`harness owner-token ABC-1 go"),
            (f"env -u CLAUDECODE {H} owner-token ABC-1 clear", "`harness owner-token ABC-1 clear"),
            (f"H='python3 {HARNESS}'; $H owner-token ABC-1 clear", "terminal"),
            (f'cd /tmp && X=$({H} owner-token ABC-1 clear)', "terminal"),
            (f"bash <<'EOF'\n{H} owner-token ABC-1 clear\nEOF", "terminal"),
            (f"{H} approve-config", "`harness approve-config`"),
            (f"{H} approve-contract ABC-1 --file x.md", "`harness approve-contract ABC-1`"),
            (f'{H} verify ABC-1 --dismiss V1 --note "wrong"', "harness wait ABC-1 owner"),
            (f"{shlex.quote(str(HARNESS))} owner-token ABC-1 clear", "terminal"),
            ("uv run python -X dev harness.py owner-token ABC-1 clear", "terminal"),
        ):
            self.no(cmd, line)

    def test_answering_through_autopilot_is_always_refused(self):
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        says = "answer ABC-1 --question 3f9a1c0b7d2e --via roci"
        for cmd in (
            f"{A} {says}",
            f"env -u CLAUDECODE {A} {says}",
            f"A='python3 {AUTOPILOT}'; $A {says}",
            f"cd /tmp && X=$({A} {says})",
            f"bash <<'EOF'\n{A} {says}\nEOF",
            f"{shlex.quote(str(AUTOPILOT))} {says}",
            f"uv run python -X dev autopilot.py {says}",
            f"autopilot {says}",
            f"cd {AUTOPILOT.parent} && python3 -m autopilot {says}",
            f"{A} answer --via roci --question=3f9a1c0b7d2e ABC-1",
            f"{A} answer --gate go --words 'yes please' --via roci ABC-1",
            f"{A} -- {says}",
            f"cd {PLUGIN} && python3 -m autopilot.autopilot {says}",
        ):
            self.no(cmd, "terminal", "`harness owner-token ABC-1 ")
        self.no(f"{A} answer", "`harness owner-token <T> ")
        self.assertEqual(self.r.token("clear", "blue")[0], 0)
        self.no(f"{A} {says}", "terminal")  # a waiting token is for `harness wait`, not for this

    def test_starting_another_run_through_autopilot_is_always_refused(self):
        for cmd in (
            f"{A} start ABC-2",
            f"env -u CLAUDECODE {A} start ABC-2",
            f"A='python3 {AUTOPILOT}'; $A start ABC-2",
            f"cd /tmp && X=$({A} start ABC-2)",
            f"bash <<'EOF'\n{A} start ABC-2\nEOF",
            f"{shlex.quote(str(AUTOPILOT))} start ABC-2",
            "uv run python -X dev autopilot.py start ABC-2",
            "autopilot start ABC-2",
            f"cd {AUTOPILOT.parent} && python3 -m autopilot start ABC-2",
            f"{A} -- start ABC-2",
            f"cd {PLUGIN} && python3 -m autopilot.autopilot start ABC-2",
            f"{A} start",
        ):
            self.no(cmd, "start other runs", "Needs you")
        for cmd in (f"{A} start --help", "echo 'autopilot start ABC-2'", "grep -rn 'autopilot.py start' .", f"{A} run --dry-run"):
            self.yes(cmd)

    def test_autopilots_other_commands_pass(self):
        for cmd in (f"{A} status", f"{A} status --json", f"{A} check", f"{A} --help", f"{A} answer --help",
                    "echo 'autopilot answer ABC-1 --question x --via roci'", "grep -rn 'autopilot.py answer' .",
                    f"grep answer {AUTOPILOT}"):
            self.yes(cmd)

    def test_a_verb_waits_for_its_token(self):
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        for verb in ("go", "redirect", "stop", "another-round", "fix", "device-result A1 pass", "waive A1",
                     "accept-retry-pass 'make t' --build abcdef0", "forward-port nothing", "raise"):
            self.no(f"{H} owner ABC-1 {verb}", f"harness owner-token ABC-1 {verb.split()[0]}")
        self.no(f"{H} owner --layer review ABC-1 fix", "harness owner-token ABC-1 fix")
        self.no(f"{H} wait ABC-1 clear", "harness owner-token ABC-1 clear")
        self.no(f"{H} wait --question 3f9a1c0b7d2e ABC-1 clear", "harness owner-token ABC-1 clear")
        self.no(f"{H} owner --question 3f9a1c0b7d2e ABC-1 another-round", "harness owner-token ABC-1 another-round")
        code, out = self.r.token("clear", "blue")
        self.assertEqual(code, 0, out)
        self.no(f"{H} owner ABC-1 stop")  # a token opens its own verb only
        self.yes(f"{H} wait ABC-1 clear")
        self.assertEqual(self.r.h("wait", "ABC-1", "clear")[0], 0)
        self.r.h("wait", "ABC-1", "owner", "pick a size")
        self.no(f"{H} wait ABC-1 clear")  # the token is spent

    def test_what_is_not_an_answer_for_the_owner_passes(self):
        self.r.h("wait", "ABC-1", "clarify", "Q1")
        for cmd in (
            f"{H} wait ABC-1 clear", f"{H} wait ABC-1 owner 'pick a colour'", f"{H} owner ABC-1 correction 'wrong copy'",
            f"{H} owner-token --help", f"{H} verify-index ABC-1", f"{H} lane ABC-1 --touches auth",
            "echo 'harness owner-token ABC-1 go'", "grep -rn 'harness owner-token' .",
            "cat > task/ABC-1/handoff.md <<'EOF'\n## Needs you\n- run\n\nharness owner-token ABC-1 go \"<your words>\"\nEOF",
        ):
            self.yes(cmd)


class PushToBase(GuardCase):
    def test_a_push_to_the_base_is_refused(self):
        root = self.r.root
        for cmd in ("git push origin main", "git push origin HEAD:main", "git push -u origin HEAD:refs/heads/main",
                    "git push origin :main", "git push -o ci.skip origin main", "git push --all origin", "git push --mirror",
                    "git push origin harness/abc-1 main", "git push origin 'refs/heads/*:refs/heads/*'",
                    "git push --delete origin main", f"cd {self.r.main}/tickets && git push"):
            self.no(cmd, "harness pr ABC-1", cwd=root)
        self.no(f"git -C {root} push origin HEAD:main")
        self.no("git push")  # the main checkout has the base checked out
        self.no("git push origin HEAD")

    def test_a_bare_push_that_follows_the_upstream_is_refused(self):
        root = str(self.r.root)
        self.yes("git push", cwd=root)
        self.r.sh("git", "-C", root, "branch", "-q", "--set-upstream-to=origin/main")
        self.r.sh("git", "config", "push.default", "upstream")
        self.no("git push", cwd=root)

    def test_the_bases_of_the_active_runs_count(self):
        self.r.force_state(release_branch="release/2.1")
        self.no("git push origin HEAD:release/2.1", cwd=self.r.root)

    def test_other_pushes_pass(self):
        root = self.r.root
        for cmd in ("git push origin HEAD", "git push -u origin harness/abc-1", "git push origin HEAD:harness/abc-1",
                    'git push origin "$(git branch --show-current)"', "git push --tags", "git push origin main:harness/x",
                    "git push origin maintenance", "echo git push origin main", "git log origin/main", "git stash push main"):
            self.yes(cmd, cwd=root)
        other = Repo()
        self.addCleanup(other.close)
        self.yes(f"git -C {other.main} push origin main", cwd=root)  # the hub, or any other repo
        self.r.force_state(status="delivered")
        self.yes("git push origin main")


class Wording(unittest.TestCase):
    def test_every_gate_file_names_what_writes_it(self):
        for rel, command in {**gate_guard.GATE_FILES, **gate_guard.adapter_files()}.items():
            self.assertRegex(command.format(key="ABC-1"), r"`harness( [a-z-]+)+ ABC-1", rel)


if __name__ == "__main__":
    unittest.main()
