# RegCite

## Status: v1.0.0, finished (17 Dec 2026)

- **What it does:** answers questions about the articles of three EU acts on maritime emissions (the ETS Directive,
  MRV and FuelEU Maritime). Each answer is a set of quotes, each one checked verbatim at its character offsets
  against the pinned text. When that is not possible it refuses and says why. By default no language model is used.
  A model-written mode is optional, and its sentences are shown only when they rest on verified quotes.
- **What is measured**, each figure from a committed record:
  - 13/14 golden items, with 90/90 displayed quotes verified
    ([record](corpus/eval-baseline.json), 2026-12-03, `378716d`, measured on that commit's uncommitted tree as the
    record says; reproduced on the clean `8392316`, [run](docs/runs/wide-2026-12-17.md)).
  - Generated mode, 10/14 with both NVIDIA's Nemotron ([record](corpus/eval-generated-baseline.json), 2026-12-08,
    `7dc6184`) and Azure OpenAI ([record](corpus/eval-generated-azure.json), 2026-12-10, `0f09216`).
  - Swedish questions translated first: 7/17 items pass, against 16/17 for English
    ([record](corpus/swedish-translated.json), 2026-12-16, `7031a17`).
  - A model given the same passages without the checks invented 0 of 221 citations
    ([record](corpus/lie-detector.json), 2026-12-15, `fda4cb1`).
  - 1,126 tests pass in CI ([run](docs/runs/checks-2026-12-17.md), 2026-12-17, `c74c0f2`).
- **The two limits that matter:**
  - **One annotator.** The golden set has 14 items (12 answerable), written by one person. Agreement with a second
    annotator has never been measured.
  - **A corpus of three acts**, articles only by default. A 48-act profile exists, but on the same questions it does
    worse: 10/14 ([run](docs/runs/wide-2026-12-17.md), 2026-12-17, `8392316`).
- **Not built**, each with why and a rough size: [docs/NEXT.md](docs/NEXT.md). Live deployment:
  [docs/DEPLOYED.md](docs/DEPLOYED.md).

## In short

- **What:** cited answers about EU maritime emissions law (ETS, MRV, FuelEU): every claim a quote checked verbatim against the pinned act, or a refusal that says why.
- **Caveat:** a [reference engagement](docs/ENGAGEMENT.md), built alone as if for a client; the client is synthetic, the system and its numbers are real.
- **Evaluate it in one command:** `uv run regcite eval` (after the one-time `uv sync`, `scripts/fetch_corpus.py` and `scripts/fetch_model.py`, which need the network); then no key, no network. The first run embeds every passage, about 2.5 minutes on a laptop CPU; later runs take under a minute. Its reranking comparison is skipped, and says so, until `scripts/fetch_model.py --reranker` has run. A fresh-clone run of every command below, timed: [STRANGER-TEST.md](docs/STRANGER-TEST.md).
- **Start with** [docs/ENGAGEMENT.md](docs/ENGAGEMENT.md), then [the ablation](docs/ABLATION.md) and [the field notes](docs/FIELD-NOTES.md).

**Live:** <https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io> — Azure Container Apps, one replica
maximum, scaled to zero when idle, so the first request after a quiet spell takes about 30 seconds (30.7 s measured on
12 Dec 2026; 0.25 s warm). Verified on the
deployed instance on 4 Dec 2026: `/healthz` reported 1,132 passages across the three acts; "What must the monitoring
plan contain?" returned 35 quotes each with its CELEX, article path and character offsets; "How much does an EU
allowance cost in 2026?" was refused as out of scope, naming what was searched; `POST /ask` returned the same answer
with a JSON trace (retrieval 12.9 ms, extraction 1.8 ms, verification 3.6 ms, total 18.3 ms, 35/35 quotes verified,
no question text in the trace) and `GET /trace/{id}` served it back. The page is a client of that same endpoint.

RegCite answers operational questions about EU energy and freight regulation (EU ETS maritime, MRV, FuelEU Maritime). Every answer cites the article and a quote checked verbatim against the source; when evidence is thin, it refuses. Retrieval and answer quality are measured against an owner-written golden set that gates CI.

