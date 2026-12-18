**This is a reference engagement: a project built alone, as if for a client, to show how the work would be delivered. The client does not exist.** The setting, the people and their answers below are synthetic. The system, the decisions, the numbers and the commits are real: every figure links to a committed run.

# RegCite: cited answers on EU maritime emissions regulation

## The problem, as the client stated it

A compliance team at a mid-sized shipping company (synthetic) said:

> "Our people spend hours finding where the MRV and FuelEU rules actually say something. We want to ask a question and get the answer."

That is not buildable as stated: "the answer" hides who reads it, what a wrong one costs, and which text counts. Discovery turned it into a scope. Each question below is one I would ask; each answer is the one that produced what was built.

| # | Question asked in discovery | Answer | What it changed |
|---|---|---|---|
| 1 | Who reads the answer, and what do they do next? | Compliance officers, who paste it into internal guidance and must defend it to an auditor. | Every answer cites the act, the article path and a quote with character offsets, checked verbatim against the source. |
| 2 | Is a wrong answer worse than no answer? | Much worse: a wrong citation in an audit trail is a finding. | The system refuses when evidence is thin, and says why. Refusal is a result, measured like an answer. |
| 3 | Which acts, and which versions of them? | The EU ETS Directive, MRV and FuelEU Maritime, as consolidated and in force. | A pinned corpus: each text fetched by URL and checked by SHA-256 (`corpus/manifest.yaml`). Every answer names its version. |
| 4 | Do the annexes and tables matter? | Sometimes, but the questions are mostly about the articles. | Annexes and tables are not indexed by default. A question that names an annex is refused rather than answered from the wrong place. `--include-annexes` indexes the 53 rows of the 3 tables that can be read ([ANNEXES.md](ANNEXES.md)). |
| 5 | Do you want the system to tell you what to do? | No. "What does the text say", not "what should we do". | No legal advice and no judgement: "how much will we pay" or "are we compliant" is refused as out of scope. |
| 6 | May your questions leave the building? | Not by default: questions can reveal commercial positions. | The default path uses no language model. Embeddings run locally on CPU. Traces hold a keyed hash of the question, not its text, unless the operator starts the server with `--log-questions`. A model is opt-in and named on every answer. |
| 7 | Who decides what a right answer is? | Our compliance lead. | An owner-written golden set (14 questions, 2 deliberately unanswerable) is the oracle, and CI fails on a drop below its baseline. Nobody measured may edit it. |
| 8 | How fresh must it be? | Amendments come a few times a year; dated is fine, silently stale is not. | Texts are pinned and refetched on purpose. Answers are computed from the pinned text every time: no answer cache to go stale. |
| 9 | Where must it run, and who operates it? | Our Azure tenancy. Nobody on the team does operations. | One container on Azure Container Apps, one replica at most, scaled to zero, with a monthly budget alert of 5 in the subscription's currency. Deployed by one manual workflow with no stored cloud secret. |
| 10 | Do you need drafts or summaries? | It would be nice. | Not built: a summary is a claim no quote can verify. The passages are the answer. |

## Scope and non-goals

**Built:** answers to questions about the articles of three acts, each claim a verified quote; refusals with a reason; an HTTP API with a per-request trace; a page that is a client of that API; three evaluation harnesses; an optional language model behind a verifier.

**Deliberately not built:**

- **Annexes and tables, by default.** Most tables cannot be quoted reliably as text, so a question naming an annex is refused. Behind `--include-annexes`, off by default, the 53 rows of the 3 readable tables are indexed and quoted row by row; the other 69 tables are listed with the reason ([ANNEXES.md](ANNEXES.md)).
- **Legal advice.** No interpretation of the client's own situation, no prices, no compliance verdicts.
- **Drafting.** No letters, no guidance text: the system's words would carry no citation.
- **Summarising beyond the passages.** Generated mode may phrase an answer, but a sentence is shown only if its own verified quotes hold its words.
- **Cached answers.** Every answer is recomputed from the pinned text, so a corpus update cannot leave old answers behind.

## The three decisions that mattered

### 1. Refuse instead of guess

**Alternative:** always answer from the best-ranked passages, as most retrieval demos do.

**Number:** refusal accuracy **0.929 (13/14)** on the golden set; both unanswerable questions refused on every answer path in the ablation ([ABLATION.md](ABLATION.md)). The one miss is an answerable question refused for insufficient evidence, the safe direction for this client.

Retrieval alone cannot refuse: every ranking returns passages for any question, including "how much does an allowance cost". Refusal lives in the answer path, where scope and evidence are checked.

### 2. Extractive by default; generated mode measured and shown

**Alternative:** let a language model write the answer, as the client's question implied.

**Number:** items citing every required unit fall from **0.9167 (11/12)** extractive to **0.6667 (8/12)** generated, both with NVIDIA's Nemotron ([E13 record](../corpus/eval-generated-baseline.json)) and with Azure OpenAI ([Azure record](../corpus/eval-generated-azure.json)). The model's prose reads better and cites less of what the question needs.

Generated mode ships, off by default, with every sentence held to its own verified quotes. The page shows both modes side by side, each with its model, date and commit.

### 3. Deploy by digest, then smoke-test what was deployed

**Alternative:** deploy a tag, or run a script that deploys a fixed image.

