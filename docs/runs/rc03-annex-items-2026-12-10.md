<!-- Recorded by hand around the generated report below. -->
Run 2026-12-10 at commit `28b5d15` by `uv run regcite eval --include-annexes --golden corpus/golden-annex.yaml --no-gate`: the three annex-only items (RC-03). Not gated: there is no baseline for them yet.

# Evaluation of the golden set

3/3 items passed. Retrieval: hybrid. No language model. Passing means every grade-2 unit was cited (or, for an unanswerable item, that it was refused); it does not judge the wording or the completeness.

These items were visible while the rules were written, and their failures were used to change the rules. With so few of them the numbers are optimistic; a larger set from the owner, and reranking, come next.

| Item | Result | Status | Ranked by | Rank of required | of supporting | Detail | Rank moved, off -> on |
|---|---|---|---|---|---|---|---|
| annex-01 | PASS | answered | hybrid | 1 |  | 1 of 1 citations are in expected units |  |
| annex-02 | PASS | answered | hybrid | 1 |  | 1 of 2 citations are in expected units |  |
| annex-03 | PASS | answered | hybrid | 1 |  | 1 of 1 citations are in expected units |  |

Ranks are among the passages considered, at most 20; '-' is not among them.

- Refusals: 0/0 unanswerable items refused; 3/3 answerable items returned something.
- Citations: 3/3 answerable items cited every required unit; 3/3 cited at least one.
- Quotes: 4/4 displayed quotes verified again here; 0 withheld by the answerer.

| Metric | Value | Count | 95% bootstrap interval |
|---|---|---|---|
| refusal_accuracy | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| refusal_precision | n/a | 0/0 | n/a to n/a |
| refusal_recall | n/a | 0/0 | n/a to n/a |
| items_citing_all_required | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| items_with_required_hit@5 | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| items_with_required_hit@10 | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| recall@5 | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| recall@10 | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| mrr | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| ndcg@10 | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| citation_accuracy | 0.7500 | 3/4 | 0.5000 to 1.0000 |
| citation_coverage | 1.0000 | 3/3 | 1.0000 to 1.0000 |
| verification_rate | 1.0000 | 4/4 | 1.0000 to 1.0000 |


## Reranking: both variants on the same items

The variant gated is **off**; the other is evidence, not a second gate. Reranker: Xenova/ms-marco-MiniLM-L-6-v2@a09144355ade, ONNX on CPU, the first 50 fused candidates scored one at a time.

Criterion, fixed before measuring: reranking helps only if items_citing_all_required or citation_coverage rises, neither falls, verification_rate stays exactly 1.0000 and refusal_precision does not fall; mrr and ndcg@10 are secondary.

Result: reranking does not help on this set: the primary metrics did not move: items_citing_all_required, citation_coverage.

| Metric | off | on | on - off |
|---|---|---|---|
| refusal_accuracy | 1.0000 | 1.0000 | +0.0000 |
| refusal_precision | n/a | n/a | n/a |
| refusal_recall | n/a | n/a | n/a |
| items_citing_all_required | 1.0000 | 1.0000 | +0.0000 |
| items_with_required_hit@5 | 1.0000 | 1.0000 | +0.0000 |
| items_with_required_hit@10 | 1.0000 | 1.0000 | +0.0000 |
| recall@5 | 1.0000 | 1.0000 | +0.0000 |
| recall@10 | 1.0000 | 1.0000 | +0.0000 |
| mrr | 1.0000 | 1.0000 | +0.0000 |
| ndcg@10 | 1.0000 | 1.0000 | +0.0000 |
| citation_accuracy | 0.7500 | 0.7500 | +0.0000 |
| citation_coverage | 1.0000 | 1.0000 | +0.0000 |
| verification_rate | 1.0000 | 1.0000 | +0.0000 |

- Items reranked: 3/3; the others were settled by lookup, definition or scope rules, which rank nothing.
- FAIL -> PASS with reranking: none.
- PASS -> FAIL with reranking: none.
- Answers that changed (status or citations): none.

| Time, ms, this machine | off | on |
|---|---|---|
| answer, median | 96 | 2891 |
| answer, worst | 101 | 3069 |
| reranking stage, median | - | 2747 |
| reranking stage, worst | - | 2930 |
| opening the reranker, once | - | 567 |

Times are of one run on the machine that ran it, and vary; they are not in result.json.
