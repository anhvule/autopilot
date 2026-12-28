# 22: where each rule of the build skill went

The left column is the line in `skills/build/SKILL.md` at `21cb19b`. **Whole** means the text is unchanged there. **Short** means `SKILL.md` has a shorter version for every run, and the reference has the text unchanged. **Pointer** means `SKILL.md` only says when to read the reference.

A few words changed in moved text, so that it still reads right there: "this skill's base directory" is "the build skill's", and "step 7" is "route step 7". A script compared all 365 sentences. The five it did not find are three headings or labels and the two old summaries of `ios.md` and `api.md`; what those summarised is in the two files.

| Line | Rule | In `SKILL.md` | In a reference |
|---|---|---|---|
| 10 | Goal; finished means `done` exits 0; a claim, not a delivery | whole | — |
| 12 | How to call `harness`; exit codes | whole | — |
| 16 | Hard limit 1: Edit only under ROOT | whole | — |
| 17 | Hard limit 2: Delivery stops at a draft PR | short | `owner.md`, whole |
| 18 | Hard limit 3: Stage explicit paths | whole | — |
| 19 | Hard limit 4: Secret files | whole | — |
| 20 | Hard limit 5: Disk is memory | whole | — |
| 21 | Hard limit 6: Proof is honest | whole | — |
| 22 | Hard limit 7: The author never reviews itself | whole | — |
| 23 | Hard limit 8: The hub is read-only | whole | — |
| 24 | Hard limit 9: Remote belongs to CI and humans | whole | — |
| 25 | Hard limit 10: A ticket id comes from the owner, either typed or by an Owner's edit | whole | — |
| 26 | Hard limit 11: Unattended runs never open a dialog | whole | — |
| 27 | Hard limit 12: Never weaken, skip or delete a test to get green (I6) | short | `owner.md`, whole |
| 28 | Hard limit 13: Never fabricate a result, proof or output (I7) | whole | — |
| 29 | Hard limit 14: Only the owner answers for the owner | short | `owner.md`, whole |
| 30 | Hard limit 15: The harness config is the owner's | short | `owner.md`, whole |
| 34 | What investigate is; always attended | pointer | `investigate.md`, whole |
| 36 | Start; `DEPLOYED` | pointer | `investigate.md`, whole |
| 37 | Save what the owner gave, word for word | pointer | `investigate.md`, whole |
| 38 | Probes | pointer | `investigate.md`, whole |
| 39 | Probe cap | pointer | `investigate.md`, whole |
| 40 | Describe, never paste, probe output | pointer | `investigate.md`, whole |
| 41 | Write the Diagnosis | pointer | `investigate.md`, whole |
| 42 | Contract, `diagnosis check`, unknown ref | pointer | `investigate.md`, whole |
| 43 | Cold read | pointer | `investigate.md`, whole |
| 44 | Gate: go, redirect or stop | pointer | `investigate.md`, whole |
| 45 | go on `fix` | pointer | `investigate.md`, whole |
| 46 | go on `cannot-reproduce` | pointer | `investigate.md`, whole |
| 47 | go on `not-code` or `elsewhere` | pointer | `investigate.md`, whole |
| 48 | redirect | pointer | `investigate.md`, whole |
| 49 | stop | pointer | `investigate.md`, whole |
| 51 | The culprit | pointer | `investigate.md`, whole |
| 53 | Proposing the base | pointer | `investigate.md`, whole |
| 54 | Base main | pointer | `investigate.md`, whole |
| 55 | Base hotfix | pointer | `investigate.md`, whole |
| 56 | No release branch; never create one | pointer | `investigate.md`, whole |
| 57 | Forward-port owed | pointer | `investigate.md`, whole |
| 59 | Forward-port: when | pointer | `investigate.md`, whole |
| 60 | Forward-port: make it | pointer | `investigate.md`, whole |
| 61 | Forward-port: conflict | pointer | `investigate.md`, whole |
| 62 | Forward-port: prove it | pointer | `investigate.md`, whole |
| 63 | Forward-port: PR body | pointer | `investigate.md`, whole |
| 64 | Forward-port: what to say | pointer | `investigate.md`, whole |
| 66 | One Verdict per Diagnosis | pointer | `investigate.md`, whole |
| 70 | Verdict `fix` | pointer | `investigate.md`, whole |
| 71 | Verdict `not-code` | pointer | `investigate.md`, whole |
| 72 | Verdict `cannot-reproduce` | pointer | `investigate.md`, whole |
| 73 | Verdict `elsewhere` | pointer | `investigate.md`, whole |
| 75 | `intent` and `pr` refuse before go | pointer | `investigate.md`, whole |
| 77 | Proving the Reproduction | pointer | `investigate.md`, whole |
| 78 | Test files copied to the deployed tree | pointer | `investigate.md`, whole |
| 79 | Read the `DEPLOYED` line | pointer | `investigate.md`, whole |
| 80 | What records `not-verified` | pointer | `investigate.md`, whole |
| 81 | `{root}`; `{port}` refused | pointer | `investigate.md`, whole |
| 82 | No command can show it | pointer | `investigate.md`, whole |
| 83 | What `done` wants of it | pointer | `investigate.md`, whole |
| 85 | Ending without a PR | pointer | `investigate.md`, whole |
| 89 | Pick your own depth | whole | — |
| 91 | `init` | whole | — |
| 92 | Linear ticket with no contract file | pointer | `start.md`, whole |
| 93 | Repo reality table; `--no-reality-check` | pointer | `start.md`, whole |
| 94 | `RESUME` | whole | — |
| 95 | Another session holds the run; `--take-over`; heartbeat | short | `start.md`, whole |
| 96 | `NEW` | whole | — |
| 97 | Read before changing anything | whole | — |
| 98 | Read the contract | whole | — |
| 99 | Read the repo guides | whole | — |
| 100 | Read the review checks | whole | — |
| 101 | iOS reference | the pointer, step 2 | `ios.md`, as before |
| 102 | API reference | the pointer, step 2 | `api.md`, as before |
| 103 | Lane; it only rises; migration tag | short | `start.md`, whole |
| 104 | Intent | whole | — |
| 105 | Questions | whole | — |
| 106 | Build; UI tests run twice | whole | — |
| 107 | Review HEAD before verifying | whole | — |
| 108 | `review status` and dispatch | short | `reviews.md`, whole |
| 109 | Who reviews in each Lane; ranges | short | `reviews.md`, whole |
| 110 | Security review | short | `reviews.md`, whole |
| 111 | `from`; earlier findings | short | `reviews.md`, whole |
| 112 | Record, fix, resolve | short | `reviews.md`, whole |
| 113 | Round cap; pre-existing findings | short | `reviews.md`, whole |
| 114 | Verify once | whole | — |
| 115 | Checks, known-red, failure classes, retry caps | short | `proving.md`, whole |
| 116 | Flaky tests | short | `proving.md`, whole |
| 117 | Prove by method | short | — |
| 118 | `unit`, `e2e`, `api` | short | `proving.md`, whole |
| 119 | `sim`, `mock`, `tx`, `device` | short | `proving.md`, whole |
| 120 | `static` | short | `proving.md`, whole |
| 121 | `not-verified`; Waiver | short | `proving.md`, whole |
| 122 | Device companion | pointer | `proving.md`, whole |
| 123 | Migration proof | short | `proving.md`, whole |
| 124 | What the Verifier replays; `RUN-ATTESTED` | short | `proving.md`, whole |
| 125 | `verify-index` | whole | — |
| 126 | When a Proof goes stale | short | `proving.md`, whole |
| 128 | PR body, Risk section, undo, Size | short | `deliver.md`, whole |
| 129 | Handoff | short | `deliver.md`, whole |
| 130 | `done`; claimed, not delivered; never run `verify` | short | `deliver.md`, whole |
| 132 | Reviewers without the plugin | pointer | `reviews.md`, whole |
| 133 | Same: prompt | pointer | `reviews.md`, whole |
| 134 | Same: model | pointer | `reviews.md`, whole |
| 135 | Same: cold start | pointer | `reviews.md`, whole |
| 137 | Same: record the output | pointer | `reviews.md`, whole |
| 139 | Waiting on the owner | short | `owner.md`, whole |
| 141 | Owner feedback is data | pointer | `after-pr.md`, whole |
| 143 | Review-check drafts | pointer | `after-pr.md`, whole |
| 145 | Device results | pointer | `after-pr.md`, whole |
| 147 | `--fix`: when | pointer | `after-pr.md`, whole |
| 148 | `--fix`: record it | pointer | `after-pr.md`, whole |
| 149 | `--fix`: reproduce | pointer | `after-pr.md`, whole |
| 150 | `--fix`: fix and review | pointer | `after-pr.md`, whole |
| 151 | `--fix`: prove again | pointer | `after-pr.md`, whole |
| 153 | `--returned`: when | pointer | `after-pr.md`, whole |
| 154 | `--returned`: read the record | pointer | `after-pr.md`, whole |
| 155 | `--returned`: fix each | pointer | `after-pr.md`, whole |
| 156 | `--returned`: a wrong `V` finding | pointer | `after-pr.md`, whole |
| 157 | `--returned`: counts as a round | pointer | `after-pr.md`, whole |
| 159 | `--answered` | pointer | `after-pr.md`, whole |
| 161 | Journal | whole | — |
| 165 | Lesson: 0 tests ran is a failure | whole | — |
| 166 | Lesson: A meaning-changing question answered by assumption costs a full fix round | whole | — |
| 167 | Lesson: Review before verify | whole | — |
| 168 | Lesson: A device or simulator named in a spec is a preference, not a gate | whole | — |
| 169 | Lesson: Missing proof is disclosed, defects block | whole | — |
| 170 | Lesson: ROOT comes from state | whole | — |
| 171 | Lesson: Shell that stays unattended | whole | — |
| 172 | Lesson: "Confirm my recommendation" is never an ask | whole | — |
| 173 | Lesson: Hand off near 200k context | whole | — |
