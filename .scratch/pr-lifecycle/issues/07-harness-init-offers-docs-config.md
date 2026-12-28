# 07: harness-init offers docs config and doctor checks it

**What to build:** Setting up the docs pass is one confirmation, and a typo can't silently switch it off. `harness-init` offers the docs section with suggested watch rules from what repo inspection found (for example an OpenAPI file, a CLI's README section, a public schema folder), and writes it only on the owner's yes. `doctor` fails when a watched glob matches no file at base or a doc path doesn't exist. See roadmap capability D and spec stories 43–44.

**Blocked by:** 06 (docs pass gate)

**Status:** done

**Decided by the owner, 2026-12-28:**

- Only a clear match is suggested: an OpenAPI/Swagger file, a schema folder or a CLI folder (`bin/`, `cli/`), each with a doc about it, or a README with a heading about it. `README.md` is never the fallback. No clear doc: no suggestion.
- `doctor` fails on any unknown key under `[docs]` and names it: `wach` for `watch` would switch the check off without a word.

**Settled by the overseer's brief, 2026-12-28:**

- `inspect` prints the suggestions under `docs_watch`. `bootstrap --set "docs.watch.<glob>=<doc path>"` writes one rule and an empty value removes it. Any other `docs.` key is a usage error.
- `doctor` checks against the tracked files of the configured remote base, or of the local base branch when the remote one is not here. It uses the gate's own matching (`docs_pass.split`), so case does not count and `./docs/api.md` fails.
- A section that is no table (`docs = 1`, `[[docs]]`) was a traceback, for every section. It is a usage error that names the section and the file.
- Dropped after the review: `<!--` in a code span or a fence was to be no comment (from 06's review). Telling them apart takes GitHub's own parser. The version built here counted waivers GitHub hides, in four shapes. `<!--` counts as a comment wherever it is, as in 06, and the refusal now says when that is why.

**Choices the brief left open:**

- A doc is about the code when every word of its name is the topic or a neutral word: `api-reference.md` is, `api-roadmap.md` and `capital.md` are not. A README or an index in a folder goes by the folder's name. A README heading is read the same way (`## Commands`, not `## API keys`), outside fences and comments.
- The doc must be in the root, in `docs/` or in the code's own folder. Two docs about the same code give no suggestion: only the owner can say which. A doc of its own comes before a README heading.
- A folder that holds docs too gets one rule for each file type in it (`schema/**/*.sql`), so no suggestion covers a doc.
- A glob that matches only its own doc fails `doctor`: the gate would never ask.
- `[docs]` with an empty `watch` table gets a PASS row. An empty `[docs]` gets no row.
- From #88 (`482ee3e`, `e817c66`): `docs_watch`, the `--set` form and the two doctor messages. Not ported: its matcher, matching a doc by a part of a word (`client.md` for the CLI), and the fallback to `README.md`.

**Known limits:**

- Schema and CLI folders are found in the root and in `src/` only, and an OpenAPI file by its name. The owner can name any other rule.
- `doctor` does not fetch: it reads the remote base as last fetched.
- A waiver is refused, though the owner sees it, below a `<!--` quoted in code. The way out is to put it above.
- GitHub also hides `<![CDATA[…]]>` and `<?…?>`. A waiver in one counts, as it did in 06.
- A glob that contains `=` can be written only by hand.


- [x] Repo inspection reports candidate watch rules when it finds docs next to public surfaces
- [x] `harness-init` offers them and writes the section only after the owner agrees
- [x] `doctor` fails on a glob that matches nothing at base, naming it
- [x] `doctor` fails on a doc path that does not exist, naming it
- [x] A repo with no docs section passes `doctor` as before
- [x] Selftests cover suggestion, both doctor failures and the absent section; `python3 selftest.py` passes; plugin version bumped
