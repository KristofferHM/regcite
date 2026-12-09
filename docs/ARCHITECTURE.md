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

Generated mode (E13) puts a language model over the retrieved passages; the seam is
`src/regcite/llm_providers.py`, selected by `REGCITE_LLM_PROVIDER`. Any value it does not know is an
error at start, never a fallback. (The agent's LangChain chat models are a separate seam, in
`providers.py`; the generator does not load LangChain.)

| `REGCITE_LLM_PROVIDER` | Embed | Generate | Needs |
|---|---|---|---|
| unset or `none` (default) | local | none: the extractive answer, byte for byte | nothing after setup |
| `nvidia` | local | `nvidia/nemotron-3.5-lightning-30b-a3b` on NVIDIA's OpenAI-compatible endpoint (`REGCITE_LLM_MODEL` overrides) | `NVIDIA_API_KEY` in the environment |
| `azure` | local | the Azure OpenAI deployment `REGCITE_AZURE_DEPLOYMENT`, through `AzureChatOpenAI` | `REGCITE_AZURE_ENDPOINT` (https), `REGCITE_AZURE_API_KEY`, `REGCITE_AZURE_DEPLOYMENT`; `REGCITE_AZURE_API_VERSION` optional, default `2024-10-21`; the `openai` extra |

The NVIDIA provider spaces requests by a token bucket (30 a minute, no burst), honours
`Retry-After`, backs off exponentially on 429 and 5xx up to 30 s, and fails with a typed
`ProviderFailed` after five attempts. Nemotron's reasoning is switched off
(`chat_template_kwargs.enable_thinking: false`): with it on, the reasoning used the whole token budget
and no answer began. Replies are held to a JSON schema with `response_format`.

The Azure provider is one function in `providers.py` (`azure_settings`, `azure_chat`) used by both
seams: the agent selects it with `--provider azure` (or `serve --agent-provider azure`), generated
mode with `REGCITE_LLM_PROVIDER=azure`, where `AzureProvider` in `llm_providers.py` gives it the same
`complete(system, user, schema)` as NVIDIA's. The deployment is the model: no model id is accepted in
its place, and a missing variable is named at start, never filled in. The key reaches the client
only as a `SecretStr`; a failed call is reported by its kind and HTTP status, never by the
provider's own message, so the key appears in no error, `repr`, log or trace
(`tests/test_azure_provider.py`). Throttling and retries are the client's own (four retries,
honouring `Retry-After`); there is no token bucket, because an Azure deployment's quota is set per
deployment by its owner.

The embedding model is the same in every mode, so retrieval baselines hold everywhere (ADR 0003).

### Generated mode

The model sees the passages retrieval surfaced (the units considered, and those the extractive quotes
came from), each under an id `<CELEX> <path>`, and replies with sentences that each cite ids and quote
them. Every citation must name a corpus unit (`unknown_id`), be one of the passages given
(`not_retrieved`: a fabrication), verify verbatim by `verify.verify`, the one verifier, and lie within
the text shown (`outside_retrieved_passage`). A sentence with no citation left, or whose own content
words its quotes do not hold (two thirds, the extractive threshold: `not_supported_by_its_quotes`), is
dropped and counted. If none is left the answer is a refusal naming what was searched. A question the
extractive path refuses as out of scope is refused without asking the model. The page and the API show
the model's sentences as its words, beside the verified quotes they rest on.

## Index

ASSUMPTION: the corpus is at most 3,000 chunks and fits one 50 MB free index; RC-02's count and an RC-23 trial upload confirm it.

Both sit behind `Retriever`: `LocalIndex` (SQLite FTS5 plus exact vector search) and `AzureSearchIndex` (BM25 plus vector, Free tier). Fusion and reranking happen in RegCite, so there is one behaviour to evaluate.

## Deployment

```
 GitHub Actions --OIDC--> Azure resource group "regcite-demo"
      |                    |
      v                    +-- Container Apps env
    ACR (image, built      |     app: min 0, max 1 replica
    pinned corpus,         +-- no index volume needed: the image carries its vectors,
    no index)              |   built from the pinned text with digests checked at build
                           +-- AI Search (Free; stretch)
                           +-- Azure OpenAI (optional)
                           +-- Log Analytics (daily cap)
                           +-- Budget alert
```

The resource group is `regcite-demo`, the name `deploy/azure-deploy.sh` creates and `scripts/teardown.sh` deletes;
an earlier draft of this diagram said `rg-regcite`, which nothing creates. The deploy workflow (RC-19,
[DEPLOY-OIDC.md](DEPLOY-OIDC.md)) builds the image in the group's registry with `az acr build` and deploys it by
digest; CI still builds and publishes to GHCR, which `deploy/azure-deploy.sh` pins. The image carries the corpus and
its vectors, so no mount is used today.

The original plan, kept for RC-23: a setup job fetches and indexes into an Azure Files mount, which also holds the text for quote verification. With stretch story RC-23, AI Search holds both instead. ASSUMPTION: account credit covers Azure Files and SQLite reads work on the mount (opened read-only); the price page and an RC-19 smoke test confirm.

## Trust boundaries

Questions and retrieved text are untrusted. The model has three read-only tools, no network and no shell. The page renders text, never HTML from an act or a model. Public traffic is rate limited and defaults to `extractive`.
