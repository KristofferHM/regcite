# BRIEF: RegCite — make the repo drive itself the way the agents actually work

Repository: C:\Users\harrk\Coding projects\regcite, `main` at the commit after A2b, clean, CI green.
This slice adds the Claude Code configuration the project has been missing: path-scoped rules, a
settings file with an allowlist and one deterministic hook, and — the point of the exercise — a way for an
unattended session to never park on a question. Read `.claude/` conventions in the Claude Code docs first and keep
everything minimal.

## 1. `.claude/rules/` — rules that load only where they apply

Four short rule files, each with `paths:` frontmatter so it is read only when matching files are in play:

- `evidence.md` — for `src/regcite/verify.py`, `generate.py`, `answer.py`, `entailment.py`, `compare.py`:
  a quote is verified at its offsets or it is not shown; never widen a verifier to make a test pass; no
  translated evidence; a refusal names what was missing.
- `corpus.md` — for `corpus/**`, `data/**`, `scripts/fetch_*.py`: digests are reviewed edits, never written by a
  script; a CELEX is verified against Cellar before it is added; `maritime` is the default profile and its
  numbers stay comparable.
- `docs.md` — for `docs/**`, `README.md`: every number links to a committed run; write the finding, not the
  adjective; a document is rewritten when the thing it describes changes.
- `tests.md` — for `tests/**`: a test is never weakened to go green; no network in tests; no secrets in
  fixtures; a new rule gets a failing case first.

Each ≤ 30 lines. No rule may repeat what `CLAUDE.md` already says; they are the path-scoped detail.

## 2. `.claude/settings.json` — the guardrails outside the prompt

- A permissions allowlist for the read-only and verification commands this project actually uses:
  `uv run pytest`, `uv run ruff check`, `uv run regcite …`, `git status`, `git diff`, `git log`, `gh run list`,
  `gh run view`. Deny `Read` on `.env.local` and `.env.*` (the key lives there), and deny `Bash(rm -rf*)`.
- One `PostToolUse` hook on `Edit|Write` for `*.py` that runs `ruff format` then `ruff check --fix` on the
  edited file only, and reports nothing when clean. Put the script in `.claude/hooks/`; it must work under the
  git-bash shell on this machine and exit non-zero only when ruff does.
- A short `statusline` is optional; skip it if it adds a dependency.

## 3. Unattended sessions must not park

The failure this prevents: a session stops on a question for hours with the tree uncommitted. Add
`.claude/skills/unattended/SKILL.md` with `disallowed-tools: AskUserQuestion` and body that says: when a
decision is needed, apply the pre-registered rule; if there is none, append the question and the default you
are taking to `DECISIONS-PENDING.md` at the repo root and continue. Add the same `disallowed-tools` line to a
`.claude/agents/` entry? No — keep it to the skill, and say in `docs/WORKING-WITH-CLAUDE.md` how to enable it
(a session that starts with that skill loaded, or the message "use the unattended skill").

## 4. `docs/WORKING-WITH-CLAUDE.md`

One page: how this repo is driven. The loop — a written brief with the exit criteria and the falsifier fixed
in advance; a session run unattended; commits at commit boundaries so a limit hit lands on a green tree;
verification from outside the app, not from the repo; the rules in `.claude/rules/`; the unattended skill; the
hook. Link it from `ENGAGEMENT.md`'s handover section and from `README.md`.

## 5. Tests

- `tests/test_claude_config.py`: `.claude/settings.json` parses; every `paths:` glob in `.claude/rules/` is a
  valid glob; the hook script exists; no allowlist entry exposes `.env`; the unattended skill declares
  `disallowed-tools: AskUserQuestion`; every rule file is ≤ 30 lines.
- Nothing in the repo's existing tests may break, and `scripts/check_leaks.py` must still pass (no secret in
  any new file).

## Exit criteria

- The four rules, settings.json, hook, unattended skill, WORKING-WITH-CLAUDE.md, tests, links from README and
  ENGAGEMENT.md. Tests green, ruff clean, CI green, pushed. No deploy needed (nothing user-facing changed).

## Rules

Do not add a plugin or a dependency. Do not read `.env.local`. `uv run` only. Keep every file short — a
configuration nobody reads is configuration that does not exist.

## Stop and report

What each rule scopes; what the hook runs and how long it takes; what the unattended skill changes about a
session; and the one thing in the old configuration that was actually costing you time.

## 6. Briefs live in the repository, not in a scratch folder

The written briefs that drive this work have lived in a temporary folder outside the repo. That folder is
pruned after a day of idleness, and the briefs are gone: this one survived, the earlier ones did not. A project
whose instructions are ephemeral cannot be reproduced by a stranger, which is the claim `docs/STRANGER-TEST.md`
makes.

Create `docs/briefs/` and commit this brief there as `docs/briefs/claude-config.md` (copy the text; do not
summarise it). Add one line to `docs/WORKING-WITH-CLAUDE.md` saying that every brief is committed here before
a session starts. Do not invent the older briefs — note in the same file that the March–December briefs
pre-date this practice and are not in the repository.
