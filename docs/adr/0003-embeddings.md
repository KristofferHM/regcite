# ADR 0003: Embeddings and reranking

Status: accepted, amended: the reranker was judged on the whole golden set, which has no `dev` split
(`corpus/golden-set.yaml`), and ships off (`DEFAULT` in `src/regcite/rerank.py`). The embedding model is as decided
(`src/regcite/model.py`).

## Context
CI needs determinism without a key; storage is scarce; legal vocabulary is literal.

## Decision
Local `bge-small-en-v1.5` (384 dimensions) in every profile and `ms-marco-MiniLM-L6-v2` as reranker, both ONNX on CPU with pinned hashes. Reranking ships only if it helps on `dev` *(amended: on the whole golden set; see Status)*.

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

## Addendum, A2 (2026-12-15): a multilingual model for questions, measured

The corpus is still English; the question was whether Swedish *questions* need a multilingual model.
Two that fastembed 0.9.1 offers were pinned as this one is (repository commit, every file by SHA-256,
`DenseModel` in `src/regcite/model.py`) and measured on the golden set asked in Swedish:
`paraphrase-multilingual-MiniLM-L12-v2` (0.25 GB, 128 tokens) and
`paraphrase-multilingual-mpnet-base-v2` (1.1 GB, too large for the image). Both rank Swedish questions
better than this model and worse than this model ranks English ones, and the answer path refuses
every Swedish question whatever ranks it. The decision stands: `bge-small-en-v1.5` in every profile,
no multilingual path. Measured in [SWEDISH.md](../SWEDISH.md).
