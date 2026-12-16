---
paths:
  - "corpus/**"
  - "data/**"
  - "scripts/fetch_*.py"
---

# Corpus: the pinned texts and what is measured on them

- A digest in a manifest is a reviewed, hand-made edit. `fetch_corpus.py --digest` prints digests
  and writes nothing; no script writes a SHA-256 into `corpus/`.
- A CELEX is verified against Cellar (it exists, has an English title, is in force) before it is
  added. Never type one from memory. See docs/CORPUS-EXPANSION.md for the queries.
- `data/raw` is fetched, never edited by hand, and checked by digest at every load.
- `maritime` is the default profile. Its golden set, baselines and numbers stay comparable across
  changes: a new act goes into another profile (`maritime-wide`, `reach`) unless the change is
  itself the decision to move the default, recorded as an ADR.
- The golden sets are the owner's. Never change an item's question, `answerable` or cites to make
  a run pass; propose the change and leave it to the owner.
- A baseline (`*-baseline*.json`) is rewritten only by `--write-baseline REASON`, as its own
  commit, never in the same commit as the change it measures.
- A record (`swedish*.json`, `lie-detector.json`, ...) is made on a clean checkout and names its
  commit; it is never edited by hand.