**Why:** a revision silently lagging the repository is a production failure that looks like success. It happened here: the live page served E11 while `main` had reached E13 ([field note 1](FIELD-NOTES.md#1-the-live-page-was-one-revision-behind)).

The workflow ([DEPLOY-OIDC.md](DEPLOY-OIDC.md)) builds the commit in the registry, deploys that image by digest, checks that the app runs exactly that reference, waits for `/healthz`, then asks one golden question that must be answered with a citation and one that must be refused. The run summary records the digest it deployed and the one it replaced.

## The ablation

Measured on the same 14 questions with nothing else changed ([ABLATION.md](ABLATION.md), `uv run python scripts/ablation.py`):

- **Hybrid beats dense:** recall@10 0.681 against 0.639.
- **BM25 alone is within noise of hybrid as retrieval** (0.667 against 0.681, the same 9/12 questions with every required passage in the top ten), but fusion is worth one question end to end: **13/14 against 12/14**.
- **Reranking buys recall and costs answers:** recall@10 rises to **0.750**, yet the answer path drops from **13/14 to 12/14**, at **11×** the median latency (**132 → 1455 ms**). The cross-encoder promotes a near-duplicate article from the other act into the top three.

So the reranker ships **off**, with that number on the record. A retrieval metric that rises while the answer metric falls is why the whole path is measured, not only recall.

## What the client would get next

In priority order. The estimates are mine, for one engineer, and are estimates, not measurements.

| # | Next | Why | Estimate |
|---|---|---|---|
| 1 | A golden set for the REACH and CLP corpus | The `reach` profile loads and answers, but has no oracle, so its quality is unknown. The template is written (`corpus/reach-set.template.yaml`). | 1 day of engineering, plus 2–3 days of the client's expert writing items |
| 2 | A second annotator for the evaluation | One person wrote the golden set; agreement between two would put an error bar on the oracle itself. | 2 days: second annotation, agreement (Cohen's kappa), resolution session |
| 3 | Per-tenant cost caps | Generated mode spends tokens (about 2,050 in and 300 out a question on Azure); with more than one team, spend must be capped per team, not watched. | 3–5 days: identity on requests, counters, a hard stop |
| 4 | The LangGraph comparison on the multi-hop path | The supervisor graph exists and was compared on scripted replies only ([ADR 0011](adr/0011-supervisor-graph.md)); a real model on multi-hop questions decides whether it earns its cost. | 2–3 days, plus model spend |

## Handover: the first hour for a new engineer

How the work is driven (written briefs in `docs/briefs/`, unattended sessions, the rules and the hook in `.claude/`): [WORKING-WITH-CLAUDE.md](WORKING-WITH-CLAUDE.md).

**1. The pinned corpus.** `corpus/manifest.yaml` lists each act's URL and SHA-256. Fetch and check:

```
uv sync
uv run python scripts/fetch_corpus.py
uv run python scripts/fetch_model.py
uv run python scripts/fetch_model.py --reranker
```

The texts and models land outside the repository (`data/raw`, ignored, and the user cache folder) and are checked by digest at every load.

**2. The evaluation.** `uv run regcite eval` answers the golden set, writes `out/eval/report.md`, and fails on a drop below `corpus/eval-baseline.json`. It needs no key and no network. `uv run regcite agent-eval` does the same for the agent on scripted replies.

**3. The deploy.** `gh workflow run deploy.yml` on `main`, after a one-time setup in Cloud Shell ([DEPLOY-OIDC.md](DEPLOY-OIDC.md)). Rollback is redeploying the previous digest named in the last run's summary.

**4. The environment variables.** Seven select and configure a language model; none is needed for the default path:

| Variable | For |
|---|---|
| `REGCITE_LLM_PROVIDER` | generated mode: `none` (default), `nvidia` or `azure` |
| `REGCITE_LLM_MODEL` | the NVIDIA model, if not the default |
| `NVIDIA_API_KEY` | NVIDIA |
| `REGCITE_AZURE_ENDPOINT` | Azure OpenAI, https only |
| `REGCITE_AZURE_API_KEY` | Azure OpenAI |
| `REGCITE_AZURE_DEPLOYMENT` | Azure OpenAI: the deployment is the model |
| `REGCITE_AZURE_API_VERSION` | optional, default `2024-10-21` |

Three select the retriever: `REGCITE_RETRIEVER` (`local`, the default, or `azure-search`), and for `azure-search` `REGCITE_SEARCH_ENDPOINT` and `REGCITE_SEARCH_QUERY_KEY`. `REGCITE_SEARCH_ADMIN_KEY` is for `scripts/azure_search_index.py` on a person's machine only; never give it to the app.

Seven more are optional: `REGCITE_CACHE` (where models and vectors live), `REGCITE_TRANSLATE_QUESTION` (`on` makes `serve` offer question translation, as its `--translate-question` does; it needs a model), `REGCITE_OPENAI_BASE_URL`, `REGCITE_OPENAI_API_KEY` and `REGCITE_OPENAI_MODEL` (the agent on any OpenAI-compatible endpoint), and `REGCITE_PRICE_INPUT_PER_MTOK` and `REGCITE_PRICE_OUTPUT_PER_MTOK` (the cost estimate in `/metrics`). A missing or unknown value stops the start, naming the variable; no value is ever printed.

**5. The three things that will bite you:**

1. **`deploy/azure-deploy.sh` pins an old image.** Run against an existing app, it moves the app back to that image. Use it only to create the environment; deploy with the workflow.
2. **Generated-mode numbers drift.** Three runs at temperature 0 gave 11, 10 and 10 of 14. They are recorded, never gated, and CI has no key. Do not chase a one-question difference.
3. **The golden set is the client's, not yours.** Changing an item's citations to make a test pass measures nothing. Ask the owner; the file's header says so.

## Observability

`GET /metrics` returns counts, the median and p95 of each stage, the refusal and verification rates, and tokens per question where a model was used ([METRICS.md](METRICS.md), from a real run). Each request also has a JSON trace at `GET /trace/{id}`. There is no dashboard framework: one JSON document is what this system's operators need.
