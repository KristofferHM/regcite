# Evaluation

## Rule: the owner writes the oracle

**The owner alone writes the golden set's expected citations, answerability labels and support judgements. The AI assistant may build the format, validate it and propose candidate questions. It may not supply, complete or correct an expected answer, and no system output may be copied in as one.**

Reason: the assistant also builds the retriever. If it wrote the answers too, the score would measure its agreement with itself, sharing its misreadings of the law. It would look rigorous and mean nothing.

## Authoring protocol

1. Read the act on EUR-Lex, **not** through RegCite, at the manifest's version.
2. Write the question as an operator would ask it, without quoting the article.
3. Record every acceptable citation: CELEX plus article/paragraph or annex point. Several may be valid; grade each 2 (answers it) or 1 (necessary context).
4. For unanswerable items, record why: out of corpus, judgement required, or missing fact.
5. Assign a split **before** running the system: `dev` (tuning) or `gate` (never tuned on), stratified by act and answerability.
6. Commit `authored_by`, date and notes. Re-read everything a day later, before any scores are seen.
7. A later correction needs a commit saying which text proves the label wrong. "The system disagreed" is not a reason.

Target: 12 seed items by E4; 45 by E7, about 30 answerable and 15 unanswerable, with cross-references and near-misses. Five owner hours for 45 items is under 7 minutes each; stop at the count five careful hours produce. Until RC-03 ships, items needing an annex are labelled unanswerable (not indexed), keep their annex citation in the notes, and are relabelled by the owner, with a new baseline, when it does. (RC-03 shipped behind `--include-annexes`, off by default; no item of the 14 needed an annex, so none is relabelled. Its own items are below, under "Annex tables".) This is a planning target, not proof of sufficiency.

```yaml
- id: ""
  split: ""            # dev | gate
  question: ""
  answerable:          # owner
  expected: []         # owner: {celex, unit, grade}
  unanswerable_reason: ""
  authored_by: ""
  authored_on: ""
```

### Candidate questions for owner review, deliberately unanswered

- How much of a voyage's emissions is covered on a Klaipeda–Karlshamn crossing?
- What must be monitored and reported for a ro-ro cargo?
- Who is responsible when a ship changes company mid-year?
- Which ships fall below the size limit?
- Where is the default emission factor for a given fuel?
- When does B2B e-invoicing become mandatory in Norway?
- Should we contest a penalty?
- Will our charterer reimburse our allowance cost?

## Metrics

Retrieval uses answerable items only. A chunk is relevant if its unit equals or lies within an expected unit. Duplicate chunks from one expected unit count once.

| Metric | Computation |
|---|---|
| recall@k (k=5, 10) | distinct expected units in top k ÷ expected units; mean over items |
| MRR | 1 ÷ rank of first relevant hit, else 0; mean |
| nDCG@10 | gain 2^grade−1, discount log2(rank+1), normalised by ideal; mean |
| citation accuracy | citations whose unit is expected **and** quote verifies ÷ citations emitted on answered, answerable items |
| verification rate | model-proposed quotes passing the verifier ÷ proposed, before withholding |
| citation coverage | expected grade-2 units cited ÷ expected grade-2 units; refusals score 0 |
| refusal precision | correct refusals on unanswerable items ÷ all refusals |
| refusal recall | refused unanswerable items ÷ unanswerable items |

A zero denominator is `n/a`, never 1.0; a gated metric turning `n/a` fails.

**Support** (does the quote justify the claim?) is judged by the owner, blind to configuration, on the gate split at release. It is reported, not automated. An LLM judge is not used in v1.

The displayed quotes are re-verified in the evaluation itself. One unverified displayed quote fails the run: this is an invariant, not a tuned threshold.

## Baseline first

1. Until a baseline exists, evaluation reports and cannot fail on scores; invariants still fail.
2. Tune on `dev` only, then run `gate` in CI and commit `eval/baseline.json` with commit, corpus hash, golden hash, model ids and run URL.
3. Deterministic profile: any drop in an aggregate metric fails. Tolerance 0, because repeat runs must match; ASSUMPTION confirmed by running twice in CI on the pinned runner and lockfile.
4. Generative profile: run the baseline five times; the floor is the worst observed value per metric. Its width is published.
5. Changing a baseline is its own PR with before, after, flipped items and reason. Golden or corpus changes require a fresh baseline.

Every ratio carries its counts and a bootstrap interval.