**In detail:** what runs is the pinned corpus fetch, the leak check, CI, and `regcite ask` over the articles of three acts (ETS Directive, MRV, FuelEU Maritime): lexical search, quoted passages checked verbatim, or a refusal, with no language model. Annexes are not indexed, and it refuses questions that name one; with `--include-annexes` (RC-03, off by default) the 53 rows of the three annex tables that can be read are indexed and quoted row by row, and the 69 tables that cannot are listed with their reasons ([ANNEXES.md](docs/ANNEXES.md)). `regcite search` lists passages by hybrid search: BM25 and a small local neural embedding model (bge-small-en-v1.5, ONNX, CPU), fused by reciprocal rank fusion; `regcite ask` ranks by it too when the model is there, and says so when it is not. `regcite eval` runs the golden set and fails on a drop below `corpus/eval-baseline.json`; the set is small and its failures were used to write the rules, so its numbers are optimistic. `regcite agent` lets a chat model choose what to look up and quote, through three read-only tools; every quote is verified, the model's own words are never shown, and `regcite agent-eval` scores it on scripted scenarios ([results](docs/AGENT-EVAL.md)); no real model has been measured. `--mode supervisor` runs the same tools through a LangGraph graph that plans sub-questions, researches each and audits every verified quote for relevance; on the scripted scenarios it removed two irrelevant answers and refused ten correct ones, so the single agent stays the default ([comparison](docs/AGENT-EVAL.md#single-agent-or-supervisor), [ADR 0011](docs/adr/0011-supervisor-graph.md)). `regcite serve` is one FastAPI process: `POST /ask` returns the answer with a JSON trace of the request (stage timings, ranks and scores, verifier results; no question text unless `--log-questions`), `GET /healthz` the loaded index and its digests, and `GET /` a server-rendered page that works with JavaScript off and shows each quote with its act, article path and offsets, refusals with their reasons, and the committed numbers. Traces of the last 100 requests are held in memory only. A cross-encoder reranker (`--rerank on`) is built and measured, and ships off: on the golden set it made the answers worse and slower ([evaluation](docs/EVALUATION.md#reranking-rc-05)). **By default, no command but `agent` uses a language model.** E13 adds `--mode generated` to `ask`, `eval`, `POST /ask` and the page: a language model (NVIDIA's `nemotron-3.5-lightning-30b-a3b`, selected by `REGCITE_LLM_PROVIDER=nvidia`) writes sentences over the retrieved passages, and a sentence is shown only if it rests on a quote that verifies and holds its words. Measured on the golden set it passes 10/14 items against extractive's 13/14, so extractive stays the default ([both modes](docs/EVALUATION.md#generated-mode-e13)). The same run through Azure OpenAI (`REGCITE_LLM_PROVIDER=azure`, deployment `chat`, 10 Dec 2026) also passes 10/14 ([record](corpus/eval-generated-azure.json)); the page shows both records side by side, each with its provider, model, date and commit.

Works today:

```
uv sync
uv run python scripts/fetch_corpus.py          # pinned texts into data/raw (ignored)
uv run python scripts/fetch_corpus.py --check  # verify them, no network
uv run python scripts/fetch_model.py           # pinned embedding model, 67 MB, into the user cache folder
uv run regcite search "fine for a vessel that missed its target"   # hybrid, both ranks shown
uv run regcite ask "What must the monitoring plan contain?"   # --json for the full response
uv run regcite agent "Who issues the MRV document of compliance?" --provider scripted --script examples/agent-replies.json   # or openai, with REGCITE_OPENAI_* set
uv run regcite agent-eval                       # agent scenarios, scripted replies, gate
uv run regcite serve                            # API and page on http://127.0.0.1:8501, --port N
uv run regcite eval                             # golden set, report in out/eval, gate
uv run python scripts/check_leaks.py
uv run python scripts/fetch_corpus.py --xhtml           # the tests also need these three, as CI fetches them:
uv run python scripts/fetch_corpus.py --corpus reach    #   the source XHTML (annex tables), the REACH texts,
uv run python scripts/fetch_model.py --reranker         #   and the reranker (92 MB, docs/runs/checks-2026-12-17.md); without them, tests error
                                                        #   and name the command to run
uv run pytest                                           # about 3.5 minutes on a laptop
```

## Run with no cloud account (articles only)

