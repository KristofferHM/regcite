"""Translate the question, never the evidence (A2b). With --translate-question a Swedish question
is answered as its English counterpart is, and the translation is shown beside the answer; without
it, the question is refused as before; with no configured model the flag is an error, never a
silent skip. The model here is scripted: it translates by looking the question up in the
committed Swedish set. Needs the English model (scripts/fetch_model.py)."""

import dataclasses
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from regcite import cli, serve
from regcite.llm_providers import ScriptedProvider
from regcite.page import Service, open_service
from regcite.translate import (
    NOT_CONFIGURED,
    SYSTEM,
    Translating,
    TranslationFailed,
    Translator,
    cleaned,
    required,
)
from tests.conftest import ROOT
from tests.test_page import Page, toy

SWEDISH = ROOT / "corpus" / "golden-sv.yaml"
ENGLISH_SETS = (ROOT / "corpus" / "golden-set.yaml", ROOT / "corpus" / "golden-annex.yaml")
# mrv-06: its required unit is MRV Article 7(2).
WHEN_TO_MODIFY = "När måste ett företag ändra sin övervakningsplan?"
# out-of-scope-01: refused in English too.
PRICE = "Hur mycket kostar ETS-utsläppsrätterna för en överfart mellan Klaipeda och Karlshamn 2026?"


def _items(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))["items"]
    return items


ENGLISH_OF: dict[str, str] = {
    sv["question"]: en["question"]
    for sv, en in zip(_items(SWEDISH), [i for p in ENGLISH_SETS for i in _items(p)], strict=True)
}


def by_the_set(system: str, user: str) -> str:
    """A translator that knows only the committed set: the English question of each item."""
    assert system == SYSTEM
    return ENGLISH_OF[user]


def scripted(n: int = 20) -> ScriptedProvider:
    return ScriptedProvider([by_the_set] * n, name="scripted", model="translator")


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REGCITE_LLM_PROVIDER", raising=False)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ScriptedProvider:
    """The configured model, as cli.llm_provider would return it."""
    chosen = scripted()
    monkeypatch.setattr(cli, "llm_provider", lambda: chosen)
    return chosen


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


# The translator.


def test_the_reply_is_taken_as_one_line_without_quotation_marks() -> None:
    assert cleaned('  "When must a company\n modify its monitoring plan?"  ') == (
        "When must a company modify its monitoring plan?"
    )
    assert cleaned("“What is a voyage?”") == "What is a voyage?"


@pytest.mark.parametrize("reply", ["", "   ", '""', "x" * 2001])
def test_no_usable_translation_is_an_error_not_the_original(reply: str) -> None:
    with pytest.raises(TranslationFailed):
        Translator(ScriptedProvider([reply]))(WHEN_TO_MODIFY)


def test_no_configured_model_is_refused_by_the_translator() -> None:
    from regcite.llm_providers import LLMProviderError, NullProvider

    for none in (None, NullProvider()):
        with pytest.raises(LLMProviderError, match="--translate-question needs a language model"):
            required(none)


def test_an_evaluation_asks_once_per_question_a_server_every_time() -> None:
    remembering = Translator(scripted())
    remembering(WHEN_TO_MODIFY)
    remembering(WHEN_TO_MODIFY)
    assert len(remembering.model.asked) == 1  # type: ignore[attr-defined]
    assert [t.asked for t in remembering.made()] == [WHEN_TO_MODIFY]
    forgetting = Translator(scripted(), remember=False)
    forgetting(WHEN_TO_MODIFY)
    forgetting(WHEN_TO_MODIFY)
    assert len(forgetting.model.asked) == 2  # type: ignore[attr-defined]
    assert forgetting.made() == []


def test_the_answerer_is_asked_the_english_and_nothing_else() -> None:
    class Echo:
        def __init__(self) -> None:
            self.asked: list[str] = []

        def ask(self, question: str) -> str:
            self.asked.append(question)
            return question

    echo = Echo()
    translating = Translating(echo, Translator(scripted()))
    assert translating.ask(WHEN_TO_MODIFY) == ENGLISH_OF[WHEN_TO_MODIFY]
    assert echo.asked == [ENGLISH_OF[WHEN_TO_MODIFY]]
    assert translating.translations[0].asked == WHEN_TO_MODIFY


