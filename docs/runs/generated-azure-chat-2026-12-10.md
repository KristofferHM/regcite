<!-- The report printed by the run below, kept verbatim. It was printed before 'reasoning off' became 'reasoning not set by RegCite' for a provider without that switch: the Azure deployment's reasoning was not set by RegCite. Record: corpus/eval-generated-azure.json. Command: REGCITE_LLM_PROVIDER=azure uv run --env-file .env.local regcite eval --mode generated --baseline corpus/eval-generated-azure.json --write-baseline REASON -->

# Evaluation of the golden set, generated mode

Model azure:chat, temperature 0.0, reasoning off, prompt 92c233d223cd7591; measured 2026-12-10 at commit 0f09216d1abe.

10/14 items passed. The same judge as extractive mode: an answerable item passes if every grade-2 unit was cited by a quote that verifies, an unanswerable one if it was refused. The model's sentences are checked only for being held by their own quotes, not for being right.

## Both modes

| Metric | Extractive | Generated |
|---|---|---|
| produced by | no language model | azure:chat |
| when | measured 2026-12-03 at commit 378716d8e14e-dirty | measured 2026-12-10 at commit 0f09216d1abe |
| citation_accuracy | 0.6333 (57/90) | 0.7222 (26/36) |
| citation_coverage | 0.9231 (12/13) | 0.6923 (9/13) |
| verification_rate | 1.0000 (90/90) | 0.9730 (36/37) |
| items_citing_all_required | 0.9167 (11/12) | 0.6667 (8/12) |
| refusal_accuracy | 0.9286 (13/14) | 1.0000 (14/14) |

## What the model did and cost

- questions: 14
- model asked: 12
- provider errors: 0
- sentences proposed: 22
- sentences dropped: 1
- sentences not supported by their quotes: 0
- refusals: 2
- refused by model: 0
- refused out of scope before the model: 2
- refused nothing verified: 0
- unreadable replies: 0
- prompt tokens per question: 2051.8
- completion tokens per question: 311.2
- seconds per question median: 3.17
- seconds per question mean: 3.02
- seconds per question max: 5.73
- retries: 0
- rejections: {'not_found': 1}

## Items

| Item | Result | Status | Sentences kept/proposed | Quotes shown | Citations refused | Tokens in/out | Seconds | Detail |
|---|---|---|---|---|---|---|---|---|
| mrv-01 | FAIL | answered | 1/1 | 6 | none | 2942/431 | 4.4 | not cited: 32015R0757 article 6(3); cited: 32023R1805 article 8(3), 32023R1805 article 8(3)(a), 32023R1805 article 8(3)(b), ...; 0 of 6 citations are in expected units |
| mrv-02 | PASS | answered | 2/2 | 2 | none | 2136/301 | 3.0 | 2 of 2 citations are in expected units |
| mrv-03 | PASS | answered | 1/1 | 1 | none | 1509/133 | 2.0 | 1 of 1 citations are in expected units |
| mrv-04 | PASS | answered | 1/1 | 9 | none | 1972/364 | 3.4 | 7 of 9 citations are in expected units |
| mrv-05 | PASS | answered | 1/1 | 1 | none | 2255/126 | 2.6 | 1 of 1 citations are in expected units |
| mrv-06 | PASS | answered | 6/6 | 6 | none | 1637/478 | 3.8 | 6 of 6 citations are in expected units |
| mrv-07 | PASS | answered | 1/1 | 1 | none | 3551/126 | 1.6 | 1 of 1 citations are in expected units |
| mrv-08 | PASS | answered | 1/1 | 1 | none | 1168/83 | 1.0 | 1 of 1 citations are in expected units |
| mrv-09 | FAIL | answered | 1/1 | 1 | none | 1366/128 | 1.4 | not cited: 32015R0757 article 13(1); cited: 32023R1805 article 11(1); 0 of 1 citations are in expected units |
| mrv-10 | PASS | answered | 1/1 | 3 | none | 1378/704 | 5.7 | 3 of 3 citations are in expected units |
| mrv-11 | FAIL | answered | 3/3 | 3 | none | 2223/445 | 3.9 | not cited: 32015R0757 article 6(3)(g); cited: 32023R1805 article 10(1)(a), 32023R1805 article 10(1)(b), 32023R1805 article 10(2); 3 of 3 citations are in expected units |
| mrv-12 | FAIL | answered | 2/3 | 2 | not_found | 2485/416 | 3.5 | not cited: 32015R0757 article 20(3); cited: 32015R0757 article 13(4), 32015R0757 article 20(1); 1 of 2 citations are in expected units |
| out-01 | PASS | refused (out_of_scope) | model not asked | 0 | none | 0/0 | 0.0 | refused: out_of_scope |
| out-02 | PASS | refused (out_of_scope) | model not asked | 0 | none | 0/0 | 0.0 | refused: out_of_scope |

| Metric | Value | Count | 95% bootstrap interval |
|---|---|---|---|
| refusal_accuracy | 1.0000 | 14/14 | 1.0000 to 1.0000 |
| refusal_precision | 1.0000 | 2/2 | 1.0000 to 1.0000 |
| refusal_recall | 1.0000 | 2/2 | 1.0000 to 1.0000 |
| items_citing_all_required | 0.6667 | 8/12 | 0.3846 to 0.9167 |
| items_with_required_hit@5 | 0.7500 | 9/12 | 0.5000 to 1.0000 |
| items_with_required_hit@10 | 0.7500 | 9/12 | 0.5000 to 1.0000 |
| recall@5 | 0.6806 | 8.16667/12 | 0.4583 to 0.8750 |
| recall@10 | 0.6806 | 8.16667/12 | 0.4583 to 0.8750 |
| mrr | 0.6032 | 7.2381/12 | 0.3939 to 0.8095 |
| ndcg@10 | 0.5733 | 6.87997/12 | 0.3814 to 0.7645 |
| citation_accuracy | 0.7222 | 26/36 | 0.4231 to 0.9583 |
| citation_coverage | 0.6923 | 9/13 | 0.4615 to 0.9167 |
| verification_rate | 0.9730 | 36/37 | 0.9032 to 1.0000 |
