"""pr lifecycle 05: `harness sync` merges the base in."""
import json
import unittest

from support import PLUGIN, Repo, remembered
from test_forward_port import Port
from test_harness import LifecycleBase
from test_review_rounds import P2
from test_stale_base import move_base
from test_verifier import Claimed

LINES = "".join(f"line {n}\n" for n in range(20))
MINE = LINES.replace("line 0\n", "mine\n")
ELSEWHERE = LINES.replace("line 19\n", "theirs\n")  # the same file, and git can merge it
SAME_LINE = LINES.replace("line 0\n", "theirs\n")


class Synced(LifecycleBase):
    """A delivered quick run that changed `lib.txt`, whose fresh review names the base it started from."""

    def setUp(self):
        self.r = Repo(files={"lib.txt": LINES})
        self.addCleanup(self.r.close)
        self.first, self.base = self.delivered()

    @remembered
    def delivered(self):
        self.start()
        self.r.write("lib.txt", MINE)
        first, base = self.r.commit("lib.txt"), self.state("base_sha")
        self.assertEqual(self.record("fresh", first, base)[0], 0)
        self.deliver(None)
        return first, base

    def git(self, *args):
        return self.r.sh("git", "-C", str(self.r.root), *args)

    def head(self):
        return self.git("rev-parse", "HEAD")

    def tip(self):
        return self.r.sh("git", "rev-parse", "HEAD")  # the main checkout pushed it

    def state(self, key):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def sync(self):
        return self.r.h("sync", "ABC-1")

    def done(self):
        return self.r.h("done", "ABC-1")

    def status(self):
        return self.r.h("review", "ABC-1", "status")[1]

    def record(self, kind, head, start, findings=(), n=1):
        return self.r.h("review", "ABC-1", "record", "--file", self.r.review(kind, head, findings, n=n, start=start))

    def merging(self):
        return (self.r.main / ".git" / "worktrees" / "ABC-1" / "MERGE_HEAD").exists()

    def pushed(self):
        """The run's branch on the remote."""
        return self.r.sh("git", "-C", str(self.r.origin), "rev-parse", f"refs/heads/{self.state('branch')}")

    def untouched(self, head):
        self.assertEqual((self.head(), self.git("status", "--porcelain"), self.merging()), (head, "", False))

    def rename_on_base(self):
        """The base renames the file the run changed, and changes the same line: git names the conflict by their name."""
        self.r.sh("git", "mv", "lib.txt", "moved name.txt")
        move_base(self.r, "moved name.txt", SAME_LINE)


