"""GET /metrics (FDE slice B): counts, stage percentiles, refusal and verification rates, tokens
and an estimated cost, summed from the requests' own traces. Numbers only, never a question."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from regcite import observe, serve
from regcite.llm_providers import ScriptedProvider
from regcite.observe import Metrics, Prices, percentile, prices_from
from regcite.page import Service, open_service
from regcite.profiles import PROFILES
from regcite.verify import ParsedAct
from tests.conftest import ROOT
from tests.test_generate import quoting_first
from tests.test_page import toy

PLAN = "What must the monitoring plan contain?"
TOPIC = "What happens when a monitoring plan is found not to conform?"
PRICE = "How much does an ETS allowance cost?"  # refused: out of scope
MARKER = "Zanzibarquux"


def trace(
    status: str = "answered",
    total: float = 10.0,
    checked: int = 2,
    verified: int = 2,
    mode: str = "extractive",
    tokens: tuple[int, int] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    made: dict[str, Any] = {
        "mode": mode,
        "status": status,
        "refusal_reason": reason,
        "timings_ms": {"retrieval": total / 2, "rerank": None, "total": total},
        "verifier": {"checked": checked, "verified": verified},
    }
    if tokens is not None:
        made["generation"] = {
            "model_asked": True,
            "prompt_tokens": tokens[0],
            "completion_tokens": tokens[1],
            "sentences_proposed": 4,
            "sentences_dropped": 1,
        }
    return made


def test_percentile_is_the_nearest_rank() -> None:
    assert percentile([], 0.5) is None
    assert percentile([3.0, 1.0, 2.0], 0.5) == 2.0
    assert percentile([float(n) for n in range(1, 21)], 0.95) == 19.0
    assert percentile([float(n) for n in range(1, 21)], 0.5) == 10.0


def test_an_empty_server_reports_zero_and_no_rates() -> None:
    snapshot = Metrics().snapshot()
    assert snapshot["requests_total"] == 0
    assert snapshot["refusal_rate"] is None
    assert snapshot["verification"]["rate"] is None
    assert snapshot["stages_ms"] == {}
    assert snapshot["model"]["questions"] == 0
    assert snapshot["model"]["estimated_cost_per_question_usd"] is None


def test_counts_rates_and_percentiles_are_summed_from_traces() -> None:
    metrics = Metrics()
    for n in range(1, 11):
        metrics.record(trace(total=float(n)))
    metrics.record(trace("refused", total=100.0, checked=0, verified=0, reason="out_of_scope"))
    metrics.record(trace(checked=4, verified=3))
    snapshot = metrics.snapshot()
    assert snapshot["requests_total"] == 12
    assert snapshot["by_status"] == {"answered": 11, "refused": 1}
    assert snapshot["by_mode"] == {"extractive": 12}
    assert snapshot["refusal_rate"] == round(1 / 12, 6)
    assert snapshot["refusal_reasons"] == {"out_of_scope": 1}
    assert snapshot["verification"] == {"checked": 24, "verified": 23, "rate": round(23 / 24, 6)}
    total = snapshot["stages_ms"]["total"]
    assert total["count"] == 12
    assert total["p95"] == 100.0  # the twelfth of twelve, by nearest rank
    assert total["p50"] == 6.0
    assert "rerank" not in snapshot["stages_ms"]  # never run, so no percentile is invented


def test_tokens_are_per_question_asked_and_cost_needs_both_prices() -> None:
    unpriced = Metrics()
    priced = Metrics(prices=Prices(2.0, 8.0))
    for metrics in (unpriced, priced):
        metrics.record(trace(mode="generated", tokens=(1000, 200)))
        metrics.record(trace(mode="generated", tokens=(3000, 400)))
        metrics.record(trace("refused", mode="generated"))  # refused before the model
    model = unpriced.snapshot()["model"]
    assert model["questions"] == 2
    assert model["prompt_tokens_per_question"] == 2000.0
    assert model["completion_tokens_per_question"] == 300.0
    assert model["estimated_cost_per_question_usd"] is None
    assert "no price configured" in model["price_basis"]
    assert (model["sentences_proposed"], model["sentences_dropped"]) == (8, 2)
    assert model["sentences_dropped_rate"] == 0.25
    cost = priced.snapshot()["model"]["estimated_cost_per_question_usd"]
    assert cost == round((2000 * 2.0 + 300 * 8.0) / 1_000_000, 6)


def test_the_window_bounds_what_is_held_but_not_the_count() -> None:
    metrics = Metrics(window=3)
    for n in range(5):
        metrics.record(trace(total=float(n)))
    snapshot = metrics.snapshot()
    assert snapshot["requests_total"] == 5
    assert snapshot["window"] == {"held": 3, "bound": 3}
    assert snapshot["stages_ms"]["total"]["count"] == 3
    with pytest.raises(ValueError, match="at least one"):
        Metrics(window=0)


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, None),
        (
            {observe.PRICE_INPUT: "2.5", observe.PRICE_OUTPUT: "10"},
            Prices(2.5, 10.0),
        ),
    ],
)
def test_prices_are_read_only_when_both_are_set(
    environment: dict[str, str], expected: Prices | None
) -> None:
    assert prices_from(environment) == expected


@pytest.mark.parametrize(
    "environment",
    [
        {observe.PRICE_INPUT: "2.5"},
        {observe.PRICE_INPUT: "cheap", observe.PRICE_OUTPUT: "1"},
        {observe.PRICE_INPUT: "-1", observe.PRICE_OUTPUT: "1"},
        {observe.PRICE_INPUT: "nan", observe.PRICE_OUTPUT: "1"},
    ],
)
def test_a_bad_price_is_an_error_not_a_guess(environment: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="REGCITE_PRICE"):
        prices_from(environment)


@pytest.fixture(scope="module")
def service(acts: dict[str, ParsedAct]) -> Service:
    return open_service(ROOT, toy)


@pytest.fixture
def client(service: Service) -> Iterator[TestClient]:
    options = serve.Options(
        generator=ScriptedProvider([quoting_first] * 10),
        log_questions=True,  # even then, /metrics holds no question
        metrics=Metrics(prices=Prices(1.0, 4.0)),
    )
    with TestClient(serve.web_app(service, options)) as open_client:
        yield open_client


def test_metrics_follow_the_requests_the_server_answered(client: TestClient) -> None:
    assert client.get("/metrics").json()["requests_total"] == 0
    for question in (PLAN, f"{TOPIC} {MARKER}"):
        assert client.post("/ask", json={"question": question}).status_code == 200
    assert client.post("/ask", json={"question": PRICE}).status_code == 200
    generated = client.post("/ask", json={"question": TOPIC, "mode": "generated"}).json()
    response = client.get("/metrics")
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["requests_total"] == 4
    assert snapshot["by_mode"] == {"extractive": 3, "generated": 1}
    assert snapshot["by_status"]["refused"] >= 1
    assert snapshot["refusal_reasons"].get("out_of_scope") == 1
    assert snapshot["verification"]["rate"] == 1.0
    assert {"retrieval", "verification", "total"} <= set(snapshot["stages_ms"])
    assert snapshot["stages_ms"]["model"]["count"] == 1
    model = snapshot["model"]
    tokens = generated["trace"]["generation"]
    assert model["questions"] == 1
    assert model["prompt_tokens_per_question"] == tokens["prompt_tokens"]
    assert model["sentences_proposed"] == tokens["sentences_proposed"]
    assert model["sentences_dropped"] == tokens["sentences_dropped"]
    expected = (tokens["prompt_tokens"] * 1.0 + tokens["completion_tokens"] * 4.0) / 1_000_000
    assert model["estimated_cost_per_question_usd"] == round(expected, 6)
    text = json.dumps(snapshot)
    for words in (PLAN, TOPIC, PRICE, MARKER):
        assert words not in text


def test_a_request_that_failed_is_not_counted(service: Service) -> None:
    with TestClient(serve.web_app(service)) as plain:
        assert plain.post("/ask", json={"question": TOPIC, "mode": "generated"}).status_code == 503
        assert plain.get("/metrics").json()["requests_total"] == 0


def test_the_image_carries_every_record_the_page_reads() -> None:
    """Field note 2: the page read a record the image did not contain."""
    copied = " ".join(
        line
        for line in (ROOT / "Dockerfile")
        .read_text(encoding="utf-8")
        .replace("\\\n", " ")
        .splitlines()
        if line.startswith("COPY ")
    )
    for chosen in PROFILES.values():
        records = (chosen.eval_baseline, chosen.agent_baseline, chosen.generated_baseline)
        for record in (*records, *chosen.generated_records, chosen.comparison):
            if record is not None:
                assert record.as_posix() in copied, record


def test_a_request_refused_before_the_model_adds_no_model_time() -> None:
    metrics = Metrics()
    asked = trace(mode="generated", tokens=(10, 5))
    asked["timings_ms"]["model"] = 900.0
    refused = trace("refused", mode="generated")
    refused["timings_ms"]["model"] = 0.0
    refused["generation"] = {"model_asked": False, "prompt_tokens": 0, "completion_tokens": 0}
    metrics.record(asked)
    metrics.record(refused)
    assert metrics.snapshot()["stages_ms"]["model"] == {"count": 1, "p50": 900.0, "p95": 900.0}
