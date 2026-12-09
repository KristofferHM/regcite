# Metrics from a real run

What `GET /metrics` returned on 2026-12-10 after the 14 golden questions were asked through `POST /ask` in extractive and generated mode, on the pinned corpus, in process on one laptop. Regenerate with `uv run python scripts/metrics_snapshot.py` (add `REGCITE_LLM_PROVIDER` and its variables for generated mode). The raw response is [`metrics-2026-12-10.json`](runs/metrics-2026-12-10.json).

The endpoint sums each request's own trace (`observe.Metrics`): numbers and labels, never the question. It holds the last 1000 requests of the process and is lost on restart, like the ring of traces. It is not Prometheus and not a dashboard: one JSON document a demo or a health check can read.

## Requests

| | |
|---|---|
| requests | 28 |
| by mode | extractive 14, generated 14 |
| by status | answered 23, refused 5 |
| refusal rate | 0.178571 |
| refusal reasons | insufficient_evidence 1, out_of_scope 4 |
| verification | 134 of 135 quotes checked, rate 0.992593 |

## Stage times, milliseconds

| stage | requests | p50 | p95 |
|---|---|---|---|
| index_load | 28 | 0.0 | 0.0 |
| retrieval | 28 | 81.094 | 246.0 |
| rerank | 0 | - | - |
| extraction | 28 | 4.162 | 15.537 |
| model | 12 | 2885.0 | 4576.0 |
| verification | 28 | 1.676 | 18.679 |
| total | 28 | 252.105 | 4403.233 |

`model` is the language model's own time, in generated mode only; `rerank` is empty because reranking ships off (see ABLATION.md); `index_load` is zero because the server loads its index before it opens a port.

## Language model

| | |
|---|---|
| questions that asked a model | 12 |
| prompt tokens per question | 2051.8 |
| completion tokens per question | 292.8 |
| sentences proposed / dropped (not held by their own quotes) | 17 / 1 |
| estimated cost per question (USD) | - |
| price basis | no price configured: set REGCITE_PRICE_INPUT_PER_MTOK and REGCITE_PRICE_OUTPUT_PER_MTOK (USD) |
