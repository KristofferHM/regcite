# ADR 0010: the image holds the pinned corpus, the repository never does

Status: accepted

Date: 2026-12-04

## Context

RC-18 asked for an image holding **no corpus**, with the index mounted, and the repository rule since E1 is that `data/`
never enters git. The container changed the question. A container that must fetch three acts from EUR-Lex at start-up
can fail to start for reasons outside this project — a 202, a slow Cellar, a rate limit — and the demo would then prove
nothing on the day it matters. The image also cannot answer offline without its text, and offline is the property the
project exists to show.

Two facts decide the legal half. The repository stays clean either way. EUR-Lex permits reuse of its legal documents and
publishes consolidated texts under CC BY 4.0 with acknowledgement and an indication of changes, which the README and the
page both carry (`docs/RISKS.md`).

## Decision

- The **repository** holds no corpus, no index and no vectors. Unchanged, and enforced by the leak guard.
- The **image** holds the pinned corpus and the vectors computed from it. `fetch_corpus.py` verifies every sha256 against
  `corpus/manifest.yaml` **during the build**, so a source that changed fails the build rather than shipping silently;
  the text is embedded at build time so the container starts without network.
- `corpus/manifest.yaml` is copied into the image so the running container can name its own digests, and `/healthz`
  reports that the index loaded.
- No secret is ever in the image; the app needs none for the extractive path.

## Rejected

- **Fetch at start-up**: turns a pinned evidence chain into a network dependency and makes cold start a failure mode.
- **Mount the corpus and the index as volumes**: correct for Azure Files and still the plan once RC-23 moves the index to
  AI Search, but it moves the failure to the mount for no gain while the index is local and small (a few MB).
- **Ship the corpus in the repository**: would make `git clone` the distribution channel for legal text and break the
  digest story the leak guard exists to protect.

## Consequences

- An image is a build artifact with recorded inputs, not a second source of truth: the manifest and the lockfile decide
  what is inside, and the build fails if the outside world disagrees with the pin.
- Image size grows by the corpus (~0.5 MB) and the vectors (a few MB) — nothing that changes the consumption grant.
- Anyone can check what a running container contains by reading its manifest digests off `/healthz` rather than trusting
  the tag.

## Revisit when

The live app's index moves to AI Search (RC-23 built the adapter, [ADR 0012](0012-retriever-seam.md); the live app does
not use it), at which point the image keeps the corpus for the reranker and the refusal gate to
quote from, or a corpus too large for an image is pinned — then a mounted volume becomes the right answer and this ADR
is superseded.
