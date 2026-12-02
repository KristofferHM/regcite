# ADR 0002: Index

Status: proposed

## Context
The app must run without an account, yet demonstrate Azure hybrid search within 50 MB and 3 indexes.

## Decision
One `Retriever` interface, two adapters: SQLite FTS5 with exact vector search locally; Azure AI Search Free on Azure. RegCite performs RRF itself. The local adapter is the reference for the gate.

## Rejected
- **Azure only**: breaks the no-account rule.
- **Local only**: does not exercise the platform the role names. It is nevertheless what ships until RC-23 (stretch).
- **Qdrant or pgvector**: another service to run, for a corpus small enough to scan exactly.
- **Azure's built-in fusion and semantic ranker**: would make two systems with two baselines.

## Consequences
BM25 analysers differ, so rankings will too; Azure gets its own evaluation and is never assumed equal. Exact search limits corpus growth.

## Revisit when
The index passes 40 MB, exact search dominates measured latency, or Free is withdrawn.
