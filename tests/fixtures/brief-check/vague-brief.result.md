## brief-check: vague-brief.md

| check | verdict | evidence (quoted) |
|---|---|---|
| exact files | NOT MET | "Improve the retrieval ... and update the docs to match." It names no file or folder. "the retrieval" and "the docs" are the vague references the check rules out. |
| exit criteria | NOT MET | "so that the answers get better" cannot be checked. It names no tests, gates, commit, push or deploy, and it doesn't say "none". |
| falsifier / pass rule | NOT MET | Absent. There is no metric, threshold, baseline or failure condition. "Better" is left to be defined after the run. |
| what not to touch | NOT MET | Absent. It doesn't protect the golden sets, data, secrets, dependencies or deploys. "Use your judgement on the approach" leaves the scope open. |
| stop and report | NOT MET | Absent. It says nothing about when to stop or what to report. |

Open questions:
- Which code is "the retrieval"? For example, which module, index or ranker. - default if unattended: no rule in `docs/briefs/`, `.claude/rules/`, `docs/adr/` or `docs/EVALUATION.md` decides this from the brief. The session would log it in `DECISIONS-PENDING.md` and change nothing, or make only a flag-off change.
- What does "answers get better" mean, and which metric or golden set measures it? - default if unattended: measure rather than ship. Leave the golden sets and baselines unchanged, and record a baseline only.
- Which "docs" must match? - default if unattended: update no docs, and log the question in `DECISIONS-PENDING.md`.
- May dependencies, models or the index be changed or rebuilt? - default if unattended: no. Add no dependencies, and fetch no models beyond the pinned cache.
- Is a commit, push or deploy expected? - default if unattended: commit only at green boundaries (tests and ruff pass). No push and no deploy.
- What counts as done, and when should the session stop? - default if unattended: stop after the baseline measurement and the `DECISIONS-PENDING.md` entries, then report those entries.

VERDICT: REJECT
- Exact files: name the retrieval files or folders to change and the docs files to update, with paths.
- Exit criteria: state what must be true at the end, such as tests and ruff passing, a commit, a push, or "no deploy".
- Falsifier / pass rule: fix the metric, the golden set, the baseline and the threshold before the run, plus what result counts as failure.
- What not to touch: list the golden sets, data, secrets, dependencies, deploys and any other off-limits files.
- Stop and report: say when to stop, and what to report, including the `DECISIONS-PENDING.md` entries.
