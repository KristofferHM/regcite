<!-- Recorded by hand around the generated report below. -->
Run 2026-12-10 at commit `28b5d15` by `uv run regcite eval --include-annexes`: the committed 14-item golden set with the annex tables indexed (RC-03). Its gate FAILED, on one metric: mrr, baseline 0.6032, actual 0.6028 (mrv-07: an expected passage moved from rank 14 to 15). No item changed between pass and fail.

# Evaluation of the golden set

13/14 items passed. Retrieval: hybrid. No language model. Passing means every grade-2 unit was cited (or, for an unanswerable item, that it was refused); it does not judge the wording or the completeness.

These items were visible while the rules were written, and their failures were used to change the rules. With so few of them the numbers are optimistic; a larger set from the owner, and reranking, come next.

| Item | Result | Status | Ranked by | Rank of required | of supporting | Detail | Rank moved, off -> on |
|---|---|---|---|---|---|---|---|
| mrv-01 | PASS | answered | lexical | 2 | - | 18 of 35 citations are in expected units |  |
| mrv-02 | PASS | answered | hybrid | 1 | 2 | 2 of 2 citations are in expected units |  |
| mrv-03 | PASS | answered | lexical | 2 | - | 1 of 1 citations are in expected units |  |
| mrv-04 | PASS | answered | hybrid | 2 | 3 | 8 of 8 citations are in expected units | article 9(1): 2 -> 6; article 11(1): 3 -> 4 |
| mrv-05 | PASS | answered | hybrid | 1 |  | 1 of 3 citations are in expected units |  |
| mrv-06 | PASS | answered | hybrid | 1 | 15 | 6 of 13 citations are in expected units | article 7(1): 15 -> 6 |
| mrv-07 | PASS | answered | hybrid | 15 | -, - | 1 of 6 citations are in expected units | article 2(2): 15 -> - |
| mrv-08 | PASS | answered | lexical | 3 |  | 1 of 1 citations are in expected units |  |
| mrv-09 | PASS | answered | hybrid | 5 | 3 | 2 of 3 citations are in expected units | article 7(2)(e): 3 -> 1 |
| mrv-10 | PASS | answered | hybrid | 1 |  | 15 of 15 citations are in expected units |  |
| mrv-11 | FAIL | refused | hybrid | - | 2, 1 | refused: insufficient_evidence | article 6(3)(g): - -> 3; article 5: 2 -> 6 |
| mrv-12 | PASS | answered | hybrid | -, - | -, - | 2 of 3 citations are in expected units |  |
| out-01 | PASS | refused | lexical |  |  | refused: out_of_scope |  |
| out-02 | PASS | refused | lexical |  |  | refused: out_of_scope |  |

Ranks are among the passages considered, at most 20; '-' is not among them.

- Refusals: 2/2 unanswerable items refused; 11/12 answerable items returned something.
- Citations: 11/12 answerable items cited every required unit; 11/12 cited at least one.
- Quotes: 90/90 displayed quotes verified again here; 0 withheld by the answerer.

| Metric | Value | Count | 95% bootstrap interval |
|---|---|---|---|
| refusal_accuracy | 0.9286 | 13/14 | 0.7857 to 1.0000 |
| refusal_precision | 0.6667 | 2/3 | 0.0000 to 1.0000 |
| refusal_recall | 1.0000 | 2/2 | 1.0000 to 1.0000 |
| items_citing_all_required | 0.9167 | 11/12 | 0.7273 to 1.0000 |
| items_with_required_hit@5 | 0.7500 | 9/12 | 0.5000 to 1.0000 |
| items_with_required_hit@10 | 0.7500 | 9/12 | 0.5000 to 1.0000 |
| recall@5 | 0.6806 | 8.16667/12 | 0.4583 to 0.8750 |
| recall@10 | 0.6806 | 8.16667/12 | 0.4583 to 0.8750 |
| mrr | 0.6028 | 7.23333/12 | 0.3939 to 0.8095 |
| ndcg@10 | 0.5733 | 6.87997/12 | 0.3814 to 0.7645 |
| citation_accuracy | 0.6333 | 57/90 | 0.4773 to 0.8769 |
| citation_coverage | 0.9231 | 12/13 | 0.7500 to 1.0000 |
| verification_rate | 1.0000 | 90/90 | 1.0000 to 1.0000 |

- out-01: The question asks for a price or a cost, which RegCite does not give. Searched: 32003L0087 (02003L0087-20240301), articles and indexed annex tables.
- out-02: The question asks for judgement, advice or drafting, which RegCite does not do. Searched: 32003L0087 (02003L0087-20240301), 32015R0757 (02015R0757-20250101), 32023R1805 (original), articles and indexed annex tables.

## Reranking: both variants on the same items

The variant gated is **off**; the other is evidence, not a second gate. Reranker: Xenova/ms-marco-MiniLM-L-6-v2@a09144355ade, ONNX on CPU, the first 50 fused candidates scored one at a time.

Criterion, fixed before measuring: reranking helps only if items_citing_all_required or citation_coverage rises, neither falls, verification_rate stays exactly 1.0000 and refusal_precision does not fall; mrr and ndcg@10 are secondary.

Result: reranking does not help on this set: a primary metric fell: items_citing_all_required, citation_coverage.

| Metric | off | on | on - off |
|---|---|---|---|
| refusal_accuracy | 0.9286 | 0.9286 | +0.0000 |
| refusal_precision | 0.6667 | 0.6667 | +0.0000 |
| refusal_recall | 1.0000 | 1.0000 | +0.0000 |
| items_citing_all_required | 0.9167 | 0.8333 | -0.0833 |
| items_with_required_hit@5 | 0.7500 | 0.7500 | +0.0000 |
| items_with_required_hit@10 | 0.7500 | 0.8333 | +0.0833 |
| recall@5 | 0.6806 | 0.6389 | -0.0417 |
| recall@10 | 0.6806 | 0.7500 | +0.0694 |
| mrr | 0.6028 | 0.6319 | +0.0292 |
| ndcg@10 | 0.5733 | 0.5972 | +0.0239 |
| citation_accuracy | 0.6333 | 0.6154 | -0.0179 |
| citation_coverage | 0.9231 | 0.8462 | -0.0769 |
| verification_rate | 1.0000 | 1.0000 | +0.0000 |

- Items reranked: 9/14; the others were settled by lookup, definition or scope rules, which rank nothing.
- FAIL -> PASS with reranking: none.
- PASS -> FAIL with reranking: mrv-09.
- Answers that changed (status or citations): mrv-09, mrv-10.

| Time, ms, this machine | off | on |
|---|---|---|
| answer, median | 72 | 1326 |
| answer, worst | 108 | 2887 |
| reranking stage, median | - | 1563 |
| reranking stage, worst | - | 2636 |
| opening the reranker, once | - | 550 |

Times are of one run on the machine that ran it, and vary; they are not in result.json.
