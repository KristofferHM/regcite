"""Generated answers with citation discipline, and the providers behind them (E13).

Every model here is scripted: the suite never touches the network.
"""

import itertools
import json
import re
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from regcite import serve
from regcite.answer import Answerer, RefusalReason, Status, render
from regcite.cli import main
from regcite.generate import (
    SCHEMA,
    SYSTEM,
    GeneratedAnswerer,
    Rejection,
    passages,
    render_generation,
    supported,
    unit_id,
)
from regcite.generated_eval import ERROR_LIMIT, evaluate_generated, generated_report
from regcite.llm_providers import (
    KEY_VARIABLE,
    NVIDIA_MODEL,
    PROVIDER_VARIABLE,
    LLMProviderError,
    NullProvider,
    NvidiaProvider,
    ProviderFailed,
    Reply,
    ScriptedProvider,
    TokenBucket,
    backoff,
    checked_url,
    llm_provider,
    retry_after,
)
from regcite.page import Service, mode_figures, open_service
from regcite.verify import ParsedAct, Reason
from tests.conftest import ROOT
from tests.test_page import toy

TOPIC = "What happens when a monitoring plan is found not to conform?"
PLAN = "What must the monitoring plan contain?"
PRICE = "How much does an ETS allowance cost?"
GOLDEN = ROOT / "corpus" / "golden-set.yaml"
SEARCHED = re.compile(r"Searched: 32\d{3}[LR]\d{4} \(")
FAKE_KEY = "nvapi-not-a-real-key-0123456789abcdef"


@pytest.fixture(scope="module")
def answerer(acts: dict[str, ParsedAct]) -> Answerer:
    return Answerer(acts.values())  # lexical: no model, no network


def given(user: str) -> dict[str, str]:
    """The passages of a prompt, by id, as the model sees them."""
    found = re.findall(r"\[id: ([^\]]+)\]\n(.*?)(?=\n\n\[id: |\n\nAnswer in the JSON)", user, re.S)
    return dict(found)


def longest_line(text: str) -> str:
    return max(text.split("\n"), key=len)


def reply(*sentences: tuple[str, list[tuple[str, str]]], refuse: bool = False) -> str:
    return json.dumps(
        {
            "refuse": refuse,
            "sentences": [
                {"text": text, "citations": [{"id": i, "quote": q} for i, q in cited]}
                for text, cited in sentences
            ],
        }
    )


SAYS = "It says: "


def quoting_first(_system: str, user: str) -> str:
    """A model that quotes one whole line of the first passage it was given, and writes it as its
    sentence, as the prompt asks."""
    name, text = next(iter(given(user).items()))
    line = longest_line(text)
    return reply((SAYS + line, [(name, line)]))


def outside(acts: Mapping[str, ParsedAct], user: str) -> tuple[str, str]:
    """A unit of the corpus that was not given, and a line of it that would verify there."""
    shown = given(user)
    for act in acts.values():
        for chunk in act.chunks:
            name = unit_id(chunk.celex, chunk.path)
            line = longest_line(chunk.text)
            if name not in shown and len(line) > 60 and chunk.path.count("(") >= 1:
                return name, line
    raise AssertionError("every unit was given")


# The provider seam.


def test_the_default_provider_is_none_and_has_no_model() -> None:
    chosen = llm_provider({})
    assert isinstance(chosen, NullProvider)
    assert chosen.model is None
    assert isinstance(llm_provider({PROVIDER_VARIABLE: "none"}), NullProvider)


@pytest.mark.parametrize("value", ["openai", "azure-openai", "NVIDIA", "scripted"])
def test_an_unsupported_provider_is_an_error_not_a_fallback(value: str) -> None:
    with pytest.raises(LLMProviderError, match="not supported"):
        llm_provider({PROVIDER_VARIABLE: value})


def test_an_unknown_provider_fails_the_command_at_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(PROVIDER_VARIABLE, "bogus")
    asked: list[str] = []
    monkeypatch.setattr("regcite.cli.ask", lambda *a, **k: asked.append("asked"))
    assert main(["ask", PLAN]) == 1
    assert "REGCITE_LLM_PROVIDER='bogus' is not supported" in capsys.readouterr().err
    assert asked == []  # nothing ran


