# Next: considered, not built

RegCite stopped at v1.0.0 on 2026-12-17. Nothing below is built under that tag. One item has been
started since: the Azure AI Search adapter (RC-23, [ADR 0012](adr/0012-retriever-seam.md)), whose
remaining steps are listed. Each item says why it matters and a rough size: **small** (a day or less), **medium**
(a few days), **large** (a week or more). These sizes are guesses, not measurements.

## The evaluation

| item | why | size |
|---|---|---|
| Golden set to about 100 items, with a second annotator | 14 items, written by one person. Agreement between two annotators (Cohen's kappa) has never been measured, so the oracle has no error bar of its own. With 12 answerable items, a one-item change is inside any interval the set can give. | large, most of it the annotators' time |
| An adversarial set | Prompt injection in a passage, near-miss questions and questions built to provoke a confident wrong citation are covered only by a few agent scenarios (`corpus/agent-scenarios`), not by a scored set on the answer path. | medium |
| Nightly evaluation | `regcite eval` gates every push, but generated mode is recorded by hand only. A scheduled run would show drift and provider changes as they happen. It needs a key in CI, which the repository has avoided so far. | small to build, then a decision about the key |
| A golden set for `reach` | The REACH and CLP profile answers but has no oracle, so `regcite eval --corpus reach` refuses to run (README). | medium, most of it an expert's time |
| Owner review of the drafted sets | `corpus/golden-sv.yaml` (17 Swedish questions) and `corpus/golden-annex.yaml` (3) were drafted by the assistant and are marked not reviewed. | small |
| The `maritime-wide` baselines on a clean commit | `corpus/eval-baseline-wide.json` and `agent-eval-baseline-wide.json` name `fb7bf8a18492-dirty`: they were written before the profile change was committed, and committed with it. On 2026-12-17 they were reproduced exactly on a clean checkout ([run](runs/wide-2026-12-17.md)), but the files still name the dirty tree. Rewrite them with `--write-baseline` in a commit of their own. | small |

## The product

| item | why | size |
|---|---|---|
| `maritime-wide` as the default | On the 14 items it answers worse: 10/14 against 13/14 ([CORPUS-EXPANSION.md](CORPUS-EXPANSION.md)). First it would need a golden set that asks about the added acts, and a question scoped to the act it names before retrieval. | large |
| A Swedish glossary in the translation prompt | Translating the question raises Swedish from 2/17 to 7/17 against 16/17 for English. Nine items are lost to fair translations in other words than the act's (*amend* for *modify*). A glossary of the acts' own terms is the obvious next try, and it is not measured ([SWEDISH.md](SWEDISH.md)). | small to build, medium to measure honestly |
| Working-paper export | Compliance officers paste answers into internal guidance (ENGAGEMENT.md, question 1). An export with each quote, its CELEX, article path, offsets and the corpus digests would save retyping them. | medium |
| Authentication and question history | The live app is open and keeps no history: traces of the last 100 requests are held in memory only. Accounts and history need storage and a privacy decision, because questions can reveal commercial positions (ENGAGEMENT.md, question 6). | large |
| The API key and rate limit, live | Built in the code: a per-client limit on model-calling requests (10 an hour by default) and an optional `REGCITE_API_KEY`; extractive stays open ([DEPLOYED.md](DEPLOYED.md#the-guard-on-model-calling-requests-in-the-code-not-live)). Not built: a deploy that carries it, the key as a Container Apps secret, a limit shared between replicas or kept across restarts, and a total cap across all clients (a client that rewrites `X-Forwarded-For` counts as a new one). Until a deploy, the live app's generated mode is still open; a budget alert gives notice but does not stop spending. | small |
| Cost in `/metrics` | `/metrics` computes a cost per question only when `REGCITE_PRICE_INPUT_PER_MTOK` and `REGCITE_PRICE_OUTPUT_PER_MTOK` are set. They are not set live, so it reports `null`, "no price configured". Setting them needs a checked price for the Azure deployment. | small |
| Azure AI Search on the real service (what is left of RC-23) | The adapter is built and tested against a fake only. Left, in order: the owner creates the Free service and sets its three variables; `scripts/azure_search_index.py --probe` shows whether vector fields work on that tier; the same script builds the index; the contract suite runs live; the golden set is measured against the local 13/14, with an ablation row. Until then no claim about its quality. The live app would change only by a decision after that. | small |
| A concurrency test | The app runs one replica with an in-memory index and trace buffer. No test sends simultaneous requests, so behaviour under load is unmeasured. | small |

## Operations

| item | why | size |
|---|---|---|
| The teardown-and-redeploy rehearsal | **Not run.** It deletes the live app, and the owner has not said yes in writing. Reading the scripts shows the redeploy is not one step: `deploy.yml` updates an existing app and cannot create one ([DEPLOYED.md, Teardown](DEPLOYED.md#teardown)). | medium, including writing the missing recreate step for generated mode's settings |
| Alerting when `main` is ahead of what is deployed | Field note 1, still open: nothing alerts. Deploying stays a person's decision. | small |