class CleanMerge(Synced):
    def test_done_names_sync_and_no_merge_by_hand(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("stale base: origin/main moved 1 commit and changed files this run changed: lib.txt", out)
        self.assertIn("`harness sync ABC-1`", out)
        self.assertNotIn("merge --no-edit", out)

    def test_it_merges_the_base_records_it_and_the_gates_ask_for_the_work_again(self):
        r = self.r
        move_base(r, "lib.txt", ELSEWHERE)
        pushed = self.pushed()
        self.assertEqual(pushed, self.first)
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn(f"SYNCED ABC-1 origin/main {self.tip()[:12]} (1 commit)", out)
        head = self.head()
        self.assertEqual(self.git("rev-list", "--parents", "-1", "HEAD").split(), [head, self.first, self.tip()])
        self.assertEqual((r.root / "lib.txt").read_text(), MINE.replace("line 19\n", "theirs\n"))
        self.assertEqual(self.state("base_sha"), self.tip())
        self.assertEqual(self.pushed(), pushed)  # `pr` pushes, and `sync` never does
        self.assertIn("sync", (r.run_dir / "journal.md").read_text())

        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("PASS base is not stale", out)
        for redo in ("checks on final tree", "every item proven", "review covers HEAD, no open P1/P2"):
            self.assertIn(f"FAIL {redo}", out)

        self.assertIn(f"fresh {self.first[:12]}..{head[:12]}", self.status())  # only what the merge brought
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.deliver(None)  # `pr` pushes the merge without force
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.pushed(), head)

    def test_a_base_that_moved_elsewhere_can_be_merged_too(self):
        move_base(self.r, "other.txt")
        move_base(self.r, "more.txt")
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("(2 commits)", out)
        self.assertEqual(self.state("base_sha"), self.tip())

    def test_nothing_to_merge_changes_nothing(self):
        head = self.head()
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to merge", out)
        self.untouched(head)
        self.assertEqual(self.state("base_sha"), self.base)
        self.assertEqual(self.done()[0], 0)

    def test_a_second_sync_after_the_first_has_nothing_to_merge(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.assertEqual(self.sync()[0], 0)
        head = self.head()
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to merge", out)
        self.untouched(head)

    def test_uncommitted_work_is_refused(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.r.write("greet.py", "def greet():\n    return 'wip'\n")
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertIn("commit", out)
        self.assertEqual((self.head(), self.merging()), (self.first, False))

    def test_a_base_that_cannot_be_fetched_fails(self):
        self.r.origin.rename(self.r.origin.with_name("gone.git"))
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertIn("cannot fetch origin/main", out)

    def test_it_is_a_merge_and_the_guard_still_refuses_a_forced_push(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.assertEqual(self.sync()[0], 0)
        self.assertEqual(self.git("rev-parse", "HEAD^1"), self.first)  # the run's commits are where they were
        root = self.r.root
        for refused in (f'git -C "{root}" push --force origin harness/ABC-1', f'git -C "{root}" push -f'):
            self.assertEqual(self.r.guard("Bash", {"command": refused}, cwd=root)[0], 2, refused)


class Chain(Synced):
    """The review chain has no gap once the recorded base has moved."""

    def synced(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.assertEqual(self.sync()[0], 0)
        return self.head()

    def test_a_reviewer_that_started_at_the_old_base_reads_on_from_its_last_commit(self):
        head = self.synced()
        out = self.status()
        self.assertIn(f"fresh {self.first[:12]}..{head[:12]}", out)
        self.assertNotIn(f"fresh {self.tip()[:12]}", out)  # not the whole diff again
        code, out = self.record("fresh", head, self.tip(), n=2)  # that would skip nothing, but it is not its chain
        self.assertEqual(code, 1, out)
        self.assertIn(f"must start at {self.first[:12]}", out)
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.assertIn("CLEAR", self.status())

    def test_a_reviewer_that_has_not_reviewed_yet_starts_at_the_new_base(self):
        head = self.synced()
        self.assertEqual(self.r.h("lane", "ABC-1", "--escalate", "the merge touches the same file")[0], 0)
        self.assertIn(f"code {self.tip()[:12]}..{head[:12]}", self.status())  # the run's change, not the base's commits
        self.assertEqual(self.record("code", head, self.tip(), n=3)[0], 0)
        self.assertNotIn("code is behind", self.status())

    def test_a_first_review_from_an_earlier_base_leaves_no_gap_either(self):
        head = self.synced()
        self.assertEqual(self.r.h("lane", "ABC-1", "--escalate", "the merge touches the same file")[0], 0)
        self.assertEqual(self.record("code", head, self.base, n=3)[0], 0)  # it read more than it had to
        self.assertNotIn("code is behind", self.status())

    def test_a_first_review_from_any_other_commit_is_refused(self):
        head = self.synced()
        self.assertEqual(self.r.h("lane", "ABC-1", "--escalate", "the merge touches the same file")[0], 0)
        code, out = self.record("code", head, self.first, n=3)
        self.assertEqual(code, 1, out)
        self.assertIn(f"must start at the base {self.tip()[:12]}", out)

    def test_two_syncs_keep_the_chain(self):
        first_merge = self.synced()
        self.assertEqual(self.record("fresh", first_merge, self.first, n=2)[0], 0)
        move_base(self.r, "other.txt")
        self.assertEqual(self.sync()[0], 0)
        head = self.head()
        self.assertIn(f"fresh {first_merge[:12]}..{head[:12]}", self.status())
        self.assertEqual(self.record("fresh", head, first_merge, n=3)[0], 0)
        self.assertIn("CLEAR", self.status())


class Rounds(Synced):
    """A sync never resets the round count, and a merge it made cleanly adds no round."""

    def round(self, previous, n, findings=()):
        self.r.write("greet.py", f'def greet():\n    return "hi{n}"\n')
        head = self.r.commit("greet.py", msg=f"round {n}")
        code, out = self.record("fresh", head, previous, findings, n=n)
        return code, out, head

    def clean_sync(self, rel="other.txt"):
        move_base(self.r, rel)
        self.assertEqual(self.sync()[0], 0)
        return self.head()

    def test_the_review_of_a_clean_merge_is_no_round(self):
        self.assertIn("ROUND 1", self.status())
        merge = self.clean_sync()
        self.assertIn("ROUND 1", self.status())
        self.assertEqual(self.record("fresh", merge, self.first, n=2)[0], 0)
        self.assertIn("ROUND 1", self.status())
        self.assertEqual(self.r.h("scorecard", "ABC-1")[0], 0)
        self.assertEqual(json.loads((self.r.run_dir / "scorecard.json").read_text())["review_rounds"], 1)

    def test_a_clean_merge_does_not_bring_the_cap_nearer(self):
        code, out, second = self.round(self.first, 2, [P2])
        self.assertEqual(code, 0, out)
        merge = self.clean_sync()
        code, out = self.record("fresh", merge, second, n=3)  # the third commit it covers, with a P2 open
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)
        self.assertEqual(self.state("waiting"), "")

    def test_a_sync_does_not_take_a_run_away_from_the_cap(self):
        code, out, second = self.round(self.first, 2, [P2])
        merge = self.clean_sync()
        self.assertEqual(self.record("fresh", merge, second, n=3)[0], 0)
        code, out, _third = self.round(merge, 4)  # round 3, and the P2 of round 2 is still open
        self.assertEqual(code, 3, out)
        self.assertIn("Review round 3", out)
        self.assertEqual(self.state("waiting"), "owner")

    def test_the_review_reset_and_the_returns_stay_as_they_were(self):
        self.r.force_state(review_returns="1", review_reset_n="0")
        self.clean_sync()
        self.assertEqual((self.state("review_returns"), self.state("review_reset_n")), ("1", "0"))

    def test_a_merge_the_run_changed_afterwards_counts(self):
        merge = self.clean_sync()
        self.r.write("greet.py", 'def greet():\n    return "slipped in"\n')
        self.git("add", "greet.py")
        self.git("commit", "-q", "--amend", "--no-edit")
        amended = self.head()
        self.assertNotEqual(amended, merge)
        self.assertEqual(self.record("fresh", amended, self.first, n=2)[0], 0)
        self.assertIn("ROUND 2", self.status())


class OwnConflict(Synced):
    def conflict(self):
        move_base(self.r, "lib.txt", SAME_LINE)
        return self.sync()

    def resolve(self):
        self.r.write("lib.txt", LINES.replace("line 0\n", "both\n"))
        self.git("add", "lib.txt")
        self.git("commit", "-q", "--no-edit")
        return self.head()

    def test_the_merge_is_left_for_the_run_and_says_so(self):
        code, out = self.conflict()
        self.assertEqual(code, 1, out)
        self.assertIn("CONFLICT ABC-1 in files this run changed: lib.txt", out)
        self.assertIn("Resolve those files", out)
        self.assertTrue(self.merging())
        self.assertIn("<<<<<<<", (self.r.root / "lib.txt").read_text())
        self.assertEqual((self.head(), self.state("base_sha"), self.state("waiting")), (self.first, self.base, ""))

    def test_a_second_sync_waits_for_the_merge_to_end(self):
        self.conflict()
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertIn("a merge is in progress", out)
        self.assertTrue(self.merging())

    def test_the_new_base_is_recorded_once_the_run_has_committed_the_merge(self):
        self.conflict()
        head = self.resolve()
        out = self.status()  # the first harness command after the commit
        self.assertEqual(self.state("base_sha"), self.tip())
        self.assertIn(f"fresh {self.first[:12]}..{head[:12]}", out)
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.deliver(None)
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_done_records_it_as_well(self):
        self.conflict()
        self.resolve()
        out = self.done()[1]
        self.assertIn("PASS base is not stale", out)
        self.assertEqual(self.state("base_sha"), self.tip())

    def test_a_merge_the_run_resolved_is_a_round(self):
        self.conflict()
        head = self.resolve()
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.assertIn("ROUND 2", self.status())

    def test_an_aborted_merge_keeps_the_old_base(self):
        self.conflict()
        self.git("merge", "--abort")
        self.status()
        self.assertEqual((self.state("base_sha"), self.head()), (self.base, self.first))
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("stale base", out)
        code, out = self.sync()  # and the run may try again
        self.assertEqual(code, 1, out)
        self.assertIn("CONFLICT", out)


class ForeignConflict(Synced):
    REASON = "base conflict in moved name.txt"

    def test_it_merges_nothing_and_waits_on_the_owner_naming_the_paths(self):
        self.rename_on_base()
        code, out = self.sync()
        self.assertEqual(code, 3, out)
        self.assertIn(f"WAITING-OWNER ABC-1 {self.REASON}", out)
        self.untouched(self.first)
        self.assertEqual((self.state("waiting"), self.state("waiting_reason"), self.state("base_sha")),
                         ("owner", self.REASON, self.base))
        self.assertIn('"waiting": "owner"', self.r.h("state", "ABC-1", "--json")[1])  # what Autopilot reads
        self.assertIn(self.REASON, (self.r.run_dir / "journal.md").read_text())

    def test_done_says_the_conflict_is_the_owners_and_names_sync(self):
        self.rename_on_base()
        out = self.done()[1]
        self.assertIn("conflicts in moved name.txt", out)
        self.assertIn("`harness sync ABC-1`", out)
        self.assertIn("owner", out)
        self.assertNotIn("harness wait ABC-1 owner", out)  # `sync` records the wait itself

    def test_only_the_owners_token_ends_the_wait(self):
        self.rename_on_base()
        self.assertEqual(self.sync()[0], 3)
        code, out = self.sync()  # the run cannot sync its way out of the wait
        self.assertEqual(code, 3, out)
        self.assertIn(f"waiting on the owner: {self.REASON}", out)
        self.assertNotEqual(self.r.h("wait", "ABC-1", "clear")[0], 0)
        self.assertEqual(self.state("waiting"), "owner")
        self.untouched(self.first)

    def test_after_the_answer_a_conflict_that_is_still_there_waits_again(self):
        self.rename_on_base()
        self.assertEqual(self.sync()[0], 3)
        code, out = self.r.owner("clear", "take theirs")
        self.assertEqual(code, 0, out)
        code, out = self.sync()  # the owner's words do not let the run choose a side
        self.assertEqual(code, 3, out)
        self.assertEqual(self.state("waiting_reason"), self.REASON)
        self.untouched(self.first)

    def test_after_the_owner_settled_it_on_the_base_the_run_catches_up(self):
        self.rename_on_base()
        self.assertEqual(self.sync()[0], 3)
        self.r.sh("git", "mv", "moved name.txt", "lib.txt")
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.assertEqual(self.sync()[0], 3)  # not before the answer
        self.assertEqual(self.r.owner("clear", "the rename is undone on main")[0], 0)
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("SYNCED ABC-1", out)
        self.assertEqual((self.state("base_sha"), self.state("waiting")), (self.tip(), ""))

    def test_one_foreign_path_among_the_runs_own_is_enough(self):
        self.r.sh("git", "mv", "lib.txt", "moved name.txt")
        (self.r.main / "README.md").write_text("theirs\n")
        self.r.sh("git", "add", "README.md")
        move_base(self.r, "moved name.txt", SAME_LINE)
        code, out = self.sync()
        self.assertEqual(code, 3, out)
        self.assertIn(f"WAITING-OWNER ABC-1 {self.REASON}", out)
        self.assertNotIn("README.md", self.state("waiting_reason"))
        self.untouched(self.first)


class Waiting(Synced):
    """While the run waits or a cap is open, `sync` merges nothing."""

    def refused(self, why):
        code, out = self.sync()
        self.assertEqual(code, 3, out)
        self.assertIn(why, out)
        self.assertIn("nothing was merged", out)
        self.untouched(self.first)
        self.assertEqual(self.state("base_sha"), self.base)

    def setUp(self):
        super().setUp()
        move_base(self.r, "lib.txt", ELSEWHERE)

    def test_an_owner_wait(self):
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "which wording?")[0], 3)
        self.refused("waiting on the owner: which wording?")
        self.assertEqual(self.r.owner("clear", "the short one")[0], 0)
        self.assertEqual(self.sync()[0], 0)

    def test_a_clarify_wait(self):
        self.r.force_state(waiting="clarify", waiting_reason="Q1")
        self.refused("waiting on clarify: Q1")

    def test_an_open_retry_cap(self):
        self.r.force_state(waiting="owner", waiting_reason="Retry cap: TEST_FAIL", waiting_cap="TEST_FAIL")
        self.refused("Retry cap for TEST_FAIL is open")

    def test_a_retry_cap_whose_wait_was_overwritten(self):
        self.r.force_state(waiting="", waiting_reason="", waiting_cap="TEST_FAIL")
        self.refused("Retry cap for TEST_FAIL is open")

    def test_an_open_round_cap(self):
        self.r.force_state(waiting="owner", waiting_reason="Review round 3 ended with open findings: R1-F1",
                           review_cap_head=self.first, review_cap_round="3")
        self.refused("round cap (round 3) is open")

    def test_the_round_the_owner_allowed_until_it_has_ended(self):
        self.r.force_state(review_cap_head=self.first, review_cap_round="3", review_extra="1")
        self.refused("the round the owner allowed has not ended")


class ByHand(Synced):
    """A run that merged the base itself, as 0.7.74 told it to, still works."""

    def by_hand(self):
        move_base(self.r, "lib.txt", ELSEWHERE)
        self.git("fetch", "-q", "origin", "main")
        command = f'git -C "{self.r.root}" merge --no-edit origin/main'
        self.assertEqual(self.r.guard("Bash", {"command": command}, cwd=self.r.root), (0, ""))
        self.git("merge", "-q", "--no-edit", "origin/main")
        return self.head()

    def test_it_delivers_without_a_sync(self):
        head = self.by_hand()
        self.assertEqual(self.state("base_sha"), self.base)
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.deliver(None)
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_sync_records_the_base_it_merged_and_merges_nothing(self):
        head = self.by_hand()
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to merge", out)
        self.assertIn(self.tip()[:12], out)
        self.untouched(head)
        self.assertEqual(self.state("base_sha"), self.tip())
        self.assertIn(f"fresh {self.first[:12]}..{head[:12]}", self.status())
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.deliver(None)
        self.assertEqual(self.done()[0], 0)

    def test_a_merge_by_hand_is_a_round(self):
        head = self.by_hand()
        self.sync()
        self.assertEqual(self.record("fresh", head, self.first, n=2)[0], 0)
        self.assertIn("ROUND 2", self.status())


class Owned(Synced):
    def test_the_run_cannot_set_what_sync_records(self):
        for key in ("base_was", "sync_base", "sync_merges"):
            code, out = self.r.h("state", "ABC-1", "--set", f"{key}=abc")
            self.assertNotEqual(code, 0, key)
            self.assertIn("`harness sync ABC-1` sets it", out)


class Hotfix(Port):
    def sync(self):
        return self.r.h("sync", "ABC-1")

    def test_a_hotfix_is_refused_with_a_usage_error(self):
        self.hotfix()
        head = self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")
        self.move_main("greet.py", "def greet():\n    return 'theirs'\n")
        code, out = self.sync()
        self.assertEqual(code, 2, out)
        self.assertIn("Hotfix", out)
        self.assertEqual(self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"), head)

    def test_so_is_its_forward_port(self):
        self.hotfix()
        self.finish_the_hotfix()
        self.assertEqual(self.port()[0], 0)
        head = self.port_git("rev-parse", "HEAD")
        self.move_main("greet.py", "def greet():\n    return 'theirs'\n")
        code, out = self.sync()
        self.assertEqual(code, 2, out)
        self.assertIn("Forward-port", out)
        self.assertEqual(self.port_git("rev-parse", "HEAD"), head)


class Returned(Claimed):
    """The Verifier sent a Stale base back: the run syncs, claims again, and no round was counted."""
    files = {"lib.txt": LINES}

    def test_a_returned_claim_catches_up_with_sync(self):
        r = self.r
        self.start()
        r.write("lib.txt", MINE)
        first = r.commit("lib.txt")
        self.deliver(first)
        self.assertEqual(r.h("done", "ABC-1")[0], 0)
        self.held_elsewhere()
        move_base(r, "lib.txt", ELSEWHERE)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("SENT BACK", out)
        (r.run_dir / ".lock").unlink()
        code, out = r.h("sync", "ABC-1")
        self.assertEqual(code, 0, out)
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=2, start=first))[0], 0)
        self.deliver(None)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("review_returns"), "")
        self.held_elsewhere()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("VERIFIED ABC-1", out)
        self.assertEqual(self.card()["review_rounds"], 1)


class Docs(unittest.TestCase):
    REFS = PLUGIN / "skills" / "build" / "references"

    def test_the_run_is_told_to_sync_and_not_to_merge_by_hand(self):
        deliver, after = (self.REFS / "deliver.md").read_text(), (self.REFS / "after-pr.md").read_text()
        self.assertIn("`harness sync <T>`", deliver)
        self.assertIn("`harness sync <T>`", after)
        for text in (deliver, after):
            self.assertNotIn("merge --no-edit", text)
            self.assertNotIn("merge --abort", text)

    def test_the_glossary_says_how_a_run_catches_up(self):
        text = (PLUGIN / "CONTEXT.md").read_text()
        stale = next(block for block in text.split("\n\n") if block.startswith("**Stale base**"))
        self.assertIn("`harness sync`", stale)
        rounds = next(block for block in text.split("\n\n") if block.startswith("**Review round**"))
        self.assertIn("sync", rounds)


if __name__ == "__main__":
    unittest.main()
