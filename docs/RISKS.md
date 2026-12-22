# Risks

L/I = likelihood/impact, judged low, medium or high.

| ID | Risk | L | I | Mitigation |
|---|---|---|---|---|
| R1 | Azure OpenAI refused or quota is zero | M | M | Check on E1. Extractive and Ollama run everything; the Azure provider keeps contract tests; README says "not run on Azure OpenAI" if so. |
| R2 | AI Search Free too small or deleted (50 MB, 3 indexes, inactivity deletion) | M | M | 384 dimensions, one index, 40 MB abort, rebuild script, local index as reference. |
| R3 | Corpus licensing | L | M | See below. |
| R4 | Golden set too small | H | H | Report n and intervals; gate on flips; owner adds items; never claim general legal accuracy. |
| R5 | Owner has no time for the oracle | H | H | 5 owner-only hours (RC-13a/b) scheduled E3 to E7; RC-24 adds 2; Sprint 1 cannot close without it; no substitute author. |
| R6 | Two-week overrun: 42 points, 42 hours, no slack | H | H | Two off evenings, fixed cut order, E3 submission; week-one subset in ROADMAP. |
| R7 | Verbatim quote, wrong conclusion | M | H | Citation accuracy, coverage and blind owner support review; answer shows its quote. |
| R8 | "Built for the ad" | H | M | See below. |
| R9 | Law changes after the snapshot | M | H | Version date on each citation; fetch fails on drift; a "not current law" notice. |
| R10 | EUR-Lex layout or availability breaks fetch | M | M | Pinned normalised hashes, parser fixtures written by hand, CI cache, fail loudly. |
| R11 | Tables parse wrongly | H | H | Excluded until RC-03 (Should); then exclude and report what cannot parse. Refuse, and say annexes are not indexed. |
| R15 | No local Docker: container faults surface late | M | M | CI builds from E9; small Dockerfile; demo runs without a container. |
| R16 | Azure demo lacks AI Search, which the ad's vector-search focus may expect | H | M | The adapter is built (RC-23, [ADR 0012](adr/0012-retriever-seam.md)), not measured, and not what the live app runs; say all three. |
| R12 | Public endpoint abused | M | M | Extractive default. In the code, not yet deployed: a per-client rate limit on model-calling requests and an optional API key (`src/regcite/serve.py`, [DEPLOYED.md](DEPLOYED.md#the-guard-on-model-calling-requests-in-the-code-not-live)); the live app runs a commit without them. |
| R13 | Prompt injection | L | M | Read-only tools, verifier outside the model, test. |
| R14 | Threshold overfits | M | H | Dev/gate split assigned before any run. |

## R3: licensing

EUR-Lex's [legal notice](https://eur-lex.europa.eu/content/legal-notice/legal-notice.html) allows commercial and non-commercial reuse of its legal documents unless otherwise specified; consolidated texts are CC BY 4.0, requiring acknowledgement and indication of changes. Redistribution looks permitted; the repository still carries no corpus.

- Attribute "© European Union, EUR-Lex" in the page and README; say that text was chunked.
- Show that only the Official Journal is authentic.
- ASSUMPTION: no manifest act contains separately licensed third-party material (for example ISO text). The owner confirms per act when pinning.
- ASSUMPTION: low-volume scripted fetching is acceptable. EUR-Lex/Cellar reuse documentation confirms it in RC-01; otherwise use the official webservice.

## R8: credibility

It **was** built partly for the ad; pretending otherwise would be the real problem. The answer is evidence:

- the README states the motive, duration and AI assistance;
- the second consumer, Freight-emissions-intelligence, has its own need; no integration is claimed until it exists;
- commits, red CI runs and rejected alternatives stay visible;
- the owner's oracle is work the assistant could not do;
- no production users, scale or accuracy beyond a run are implied.

## Disagreements with the brief

1. **Azure OpenAI gating** is dated: no registration form is needed except for limited-access models and modified guardrails. Quota and billing are likelier blockers. The fallback remains right.
2. **"Free tier only"**: Azure OpenAI is consumption-billed (assumed). Alternative: credit with an owner-set cap, or Ollama.
3. **Norwegian e-invoicing** is outside the stated corpus. Recommended: refuse. Alternative: RC-27.
4. **Answer quality in every CI run**: without a key, a PR cannot cheaply gate an LLM. Alternative chosen: ADR 0005's second gate.
5. **Refusal precision alone** rewards rarely refusing; recall and coverage added.
6. **Scope versus time**: Musts fit 42 hours only with RC-03, 11, 16 and 23 as stretch. Support review and diff reading are unbudgeted. Alternative: make RC-19 stretch too.
7. **`.gitignore`** covers less than the `data/` rule; RC-00 fixes it.