Needs [uv](https://docs.astral.sh/uv/) and one online setup; `uv sync` fetches Python 3.12 itself if the machine has another version. No key or account; offline afterwards.

```
uv sync
uv run python scripts/fetch_corpus.py
uv run python scripts/fetch_model.py
uv run regcite ask "What must be monitored and reported for a ro-ro cargo?"
uv run regcite serve     # API and page; the first start embeds every passage
```

`ask` and `serve` return quoted passages without a language model and say so. Without development tools: `uv sync --no-dev --extra serve`.

Generated mode needs a language model, read from the environment only: a key from build.nvidia.com as below, or
an Azure OpenAI deployment with `REGCITE_LLM_PROVIDER=azure` and `REGCITE_AZURE_ENDPOINT`, `REGCITE_AZURE_API_KEY`,
`REGCITE_AZURE_DEPLOYMENT`, `REGCITE_AZURE_API_VERSION`. Without either it stops with a message naming them.

```
export REGCITE_LLM_PROVIDER=nvidia NVIDIA_API_KEY=...   # never committed, never printed
uv run regcite ask "What happens when a monitoring plan is found not to conform?" --mode generated
uv run regcite eval --mode generated          # the golden set; recorded, not gated
uv run regcite serve                          # the page and POST /ask then offer mode "generated"
```

```
curl -s http://127.0.0.1:8501/ask -H 'content-type: application/json'   -d '{"question": "What must the monitoring plan contain?", "mode": "extractive"}'
curl -s http://127.0.0.1:8501/trace/<request_id>   # while it is among the last 100
curl -s http://127.0.0.1:8501/healthz
```

## A second corpus: REACH and CLP

The pipeline knows no subject; a *corpus profile* is a manifest plus the files it pins. `maritime` (`corpus/manifest.yaml`, the three acts above) is the default and is unchanged. `reach` (`corpus/reach.yaml`) pins the consolidated English texts of REACH (EC) No 1907/2006 and CLP (EC) No 1272/2008, articles only. Every command takes `--corpus maritime|maritime-wide|reach`. Each profile has its own text under `data/` and its own vectors under the cache folder (`<cache>/<profile>/vectors`), so they never share a file.

```
uv run python scripts/fetch_corpus.py --corpus reach     # into data/reach/raw (ignored)
uv run regcite ask --corpus reach "Who must register a substance under REACH?"
uv run regcite serve --corpus reach                      # GET /healthz names the profile
```

**The reach profile has no quality numbers at all.** It has no golden set and no baseline, so `regcite eval --corpus reach` refuses to run. The set is the owner's to write; `corpus/reach-set.template.yaml` holds its fields and four unapproved candidate questions. The answering rules were written against the maritime acts and have not been tuned on chemicals.

### A wider maritime corpus: measured, not the default

`maritime-wide` (`corpus/maritime-wide.yaml`) holds the three maritime acts, unchanged, and 45 more EU maritime instruments: sulphur, port reception facilities, ship-source pollution, port State control, flag State, vessel traffic monitoring, alternative fuels infrastructure and the MRV and FuelEU implementing acts. That is 48 acts and 4,192 passages, each CELEX verified in Cellar and each text parsed whole. It answers questions the three acts must refuse, but on the same golden set it does worse: 10/14 against 13/14, citation coverage 0.615 against 0.923, at about 2.7 times the median latency (2026-12-17, `8392316`, [run](docs/runs/wide-2026-12-17.md)). Every quote it shows still verifies. So `maritime` stays the default and the live app. [docs/CORPUS-EXPANSION.md](docs/CORPUS-EXPANSION.md) has the method, the 14 rejected candidates and the before/after tables.

### Questions in Swedish: translated first, on request

Asked in Swedish, the 15 answerable golden questions are all refused, with the English embedding model or with either multilingual one fastembed offers. A multilingual model ranks the right articles better (recall@10 from 0.222 to 0.300 with the small model, 0.567 with one too large for the image, against 0.744 for English questions; 2026-12-16, `c3d4d07`, [record](corpus/swedish.json)), but the answer path decides scope and support on English words, so it refuses a Swedish question before reading any ranking. No multilingual model ships; translating the question does (below). Quotes are never translated. [docs/SWEDISH.md](docs/SWEDISH.md) has the six configurations, the pinned models and what would close the gap.

`--translate-question` (on `ask`, `eval` and `serve`; off by default, needs `REGCITE_LLM_PROVIDER`) has a language model translate the question into English before anything else. The English pipeline then runs unchanged, every quote stays the act's English text, and the translation is always shown beside the answer, refusals included, so a mistranslation is visible to the asker. Measured with `azure:chat` on the 17 Swedish items it raises items passed from 2/17 to 7/17, against 16/17 for English (2026-12-16, `7031a17`, [record](corpus/swedish-translated.json)): the losses are fair translations that use other words than the act's (*amend* for *modify*, *journey* for *voyage*), which the extractive answerer does not bridge. [docs/SWEDISH.md](docs/SWEDISH.md#translated-first-a2b---translate-question) has every translation of the Swedish set verbatim and what translation does not fix.

`mode: "agent"` is off unless the server is started with `--agent-provider scripted|openai`. There is no separate `page` command: `serve` was the Streamlit page and is now the API and its page (Streamlit is gone). `--trace-file PATH` also appends each trace to a file; traces always go to standard output.

## Read the plan

[Vision](docs/VISION.md) · [Roadmap](docs/ROADMAP.md) · [Backlog](docs/BACKLOG.md) · [Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) · [Delivery](docs/DELIVERY.md) · [Risks](docs/RISKS.md) · [Done](docs/DEFINITION-OF-DONE.md) · [Demo](DEMO.md) · [Decisions](docs/adr/) · [Working with Claude](docs/WORKING-WITH-CLAUDE.md)

## Licence

[Copyright © 2026 Kristoffer Harr. All rights reserved.](LICENSE) The repository is public so the work can be read
and checked; running it and quoting short passages in a review are welcome, reuse in another product needs written
permission. The regulation text is the European Union's, not mine.

## Plainly

Planned as twelve evenings (about 42 hours) with an AI coding assistant, partly to support a GenAI Developer application. Not legal advice. Source: © European Union, EUR-Lex; only the Official Journal is authentic.
