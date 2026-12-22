"""The guard on the requests that call a language model: a per-client sliding-window rate limit,
and an optional API key. Extractive mode calls no model and is never guarded. The clock is a fake:
no test sleeps. The model is a ScriptedProvider that counts what it was asked, so that a request
the guard refuses can be shown to have asked it nothing."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from regcite import cli, serve
from regcite.llm_providers import ScriptedProvider
from regcite.page import Service, open_service
from regcite.translate import Translator
from tests.conftest import ROOT
from tests.test_generate import TOPIC, quoting_first
from tests.test_page import Page, toy
from tests.test_translate import WHEN_TO_MODIFY, scripted

KEY = "not-a-real-key-Quokka"  # long enough to find, nothing a leak check would flag
WINDOW = 60
ONE = "198.51.100.1"  # addresses for documentation, RFC 5737
TWO = "198.51.100.2"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def service() -> Service:
    return open_service(ROOT, toy)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def model() -> ScriptedProvider:
    return ScriptedProvider([quoting_first] * 20)


def app(
    service: Service,
    model: ScriptedProvider,
    clock: Clock,
    limit: int = 2,
    key: str | None = None,
    translator: Translator | None = None,
) -> TestClient:
    guard = serve.Guard(limit, WINDOW, key)
    options = serve.Options(
        generator=model,
        translator=translator,
        rate_limit=guard.rate_limit(clock),
        api_key=guard.key,
    )
    return TestClient(serve.web_app(service, options))


@pytest.fixture
def limited(service: Service, model: ScriptedProvider, clock: Clock) -> Iterator[TestClient]:
    with app(service, model, clock) as client:
        yield client


@pytest.fixture
def keyed(service: Service, model: ScriptedProvider, clock: Clock) -> Iterator[TestClient]:
    with app(service, model, clock, key=KEY) as client:
        yield client


def generated(client: TestClient, **headers: str) -> Any:
    return client.post("/ask", json={"question": TOPIC, "mode": "generated"}, headers=headers)


def extractive(client: TestClient, **headers: str) -> Any:
    return client.post("/ask", json={"question": TOPIC}, headers=headers)


# Extractive mode.


def test_extractive_is_never_limited_nor_keyed(keyed: TestClient) -> None:
    for _ in range(10):  # five times the limit, without a key
        assert extractive(keyed).status_code == 200
        response = keyed.post("/", data={"question": TOPIC, "mode": "extractive"})
        assert response.status_code == 200
    assert keyed.get("/healthz").json()["guard"]["rate_limit"]["clients"] == 0


def test_extractive_still_answers_a_client_the_limit_refuses(
    limited: TestClient, model: ScriptedProvider
) -> None:
    for _ in range(2):
        assert generated(limited).status_code == 200
    assert generated(limited).status_code == 429
    assert extractive(limited).status_code == 200


# The rate limit.


def test_over_the_limit_is_a_429_with_retry_after_and_asks_no_model(
    limited: TestClient, model: ScriptedProvider, clock: Clock
) -> None:
    assert generated(limited).status_code == 200
    clock.now += 15
    assert generated(limited).status_code == 200
    asked = len(model.asked)
    clock.now += 5
    response = generated(limited)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(WINDOW - 20)  # when the first one expires
    detail = response.json()["detail"]
    assert "at most 2 per 60 seconds" in detail
    assert "extractive mode is not limited" in detail
    assert len(model.asked) == asked  # refused before the model


def test_the_window_slides_and_its_expiry_frees_the_client(
    limited: TestClient, clock: Clock
) -> None:
    assert generated(limited).status_code == 200
    clock.now += 30
    assert generated(limited).status_code == 200
    clock.now += 29.5
    assert generated(limited).status_code == 429
    clock.now += 0.5  # the first is now a full window old
    assert generated(limited).status_code == 200
    assert generated(limited).status_code == 429  # the second is still inside it
    clock.now += 30
    assert generated(limited).status_code == 200


def test_the_page_says_429_with_retry_after(limited: TestClient) -> None:
    for _ in range(2):
        assert limited.post("/", data={"question": TOPIC, "mode": "generated"}).status_code == 200
    response = limited.post("/", data={"question": TOPIC, "mode": "generated"})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(WINDOW)
    assert any("Too many requests" in line for line in Page(response.text).text())


def test_translation_is_limited_as_a_model_call(
    service: Service, model: ScriptedProvider, clock: Clock
) -> None:
    translator = Translator(scripted(), remember=False)
    with app(service, model, clock, limit=1, translator=translator) as client:
        ask = {"question": WHEN_TO_MODIFY, "translate": True}
        assert client.post("/ask", json=ask).status_code == 200
        assert client.post("/ask", json=ask).status_code == 429
        assert client.post("/ask", json={"question": WHEN_TO_MODIFY}).status_code == 200


def test_each_client_by_its_first_forwarded_hop_has_its_own_limit(limited: TestClient) -> None:
    one = {"X-Forwarded-For": f"{ONE}, 10.0.0.1"}
    for _ in range(2):
        assert generated(limited, **one).status_code == 200
    assert generated(limited, **one).status_code == 429
    # The proxy's own hop after it does not make another client; another first hop does.
    assert generated(limited, **{"X-Forwarded-For": f"{ONE}, 10.0.0.2"}).status_code == 429
    assert generated(limited, **{"X-Forwarded-For": TWO}).status_code == 200
    # Without the header the socket's peer is the client: the test client, not yet counted.
    assert generated(limited).status_code == 200


def test_the_client_address_is_in_no_trace(limited: TestClient) -> None:
    body = generated(limited, **{"X-Forwarded-For": ONE}).json()
    assert ONE not in json.dumps(body)
    assert ONE not in json.dumps(limited.get("/metrics").json())
    assert ONE not in limited.get("/healthz").text


def test_a_limit_of_zero_is_no_limit(service: Service, clock: Clock) -> None:
    model = ScriptedProvider([quoting_first] * 20)
    with app(service, model, clock, limit=0) as client:
        for _ in range(12):  # more than the default of 10
            assert generated(client).status_code == 200
        assert client.get("/healthz").json()["guard"]["rate_limit"] is None


def test_memory_is_bounded_and_a_full_table_refuses_new_clients_not_old_quota(
    clock: Clock,
) -> None:
    limit = serve.RateLimit(1, WINDOW, clock, max_clients=2)
    assert limit.admit("a") is None
    assert limit.admit("b") is None
    assert limit.admit("c") == WINDOW  # full: refused, and "a" keeps its count
    assert limit.admit("a") == WINDOW
    assert len(limit) == 2
    clock.now += WINDOW
    assert limit.admit("c") is None  # expired clients are dropped to make room
    assert len(limit) == 1


# The API key.


def test_without_the_key_a_model_request_is_a_401_and_asks_no_model(
    keyed: TestClient, model: ScriptedProvider
) -> None:
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": KEY}):
        response = generated(keyed, **headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert "Extractive mode needs none" in response.json()["detail"]
    assert model.asked == []
    assert keyed.get("/healthz").json()["guard"]["rate_limit"]["clients"] == 0  # none counted


def test_with_the_key_a_model_request_is_answered(keyed: TestClient) -> None:
    response = generated(keyed, Authorization=f"Bearer {KEY}")
    assert response.status_code == 200
    assert response.json()["answer"]["status"] == "answered"


def test_the_page_takes_the_key_in_its_field(keyed: TestClient, model: ScriptedProvider) -> None:
    fields = [a for _, a in Page(keyed.get("/").text).forms[0]["fields"]]
    [field] = [a for a in fields if a.get("name") == serve.FORM_KEY]
    assert field["type"] == "password"
    data = {"question": TOPIC, "mode": "generated"}
    assert keyed.post("/", data=data | {"key": "wrong"}).status_code == 401
    assert model.asked == []
    assert keyed.post("/", data=data | {"key": KEY}).status_code == 200


def test_the_key_is_checked_before_the_limit_counts(keyed: TestClient) -> None:
    for _ in range(5):
        assert generated(keyed).status_code == 401
    right = {"Authorization": f"Bearer {KEY}"}
    assert generated(keyed, **right).status_code == 200
    assert generated(keyed, **right).status_code == 200
    assert generated(keyed, **right).status_code == 429


def test_with_no_key_set_no_key_is_asked_for(limited: TestClient) -> None:
    assert generated(limited).status_code == 200
    assert limited.get("/healthz").json()["guard"]["api_key_required"] is False
    page = Page(limited.get("/").text)
    assert not [a for _, a in page.forms[0]["fields"] if a.get("name") == serve.FORM_KEY]


def test_the_key_appears_in_no_response_trace_or_log(
    keyed: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    right = {"Authorization": f"Bearer {KEY}"}
    texts = [
        generated(keyed, **right).text,
        generated(keyed, Authorization="Bearer wrong").text,
        keyed.post("/", data={"question": TOPIC, "mode": "generated", "key": KEY}).text,
        keyed.post("/", data={"question": TOPIC, "mode": "generated", "key": "x"}).text,
        generated(keyed, **right).text,  # the third: over the limit
        keyed.get("/healthz").text,
        keyed.get("/metrics").text,
        keyed.get("/").text,
    ]
    request_id = json.loads(texts[0])["request_id"]
    texts.append(keyed.get(f"/trace/{request_id}").text)
    texts.append(repr(keyed.app.state.server.options))  # type: ignore[attr-defined]
    texts.append(repr(serve.Guard(key=KEY)))
    out, err = capsys.readouterr()
    for text in [*texts, out, err]:
        assert KEY not in text
    assert json.loads(texts[5])["guard"]["api_key_required"] is True


# The environment.


def test_the_defaults_are_ten_an_hour_and_no_key() -> None:
    assert serve.guard_from({}) == serve.Guard(10, 3600, None)
    guard = serve.guard_from(
        {serve.RATE_LIMIT: " 3 ", serve.RATE_WINDOW: "120", serve.API_KEY: KEY}
    )
    assert (guard.limit, guard.window, guard.key) == (3, 120, KEY)
    assert serve.guard_from({serve.RATE_LIMIT: "0"}).rate_limit() is None


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        (serve.RATE_LIMIT, "ten", "REGCITE_RATE_LIMIT must be a whole number"),
        (serve.RATE_LIMIT, "-1", "REGCITE_RATE_LIMIT must be 0 or more"),
        (serve.RATE_LIMIT, "2.5", "REGCITE_RATE_LIMIT must be a whole number"),
        (serve.RATE_WINDOW, "0", "REGCITE_RATE_WINDOW_SECONDS must be 1 or more"),
        (serve.RATE_WINDOW, "1h", "REGCITE_RATE_WINDOW_SECONDS must be a whole number"),
        (serve.API_KEY, f" {KEY}", "REGCITE_API_KEY must not begin or end with white space"),
        (serve.API_KEY, "nøkkel", "REGCITE_API_KEY must be ASCII"),
    ],
)
def test_an_invalid_value_fails_the_server_at_start(
    name: str,
    value: str,
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(ValueError, match=message):
        serve.guard_from({name: value})
    monkeypatch.delenv("REGCITE_LLM_PROVIDER", raising=False)
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(serve, "run", lambda *a, **k: pytest.fail("a port was opened"))
    assert cli.main(["serve"]) == 1
    out, err = capsys.readouterr()
    assert f"ERROR guard unusable: {message}" in err
    assert KEY not in out + err
    assert "Index loaded" not in out
