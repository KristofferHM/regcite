# Vision

## Problem

Operational questions about EU maritime and freight emissions rules are answered across a directive, several regulations and their implementing acts, amended at different times. A fluent answer with the wrong article is worse than none: it gets copied into a calculation.

## Who has it

1. **Freight-emissions-intelligence**, a separate project of the owner's, which needs each regulatory rule cited to its source.
2. **The person checking that citation**, who wants the article and the words, not a summary.
3. **The owner**, applying for a GenAI Developer role built around production RAG. This motive is stated openly; see RISKS R8.

No external users are claimed.

## What RegCite does

It takes a question in English and returns either:

- an answer in which every claim cites act, version and article or annex point, with a quote checked verbatim against that text; or
- a refusal that says what was searched and why the evidence was insufficient.

## Corpus boundary

In: EU ETS Directive 2003/87/EC (maritime and fuel-relevant parts), MRV Regulation (EU) 2015/757, FuelEU Maritime (EU) 2023/1805, and the implementing and delegated acts listed in the corpus manifest. English, one pinned consolidated version each. Articles first; annexes and tables only if stretch story RC-03 ships.

**The Norwegian e-invoicing example is outside this boundary.** It is national law, not EU energy or freight regulation. Until the owner decides otherwise (ADR 0001, story RC-27), refusing it is correct.

**Facts outside the corpus.** "Klaipeda–Karlshamn" needs to know which states those ports are in. The regulation does not say. RegCite states such a premise as an assumption and never dresses it up with a citation.

## Non-goals

- Legal advice, or any judgement a lawyer should make.
- Drafting contracts, filings, monitoring plans or correspondence.
- Computing allowances, penalties or surrender quantities.
- Case law, national transposition, other languages, or point-in-time queries.
- Watching for amendments. The corpus is a dated snapshot.
- Accounts, multi-tenancy, chat history.

## Done means

1. A stranger can clone, fetch, index, ask and evaluate with no cloud account or API key.
2. Every displayed quote passes the verifier; anything else is withheld.
3. Questions the corpus cannot answer are part of the gate.
4. A retrieval or answer regression fails CI against a measured baseline.
5. The same image runs on Azure, and one script removes it.
6. The owner can explain every ADR and reproduce every published number.