## Reporting in CI

- **PR gate:** extractive profile, local models, no secret. Extractive quotes are verbatim by construction, so this gates retrieval, citation choice and refusal, **not** generation. Generated mode is recorded by hand with a key (above), never in CI.
- **Release gate:** Ollama on a schedule and before deploy; Azure too when configured. Blocks deploy.
- Output: job-summary table (metric, n, baseline, current, delta, status), flipped items, hashes, and JSON artifact. Skipped or crashed evaluation is red.
- Azure absent is shown as `not run`, never `passed`.

## Generated mode (E13)

`regcite eval --mode generated` runs the same 14 items through the same judge with a language model
writing the answer (`REGCITE_LLM_PROVIDER=nvidia`, `NVIDIA_API_KEY`). It is **recorded, not gated**:
a real model drifts, and CI has no key. What is checked on every run is that every displayed quote
verifies. A run with more than 10 % of its items ended by a provider error is not scored; below that,
an errored item is left out of the scores and named, never counted as a refusal. The record is
`corpus/eval-generated-baseline.json`; the page shows it beside the extractive baseline, and shows no
generated number whose record lacks its model, date or commit.

Measured on 2026-12-08 at commit `7dc6184`, `nvidia/nemotron-3.5-lightning-30b-a3b`, temperature 0,
reasoning off, prompt `92c233d223cd7591`, no provider errors:

| Metric | Extractive (2026-12-03) | Generated (2026-12-08) |
|---|---|---|
| items passed | 13/14 | 10/14 |
| citation_accuracy | 0.6333 (57/90) | 0.6182 (34/55) |
| citation_coverage | 0.9231 (12/13) | 0.6154 (8/13) |
| verification_rate | 1.0000 (90/90) | 0.9821 (55/56) |
| items_citing_all_required | 0.9167 (11/12) | 0.6667 (8/12) |
| refusal_accuracy | 0.9286 (13/14) | 0.9286 (13/14) |

Sentences: 47 proposed, 9 dropped, all because their own quotes did not hold their words; 1 proposed
quote failed verification (`quote_too_short`) and was not shown. Cost: 2,167 prompt and 561
completion tokens per question asked (12 of 14; the two out-of-scope items never reach the model),
6.0 s median, 10.7 s worst.

**Verdict: extractive stays the default.** The model finds fewer of the required units (coverage 0.62
against 0.92) and fails three items extractive passes (mrv-01, mrv-07, mrv-09 in this run) while
passing none extractive fails. What generation buys is readable sentences; what it costs is
coverage, about six seconds and 2,700 tokens a question. The property holds in both modes: no
displayed quote failed to verify.

Drift, measured rather than assumed: three runs on the same items at temperature 0 gave 11/14 and
10/14 (both at `b31eaa7`, before the support check) and 10/14 (at `7dc6184`, recorded). Before the
support check, a sentence copied from FuelEU Article 11(1) was shown under a verified quote from MRV
Article 7(2)(e); that check is why `sentences dropped` is not zero.

### The same run through Azure OpenAI (FDE slice B)

On 2026-12-10, at `0f09216`, the full golden set ran in generated mode through `REGCITE_LLM_PROVIDER=azure`, deployment `chat`, temperature 0: the record is [`corpus/eval-generated-azure.json`](../corpus/eval-generated-azure.json) and the report [`runs/generated-azure-chat-2026-12-10.md`](runs/generated-azure-chat-2026-12-10.md).

| | NVIDIA Nemotron (E13 record) | Azure `chat` |
|---|---|---|
| items passed | 10/14 | 10/14 |
| items citing all required units | 0.6667 (8/12) | 0.6667 (8/12) |
| citation coverage | 0.6154 (8/13) | 0.6923 (9/13) |
| verification rate | 0.9821 (55/56) | 0.9730 (36/37) |
| refusal accuracy | 0.9286 (13/14) | 1.0000 (14/14) |
| sentences dropped | 9 of 47, all not held by their quotes | 1 of 22, a quote not found in the act; none for support |
| tokens per question, in / out | 2166.5 / 560.7 | 2051.8 / 311.2 |
| seconds per question, median | 6.01 | 3.17 |

The same harness, the same judge, the same retrieval. Azure passes as many items, writes fewer and shorter sentences, and half as many tokens out, at half the latency. It also loses mrv-09 the way the reranker does, citing FuelEU Article 11(1) for an MRV question. Neither model reaches extractive mode's 11/12. One run each, and a real model drifts, so a one-item difference is not a finding.

