"""The HTTP API and its trace (RC-07b, RC-20)."""

import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from regcite import observe, serve
from regcite.answer import Answerer
from regcite.cli import main
from regcite.page import Service, open_service
from regcite.providers import Provider, ScriptedChatModel, steps_of
from regcite.trace import RING_SIZE, Traces, question_hash
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT
from tests.test_page import toy

PLAN = "What must the monitoring plan contain?"
PRICE = "How much does an ETS allowance cost?"
TOPIC = "What happens when a monitoring plan is found not to conform?"
# A word no act uses, so that finding it anywhere means the question's text got there.
MARKER = "Zanzibarquux"
AUTHORIZATION = "Bearer not-a-real-token-feedbeef"
COOKIE = "session=cookie-feedface"
CLIENT = "203.0.113.7"  # an address for documentation, RFC 5737

TRACE_FIELDS = {
    "trace_version",
    "request_id",
    "timestamp",
    "question_hash",
    "question_length",
    "question_logged",
    "mode",
    "retrieval",
    "retriever",
    "timings_ms",
    "chunks",
    "quotes",
    "verifier",
    "status",
    "refusal_reason",
    "provider",
    "language_model_used",
    "model_turns",
    "tool_calls",
    "bounds",
}
STAGES = {"index_load", "retrieval", "rerank", "extraction", "verification", "model", "total"}
CHUNK_FIELDS = {
    "id",
    "act",
    "path",
    "rank",
    "lexical_rank",
    "dense_rank",
    "score",
    "score_kind",
    "fused_rank_before_rerank",
}
# The agent's scripted replies: a search whose query holds the marker, then one real quote.
QUOTE = "the company concerned shall revise its monitoring plan accordingly"
SCRIPT: list[dict[str, Any]] = [
    {"tool_calls": [{"name": "search_regulation", "args": {"query": f"plan {MARKER}"}}]},
    {"final": {"claims": [{"act": MRV, "path": "article 13(1)", "quote": QUOTE}]}},
]


@pytest.fixture(scope="module")
def service(acts: dict[str, ParsedAct]) -> Service:
    return open_service(ROOT, toy)


def scripted() -> Provider:
    """A fresh scripted model per request: a scripted model keeps what it was sent."""
    return Provider("scripted", ScriptedChatModel(steps=steps_of(SCRIPT)), False)


def app_client(service: Service | None, **options: Any) -> TestClient:
    return TestClient(serve.web_app(service, serve.Options(**options)))


@pytest.fixture
def client(service: Service, tmp_path: Path) -> Iterator[TestClient]:
    traces = Traces(path=tmp_path / "traces.jsonl")
    with app_client(service, traces=traces, agent=scripted) as open_client:
        yield open_client


def ask(client: TestClient, question: str, **more: Any) -> dict[str, Any]:
    response = client.post("/ask", json={"question": question, **more})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


# POST /ask


def test_ask_answers_the_monitoring_plan_question_with_offsets(
    client: TestClient, service: Service
) -> None:
    body = ask(client, PLAN)
    answer = body["answer"]
    assert answer["status"] == "answered"
    assert answer["claims"]
    for claim in answer["claims"]:
        act = service.acts[claim["celex"]]
        assert act.text[claim["start"] : claim["end"]] == claim["quote"]
        assert claim["path"].startswith(f"article {claim['article']}")
        assert claim["version"] == act.version
    assert answer["provider"] == "extractive"
    assert answer["language_model_used"] is False
    assert body["mode"] == "extractive"
    assert body["question_logged"] is False


def test_ask_refuses_the_price_question_and_names_what_was_searched(client: TestClient) -> None:
    answer = ask(client, PRICE)["answer"]
    assert answer["status"] == "refused"
    assert answer["claims"] == []
    assert answer["refusal"]["reason"] == "out_of_scope"
    assert answer["search"]["acts"]
    for act in answer["search"]["acts"]:
        assert act in answer["refusal"]["explanation"]
    assert "Searched: " in answer["refusal"]["explanation"]
    assert answer["search"]["queries"] == ["allowance cost"]


