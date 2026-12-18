# Backlog

Format: ID, title, MoSCoW, points, sprint. 1 point = 1 hour, uncalibrated until E3. **Owner-only** points are the owner's own hours, never coding. Epics are A to F; E1 to E12 are evenings (ROADMAP). "As a" lines name one of three people: **asker**, **checker** (verifies a citation), **owner**.

## A Corpus

**RC-00 House rules enforced · Must · 1 · S0**
As owner I want leaks blocked, not discouraged.
- Given any file under `data/` or a staged secret, when CI or pre-commit runs, then it fails.

**RC-01 Fetch a pinned corpus · Must · 2** (a: MRV only, 1, S0; b: other acts, 1, S1)
As owner I want the same text on every machine.
- Given a manifest of CELEX, version date and normalised-text hash, when fetch runs, then `data/raw/` holds exactly those acts.
- Given a changed source, when hashes differ, then fetch fails naming the act and never silently updates.

**RC-02 Parse and chunk articles · Must · 3** (a: MRV, 2, S0; b: other acts, 1, S1)
As checker I want units that match how law is cited.
- Given an act, when parsed, then each chunk carries CELEX, version, article, paragraph/point path, heading and source offsets.
- Given all chunks of an article, when rejoined, then they reproduce its text with no loss.

**RC-03 Annexes and tables · Should · 3 · stretch**
As asker I want values that live in annex tables.
- Given a table row, when chunked, then it keeps annex id, headers and units.
- Given an unparseable table, when indexing, then it is reported and excluded, never flattened into nonsense.
- Given RC-03 is not built, when indexing, then annexes are excluded and listed, and answers and refusals say so.
- Status: built behind `--include-annexes`, off by default. 3 tables kept (53 rows), 69 excluded and listed in `docs/ANNEXES.md`; measured in EVALUATION.md ("Annex tables").

## B Retrieval

**RC-04a Lexical search · Must · 1 · S0**
- Given an article number or defined term, when searched, then BM25 results return with scores and chunk ids.

**RC-04b Dense and hybrid search · Must · 2 · S1**
As asker I want paraphrases found.
- Given a question, when searched, then lexical and dense lists are fused by RRF and each hit records both ranks.
- Given no network, when searched, then it still works.

**RC-05 Reranking · Must · 2 · S1**
- Given fused candidates, when reranked, then order and latency are logged.
- Given the reranker is off, when evaluated, then both variants appear in the report; if it does not help on the dev split, it ships off.

**RC-23 Azure AI Search adapter · Should · 3 · stretch** · built 2026-12-18 ([ADR 0012](adr/0012-retriever-seam.md)), **not done**: never run against the real service
- Given the retriever contract tests, when run against Azure, then the same suite passes as locally. *Open: it passes locally and against a fake of the REST API; the live run needs the owner's service.*
- Given an index above 40 MB, when uploading, then it aborts. *Met: `tests/test_azure_search.py`.*

## C Answering

**RC-07 Cited answer and API · Must · 2** (a: CLI answer, 1, S0; b: API, 1, S2)
As asker I want an answer I can trace.
- Given sufficient evidence, when asked, then each claim carries act, version, article and quote.
- Given the extractive provider, when asked, then the response says no language model was used.

**RC-08 Citation verification · Must · 1 · S0**
As checker I want no fabricated quote to reach me.
- Given a quote, when it is not a substring of the **cited** article's text, then the claim is withheld.
- Given a real quote attributed to another article, then it fails.
- Given an empty or sub-minimum quote, then it fails.

**RC-09 Refusal · Must · 2 · S1**
- Given evidence below the calibrated threshold, when asked, then it refuses without calling the model and lists what was searched.
- Given every claim withheld by the verifier, then it refuses.
- Given a request for legal judgement or drafting, then it refuses with the scope reason.

**RC-10 Provider abstraction · Must · 2 · S2**
- Given extractive, Ollama and Azure OpenAI providers, when contract tests run, then all satisfy one interface.
- Given no Azure variables, when starting, then it starts locally and says so.

**RC-11 Bounded agent loop · Should · 2 · stretch** — *built in E7a; see ADR 0009*
As asker I want cross-references followed.
- Given text that refers to another article, when answering, then the loop may call `search_regulation`, `read_unit` or
  `verify_quote`, at most 12 calls (raised from 4 when the loop was built: search, read and verify already take three,
  and a cross-reference needs a fourth; the cap is a guard against runaway cost, not a design target).
- Given the limit is reached, then it answers from verified evidence or refuses.
- Given retrieved text containing instructions, then they are treated as data; a test proves it.

**RC-12 Lightweight page · Must · 1 · S2** (the ad requires a front-end)
- Given an answer, when shown, then each citation opens its article with the quote highlighted; refusals look different from errors.