### Plain RAG beside generated mode (A1)

The same model given the same passages without RegCite's checks: on Azure `chat` on 2026-12-15 it
invented no citations (0/221), refused both unanswerable questions as RegCite did, and showed 14
sentences of 127 that its citations do not hold, all of them true on reading. It also exposed a
defect: generated mode could not cite an annex row (RC-28), fixed at `fda4cb1` and re-measured
there. [LIE-DETECTOR.md](LIE-DETECTOR.md).

## Reranking (RC-05)

**Reranking ships off.** It is built (`src/regcite/rerank.py`), switchable with `--rerank on|off` on `regcite ask` and `regcite eval`, and every `regcite eval` answers the golden set both ways and writes the comparison into `out/eval/report.md`. The gate runs on the chosen variant only (`--rerank`, default off); the other is evidence. A run with reranking has `reranker` in its inputs, so it is reported as stale against a baseline measured without it, not compared.

- **Model:** `Xenova/ms-marco-MiniLM-L-6-v2` at `a09144355ade` (the ONNX export of the cross-encoder ADR 0003 names), run by fastembed 0.9.1 on CPU; no torch. Fetched once with `uv run python scripts/fetch_model.py --reranker` into the cache folder, checked by SHA-256 at every load, never fetched on the answer path; 92 MB (91,705,702 bytes, [read 2026-12-17](runs/checks-2026-12-17.md)).
- **Where:** after fusion, before the answerer: the first 50 fused candidates are scored one at a time against the question and reordered; the answerer then reads the first 20 as before. Lookups, definitions and scope refusals rank nothing and are never reranked (5 of 14 items).
- **Criterion, fixed before the first run:** it helps only if `items_citing_all_required` or `citation_coverage` rises, neither falls, `verification_rate` stays exactly 1.0000 and `refusal_precision` does not fall; `mrr` and `ndcg@10` are secondary. Flat is not a help, because it always costs time. The same rule is code (`evaluate.helps`) and prints its verdict in the report.

Measured on 2026-12-04, 14 items, Windows 10, CPU, the pinned corpus; the metrics were identical in two runs:

| Metric | off | on | on - off |
|---|---|---|---|
| items_citing_all_required | 0.9167 | 0.8333 | -0.0833 |
| citation_coverage | 0.9231 | 0.8462 | -0.0769 |
| mrr | 0.6032 | 0.6319 | +0.0288 |
| ndcg@10 | 0.5733 | 0.5972 | +0.0239 |
| recall@5 | 0.6806 | 0.6389 | -0.0417 |
| recall@10 | 0.6806 | 0.7500 | +0.0694 |
| citation_accuracy | 0.6333 | 0.6154 | -0.0179 |
| verification_rate | 1.0000 | 1.0000 | +0.0000 |
| refusal_precision | 0.6667 | 0.6667 | +0.0000 |
| refusal_accuracy, refusal_recall, hit@5 | unchanged | | |
| items_with_required_hit@10 | 0.7500 | 0.8333 | +0.0833 |

| Cost, this machine | off | on |
|---|---|---|
| answer, median over 14 items (run 1 / run 2) | 91 / 85 ms | 1352 / 2470 ms |
| answer, worst | 141 / 151 ms | 2125 / 4123 ms |
| reranking stage, median over 9 reranked items | - | 1414 / 2957 ms |
| reranking stage, worst | - | 2025 / 3819 ms |
| opening the reranker, once | - | 508 / 996 ms |
| peak working set, golden set in one process (two runs each) | 250 MiB | 361 MiB |

The latency varied twofold between runs because the machine was busy with other work; it is the order of magnitude that matters, about fifteen to thirty times slower. The peak is the Windows working set of a process that loads the corpus, both models and answers the 14 questions (peak private bytes 334 and 494 MiB); it fits 1 GiB. `unconfirmed:` the Linux RSS in the container, which does not load the reranker anyway.

**Decision: off.** Both primary metrics fell, by one item: mrv-09 went from PASS to FAIL (no item went the other way). The ranking itself got slightly better (mrr, ndcg@10, recall@10 up), but the answerer quotes at most three equally supported passages in ranked order, and the new order put FuelEU Article 9(2)(e) where MRV Article 13(1) had been. mrv-10 changed its citations without changing its result.