def test_the_api_and_the_page_are_one_answer_path(client: TestClient, service: Service) -> None:
    body = ask(client, TOPIC)
    expected = service.ask(TOPIC)
    assert body["answer"]["claims"] == [
        {
            "celex": c.celex,
            "version": c.version,
            "article": c.article,
            "path": c.path,
            "quote": c.quote,
            "start": c.start,
            "end": c.end,
        }
        for c in expected.claims
    ]
    assert body["answer"]["retrieval"] == expected.retrieval == "hybrid"


@pytest.mark.parametrize(
    "sent",
    [
        {"question": ""},
        {"question": "x" * 501},
        {"question": PLAN, "mode": "oracle"},
        {"question": PLAN, "extra": 1},
        {"mode": "extractive"},
    ],
)
def test_a_bad_request_is_refused_before_anything_is_asked(
    client: TestClient, sent: dict[str, Any]
) -> None:
    assert client.post("/ask", json=sent).status_code == 422


def test_agent_mode_is_off_unless_the_server_was_started_with_it(service: Service) -> None:
    with app_client(service) as client:
        response = client.post("/ask", json={"question": PLAN, "mode": "agent"})
        assert response.status_code == 503
        assert "--agent-provider" in response.json()["detail"]
        assert client.get("/healthz").json()["modes"] == ["extractive"]


def test_without_an_index_nothing_is_answered() -> None:
    with app_client(None) as client:
        assert client.post("/ask", json={"question": PLAN}).status_code == 503


# GET /healthz


def test_healthz_fails_when_the_index_is_missing(service: Service) -> None:
    with app_client(None) as client:
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json() == {"status": "index not loaded"}
    with app_client(replace(service, index=None)) as client:
        assert client.get("/healthz").status_code == 503


def test_healthz_states_the_index_the_acts_and_their_digests(service: Service) -> None:
    with app_client(service) as client:
        health = client.get("/healthz").json()
    manifest = yaml.safe_load((ROOT / "corpus" / "manifest.yaml").read_text("utf-8"))
    pinned = {str(a["celex"]): a["sha256"] for a in manifest["acts"]}
    assert health["status"] == "ok"
    assert health["acts"] == sorted(pinned)
    assert health["passages"] == len(service.chunks)
    assert {k: v["sha256"] for k, v in health["corpus"].items()} == pinned
    assert sum(v["passages"] for v in health["corpus"].values()) == len(service.chunks)
    assert service.index is not None
    assert health["index"]["embedder"] == "flat"
    assert health["index"]["digest"] == service.index.digest
    assert len(health["index"]["digest"]) == 64
    assert health["question_logging"] is False
    assert health["traces"]["bound"] == RING_SIZE