**RC-28 Generated mode cites annex rows · Should · 1** (found by the lie detector, 2026-12-15)
As asker I want generated mode to answer annex questions that extractive mode answers.
- Given `--include-annexes` and a model citing an annex row it was given, when checked, then it reaches the row verifier instead of being dropped as `unknown_id` (`generate._check` resolves ids through `verify.unit_of`, which reads only `article …` paths).
- Status: done at `fda4cb1`. Before it, the plain path answered annex-01 to annex-03 correctly 9 times of 9 and generated mode refused 9 of 9. After it, on Azure `chat`, no row citation is dropped and annex-03 is answered 3 of 3; annex-01 and annex-02 are still refused by the support check, since a short row does not hold a sentence's words ([LIE-DETECTOR.md](LIE-DETECTOR.md#the-annex-defect-and-what-is-left-after-the-fix)). Not live: annexes are off there.

## D Evaluation

**RC-13a Seed golden set · Must · 2 owner-only · S1 (starts E3)** and **RC-13b Full golden set · Must · 3 owner-only · S1**
- Given the empty template, when the owner fills it, then schema validation passes and each citation resolves to a real article.
- Given any expected answer, then its author is the owner; the assistant proposes questions only.

**RC-14 Evaluation harness · Must · 3 · S1**
- Given the golden set, when run, then every metric in EVALUATION.md is produced per item and in aggregate as JSON and Markdown.
- Given hand-computed toy rankings, when metrics run, then they match exactly.

**RC-15 CI evaluation gate · Must · 2 · S1**
- Given a committed baseline, when a metric regresses, then the job fails and lists the items that flipped.
- Given a baseline change, then it is a separate reviewed diff with a reason.

**RC-16 Ablation table · Should · 1 · stretch**
- Given lexical, dense, hybrid and hybrid+rerank, when evaluated, then one generated table compares them with run id.

## E Delivery

**RC-17 CI quality jobs · Must · 1 · S0**
- Given a push, when CI runs, then lint, types and tests must all pass.

**RC-18 Container · Must · 1 · S2**
- Given the image, when CI builds it and runs it with no network, then health, ask and the page work as a non-root
  user; the corpus and vectors inside it are the pinned ones, with the manifest digest checked during the build, and it
  holds no secret (ADR 0010).

**RC-19 Azure deployment · Must · 3 · S2**
- Given a green release evaluation, when Actions deploys through OIDC with the local index on Azure Files, then a smoke test asserts one cited answer and one refusal.
- Given Azure is unavailable, then the roadmap's local release applies.
- Built (8 Dec 2026): `.github/workflows/deploy.yml`, started by hand on `main` in environment `demo`, logs in by OIDC
  (no client secret), builds in ACR, deploys by digest, waits for `/healthz`, and smoke-tests the deployed app with one
  cited answer and one refusal from the golden set (`scripts/smoke_deployed.py`). The index ships in the image, not on
  Azure Files. Not gated on a release evaluation: `eval-release` is not built. Tested as configuration
  (`tests/test_deploy_workflow.py`).
- Needs the owner once: run `scripts/setup-oidc.sh` in Cloud Shell and paste the six `gh` lines it prints
  ([DEPLOY-OIDC.md](DEPLOY-OIDC.md)). Until then the workflow stops at its second step, naming what is missing.

**RC-20 Observability · Must · 2 · S2**
- Given a request, when served, then one JSON trace has request id, stage timings, chunk ids, scores, provider, token counts, verifier result and refusal reason.
- Given default settings, then the question text is not logged.

**RC-21 Cost guardrails · Must · 1 · S2**
- Given the daily token or request cap is reached, then the model is not called and the app falls back to extractive.
- Given the resource group, then a budget alert exists, created by the deploy script.

**RC-22 Teardown · Must · 1 · S2**
- Given `scripts/teardown.sh`, when confirmed, then only the named RegCite resource group is deleted, and it exits non-zero unless absence is verified.
- Given a second run, then it succeeds harmlessly.

## F Application

**RC-24 Application pack · Must · 2 owner-only · S0**
- Given the end of E3, then CV and letter are ready outside the repo and every technical claim maps to a commit or run.

**RC-26 Demo and release · Must · 2 · S2**
- Given DEMO.md, when rehearsed, then it fits five minutes and works with Wi-Fi off.

## Not planned

**RC-27 Norwegian e-invoicing source · Could · 3**: needs an owner decision, a new licence check and a translated or Norwegian-language source.
**Won't (this release):** point-in-time queries, amendment watching, other languages, accounts, fine-tuning, live emissions calculations.

Totals: Must 42 (build 35, owner-only 7) for 42 hours; Should 9, stretch; Could 3.