# ask.


def test_a_swedish_question_with_translation_answers_as_its_english_counterpart(
    model: ScriptedProvider, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "ask", WHEN_TO_MODIFY, "--translate-question", "--json")
    assert code == 0, err
    translated = json.loads(out)
    code, out, _ = run(capsys, "ask", ENGLISH_OF[WHEN_TO_MODIFY], "--json")
    assert code == 0
    english = json.loads(out)
    shown = translated.pop("translation")
    assert translated == english  # the same answer, claim for claim, offset for offset
    assert english["status"] == "answered"
    assert any(c["path"].startswith("article 7(2)") for c in english["claims"])
    assert shown["asked"] == WHEN_TO_MODIFY
    assert shown["english"] == ENGLISH_OF[WHEN_TO_MODIFY]
    assert shown["model"] == "scripted:translator"
    assert model.asked == [(SYSTEM, WHEN_TO_MODIFY)]  # the question, and nothing of the acts


def test_without_the_flag_a_swedish_question_is_still_refused_and_no_model_is_asked(
    model: ScriptedProvider, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "ask", WHEN_TO_MODIFY, "--json")
    assert code == 0
    answer = json.loads(out)
    assert answer["status"] == "refused"
    assert answer["refusal"]["reason"] == "out_of_scope"
    assert "translation" not in answer
    assert model.asked == []


def test_the_translation_is_printed_above_the_answer_and_above_a_refusal(
    model: ScriptedProvider, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "ask", WHEN_TO_MODIFY, "--translate-question")
    assert code == 0
    head = out.split("\n\n", 1)[0]
    assert f"Asked: {WHEN_TO_MODIFY}" in head
    assert "answered as (machine translation by scripted:translator): " in head
    assert ENGLISH_OF[WHEN_TO_MODIFY] in head
    assert "Status: answered" in out
    code, out, _ = run(capsys, "ask", PRICE, "--translate-question")
    assert code == 0
    assert f"Asked: {PRICE}" in out
    assert ENGLISH_OF[PRICE] in out
    assert "Refused:" in out


@pytest.mark.usefixtures("no_model")
@pytest.mark.parametrize(
    "argv",
    [
        ["ask", WHEN_TO_MODIFY, "--translate-question"],
        ["ask", WHEN_TO_MODIFY, "--translate-question", "--mode", "generated"],
        ["eval", "--translate-question"],
        ["serve", "--translate-question"],
    ],
)
def test_with_no_configured_model_the_flag_is_a_clear_error(
    argv: list[str], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(serve, "run", lambda *a, **k: pytest.fail("a port was opened"))
    code, out, err = run(capsys, *argv)
    assert code == 1
    assert NOT_CONFIGURED in err
    assert "Status:" not in out
    assert "Index loaded" not in out


def test_a_failed_translation_answers_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "llm_provider", lambda: ScriptedProvider([""]))
    code, out, err = run(capsys, "ask", WHEN_TO_MODIFY, "--translate-question")
    assert code == 1
    assert "returned no translation" in err
    assert out == ""