def test_nvidia_needs_its_key_from_the_environment() -> None:
    with pytest.raises(LLMProviderError, match=KEY_VARIABLE):
        llm_provider({PROVIDER_VARIABLE: "nvidia"})
    chosen = llm_provider({PROVIDER_VARIABLE: "nvidia", KEY_VARIABLE: FAKE_KEY})
    assert isinstance(chosen, NvidiaProvider)
    assert chosen.model == NVIDIA_MODEL
    other = llm_provider(
        {PROVIDER_VARIABLE: "nvidia", KEY_VARIABLE: FAKE_KEY, "REGCITE_LLM_MODEL": "x/y"}
    )
    assert other.model == "x/y"


def test_the_key_is_never_shown() -> None:
    chosen = llm_provider({PROVIDER_VARIABLE: "nvidia", KEY_VARIABLE: FAKE_KEY})
    assert FAKE_KEY not in repr(chosen)
    assert FAKE_KEY not in str(vars(chosen).get("_model"))


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_the_throttle_sleeps_rather_than_bursting() -> None:
    fake = FakeClock()
    bucket = TokenBucket(30, clock=fake.clock, sleep=fake.sleep)
    sent = []
    for _ in range(4):
        bucket.take()
        sent.append(fake.now)
    assert fake.slept == pytest.approx([2.0, 2.0, 2.0])
    assert all(b - a >= 2.0 - 1e-9 for a, b in itertools.pairwise(sent))
    fake.now += 10.0  # idle time does not build up a burst
    bucket.take()
    bucket.take()
    assert fake.slept[-1] == pytest.approx(2.0)


Sent = list[tuple[str, dict[str, Any], Mapping[str, str]]]


def endpoint(replies: list[Reply]) -> tuple[Callable[[str, bytes, Mapping[str, str]], Reply], Sent]:
    sent: Sent = []

    def send(url: str, data: bytes, headers: Mapping[str, str]) -> Reply:
        sent.append((url, json.loads(data), headers))
        return replies.pop(0)

    return send, sent


def ok(text: str = '{"refuse": true, "sentences": []}') -> Reply:
    body = {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }
    return Reply(200, {}, json.dumps(body).encode())


def nvidia(replies: list[Reply], attempts: int = 5) -> tuple[NvidiaProvider, Sent, FakeClock]:
    fake = FakeClock()
    send, sent = endpoint(replies)
    bucket = TokenBucket(30, clock=fake.clock, sleep=fake.sleep)
    provider = NvidiaProvider(
        FAKE_KEY, send=send, bucket=bucket, sleep=fake.sleep, attempts=attempts
    )
    return provider, sent, fake


def test_nvidia_sends_an_openai_chat_request_with_reasoning_off_and_the_schema() -> None:
    provider, sent, _ = nvidia([ok("hi")])
    done = provider.complete("system", "user", SCHEMA)
    assert (done.text, done.prompt_tokens, done.completion_tokens) == ("hi", 11, 7)
    url, body, headers = sent[0]
    assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert body["model"] == NVIDIA_MODEL
    assert body["temperature"] == 0.0
    assert body["messages"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "user"},
    ]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert headers["Authorization"] == f"Bearer {FAKE_KEY}"


def test_retry_after_is_honoured_on_429() -> None:
    provider, sent, fake = nvidia([Reply(429, {"Retry-After": "7"}, b""), ok()])
    done = provider.complete("s", "u")
    assert done.attempts == 2
    assert len(sent) == 2
    assert 7.0 in fake.slept


def test_5xx_backs_off_exponentially_up_to_a_cap_then_fails_typed() -> None:
    provider, sent, fake = nvidia([Reply(503, {}, b"busy") for _ in range(5)])
    with pytest.raises(ProviderFailed) as failed:
        provider.complete("s", "u")
    assert failed.value.attempts == 5
    assert failed.value.status == 503
    assert len(sent) == 5
    assert [backoff(n) for n in range(1, 5)] == [2.0, 4.0, 8.0, 16.0]
    assert backoff(10) == 30.0
    for wait in (2.0, 4.0, 8.0, 16.0):  # between the five attempts; the bucket's own waits aside
        assert wait in fake.slept
    assert FAKE_KEY not in str(failed.value)


