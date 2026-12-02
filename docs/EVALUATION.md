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

Target: 12 seed items by E4; 45 by E7, about 30 answerable and 15 unanswerable, with cross-references and near-misses. Five owner hours for 45 items is under 7 minutes each; stop at the count five careful hours produce. Until RC-03 ships, items needing an annex are labelled unanswerable (not indexed), keep their annex citation in the notes, and are relabelled by the owner, with a new baseline, when it does. This is a planning target, not proof of sufficiency.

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

- **PR gate:** extractive profile, local models, no secret. Extractive quotes are verbatim by construction, so this gates retrieval, citation choice and refusal, **not** generation.
- **Release gate:** Ollama on a schedule and before deploy; Azure too when configured. Blocks deploy.
- Output: job-summary table (metric, n, baseline, current, delta, status), flipped items, hashes, and JSON artifact. Skipped or crashed evaluation is red.
- Azure absent is shown as `not run`, never `passed`.
