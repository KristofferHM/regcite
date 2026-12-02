# RegCite

RegCite answers operational questions about EU energy and freight regulation (EU ETS maritime, MRV, FuelEU Maritime). Every answer cites the article and a quote checked verbatim against the source; when evidence is thin, it refuses. Retrieval and answer quality are to be measured against an owner-written golden set that gates CI.

**Status, 2 Dec 2026: planning only. No application code exists, nothing is deployed and no metric has been measured.** The commands below are targets and do not work yet: `serve` in Sprint 2, the rest in Sprint 0.

## Run with no cloud account (target)

Needs Python, [uv](https://docs.astral.sh/uv/) and one online setup. No key or account; offline afterwards.

```
uv sync
uv run regcite fetch     # pinned EUR-Lex texts into data/ (ignored)
uv run regcite index
uv run regcite ask "What must be monitored and reported for a ro-ro cargo?"
uv run regcite serve     # local page and API
```

The default mode returns quoted passages without a language model and says so. Ollama and Azure OpenAI are optional.

## Read the plan

[Vision](docs/VISION.md) · [Roadmap](docs/ROADMAP.md) · [Backlog](docs/BACKLOG.md) · [Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) · [Delivery](docs/DELIVERY.md) · [Risks](docs/RISKS.md) · [Done](docs/DEFINITION-OF-DONE.md) · [Demo](docs/DEMO.md) · [Decisions](docs/adr/)

## Plainly

Planned as twelve evenings (about 42 hours) with an AI coding assistant, partly to support a GenAI Developer application. Not legal advice. Source: © European Union, EUR-Lex; only the Official Journal is authentic.
