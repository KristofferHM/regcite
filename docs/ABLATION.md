# Retrieval ablation

What each stage of retrieval earns, measured on the committed golden set with nothing changed: the
same 14 questions, the same corpus, the same verifier. Rerun it with one command:

```
uv run python scripts/ablation.py
```

It rewrites only the measured block below; the reading of it after the block is written by hand
and must be checked against the new numbers. Retrieval figures are deterministic; latency is wall
clock and moves between runs.

<!-- ablation:begin -->

Measured 2026-12-10 at commit `5d8db7c6ad7b` by `uv run python scripts/ablation.py`, on the committed golden set (14 questions, 12 answerable). Embedding model `BAAI/bge-small-en-v1.5`, reranker `Xenova/ms-marco-MiniLM-L-6-v2`. Latency is milliseconds per question, median / p95, on one laptop CPU.

### The five configurations

| configuration | recall@5 | recall@10 | all required in top 10 | MRR | answer coverage | refusal accuracy | latency ms (median / p95) | tokens / question |
|---|---|---|---|---|---|---|---|---|
| 1. dense only | 0.514 | 0.639 | 9/12 | 0.513 | - (ranks only) | - (cannot refuse) | 24.6 / 53.9 | no model |
| 2. bm25 only | 0.667 | 0.667 | 9/12 | 0.643 | - (ranks only) | - (cannot refuse) | 39.5 / 59.3 | no model |
| 3. hybrid (RRF) | 0.681 | 0.681 | 9/12 | 0.641 | - (ranks only) | - (cannot refuse) | 58.9 / 73.2 | no model |
| 4. hybrid + rerank | 0.639 | 0.750 | 10/12 | 0.679 | - (ranks only) | - (cannot refuse) | 2183.5 / 5228.9 | no model |
| 5. hybrid + rerank + verifier | 0.639 | 0.750 | 10/12 | 0.632 | 12/14 pass; citation coverage 0.846 (11/13) | 0.929 (13/14) | 1454.7 / 3138.6 | no model |

Rows 1-4 rank the passages for the question and stop. Their recall is over every expected unit (grade 2 and 1); "all required in top 10" counts answerable questions whose every grade-2 unit is among the first ten: the most an answer built on that ranking could cite. Row 5 is the evaluation harness's own judgement of the full answer path: a question passes when its answer cites every required unit with a quote that verifies, or when an unanswerable one is refused. Its recall is over the passages the answer path considered (at most 20), so it is close to, not identical with, row 4.

### The full answer path on each retrieval

| answer path on | pass | citation coverage | items citing all required | refusal accuracy | verification rate | latency ms (median / p95) |
|---|---|---|---|---|---|---|
| bm25 + answer + verifier | 12/14 | 0.846 (11/13) | 0.833 (10/12) | 0.929 (13/14) | 1.000 (91/91) | 76.3 / 131.3 |
| hybrid + answer + verifier (shipped) | 13/14 | 0.923 (12/13) | 0.917 (11/12) | 0.929 (13/14) | 1.000 (90/90) | 132.2 / 208.8 |
| 5. hybrid + rerank + verifier | 12/14 | 0.846 (11/13) | 0.833 (10/12) | 0.929 (13/14) | 1.000 (91/91) | 1454.7 / 3138.6 |

Per question (pass or fail, full path):

| question | bm25 + answer + verifier | hybrid + answer + verifier (shipped) | 5. hybrid + rerank + verifier |
|---|---|---|---|
| mrv-01 | pass | pass | pass |
| mrv-02 | pass | pass | pass |
| mrv-03 | pass | pass | pass |
| mrv-04 | pass | pass | pass |
| mrv-05 | pass | pass | pass |
| mrv-06 | pass | pass | pass |
| mrv-07 | pass | pass | pass |
| mrv-08 | pass | pass | pass |
| mrv-09 | **fail** | pass | **fail** |
| mrv-10 | pass | pass | pass |
| mrv-11 | **fail** | **fail** | **fail** |
| mrv-12 | pass | pass | pass |
| out-01 | pass | pass | pass |
| out-02 | pass | pass | pass |

<!-- ablation:end -->

## What the numbers say

**Hybrid earns its place, narrowly.** As retrieval alone, fusion adds little over BM25: recall@10
0.681 against 0.667, and the same 9 of 12 questions with every required passage in the first ten.
Through the full answer path it is worth one question: mrv-09 ("What happens when a monitoring plan
is found not to conform?") passes on hybrid and fails on BM25 alone. That is 13/14 against 12/14
and citation coverage 12/13 against 11/13, for tens of milliseconds more per question (the dense
ranking needs the query embedded). One question out of fourteen is a thin margin; it is a reason to keep fusion, not proof that it is
needed.

**BM25 alone beats dense alone.** On this corpus of statutory text, the lexical ranking finds more
(recall@10 0.667 against 0.639, MRR 0.643 against 0.513). Questions about regulation reuse the
regulation's own terms ("monitoring plan", "emission report"), which is what BM25 rewards. Dense
search is not useless: fused, it adds the mrv-09 passage. Alone, it would be the weaker choice.

**The reranker improves retrieval and makes the answers worse.** It lifts recall@10 from 0.681 to
0.750 and brings one more question's required passages into the first ten. But the answer path
quotes from the top of the ranking, and there the cross-encoder promotes a near-duplicate from the
other act: on mrv-09 it puts FuelEU Maritime article 9(2)(e) above MRV article 13(1), the passage
the answer needs, so the answer drops from 13/14 to 12/14. It also costs one and a half to two seconds
a question on a CPU, more than ten times the shipped path (cross-encoding 50 candidates, one at a
time). The product already ships with it off
(`rerank.DEFAULT = False`, decided in RC-05 on the same figures, which this run reproduces); this
is the number that justifies it. A retrieval metric that rises
while the answer metric falls is the reason to measure the end-to-end path, not only recall.

**The verifier is not what limits accuracy.** Every displayed quote verified on every path (90 to
91 of each). The answer path's quality is decided by which passages reach its top, not by
fabricated quotes. The one question that fails everywhere, mrv-11, fails for every retrieval
configuration, so it is a limit of the extractive composer, not of retrieval.

**Refusals hold on every path.** Both unanswerable questions are refused on all three full paths
(refusal accuracy 13/14: the one miss is mrv-11, refused for insufficient evidence although it is
answerable and its required passage is ranked second). Retrieval
alone cannot refuse: every ranking returns passages for any question, including the out-of-scope
ones. That is why refusal sits in the answer path and not in retrieval.

**Tokens.** No configuration here calls a language model, so none uses tokens. For comparison, the
committed record of generated mode (`corpus/eval-generated-baseline.json`, E13: the shipped hybrid
path with a model writing the prose) used 2166.5 prompt and 560.7 completion tokens a question, at
a median of 6.0 s, and passed 10/14. That is fewer passes than the extractive path, at tens of
times its latency.

## What this changes

Nothing in this slice: an ablation measures what exists. For slice B, the evidence says keep
hybrid, keep the reranker off by default, and spend effort on the top-3 choice of the composer (the
reranker's failure is a near-duplicate across acts), not on recall.
