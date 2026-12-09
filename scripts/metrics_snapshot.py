"""Render GET /metrics from a real run (FDE slice B): docs/METRICS.md and its JSON.

    uv run python scripts/metrics_snapshot.py
    REGCITE_LLM_PROVIDER=azure uv run --env-file .env.local python scripts/metrics_snapshot.py

Starts the real service in process (the pinned corpus and its index), asks every golden question
through POST /ask in extractive mode, and in generated mode too when a provider is selected, then
reads GET /metrics and writes what it returned: docs/runs/metrics-<date>.json, and a table of it in
docs/METRICS.md. Nothing is computed here that the endpoint did not return. No question text is in
either file; the endpoint holds none.
"""

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from fastapi.testclient import TestClient

from regcite import observe, serve
from regcite.llm_providers import LLMProviderError, NullProvider, llm_provider
from regcite.page import open_service
from regcite.profiles import DEFAULT, PROFILES

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("index_load", "retrieval", "rerank", "extraction", "model", "verification", "total")


def cell(value: Any) -> str:
    return "-" if value is None else str(value)


def listed(counts: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in counts.items()) or "-"


def page(snapshot: dict[str, Any], json_name: str, modes: list[str], questions: int) -> str:
    model = snapshot["model"]
    verification = snapshot["verification"]
    lines = [
        "# Metrics from a real run",
        "",
        f"What `GET /metrics` returned on {date.today().isoformat()} after the {questions}"
        f" golden questions were asked through `POST /ask` in {' and '.join(modes)} mode, on the"
        " pinned corpus, in process on one laptop. Regenerate with"
        " `uv run python scripts/metrics_snapshot.py` (add `REGCITE_LLM_PROVIDER` and its"
        f" variables for generated mode). The raw response is [`{json_name}`](runs/{json_name}).",
        "",
        "The endpoint sums each request's own trace (`observe.Metrics`): numbers and labels, never"
        " the question. It holds the last 1000 requests of the process and is lost on restart,"
        " like the ring of traces. It is not Prometheus and not a dashboard: one JSON document a"
        " demo or a health check can read.",
        "",
        "## Requests",
        "",
        "| | |",
        "|---|---|",
        f"| requests | {snapshot['requests_total']} |",
        f"| by mode | {', '.join(f'{k} {v}' for k, v in snapshot['by_mode'].items())} |",
        f"| by status | {', '.join(f'{k} {v}' for k, v in snapshot['by_status'].items())} |",
        f"| refusal rate | {cell(snapshot['refusal_rate'])} |",
        f"| refusal reasons | {listed(snapshot['refusal_reasons'])} |",
        f"| verification | {verification['verified']} of {verification['checked']} quotes"
        f" checked, rate {cell(verification['rate'])} |",
        "",
        "## Stage times, milliseconds",
        "",
        "| stage | requests | p50 | p95 |",
        "|---|---|---|---|",
    ]
    for stage in STAGES:
        found = snapshot["stages_ms"].get(stage)
        if found is None:
            lines.append(f"| {stage} | 0 | - | - |")
        else:
            lines.append(f"| {stage} | {found['count']} | {found['p50']} | {found['p95']} |")
    lines += [
        "",
        "`model` is the language model's own time, in generated mode only; `rerank` is empty"
        " because reranking ships off (see ABLATION.md); `index_load` is zero because the server"
        " loads its index before it opens a port.",
        "",
        "## Language model",
        "",
        "| | |",
        "|---|---|",
        f"| questions that asked a model | {model['questions']} |",
        f"| prompt tokens per question | {cell(model['prompt_tokens_per_question'])} |",
        f"| completion tokens per question | {cell(model['completion_tokens_per_question'])} |",
        f"| sentences proposed / dropped (not held by their own quotes) |"
        f" {model['sentences_proposed']} / {model['sentences_dropped']} |",
        f"| estimated cost per question (USD) | {cell(model['estimated_cost_per_question_usd'])} |",
        f"| price basis | {model['price_basis']} |",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    chosen = PROFILES[DEFAULT]
    if chosen.golden is None:
        print("ERROR the default profile has no golden set", file=sys.stderr)
        return 1
    items = yaml.safe_load((ROOT / chosen.golden).read_text(encoding="utf-8"))["items"]
    try:
        selected = llm_provider()
        prices = observe.prices_from()
    except (LLMProviderError, ValueError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    generator = None if isinstance(selected, NullProvider) else selected
    service = open_service(ROOT, chosen=chosen)
    options = serve.Options(generator=generator, metrics=observe.Metrics(prices=prices))
    modes = ["extractive"] + (["generated"] if generator is not None else [])
    with TestClient(serve.web_app(service, options)) as client:
        for mode in modes:
            for item in items:
                response = client.post("/ask", json={"question": item["question"], "mode": mode})
                if response.status_code != 200:
                    print(
                        f"ERROR {item['id']} {mode}: HTTP {response.status_code}", file=sys.stderr
                    )
                    return 1
        snapshot = client.get("/metrics").json()
    snapshot.pop("since", None)  # the process's start time says nothing about the system
    json_name = f"metrics-{date.today().isoformat()}.json"
    runs = ROOT / "docs" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / json_name).write_bytes((json.dumps(snapshot, indent=2) + "\n").encode("utf-8"))
    text = page(snapshot, json_name, modes, len(items))
    (ROOT / "docs" / "METRICS.md").write_bytes(text.encode("utf-8"))
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