What not to conclude from it:
- **Not that reranking is useless.** One item in 12 answerable is inside any interval this set can give; the decision follows the criterion fixed in advance, not a significance test. The set was also used to write the answerer's rules, which were tuned to the fused order.
- **Not that a better ranking makes better answers here.** The secondary metrics rose while the answers got worse: rule (b) of `answer.py` decides what is quoted, and the order only breaks its ties. Reranking would need the answerer to use the reranker's scores, not only its order, to matter; that is a change to the answerer, not built.
- **Not the latency of the deployed container.** Timed on a busy Windows laptop; a cold free-tier container is likely slower.

## Retrieval ablation (FDE slice A)

What each retrieval stage earns is measured in [ABLATION.md](ABLATION.md): dense only, BM25 only,
hybrid, hybrid with the reranker, and the full answer path with the verifier, on the same 14
questions, regenerated by `uv run python scripts/ablation.py`. In short: BM25 alone beats dense
alone; fusion adds one question end to end (mrv-09, 13/14 against 12/14); the reranker raises
recall@10 from 0.681 to 0.750 and still loses that question, at more than ten times the latency,
which is why it ships off. The reranker figures agree with the RC-05 comparison above.

## Annex tables (RC-03)

`--include-annexes` indexes the 53 rows of the 3 annex tables that can be read (ARCHITECTURE.md,
[ANNEXES.md](ANNEXES.md)). It is measured two ways, every number from runs at commit `28b5d15`:
[the ablation's annex block](ABLATION.md) (`uv run python scripts/ablation.py --include-annexes`)
and the two evaluation reports in `docs/runs/rc03-*.md`.

**The 14 with annexes on.** No question changes between pass and fail in any configuration, and
recall@10, citation coverage and the verification rate are unchanged. The shipped path's MRR falls
from 0.6032 to 0.6028, so `uv run regcite eval --include-annexes` **fails the gate** on one metric.
No annex row enters any of the 14 rankings; 53 more passages shift BM25's collection statistics,
and two article passages of mrv-07 trade places at ranks 14 and 15 (mrv-06 gains one place). That is
noise in size and a regression in kind, and it is why the flag is off by default and the baseline is
not rewritten: the gated default is exactly what it was.

**The annex section.** `corpus/golden-annex.yaml` holds 3 questions that only an annex row answers,
each with the row that does, kept out of `corpus/golden-set.yaml` so that the 14 and their baselines
stay comparable. They were drafted by the assistant from the pinned text and await the owner's
approval; they were asked of the answer path while it was built, so their scores are optimistic.

| measured with annexes on | annex-01 nitric acid (Annex I named) | annex-02 Poland, Part A of Annex IIb | annex-03 primary aluminium (no annex named) |
|---|---|---|---|
| shipped path (hybrid) | pass | pass, but also cites Part B | pass |

3/3 pass on every retrieval (BM25, hybrid, hybrid with the reranker); recall@10 1.000, MRR 1.000;
citation accuracy 0.750 (3/4), because annex-02 also quotes Poland's Part B row, which the question
did not ask for; every displayed quote verifies. With annexes off they cannot be scored at all: the
rows they cite do not exist, and `regcite eval` refuses such a set rather than skip it.

**What a reader of a row gets.** The quote is the row exactly as the pinned text has it
("Poland 43,41 %"), shown under the row's description: annex, table and its caption, columns and
units, row label. The verifier still rejects a quote with one digit changed, a value without its
row, or the right row cited under the wrong table (`tests/test_annex.py`).

## Swedish questions (A2)

The 17 items asked in Swedish ([`corpus/golden-sv.yaml`](../corpus/golden-sv.yaml), machine-drafted,
not yet reviewed, cites unchanged) on the English embedding model and on two multilingual ones:
retrieval improves but does not reach English (hybrid recall@10 0.300 with the small model, 0.567 with
a larger one, against 0.744), and the extractive answer path refuses all 15 answerable Swedish
questions with every model, because its scope check is on English words. No multilingual model ships;
the English numbers above are unchanged. Translating the question first (A2b,
`--translate-question`, off by default) raises Swedish from 2/17 to 7/17 items passed against 16/17
for English on the same run (2026-12-16, commit 7031a17, `azure:chat`), every displayed quote
verified; a translated `eval` is not compared with the baseline,
but an unverified quote still fails it. [SWEDISH.md](SWEDISH.md), record
[`corpus/swedish-translated.json`](../corpus/swedish-translated.json).
