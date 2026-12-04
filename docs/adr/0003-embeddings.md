# ADR 0003: Embeddings and reranking

Status: proposed

## Context
CI needs determinism without a key; storage is scarce; legal vocabulary is literal.

## Decision
Local `bge-small-en-v1.5` (384 dimensions) in every profile and `ms-marco-MiniLM-L6-v2` as reranker, both ONNX on CPU with pinned hashes. Reranking ships only if it helps on `dev`.

ASSUMPTION: both licences allow this use, the 512-token limit suits our chunks, and they fit a 1 GiB container. Model cards and an RC-04b memory measurement confirm it.

## Rejected
- **Azure OpenAI embeddings by default**: needs quota, splits the baseline; raw 1,536-dimension float vectors are four times larger.
- **Multilingual model**: corpus is English.
- **Lexical only**: misses paraphrase; kept as an ablation.
- **LLM reranking**: cost and variance.

## Consequences
A small general model may be weak on legal text; hybrid search and the ablation show how weak. The Azure embedding adapter is not built.

Measured (RC-05, 2026-12-04, docs/EVALUATION.md): the reranker fits in memory (peak working set 250 to 361 MiB on Windows) but lowered both primary metrics on the golden set and multiplied the answer time by fifteen or more. It ships off; `--rerank on` keeps it measurable.

## Revisit when
Dense adds nothing over lexical on `dev`, or the owner wants a measured Azure comparison.
