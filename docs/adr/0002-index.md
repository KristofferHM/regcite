# ADR 0002: Index

Status: accepted, amended: the local adapter is BM25 in Python and exact vector search, both in memory
(`src/regcite/search.py`, `src/regcite/dense.py`, fused in `src/regcite/hybrid.py`), not SQLite FTS5. The
`Retriever` interface and the Azure adapter are built (`src/regcite/retriever.py`, `src/regcite/azure_search.py`), and
the fusion clause is superseded by [ADR 0012](0012-retriever-seam.md): Azure AI Search fuses its own rankings.

## Context
The app must run without an account, yet demonstrate Azure hybrid search within 50 MB and 3 indexes.

## Decision
One `Retriever` interface, two adapters: SQLite FTS5 *(amended: BM25 in memory; see Status)* with exact vector search locally; Azure AI Search Free on Azure. RegCite performs RRF itself *(amended: for the local adapter only; see ADR 0012)*. The local adapter is the reference for the gate.

## Rejected
- **Azure only**: breaks the no-account rule.
- **Local only**: does not exercise the platform the role names. It is nevertheless the default, and what the live app runs.
- **Qdrant or pgvector**: another service to run, for a corpus small enough to scan exactly.
- **Azure's built-in fusion and semantic ranker**: would make two systems with two baselines. *(Amended by ADR 0012: the built-in fusion is used, and Azure is measured apart from the baseline; the semantic ranker stays rejected.)*

## Consequences
BM25 analysers differ, so rankings will too; Azure gets its own evaluation and is never assumed equal. Exact search limits corpus growth.

## Revisit when
The index passes 40 MB, exact search dominates measured latency, or Free is withdrawn.