def test_a_client_error_is_not_retried() -> None:
    provider, sent, _ = nvidia([Reply(401, {}, b"no"), ok()])
    with pytest.raises(ProviderFailed, match="HTTP 401") as failed:
        provider.complete("s", "u")
    assert len(sent) == 1
    assert failed.value.attempts == 1
    assert FAKE_KEY not in str(failed.value)


def test_retry_after_reads_seconds_and_dates() -> None:
    assert retry_after({"retry-after": "3"}) == 3.0
    assert retry_after({}) is None
    assert retry_after({"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, now=1445412470.0) == 10.0


# Generation with citation discipline.


def test_the_prompt_says_quote_do_not_paraphrase_and_refuse() -> None:
    assert "Quote the legal text; do not paraphrase it." in SYSTEM
    assert "If the passages do not answer the question, refuse" in SYSTEM
    assert "Never invent an id" in SYSTEM


def test_null_provider_output_is_byte_identical(answerer: Answerer, acts: dict[str, Any]) -> None:
    generator = GeneratedAnswerer(answerer, acts, NullProvider())
    for question in (PLAN, TOPIC, PRICE, "Article 14", "Who needs a monitoring plan?"):
        made = generator.generate(question)
        today = answerer.ask(question)
        assert made.answer.to_json() == today.to_json()
        assert render_generation(made) == render(today)
        assert not made.model_asked


def test_the_ask_command_is_unchanged_with_provider_none(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    outputs = []
    for value in (None, "none"):
        if value is None:
            monkeypatch.delenv(PROVIDER_VARIABLE, raising=False)
        else:
            monkeypatch.setenv(PROVIDER_VARIABLE, value)
        for argv in (
            ["ask", PRICE],
            ["ask", PRICE, "--json"],
            ["ask", PRICE, "--mode", "extractive"],
        ):
            assert main(argv) == 0
            outputs.append(capsys.readouterr().out)
    assert outputs[:3] == outputs[3:]
    assert outputs[0] == outputs[2]


def test_generated_mode_without_a_model_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(PROVIDER_VARIABLE, raising=False)
    assert main(["ask", PLAN, "--mode", "generated"]) == 1
    assert "generated mode needs a language model" in capsys.readouterr().err


def test_a_verified_sentence_is_shown_with_its_units(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    model = ScriptedProvider([quoting_first])
    made = GeneratedAnswerer(answerer, acts, model).generate(TOPIC)
    answer = made.answer
    assert answer.status is Status.ANSWERED
    assert answer.language_model_used
    assert answer.provider == "scripted:scripted"
    assert len(made.sentences) == 1
    assert made.sentences[0].claims == (1,)
    claim = answer.claims[0]
    assert acts[claim.celex].text[claim.start : claim.end] == claim.quote
    name = made.sentences[0].units[0]
    assert name in given(model.asked[0][1])
    assert made.sentences_dropped == 0
    assert made.prompt_tokens == 100
    system, _ = model.asked[0]
    assert system == SYSTEM


def test_a_fabricated_citation_is_rejected_with_a_typed_reason(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    def fabricating(_system: str, user: str) -> str:
        name, line = outside(acts, user)
        first, text = next(iter(given(user).items()))
        return reply(
            (line, [(name, line)]),
            (longest_line(text), [(first, longest_line(text))]),
        )

    model = ScriptedProvider([fabricating])
    made = GeneratedAnswerer(answerer, acts, model).generate(TOPIC)
    reasons = [d.reason for d in made.answer.dropped]
    assert reasons == [Rejection.NOT_RETRIEVED.value]
    assert made.sentences_dropped == 1
    assert len(made.sentences) == 1
    assert len(made.sentences) == 1
    assert made.sentences[0].units == (next(iter(given(model.asked[0][1]))),)
    assert all(c.path != made.answer.dropped[0].path for c in made.answer.claims)


def test_an_id_that_is_not_in_the_corpus_is_unknown(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    def unknown(_system: str, user: str) -> str:
        first, text = next(iter(given(user).items()))
        line = longest_line(text)
        return reply(
            ("No such article.", [("32015R0757 article 999(9)", line)]),
            ("No such act.", [("32099R9999 article 1", line)]),
            ("Missing quote.", [(first, "")]),
        )

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([unknown])).generate(TOPIC)
    assert [d.reason for d in made.answer.dropped] == [
        Rejection.UNKNOWN_ID.value,
        Rejection.UNKNOWN_ID.value,
        Rejection.MALFORMED.value,
    ]


def test_a_sentence_with_no_valid_citation_is_dropped_and_counted(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    def mixed(_system: str, user: str) -> str:
        first, text = next(iter(given(user).items()))
        return reply(
            (longest_line(text), [(first, longest_line(text))]),
            ("Paraphrased.", [(first, "the plan must be fixed by the company quickly")]),
            ("Uncited.", []),
        )

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([mixed])).generate(TOPIC)
    assert made.sentences_proposed == 3
    assert made.sentences_dropped == 2
    assert len(made.sentences) == 1
    assert made.sentences[0].claims == (1,)
    assert [d.reason for d in made.answer.dropped] == [Reason.NOT_FOUND.value]


def test_a_quote_outside_the_passage_given_is_rejected(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    question = TOPIC
    shown = passages(answerer.ask(question), acts)
    whole = {p.id for p in shown}
    # A unit given only in part: its own words were given, some of its points were not. The
    # verifier alone would accept a quote from such a point under the unit's id.
    partial = [
        (p, c)
        for p in shown
        for c in acts[p.celex].chunks
        if c.path.startswith(p.path + "(") and unit_id(c.celex, c.path) not in whole
    ]
    if not partial:
        pytest.fail("every unit given was given whole; choose another question")
    parent, hidden = partial[0]
    line = longest_line(hidden.text)

    def beyond(_system: str, _user: str) -> str:
        return reply(("From a point not given.", [(parent.id, line)]))

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([beyond])).generate(question)
    assert [d.reason for d in made.answer.dropped] == [Rejection.OUTSIDE_PASSAGE.value]


def test_when_every_citation_fails_the_answer_is_a_refusal_naming_the_search(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    def wrong(_system: str, user: str) -> str:
        first = next(iter(given(user)))
        name, line = outside(acts, user)
        return reply(
            ("Paraphrase.", [(first, "a plan that does not conform is to be put right somehow")]),
            ("Fabricated.", [(name, line)]),
        )

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([wrong])).generate(TOPIC)
    answer = made.answer
    assert answer.status is Status.REFUSED
    assert answer.claims == ()
    assert answer.refusal is not None
    assert answer.refusal.reason is RefusalReason.NO_VERIFIED_CLAIM
    assert SEARCHED.search(answer.refusal.explanation)
    assert "articles only" in answer.refusal.explanation
    assert made.sentences == ()
    assert made.sentences_dropped == 2
    assert render_generation(made).count("Refused: no_verified_claim") == 1


def test_a_model_refusal_is_a_refusal_naming_the_search(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    silent = ScriptedProvider([reply(refuse=True)])
    made = GeneratedAnswerer(answerer, acts, silent).generate(TOPIC)
    assert made.model_refused
    assert made.answer.refusal is not None
    assert made.answer.refusal.reason is RefusalReason.INSUFFICIENT_EVIDENCE
    assert SEARCHED.search(made.answer.refusal.explanation)


def test_an_unreadable_reply_is_a_refusal(answerer: Answerer, acts: dict[str, ParsedAct]) -> None:
    made = GeneratedAnswerer(answerer, acts, ScriptedProvider(["Sure! The plan..."])).generate(
        TOPIC
    )
    assert made.unreadable
    assert made.answer.status is Status.REFUSED
    assert made.answer.refusal is not None
    assert SEARCHED.search(made.answer.refusal.explanation)


def test_a_fenced_json_reply_is_read(answerer: Answerer, acts: dict[str, ParsedAct]) -> None:
    def fenced(system: str, user: str) -> str:
        return "```json\n" + quoting_first(system, user) + "\n```"

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([fenced])).generate(TOPIC)
    assert made.answer.status is Status.ANSWERED


def test_out_of_scope_is_refused_before_any_model_is_asked(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    model = ScriptedProvider([])
    made = GeneratedAnswerer(answerer, acts, model).generate(PRICE)
    assert model.asked == []
    assert not made.model_asked
    assert made.answer.to_json() == answerer.ask(PRICE).to_json()


# The evaluation in generated mode.


def errors_then(n_errors: int, total: int) -> ScriptedProvider:
    failing = ProviderFailed("provider 'nvidia' failed after 5 attempts; last: HTTP 503", 503, 5)
    replies: list[Any] = [failing] * n_errors + [quoting_first] * total
    return ScriptedProvider(replies)


def test_a_run_with_too_many_provider_errors_is_not_scored(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    made = evaluate_generated(GOLDEN, acts, GeneratedAnswerer(answerer, acts, errors_then(2, 20)))
    assert len(made.errors) == 2
    assert made.run is None
    assert ERROR_LIMIT == 0.10
    text = generated_report(made, "2026-12-08", "abc", None)
    assert "NOT SCORED: 2 of 14 items" in text
    assert "above the 10% limit" in text


def test_a_run_within_the_limit_is_scored_without_the_errored_item(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    made = evaluate_generated(GOLDEN, acts, GeneratedAnswerer(answerer, acts, errors_then(1, 20)))
    assert made.run is not None
    assert len(made.errors) == 1
    errored = made.errors[0].id
    assert errored not in {r.id for r in made.run.items}
    assert made.run.inputs["items"] == 13
    assert made.run.inputs["provider_errors"] == 1
    assert all(r.verified == r.displayed for r in made.run.items)
    text = generated_report(made, "2026-12-08", "abc", None)
    assert f"Not scored, after a provider error: {errored}." in text


# The server and the page.


@pytest.fixture(scope="module")
def service(acts: dict[str, ParsedAct]) -> Service:
    return open_service(ROOT, toy)


@pytest.fixture
def generating(service: Service) -> Iterator[TestClient]:
    options = serve.Options(generator=ScriptedProvider([quoting_first] * 10))
    with TestClient(serve.web_app(service, options)) as client:
        yield client


def test_generated_mode_is_off_unless_a_provider_was_selected(service: Service) -> None:
    with TestClient(serve.web_app(service)) as client:
        response = client.post("/ask", json={"question": TOPIC, "mode": "generated"})
        assert response.status_code == 503
        assert "generated" not in client.get("/healthz").json()["modes"]


def test_generated_mode_answers_with_verified_quotes_and_traces_the_model(
    generating: TestClient, service: Service
) -> None:
    assert generating.get("/healthz").json()["modes"] == ["extractive", "generated"]
    body = generating.post("/ask", json={"question": TOPIC, "mode": "generated"}).json()
    answer = body["answer"]
    assert answer["status"] == "answered"
    assert answer["language_model_used"] is True
    for claim in answer["claims"]:
        assert service.acts[claim["celex"]].text[claim["start"] : claim["end"]] == claim["quote"]
    generated = body["generated"]
    assert generated["sentences"][0]["claims"] == [1]
    trace = body["trace"]
    assert trace["mode"] == "generated"
    assert trace["generation"]["prompt_tokens"] == 100
    assert "sentences" not in trace["generation"]
    # The quotes traced are the model's, not those of the extractive pass that retrieved.
    assert trace["verifier"]["verified"] == len(answer["claims"])
    assert (
        trace["verifier"]["checked"]
        == trace["verifier"]["verified"] + trace["verifier"]["rejected"]
    )
    assert TOPIC not in json.dumps(trace)


def test_the_page_shows_the_model_sentences_beside_the_verified_quotes(
    generating: TestClient,
) -> None:
    page = generating.post("/", data={"question": TOPIC, "mode": "generated"}).text
    assert "Generated answer" in page
    assert re.search(r"It says: [^<]+ \[1\]</p>", page)
    assert "Only the numbered quotes below are verified" in page
    assert 'value="generated"' in generating.get("/").text


def record(tmp_path: Path, **changes: Any) -> Path:
    made = {
        "measured_on": "2026-12-08",
        "commit": "0123456789ab",
        "model": "nvidia:some/model",
        "inputs": {"corpus": {}},
        "metrics": json.loads((ROOT / "corpus" / "eval-baseline.json").read_text("utf-8"))[
            "metrics"
        ],
        "items": {"a": True, "b": False},
        "generation": {
            "sentences_dropped": 3,
            "sentences_proposed": 9,
            "refusals": 2,
            "prompt_tokens_per_question": 1500.0,
            "completion_tokens_per_question": 300.0,
            "seconds_per_question_median": 4.2,
        },
    } | changes
    path = tmp_path / "eval-generated-baseline.json"
    path.write_text(json.dumps(made), encoding="utf-8")
    return path


def test_both_modes_side_by_side_name_model_date_and_commit(tmp_path: Path) -> None:
    figures = mode_figures(ROOT / "corpus" / "eval-baseline.json", record(tmp_path), {})
    assert figures.columns[1].startswith("Extractive: no language model; measured ")
    assert figures.columns[2] == (
        "Generated, NVIDIA (build.nvidia.com): model nvidia:some/model;"
        " measured 2026-12-08 at commit 0123456789ab"
    )
    assert ("items passed", "13/14", "1/2") in figures.rows
    assert ("sentences dropped", "-", "3/9") in figures.rows


@pytest.mark.parametrize("missing", ["model", "measured_on", "commit"])
def test_a_generated_number_without_model_date_or_commit_does_not_appear(
    tmp_path: Path, missing: str
) -> None:
    figures = mode_figures(
        ROOT / "corpus" / "eval-baseline.json", record(tmp_path, **{missing: ""}), {}
    )
    assert len(figures.columns) == 2
    assert all(len(row) == 2 for row in figures.rows)
    assert "does not name its model, date and commit" in figures.problem


def test_without_a_generated_record_the_page_says_so(tmp_path: Path) -> None:
    figures = mode_figures(ROOT / "corpus" / "eval-baseline.json", tmp_path / "none.json", {})
    assert "No generated run is recorded" in figures.problem


def test_a_sentence_its_quotes_do_not_hold_is_dropped_and_counted(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    """The case seen live: a sentence copied from one passage, shown under a verified quote from
    another. The quote verifies; the sentence does not rest on it."""

    def misattributing(_system: str, user: str) -> str:
        shown = [(name, longest_line(text)) for name, text in given(user).items()]
        # Two passages whose words differ: the first line is not held by the second.
        (first, one), (second, other) = next(
            (a, b) for a in shown for b in shown if a != b and not supported(a[1], [b[1]])
        )
        return reply(
            (one, [(second, other)]),
            (one, [(first, one)]),
        )

    made = GeneratedAnswerer(answerer, acts, ScriptedProvider([misattributing])).generate(TOPIC)
    assert made.sentences_proposed == 2
    assert made.sentences_dropped == 1
    assert made.sentences_unsupported == 1
    assert len(made.answer.claims) == 1  # the dropped sentence's quote is not shown either
    assert made.answer.dropped == ()  # every quote verified; it is the sentence that failed
    assert Rejection.UNSUPPORTED.value == "not_supported_by_its_quotes"


def test_support_is_judged_on_the_sentence_words_against_its_quotes() -> None:
    quote = "The company shall submit its modified monitoring plan to the administering authority"
    assert supported("The company must submit the modified monitoring plan.", [quote])
    assert not supported("The verifier records the plan in the FuelEU database.", [quote])
    assert supported("It applies.", [quote])  # no content word of its own


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.org/x",
        "http://example.org/v1",
        "gopher://x",
        "https://",
    ],
)
def test_the_request_goes_only_to_an_https_url(url: str) -> None:
    with pytest.raises(LLMProviderError, match="https only"):
        checked_url(url)


def test_https_and_local_http_are_allowed() -> None:
    assert checked_url("https://integrate.api.nvidia.com/v1/chat/completions").startswith("https")
    assert checked_url("http://127.0.0.1:8000/v1/chat/completions").startswith("http://")
