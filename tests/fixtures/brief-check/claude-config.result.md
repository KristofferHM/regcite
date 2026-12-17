Checking the brief against the repo; here is the report.

## brief-check: docs/briefs/claude-config.md

| check | verdict | evidence (quoted) |
|---|---|---|
| exact files | MET | "`.claude/rules/` … `evidence.md` … `corpus.md` … `docs.md` … `tests.md`", "`.claude/settings.json`", "Put the script in `.claude/hooks/`", "`.claude/skills/unattended/SKILL.md`", "`docs/WORKING-WITH-CLAUDE.md`", "`tests/test_claude_config.py`", "`docs/briefs/claude-config.md`". Every `src/regcite/*.py` file it names exists. Two references are loose: the hook script has no filename, and "`ENGAGEMENT.md`" is really `docs/ENGAGEMENT.md`. |
| exit criteria | MET | "The four rules, settings.json, hook, unattended skill, WORKING-WITH-CLAUDE.md, tests, links from README and ENGAGEMENT.md. Tests green, ruff clean, CI green, pushed. No deploy needed" |
| falsifier / pass rule | MET | This brief builds without measuring. It names the tests that must pass: "every `paths:` glob … is a valid glob; the hook script exists; no allowlist entry exposes `.env` … every rule file is ≤ 30 lines", "Nothing in the repo's existing tests may break, and `scripts/check_leaks.py` must still pass". |
| what not to touch | MET | "Do not add a plugin or a dependency. Do not read `.env.local`. `uv run` only.", "No deploy needed". It does not mention golden sets, `corpus/` or `src/`, but the secrets, dependency and deploy limits are named. |
| stop and report | MET | "What each rule scopes; what the hook runs and how long it takes; what the unattended skill changes about a session; and the one thing in the old configuration that was actually costing you time." |

Open questions:
- `CLAUDE.md` does not exist anywhere in the repo, but the brief says "No rule may repeat what `CLAUDE.md` already says". The session cannot do that check. Default if unattended: skip the check, keep the rules short, and log it in `DECISIONS-PENDING.md`.
- The brief says `ENGAGEMENT.md` and "ENGAGEMENT.md's handover section". The file is `docs/ENGAGEMENT.md`, and its "## Handover: the first hour for a new engineer" section exists. Default if unattended: link from that section of `docs/ENGAGEMENT.md`.
- The hook script's filename and how it gets the edited file path are not given. Default if unattended: `.claude/hooks/ruff-py.sh`, which reads the path from the hook's stdin JSON using only bash and `uv run python`, with no new dependency.
- "The one thing in the old configuration that was actually costing you time" assumes an old configuration. The repo has no `CLAUDE.md`, and the brief names no previous settings or hooks. Default if unattended: report "none identified" and don't invent one.
- The branch and push target are not stated, only "pushed". Default if unattended: commit to `main` at each green boundary and push normally, with no force push.
- Whether `.claude/skills/unattended/SKILL.md` and `.claude/rules/docs.md` should be created or amended is unclear, because both already exist. Default if unattended: amend them to meet the brief and don't duplicate them. This reflects the repo's state before the run, so I'm not counting it as a gap.

VERDICT: REJECT
- Say whether a `CLAUDE.md` is to be created, or drop the "no rule may repeat `CLAUDE.md`" constraint.
- Change `ENGAGEMENT.md` to `docs/ENGAGEMENT.md`.
- Name the hook script file, for example `.claude/hooks/ruff-py.sh`.
- Replace the "old configuration" report item with something the session can answer, or say to answer "none" when there is no old configuration.
- Add an explicit do-not-touch list: `src/`, `corpus/` (including the golden sets), and existing tests apart from the new file.