def test_every_response_names_the_commit_it_was_built_from(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = "28b5d15" + "0" * 33
    monkeypatch.setenv("REGCITE_COMMIT", sha)
    monkeypatch.setenv("CONTAINER_APP_REVISION", "regcite--abc123")
    with app_client(service) as client:
        health = client.get("/healthz")
        assert health.headers["X-RegCite-Commit"] == sha
        assert health.json()["commit"] == sha
        assert health.json()["revision"] == "regcite--abc123"
        assert client.get("/no-such-page").headers["X-RegCite-Commit"] == sha
    # Not a full sha (unset, or anything injected): "unknown", never echoed.
    for value in ("", "main", "abc\r\nSet-Cookie: x=1"):
        monkeypatch.setenv("REGCITE_COMMIT", value)
        with app_client(service) as client:
            assert client.get("/healthz").headers["X-RegCite-Commit"] == "unknown"


# The trace.


def test_the_trace_has_every_field_and_no_question_text(client: TestClient) -> None:
    question = f"What must the monitoring plan contain? {MARKER}"
    body = ask(client, question)
    trace = body["trace"]
    assert set(trace) == TRACE_FIELDS
    assert trace["request_id"] == body["request_id"]
    assert set(trace["timings_ms"]) == STAGES
    assert trace["question_hash"] == question_hash(question)
    assert trace["question_length"] == len(question)
    assert trace["question_logged"] is False
    assert trace["mode"] == "extractive"
    assert trace["retrieval"] in ("lexical", "hybrid", "reranked")
    assert trace["provider"] == "extractive"
    for chunk in trace["chunks"]:
        assert set(chunk) == CHUNK_FIELDS
    text = json.dumps(trace)
    assert MARKER not in text
    assert MARKER.lower() not in text.lower()
    assert "monitoring plan contain" not in text


def test_a_topic_trace_has_ranks_scores_timings_and_verifier_results(
    client: TestClient, service: Service
) -> None:
    trace = ask(client, TOPIC)["trace"]
    answer = service.ask(TOPIC)
    assert trace["retrieval"] == "hybrid"
    assert [c["id"] for c in trace["chunks"]] == list(answer.search.considered)
    for chunk in trace["chunks"]:
        assert chunk["act"] == service.chunks[chunk["id"]].celex
        assert chunk["path"] == service.chunks[chunk["id"]].path
        assert chunk["score_kind"] == "rrf"
        assert chunk["lexical_rank"] is not None or chunk["dense_rank"] is not None
    scores = [c["score"] for c in trace["chunks"]]
    assert scores == sorted(scores, reverse=True)
    timings = trace["timings_ms"]
    assert timings["rerank"] is None  # off
    assert timings["model"] is None  # extractive
    parts = [timings[k] for k in ("index_load", "retrieval", "extraction", "verification")]
    assert all(p >= 0 for p in parts)
    assert sum(parts) == pytest.approx(timings["total"], abs=0.01)
    assert timings["retrieval"] > 0
    verified = [q for q in trace["quotes"] if q["status"] == "verified"]
    assert [(q["act"], q["path"], q["start"], q["end"]) for q in verified] == [
        (c.celex, c.path, c.start, c.end) for c in answer.claims
    ]
    assert trace["verifier"]["verified"] == len(answer.claims) == trace["verifier"]["claims_shown"]
    assert trace["status"] == "answered"
    assert trace["refusal_reason"] is None


def test_a_refusal_trace_gives_its_reason(client: TestClient) -> None:
    trace = ask(client, PRICE)["trace"]
    assert trace["status"] == "refused"
    assert trace["refusal_reason"] == "out_of_scope"
    assert trace["quotes"] == []
    assert "allowance" not in json.dumps(trace)


class Reversed:
    """A reranker that puts the fused order upside down."""

    identity = "reversed"

    def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        return [float(i) for i in range(len(texts))]


def test_a_reranked_trace_says_so_and_keeps_the_fused_rank(service: Service) -> None:
    answerer = Answerer(service.acts.values(), toy, lambda: Reversed())
    with app_client(replace(service, answerer=answerer)) as client:
        trace = ask(client, TOPIC)["trace"]
    assert trace["retrieval"] == "reranked"
    assert trace["timings_ms"]["rerank"] is not None
    before = [c["fused_rank_before_rerank"] for c in trace["chunks"]]
    assert all(rank is not None for rank in before)
    assert before != sorted(before)  # the reranker's order is not the fused one


def test_agent_mode_traces_turns_and_tool_calls_without_the_query(client: TestClient) -> None:
    body = ask(
        client, f"What must a company do when its plan does not conform? {MARKER}", mode="agent"
    )
    trace = body["trace"]
    assert body["answer"]["provider"] == "scripted"
    assert body["answer"]["status"] == "answered"
    assert trace["mode"] == "agent"
    assert trace["model_turns"] == 2
    assert trace["timings_ms"]["extraction"] is None
    assert trace["timings_ms"]["model"] is not None
    assert [c["tool"] for c in trace["tool_calls"]] == ["search_regulation"]
    assert trace["tool_calls"][0]["arguments"] == {"query_length": len(f"plan {MARKER}")}
    assert trace["chunks"]
    assert [q["status"] for q in trace["quotes"]] == ["verified"]
    assert MARKER not in json.dumps(trace)
    # The response to the asker shows what the model searched for; the trace does not.
    assert MARKER in json.dumps(body["agent"])


def test_no_header_cookie_or_secret_reaches_the_trace(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/ask",
        json={"question": PLAN},
        headers={"Authorization": AUTHORIZATION, "Cookie": COOKIE, "X-Forwarded-For": CLIENT},
    )
    trace = response.json()["trace"]
    logged = (tmp_path / "traces.jsonl").read_text(encoding="utf-8")
    for text in (json.dumps(trace), json.dumps(client.get(f"/trace/{trace['request_id']}").json())):
        for secret in ("not-a-real-token", "Bearer", "feedbeef", "feedface", "cookie", CLIENT):
            assert secret not in text
        assert "testclient" not in text  # the client's host
    assert "not-a-real-token" not in logged
    assert "feedface" not in logged


def test_the_trace_is_served_while_it_is_held(client: TestClient) -> None:
    body = ask(client, PLAN)
    held = client.get(f"/trace/{body['request_id']}")
    assert held.status_code == 200
    assert held.json() == body["trace"]
    assert client.get("/trace/not-a-request").status_code == 404


def test_the_ring_drops_the_oldest_at_its_bound(service: Service) -> None:
    traces = Traces(size=3)
    with app_client(service, traces=traces) as client:
        ids = [ask(client, question)["request_id"] for question in (PLAN, PRICE, TOPIC, PLAN)]
        assert len(traces) == 3
        assert traces.ids() == ids[1:]
        assert client.get(f"/trace/{ids[0]}").status_code == 404
        for request_id in ids[1:]:
            assert client.get(f"/trace/{request_id}").status_code == 200
        assert client.get("/healthz").json()["traces"] == {"held": 3, "bound": 3}
    with pytest.raises(ValueError, match="at least one"):
        Traces(size=0)


def test_the_page_traces_its_question_like_the_api(client: TestClient, tmp_path: Path) -> None:
    page = client.post("/", data={"question": f"{PLAN} {MARKER}", "mode": "extractive"})
    assert page.status_code == 200
    logged = (tmp_path / "traces.jsonl").read_text(encoding="utf-8")
    assert len(logged.splitlines()) == 1
    assert MARKER not in logged
    request_id = json.loads(logged)["request_id"]
    assert f"/trace/{request_id}" in page.text


# --log-questions


def test_only_log_questions_puts_the_text_in_the_log(service: Service, tmp_path: Path) -> None:
    question = f"{PLAN} {MARKER}"
    for logging in (False, True):
        log = tmp_path / f"traces-{logging}.jsonl"
        options = {"traces": Traces(path=log), "log_questions": logging, "agent": scripted}
        with app_client(service, **options) as client:
            body = ask(client, question)
            ask(client, question, mode="agent")
            client.post("/", data={"question": question})
            assert body["question_logged"] is logging
            assert client.get("/healthz").json()["question_logging"] is logging
            notice = "--log-questions" in client.get("/").text
        assert notice is logging
        text = log.read_text(encoding="utf-8")
        assert len(text.splitlines()) == 3
        assert (MARKER in text) is logging
        assert (MARKER in json.dumps(body["trace"])) is logging


def test_log_questions_is_off_unless_asked_for(
    service: Service, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    started: list[serve.Options] = []
    monkeypatch.setattr("regcite.page.open_service", lambda _root, chosen: service)
    monkeypatch.setattr(
        serve, "run", lambda _service, _host, _port, options: started.append(options)
    )
    trace_file = tmp_path / "t.jsonl"
    assert main(["serve"]) == 0
    assert main(["serve", "--log-questions", "--trace-file", str(trace_file)]) == 0
    assert [o.log_questions for o in started] == [False, True]
    assert started[0].agent is None


# The answer path is only watched, never changed.


@pytest.mark.parametrize("question", [PLAN, PRICE, TOPIC, "What is a port of call?", "Article 14"])
def test_observing_changes_no_answer(service: Service, question: str) -> None:
    plain = service.ask(question)
    with observe.observing() as probe:
        watched = service.ask(question)
    assert watched == plain
    assert probe.checked or plain.refusal is not None
    assert observe.current() is None
