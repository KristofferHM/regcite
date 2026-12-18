# ADR 0012: A retriever seam, and Azure AI Search behind it as a source of candidates

Status: accepted

Date: 2026-12-18

Supersedes the fusion clause of [ADR 0002](0002-index.md): each retriever fuses its own rankings.

## Context

Retrieval was one class, in memory. ADR 0002 promised an interface with an Azure adapter behind it, and kept the fusion
in RegCite so that there would be one behaviour to evaluate. [RC-23](../briefs/rc23.md) builds the adapter and asks for
one request per question, full text and vector, fused by the service.

## Decision

**The seam.** `src/regcite/retriever.py` holds the `Retriever` protocol: `search(query, limit, acts)`, and the
`name`, `embedder` and `digest` that `/healthz` and the trace report. `REGCITE_RETRIEVER` selects `local` (the default:
`HybridIndex`, unchanged) or `azure-search`. One suite, `tests/test_retriever_contract.py`, runs over every
implementation.

**Search proposes, the pinned text decides.** `src/regcite/azure_search.py` asks Azure AI Search for document keys and
scores, nothing else. The index marks its copy of the text and the vectors as not retrievable. Every field of a hit
comes from the pinned passage the key names; a key that names none is an error. Quotes are verified against the pinned
text in the image, as before, and a test alters the text Search holds to show that no quote changes.

**One hybrid request, Search's own fusion, local vectors.** The vectors are the local model's, for passages and for
questions. No Azure embedding, no semantic ranker. Fixed before any measurement and not to be tuned to the local
numbers: the default analyzer, any word matching, HNSW defaults with cosine, and 100 vector candidates, as deep as the
local index ranks. An article reference is an address, as it is locally: it is looked up by a filter on the path.

**No fallback.** A chosen retriever that cannot be opened or that fails raises `RetrieverError`, which is deliberately
not among the errors the answerer answers with lexical search. The API replies 502 and the command line exits 1.

**The index is named by its content**: profile, then the digest of the model and every passage. An app with another
corpus asks for an index that does not exist and fails, instead of searching a stale one.

**Two keys, never shown.** The app reads the query key. Only `scripts/azure_search_index.py` reads the admin key; it
never goes into the image or the Container App. Errors give the kind, the HTTP status and a short error code, never the
service's message, the endpoint or an exception's text. Redirects are not followed, since they would carry the key
along. No managed identity: the owner has ruled it out.

## Rejected

- **Fusing in RegCite from two Search requests**: it would keep one fusion, but doubles the requests and does not use
  what the service offers. The rankings differ anyway, because the analyzers do.
- **The Azure SDK**: a dependency for five REST calls, which the standard library makes.
- **Search's semantic ranker**: a second system to evaluate, and the local reranker already ships off (ADR 0003).
- **Falling back to the local index when Search fails**: the trace would name one retriever and the answer rest on another.

## Consequences

- The local index stays the reference and the gate. `regcite eval` on `azure-search` is not compared with the local
  baseline and cannot write one; an unverified quote still fails it.
- The lexical index stays in memory under `azure-search` too. It serves definitions, article lookups and the support
  check, so those answers never reach the service, and the trace says `local` for them.
- Search documents no order for equal scores. The adapter puts them in the acts' order, but which of them make the cut
  at the limit is the service's choice.
- A page of results holds 1,000 documents, fewer than the 1,132 passages. The local index ranks all of them.
- Not proven yet: everything above runs against a fake of the REST API (`tests/fake_search.py`), written from
  Microsoft's documentation. Whether vector fields work on the Free tier, and how well Search ranks on the golden set,
  are unmeasured until the service exists ([NEXT.md](../NEXT.md)).

## Revisit when

The measurement exists. The rule was set before it: recommend `azure-search` only if it passes at least 13 of the 14
golden items with every quote verified. Below that it stays an option, and `local` the default.
