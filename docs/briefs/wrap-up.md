# BRIEF: RegCite v1.0 — the finish line, and nothing past it

Repository: C:\Users\harrk\Coding projects\regcite, `main` at `42931c2` (or later), clean, CI green.
Live app: revision `regcite--0000014`, commit `b64b328`. Main is three commits ahead (`f444c67` configuration,
`da9a323` translated-eval gate, `42931c2` agents).

RegCite has been in progress for two weeks and has stopped being a project and become a habit. This slice ends it.
**After it, no feature work.** Every idea that is not already built goes in `docs/NEXT.md` with a one-line reason and
a rough size, and stays there. The word for this slice is *finish*, not *improve*.

## Before you start

Run the `brief-check` agent on this file and print its verdict. If it REJECTs, fix the brief in
`docs/briefs/wrap-up.md` (commit it there first, verbatim) and say what you changed. Then proceed.

## 1. One consistency pass over everything user-facing

Run the `rules-check` agent over the whole change since `faa6add` (the last time docs and deploy were reconciled), and
fix every FAIL it reports, in the code or in the document, whichever is wrong. Then check by hand, against the running
code and the committed records, every number that appears in `README.md`, `DEMO.md`, `docs/ENGAGEMENT.md`,
`docs/DEPLOYED.md`, `docs/EVALUATION.md` and `docs/FIELD-NOTES.md`: test count, passage count, item counts, the
generated and extractive records, the ablation and Swedish figures. A number that does not match its committed run is
corrected, with the source named. Report how many you found wrong.

## 2. Deploy main, and verify the live thing, from outside

`gh workflow run deploy.yml --ref main`. When it is green, from the public URL only:

- `/healthz` names the new revision and `main`'s commit;
- one extractive answer and one refusal; one generated answer through `azure:chat`; the page shows both mode records;
- `--translate-question` is exercised if the live page offers it, otherwise say it is CLI-only;
- `/metrics` answers.

Rewrite `docs/DEPLOYED.md` from what the app said, with the digest, revision, commit, date, and the rollback image.

## 3. Say plainly what was not done

`docs/NEXT.md`: the items that were considered and not built, each with why and a size — golden set to 100 and a
second annotator (kappa unmeasured), adversarial set, concurrency test, nightly eval, authentication and history,
working-paper export, cost in `/metrics`, API key and rate limit, the Swedish glossary, `maritime-wide` as default,
Azure AI Search (RC-23), and the teardown-and-redeploy rehearsal if it was not done (see 5). Do not invent estimates
beyond small / medium / large.

`README.md` gets a short "Status" section at the top: what it does, what is measured, and the two limits that matter —
one annotator, and a corpus of three acts. A reader should know what they are looking at in ten seconds.

## 4. Tag it

Annotated tag `v1.0.0` on the final commit with a message listing the measured figures that are in the repository
(each linking to its committed record) and the limits above. Push the tag. Do not create a GitHub Release page; the
tag and `docs/NEXT.md` are enough.

## 5. Teardown rehearsal: ask, do not guess

The rehearsal is destructive: it deletes the live app. **Do not run it.** Instead:
- read `scripts/teardown.sh` and say exactly what it deletes, including whether anything outside the container app,
  its environment and the registry would go with it (the Azure OpenAI resource must not);
- check that the redeploy half is real: that `deploy.yml` can recreate everything the teardown removes, or list what
  it cannot;
- write the finding in `docs/DEPLOYED.md` under "Teardown". Mark the rehearsal as *not run*, with the reason, unless
  Kris has said yes in writing in this session.

## Exit criteria

- `rules-check` returns PASS on the pass; every number in the user-facing docs matches a committed record.
- Live revision serves `main`'s commit; the four live checks above pass; `DEPLOYED.md` rewritten.
- `docs/NEXT.md` exists and `README.md` has its Status section.
- Tag `v1.0.0` pushed. Tests green, ruff clean, CI green.

## Rules

No new feature, no new dependency, no new profile. Do not weaken a test. Do not read `.env.local`. `uv run` only. If
you find a real defect while checking numbers, fix it with a failing test first; if it needs more than an hour, write
it into `docs/NEXT.md` and move on.

## Added after brief-check (REJECT, 2026-12-17)

`brief-check` rejected the brief as first committed (58a53be) on *what not to touch* and *stop and report*. These
lines close those gaps; nothing above is changed.

- **What does not change.** The golden sets, the committed run records under `corpus/` and `docs/runs/`, and the eval
  baselines. When a doc and its record disagree, the record wins and the doc is corrected; no eval is re-run to make a
  number fit. No Azure resource or app setting is changed except the image, by `deploy.yml`. `scripts/teardown.sh` is
  never run.
- **Order.** Fixes from section 1, `docs/NEXT.md` and the Status section are committed and pushed to `main` first;
  then the one deploy. `docs/DEPLOYED.md` is written after it, in a docs-only commit, and needs no second deploy. The
  tag goes on that final commit; `/healthz` names its parent, and `DEPLOYED.md` says so.
- **Live cost.** One generated question through `azure:chat`, no more. The rollback image is the one the deploy run's
  summary names as "Before this run".
- **Base.** `faa6add` exists: it is the commit the previous `DEPLOYED.md` names as live on 2026-12-10.
- **Stop early.** Stop and report without tagging if CI or the deploy is still red after one fix, if a live check
  fails, or if `rules-check` still FAILs after one round of fixes. A defect that needs more than one failing-test-then-
  fix cycle goes in `docs/NEXT.md` instead.
- **Section 5.** No written yes has been given in this session: the rehearsal is recorded as not run.

## Stop and report

How many numbers were wrong; every `rules-check` FAIL and what it was; the live checks with their output; the
teardown finding; the tag. One line: what a reviewer would see first when they open the repository.
