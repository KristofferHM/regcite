# Working with Claude: how this repository is driven

This repository is built by Claude Code sessions working from written briefs, with the owner
reviewing the results: 38 of the 68 commits up to `b64b328` carry a Claude co-author line (`git log`).
This page is the loop, and the configuration in `.claude/` that holds it in place.

## The loop

1. **A written brief, before the session.** It names the files, the exit criteria, what not to
   touch, and the falsifier or pass rule, all fixed before anything is run, so that the result
   cannot redefine success. It ends with a stop-and-report: what the owner wants to read back.
   **Every brief is committed in [`docs/briefs/`](briefs/) before its session starts.** The briefs
   before [`claude-config.md`](briefs/claude-config.md) pre-date this practice: they lived in a
   scratch folder that was pruned, and they are not in the repository.
   Their results are, in the commits and the docs. A brief is committed as written, except that
   paths on the owner's machine are replaced by `this repository` or `<scratch>`.
2. **The session runs unattended** (below): it does not stop to ask.
3. **Commits at commit boundaries.** Each green step (tests, ruff, mypy) is committed as it is
   reached, so a usage limit or a crash lands on a committed, green tree, never on a half-edit. A
   record (`corpus/*.json`) is made on a clean checkout and committed after the code it measures,
   naming that commit.
4. **Verification from outside.** A claim about the deployed app is checked against the live app
   (`/healthz`, `X-RegCite-Commit`, a real request), not against the repository. A claim about a
   measurement links to the committed run. CI is the gate, not the session's own word.
5. **The stop-and-report** gives the real numbers, including the bad ones, and what was not done.

## What is in `.claude/`

- **[`rules/`](../.claude/rules/)**: four short rules, each loaded only when matching files are
  in play (`paths:` frontmatter). `evidence.md`: the verifier, generation, answering, entailment
  and comparison code; a quote verifies at its offsets or is not shown. `corpus.md`: `corpus/`,
  `data/`, the fetch scripts; digests and golden sets are reviewed edits. `docs.md`: `docs/` and
  the README; every number links to its run. `tests.md`: `tests/`; a test is never weakened to pass.
- **[`settings.json`](../.claude/settings.json)**: the guardrails that hold whatever the prompt
  says. An allowlist of the verification commands (`uv run pytest`, `ruff check`, `mypy`,
  `uv run regcite ...`, read-only `git` and `gh run`). A deny on reading `.env`, `.env.local` and
  `.env.*`, where the keys live, on shell commands that name `.env.local`, on `--write-baseline`
  (a baseline is rewritten by hand, as its own commit), and on `rm -rf`. A Bash deny is a
  tripwire, not a wall: a shell can build a file name the pattern does not see. Personal settings
  go in `.claude/settings.local.json`, which git ignores.
- **[`hooks/ruff.sh`](../.claude/hooks/ruff.sh)**: after every `Edit` or `Write` of a `.py` file,
  `ruff format`, `ruff check --fix`, and `ruff format` again, on that one file. Silent when clean;
  exit 2 with ruff's report, which Claude reads, only when ruff finds what it cannot fix. Most of its
  cost is `uv run` starting; it was not timed for a record (`tests/test_claude_config.py` runs it on
  real files).
- **[`skills/unattended/`](../.claude/skills/unattended/SKILL.md)**: a session that cannot ask.
  `disallowed-tools: AskUserQuestion` removes the question tool; the skill says what to do instead:
  apply the pre-registered rule (brief, rules, ADRs, gates), or take the safe default, append the
  question and the default to `DECISIONS-PENDING.md` at the root, and continue.

## The two checking agents

Both are read-only (`Read`, `Grep`, `Glob`), adapted from claude-code-best-practice
([ATTRIBUTION.md](ATTRIBUTION.md)), and run headless so that they load from `.claude/agents/`:

```
claude -p --agent brief-check "Check this brief: docs/briefs/<brief>.md."
claude -p --agent rules-check "Check this change: <file>.diff."
```

- **`brief-check`, before a session starts**, on every new brief in `docs/briefs/`: exact files,
  exit criteria, a falsifier fixed in advance, what not to touch, a stop-and-report. It lists the
  open questions an unattended session would have to guess, with the default it would take.
  ACCEPT or REJECT. Fix a REJECT in the brief, not in the session.
- **`rules-check`, before a change is committed** that touches evidence, corpus, tests or docs:
  one verdict per rule of `.claude/rules/`, the ADRs and the EVALUATION gates, each with the file
  and line it rests on. It reads a diff (`git diff > change.diff`, or `git show <commit>`), since
  it cannot run git. Any FAIL is fixed or argued in the commit message, never ignored.

What they said on this repository, committed as fixtures and held by `tests/test_claude_config.py`:
`rules-check` failed a deliberately bad diff (a weakened verifier test and a script that writes
digests) on five rules, on the first try. On the real A2b commit, 7031a17, it found four FAILs,
two of them real defects: a translated `eval` skipped the "unverified quotes always fail" gate of
ADR 0005, and the README still said no Swedish flag ships. Both were fixed in da9a323, on which it
gives PASS. `brief-check` rejected "improve the retrieval" on all five checks, and rejected
[`claude-config.md`](briefs/claude-config.md) chiefly because the `CLAUDE.md` it refers to does not
exist. Their verdicts come from a language model: a fixture records what one run said.

## Running a session unattended

Start the session with the skill: type `/unattended` first, or say "use the unattended skill" in the
first message. The skill's `disallowed-tools` holds while it is active; a long session that goes on
across many turns should be told again, or run headless, where nothing can be asked:

```
claude -p "Read docs/briefs/<brief>.md and do it. Use the unattended skill." --disallowedTools AskUserQuestion
```

Afterwards, read `DECISIONS-PENDING.md` before the report: each entry is a default the session
chose for the owner, with how to undo it.
