# ADR 0004: Chunking

Status: accepted, amended: every smallest labelled unit is a chunk (`src/regcite/parse.py`); none is merged, and none is
split by the model's limit. Only the article's title is put before a passage, not the act or the lead-in (`passage_text` in
`src/regcite/dense.py`). Recitals are not indexed at all. Verification uses the unit the citation names, which may be
smaller than its article (`src/regcite/verify.py`). Annex tables are built, behind a flag (`src/regcite/annex.py`).

## Context
Law is cited by article, paragraph and annex point. A quote must map back to one such unit.

## Decision
Chunk by structure: paragraph first; split at points if above the model limit, merge tiny siblings within one article *(amended: always split at the smallest unit, never merged)*. Prepend act, article heading and lead-in *(amended: the article heading only)* as retrieval context, stored separately from the original text. Annexes and tables are stretch (RC-03) and excluded until then. Tables: one chunk per row with headers and units. Recitals are tagged and ranked after operative text unless requested *(amended: not indexed)*. Verification uses the whole cited article or annex unit *(amended: the unit cited, which may be smaller)*.

## Rejected
- **Fixed windows with overlap**: cut points from their lead-in, blur citations.
- **Semantic chunking**: nondeterministic boundaries, hard to test.
- **Whole articles**: definitions and reporting articles can exceed the model limit.
- **LLM-written chunk context**: needs a key and adds unverified words.

## Consequences
The parser is the most fragile component and depends on EUR-Lex markup. Round-trip tests detect loss.

## Revisit when
`dev` misses are traced to boundaries, or recital-only answers appear in the golden set.
