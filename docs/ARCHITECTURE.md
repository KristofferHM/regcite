# Architecture

## Data flow

```
OFFLINE
 manifest.yaml (CELEX, version, text hash; in git)
      |
   fetch --> data/raw --> parse --> chunk --> embed
              (ignored)     |                  |
                            v                  v
                     article store        index writer
                     (exact text)        /            \
                                  SQLite+vectors   Azure AI Search

ONLINE
 question -> scope check -> lexical --+
                        -> dense   ---+-> RRF -> rerank
                                                 |
                                       evidence gate --thin--> REFUSE
                                                 |
                          provider (+ bounded tool loop)
                                                 |
                          verifier <-- article store
                             |    \
                             |     none survive --> REFUSE
                             v
                    answer + citations + trace id
```

## Components

| Component | Responsibility | Must not |
|---|---|---|
| `corpus` | fetch, hash, parse, chunk | call a model |
| `retrieval` | lexical, dense, RRF, rerank | know the provider |
| `providers` | generate, embed | fetch evidence itself |
| `answering` | evidence gate, tool loop | display unverified claims |
| `verify` | exact quote check | use a model or fuzzy match |
| `evaluation` | metrics, gate, report | write its own oracle |
| `api` | FastAPI, one static page | hold business logic |

Python, typed throughout. The API and the evaluation import the same verifier.

## Corpus profiles

A profile (`src/regcite/profiles.py`) is a manifest, the folder of the text it pins, the folder of its vectors, and how a question names its acts. Nothing else knows a subject: the parser, the index, the verifier and the refusal read whatever the profile's manifest pins.

| Profile | Manifest | Text | Vectors | Golden set |
|---|---|---|---|---|
| `maritime` (default) | `corpus/manifest.yaml` | `data/raw` | `<cache>/maritime/vectors` | `corpus/golden-set.yaml`, baselines |
| `reach` | `corpus/reach.yaml` | `data/reach/raw` | `<cache>/reach/vectors` | none: `corpus/reach-set.template.yaml` |

The embedding and reranking models are shared under `<cache>/models`; they are not corpus data. Act names ("the MRV Regulation", "REACH") are per profile, so a chemicals name can never change how a maritime question is scoped. The service loads one profile per process; `GET /healthz` names it.

## Citation contract

`{celex, version, article_or_annex, path, quote, start, end}`

The quote must be an exact substring of the cited unit. Both sides receive the same normalisation, once, at ingestion: Unicode NFC and whitespace collapsing only. Case, punctuation and ellipses must match. Article text is the original; headings added to chunks for retrieval are excluded from it. Annexes and tables are excluded until stretch story RC-03; tables then quote within a single cell.

Verbatim proves the words exist. It does **not** prove they support the claim; EVALUATION.md measures that separately.

## Providers

| Profile | Embed | Generate | Needs |
|---|---|---|---|
| `extractive` (default) | local | none: returns passages | nothing after setup |
| `ollama` | local | local model | Ollama installed |
| `azure` | local | Azure OpenAI | subscription with quota |

The embedding model is the same in all three, so retrieval baselines hold everywhere (ADR 0003).

## Index

ASSUMPTION: the corpus is at most 3,000 chunks and fits one 50 MB free index; RC-02's count and an RC-23 trial upload confirm it.

Both sit behind `Retriever`: `LocalIndex` (SQLite FTS5 plus exact vector search) and `AzureSearchIndex` (BM25 plus vector, Free tier). Fusion and reranking happen in RegCite, so there is one behaviour to evaluate.

## Deployment

```
 GitHub Actions --OIDC--> Azure resource group "rg-regcite"
      |                    |
      v                    +-- Container Apps env
    GHCR (image,           |     app: min 0, max 1 replica
    pinned corpus,         +-- no index volume needed: the image carries its vectors,
    no index)              |   built from the pinned text with digests checked at build
                           +-- AI Search (Free; stretch)
                           +-- Azure OpenAI (optional)
                           +-- Log Analytics (daily cap)
                           +-- Budget alert
```

A setup job fetches and indexes into an Azure Files mount, which also holds the text for quote verification. With stretch story RC-23, AI Search holds both instead. ASSUMPTION: account credit covers Azure Files and SQLite reads work on the mount (opened read-only); the price page and an RC-19 smoke test confirm.

## Trust boundaries

Questions and retrieved text are untrusted. The model has three read-only tools, no network and no shell. The page renders text, never HTML from an act or a model. Public traffic is rate limited and defaults to `extractive`.