@pytest.mark.parametrize("extra", [["--mode", "generated"], ["--write-baseline", "translated"]])
def test_a_translated_evaluation_is_never_recorded_or_generated(
    model: ScriptedProvider, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    code, _, err = run(capsys, "eval", "--translate-question", *extra)
    assert code == 2
    assert "never recorded" in err
    assert model.asked == []


def test_a_translated_evaluation_lists_every_translation_and_is_not_gated(
    model: ScriptedProvider, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    item = next(i for i in _items(SWEDISH) if i["id"] == "mrv-06")
    golden = tmp_path / "golden.yaml"
    golden.write_text(yaml.safe_dump({"version": 1, "items": [item]}, allow_unicode=True), "utf-8")
    code, out, err = run(
        capsys, "eval", "--translate-question", "--golden", str(golden), "--out", str(tmp_path)
    )
    assert code == 0, err
    assert "1/1 items passed" in out
    assert f"- {WHEN_TO_MODIFY}\n  -> {ENGLISH_OF[WHEN_TO_MODIFY]}" in out
    assert "Gate: not run on translated questions" in out
    assert len(model.asked) == 1  # both variants searched for the same English


def test_a_perfect_translation_gives_every_item_the_english_result(tmp_path: Path) -> None:
    """All 17: a translator that returns each item's English question reproduces the English run
    item for item, cites included. What a real model's run differs by is then its translation's."""
    from regcite.answer import Answerer, hybrid_loader, load_acts
    from regcite.evaluate import evaluate
    from regcite.profiles import DEFAULT, PROFILES

    a2 = _script().A2
    chosen = PROFILES[DEFAULT]
    outcomes: dict[str, list[tuple[str, bool, str, tuple[Any, ...]]]] = {"en": [], "sv": []}
    for annexes in (False, True):
        acts = {a.celex: a for a in load_acts(ROOT, chosen, annexes=annexes)}
        answerer = Answerer(acts.values(), hybrid_loader(chosen), None, chosen.naming)
        for language in outcomes:
            items = [i for i in a2.items_of(language) if i["annexes"] == annexes]
            golden = a2.golden_file(items, tmp_path, f"{language}-{annexes}")
            asked = answerer if language == "en" else Translating(answerer, Translator(scripted()))
            outcomes[language] += [
                (r.id, r.passed, r.status, r.cited) for r in evaluate(golden, acts, asked).items
            ]
    assert outcomes["sv"] == outcomes["en"]
    assert sum(passed for _, passed, _, _ in outcomes["en"]) == 16


def test_a_translated_evaluation_still_fails_on_an_unverified_quote(
    model: ScriptedProvider,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR 0005: unverified displayed quotes always fail, translated or not. The comparison with
    the baseline is skipped for translated questions; this check is not (found by rules-check)."""
    from regcite.evaluate import evaluate as real

    def one_quote_unverified(*args: Any, **kwargs: Any) -> Any:
        run = real(*args, **kwargs)
        first = run.items[0]
        assert first.displayed > 0
        tampered = dataclasses.replace(first, verified=first.displayed - 1)
        return dataclasses.replace(run, items=(tampered, *run.items[1:]))

    monkeypatch.setattr(cli, "evaluate", one_quote_unverified)
    item = next(i for i in _items(SWEDISH) if i["id"] == "mrv-06")
    golden = tmp_path / "golden.yaml"
    golden.write_text(yaml.safe_dump({"version": 1, "items": [item]}, allow_unicode=True), "utf-8")
    code, _, err = run(
        capsys, "eval", "--translate-question", "--golden", str(golden), "--out", str(tmp_path)
    )
    assert code == 3
    assert "GATE FAILED mrv-06: 1 displayed quote(s) do not verify" in err


# serve: the API and the page.


@pytest.fixture(scope="module")
def service() -> Service:
    return open_service(ROOT, toy)


@pytest.fixture
def offered(service: Service) -> Iterator[TestClient]:
    options = serve.Options(translator=Translator(scripted(), remember=False))
    with TestClient(serve.web_app(service, options)) as client:
        yield client


@pytest.fixture
def plain(service: Service) -> Iterator[TestClient]:
    with TestClient(serve.web_app(service)) as client:
        yield client


def test_the_api_answers_the_translation_and_returns_it(
    offered: TestClient, plain: TestClient
) -> None:
    body = offered.post("/ask", json={"question": WHEN_TO_MODIFY, "translate": True}).json()
    english = plain.post("/ask", json={"question": ENGLISH_OF[WHEN_TO_MODIFY]}).json()
    assert body["answer"] == english["answer"]
    assert body["translation"]["asked"] == WHEN_TO_MODIFY
    assert body["translation"]["english"] == ENGLISH_OF[WHEN_TO_MODIFY]
    traced = body["trace"]["translation"]
    assert traced["model"] == "scripted:translator"
    assert traced["english"] is None  # the question's text is not logged, nor its translation
    assert "translation" in body["trace"]["timings_ms"]


def test_a_request_that_does_not_ask_is_answered_as_before(
    offered: TestClient, plain: TestClient
) -> None:
    body = offered.post("/ask", json={"question": WHEN_TO_MODIFY}).json()
    assert "translation" not in body
    assert "translation" not in body["trace"]
    assert body["answer"]["refusal"]["reason"] == "out_of_scope"
    before = plain.post("/ask", json={"question": WHEN_TO_MODIFY}).json()
    assert body["answer"] == before["answer"]
    assert "translation" not in plain.get("/healthz").json()
    assert offered.get("/healthz").json()["translation"] == "offered"


def test_a_server_without_translation_says_so(plain: TestClient) -> None:
    response = plain.post("/ask", json={"question": WHEN_TO_MODIFY, "translate": True})
    assert response.status_code == 503
    assert "--translate-question" in response.json()["detail"]


def test_the_page_offers_the_translation_only_when_the_server_does(
    offered: TestClient, plain: TestClient
) -> None:
    def boxes(client: TestClient) -> list[dict[str, str | None]]:
        page = Page(client.get("/").text)
        return [a for tag, a in page.forms[0]["fields"] if a.get("name") == "translate"]

    assert boxes(plain) == []
    [box] = boxes(offered)
    assert box["type"] == "checkbox"
    assert "checked" not in box  # asked for, never assumed


def test_the_page_shows_the_translation_beside_the_answer(offered: TestClient) -> None:
    response = offered.post(
        "/",
        data={"question": WHEN_TO_MODIFY, "mode": "extractive", "translate": "on"},
    )
    assert response.status_code == 200
    page = Page(response.text)
    lines = page.text("p")
    assert f"Asked: {WHEN_TO_MODIFY}" in lines
    assert f"Searched for and answered as: {ENGLISH_OF[WHEN_TO_MODIFY]}" in lines
    assert any("machine translation of your question" in line for line in lines)
    unticked = Page(offered.post("/", data={"question": WHEN_TO_MODIFY}).text)
    assert f"Question: {WHEN_TO_MODIFY}" in unticked.text("p")
    assert not any(line.startswith("Searched for and answered as") for line in unticked.text("p"))


def test_a_failed_translation_is_a_502_and_answers_nothing(service: Service) -> None:
    options = serve.Options(translator=Translator(ScriptedProvider([""]), remember=False))
    with TestClient(serve.web_app(service, options)) as client:
        response = client.post("/ask", json={"question": WHEN_TO_MODIFY, "translate": True})
    assert response.status_code == 502
    assert "translation failed" in response.json()["detail"]


def test_the_tokens_of_a_translation_are_recorded() -> None:
    provider = ScriptedProvider([ENGLISH_OF[WHEN_TO_MODIFY]], tokens=(41, 9))
    made = Translator(provider)(WHEN_TO_MODIFY)
    assert (made.prompt_tokens, made.completion_tokens) == (41, 9)


# The record of the run on a real model (scripts/translate_sv.py --run) and the doc made from it.
# Only what holds whatever the model translated: the translations themselves are what it said.

RECORD = ROOT / "corpus" / "swedish-translated.json"


def _script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "translate_sv", ROOT / "scripts" / "translate_sv.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_record_holds_what_translation_cannot_change() -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert record["system_prompt"] == SYSTEM
    assert record["translator"] not in ("", "none", "scripted")
    configurations = record["configurations"]
    assert configurations["en"]["items_passed"] == [16, 17]  # the English path, unchanged
    typed = configurations["sv"]["items"]
    assert [i for i in typed if i["answerable"] and i["passed"]] == []  # still refused, as in A2
    for name, configuration in configurations.items():
        verified, displayed = configuration["citations_verified"]
        assert verified == displayed, name  # every quote shown is the act's text, translated or not
    translated = configurations["sv-translated"]["items"]
    assert [i["id"] for i in translated] == [i["id"] for i in configurations["en"]["items"]]
    for item in translated:
        assert item["translation"]["english"].strip(), item["id"]
        assert item["question"] in ENGLISH_OF, item["id"]  # the committed Swedish, as asked
    assert configurations["sv-translated"]["translation_tokens"] > 0


def test_the_doc_is_the_translated_record() -> None:
    found, wanted = _script().current_block()
    assert found == wanted
