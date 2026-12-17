---
paths:
  - "docs/**"
  - "README.md"
---

# Docs: findings, each resting on a run

- Every number links to the committed run, record or report it came from, with its date and
  commit. A number with no source is removed, not rounded.
- Write the finding, not the adjective: "7/17 items passed, against 16/17 in English", not
  "promising" or "significantly better".
- Say what was not measured and what is not claimed, in its own section where it matters.
- A negative result is written as plainly as a positive one, and is not buried under it.
- Tables between `<!-- name:begin -->` and `<!-- name:end -->` markers are written by a script
  from a record. Edit the script or the record, never the table; a test holds them equal.
- When the thing a document describes changes, the document is rewritten, not appended to.
  A superseded statement is deleted or marked superseded with a link, never left contradicting.
- A statement about what the code or an act does (a flag, a default, a file, which regulation an
  article is in) is checked against the code or the act, not written from memory.
- Link between documents with relative paths (`ADR 0003` as `adr/0003-embeddings.md`), never an
  absolute GitHub URL, so that links hold in a fork and a checkout.
- No secret, key, endpoint host or personal detail in any doc. `scripts/check_leaks.py` runs in CI.
