# ADR 0001: Scope and corpus

Status: accepted, amended: the default corpus is the three named acts and no supporting act (`corpus/manifest.yaml`). Two
of the six assumed ones, 2023/2449 and 2023/2849, are in the `maritime-wide` profile instead, and REACH and CLP in
`reach` (`src/regcite/profiles.py`): further corpora, beside the default and not in it.

## Context
Twelve evenings. Every act adds parsing, oracle and licensing work. EUR-Lex metadata checked on 2 Dec 2026 gives the latest consolidated versions below; all three acts are in force.

## Decision
English; one pinned version per act, recorded in a manifest.

- 2003/87/EC, consolidated `02003L0087-20240301`
- (EU) 2015/757, consolidated `02015R0757-20250101`
- (EU) 2023/1805, original text (the listed consolidation `02023R1805-20230922` had no English file on Cellar on 2 Dec 2026)
- ASSUMPTION: supporting acts are (EU) 2023/2297, 2023/2449, 2023/2599, 2023/2849, 2023/2895 and 2023/2917. The owner confirms relevance, version and force on EUR-Lex in RC-01. *(Amended: none is in the default corpus; see Status.)*

Sprint 0 ingests the MRV Regulation only. Norwegian e-invoicing is out.

## Rejected
- **All freight law**: cannot be evaluated in the time.
- **Norwegian source now**: different jurisdiction, language and licence for one question.
- **All versions**: point-in-time retrieval is a separate product.
- **Original OJ text only**: authentic, but the reader would have to apply amendments.

## Consequences
Answers can be out of date; each shows its version. Consolidated texts are not authentic, and the page says so.

## Revisit when
Freight-emissions-intelligence needs an excluded act, or a listed act is amended.
