import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from regcite.answer import (
    Answer,
    Answerer,
    RefusalReason,
    SearchRecord,
    Status,
    assemble,
    load_acts,
    render,
)
from regcite.cli import main
from regcite.corpus import CorpusError
from regcite.verify import Citation, ParsedAct, Verified, by_celex, verify
from tests.conftest import MRV, ROOT

RECORD = SearchRecord(("monitoring plan",), 2, ("chunk-1", "chunk-2"), ("act",))
GENUINE = "companies shall, for each of their ships, monitor and report"
FABRICATED = "companies shall, for each of their ships, purchase carbon offsets"


@pytest.fixture(scope="module")
def answerer(mrv: ParsedAct) -> Answerer:
    return Answerer([mrv])


def refused(answer: Answer, reason: RefusalReason) -> str:
    assert answer.status == Status.REFUSED
    assert answer.claims == ()
    assert answer.refusal is not None
    assert answer.refusal.reason == reason
    return answer.refusal.explanation


def test_answered_question_has_only_verified_claims(answerer: Answerer, mrv: ParsedAct) -> None:
    answer = answerer.ask("What must the monitoring plan contain?")
    assert answer.status == Status.ANSWERED
    assert answer.refusal is None
    assert answer.claims[0].path == "article 6(3)"
    # The lead-in opens a list; its points and sub-points come with it, in order.
    paths = [c.path for c in answer.claims]
    assert paths[1] == "article 6(3)(a)"
    assert "article 6(3)(h)(iii)" in paths
    assert paths[-1] == "article 6(3)(j)"
    acts = by_celex([mrv])
    for claim in answer.claims:
        assert mrv.text[claim.start : claim.end] == claim.quote
        assert claim.path.startswith(f"article {claim.article}")
        cited = Citation(claim.celex, claim.version, f"article {claim.article}", claim.quote)
        assert isinstance(verify(cited, acts), Verified)
    assert set(answer.search.considered) <= {c.chunk_id for c in mrv.chunks}
    assert answer.search.queries == ("monitoring plan",)


def test_says_that_no_language_model_was_used(answerer: Answerer) -> None:
    for question in ("What is a port of call?", "When does e-invoicing bite in Norway?"):
        answer = answerer.ask(question)
        assert answer.language_model_used is False
        assert answer.provider == "extractive"
        assert "NO language model used" in render(answer)
        assert "annexes and tables are not indexed" in render(answer)


def test_fabricated_claim_never_reaches_the_response(mrv: ParsedAct) -> None:
    candidates = [
        Citation(MRV, mrv.version, "article 4(1)", FABRICATED),
        Citation(MRV, mrv.version, "article 4(1)", GENUINE),
        Citation(MRV, mrv.version, "article 6(1)", GENUINE),  # real words, wrong article
    ]
    answer = assemble("q", candidates, by_celex([mrv]), RECORD)
    assert answer.status == Status.ANSWERED
    assert [c.quote for c in answer.claims] == [GENUINE]
    assert [d.reason for d in answer.dropped] == ["not_found", "found_elsewhere_not_here"]
    for output in (answer.to_json(), render(answer)):
        assert "carbon offsets" not in output


def test_all_claims_dropped_is_a_refusal_with_reason_and_search(mrv: ParsedAct) -> None:
    fake = Citation(MRV, mrv.version, "article 4(1)", FABRICATED)
    answer = assemble("q", [fake], by_celex([mrv]), RECORD)
    assert "None of 1" in refused(answer, RefusalReason.NO_VERIFIED_CLAIM)
    assert answer.search == RECORD
    assert "carbon offsets" not in answer.to_json()


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("When does the B2B e-invoicing mandate bite in Norway?", "norway"),
        ("Article 99", "no article 99"),
        ("What does article 6(99) require?", "no article 6(99)"),
        ("Article 6 and Article 99", "no article 99"),
        ("What does Article 6 of Directive 2003/87/EC require?", "2003/87"),
        ("What does article 5 of the ETS Directive say?", "another act"),
        ("What does Article 5 of the Implementing Regulation say?", "another act"),
        ("What does Annex I require?", "annexes are not indexed"),
        ("Should we change our monitoring plan?", "judgement"),
        ("Draft a monitoring plan", "drafting"),
    ],
)
def test_out_of_scope_refuses_with_the_scope_reason(
    answerer: Answerer, question: str, words: str
) -> None:
    explanation = refused(answerer.ask(question), RefusalReason.OUT_OF_SCOPE)
    assert words in explanation
    assert MRV in explanation


def test_own_act_number_is_in_scope(answerer: Answerer) -> None:
    answer = answerer.ask("What does Article 6(4) of Regulation (EU) 2015/757 say?")
    assert [c.path for c in answer.claims] == ["article 6(4)"]


@pytest.mark.parametrize(
    "question",
    [
        "Which penalties apply to greenhouse gas cargo?",  # every word is used, never together
        "What does Article 6(3) say about the ice class?",  # it is in 6(4)
        "Who needs a monitoring plan?",  # the plan's contents do not say who
        "What?",
        "",
        "?!",
    ],
)
def test_thin_evidence_refuses(answerer: Answerer, question: str) -> None:
    explanation = refused(answerer.ask(question), RefusalReason.INSUFFICIENT_EVIDENCE)
    assert "Searched:" in explanation


@pytest.mark.parametrize(
    ("question", "path"),
    [
        ("6(4)", "article 6(4)"),
        ("Article 6(4)", "article 6(4)"),
        ("What does Article 6 (4) say?", "article 6(4)"),
        ("What does paragraph 6(4) say?", "article 6(4)"),
        ("What does Article 6, paragraph 4 say?", "article 6(4)"),
        ("What does Article 3, point (d) say?", "article 3(d)"),
        ("Article 6 paragraph 3 point (a)", "article 6(3)(a)"),
        ("Where is port of call defined?", "article 3(b)"),
    ],
)
def test_question_naming_a_unit_quotes_that_unit(
    answerer: Answerer, question: str, path: str
) -> None:
    assert [c.path for c in answerer.ask(question).claims] == [path]


def test_reference_is_narrowed_by_the_other_words(answerer: Answerer) -> None:
    answer = answerer.ask("What does Article 6 say about the ice class?")
    assert [c.path for c in answer.claims] == ["article 6(4)"]


def test_listed_articles_are_all_quoted(answerer: Answerer) -> None:
    answer = answerer.ask("What do Articles 21(6), 22a and 24 say?")
    assert answer.search.queries == ("article 21(6)", "article 22a", "article 24")
    assert {c.article for c in answer.claims} == {"21", "22a", "24"}


def test_header_lines_are_not_claims(answerer: Answerer) -> None:
    answer = answerer.ask("Article 1")
    assert len(answer.claims) == 1
    assert answer.claims[0].quote.startswith("This Regulation lays down rules")


def test_definition_question_quotes_the_definition_only(answerer: Answerer) -> None:
    assert [c.path for c in answerer.ask("What is a port of call?").claims] == ["article 3(b)"]


def test_shipping_is_not_folded_into_ship(answerer: Answerer) -> None:
    paths = [c.path for c in answerer.ask("What is a shipping company?").claims]
    assert paths == ["article 3(d)", "article 3(p)"]


def test_when_question_is_not_answered_with_a_content_list(answerer: Answerer) -> None:
    answer = answerer.ask("When must companies submit the monitoring plan?")
    assert [c.path for c in answer.claims] == ["article 6(1)", "article 6(6)", "article 6(7)"]


def test_terminal_output_holds_no_control_characters(answerer: Answerer) -> None:
    output = render(answerer.ask("Article 1 \x1b[31m\x07\nred"))
    assert re.fullmatch(r"[^\x00-\x09\x0b-\x1f\x7f]*", output)


# The command line.


def test_answered_json_shape(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ask", "What is a port of call under the MRV Regulation?", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert list(payload) == [
        "question",
        "status",
        "provider",
        "language_model_used",
        "claims",
        "refusal",
        "dropped",
        "search",
        "coverage_note",
        "retrieval",
        "retrieval_reason",
        "reranked",
    ]
    assert payload["status"] == "answered"
    assert payload["language_model_used"] is False
    assert payload["refusal"] is None
    claim_keys = ["celex", "version", "article", "path", "quote", "start", "end"]
    assert [list(c) for c in payload["claims"]] == [claim_keys]
    assert list(payload["search"]) == ["queries", "hits", "considered", "acts"]


def test_refusal_exits_zero_with_its_own_status(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ask", "Article 99", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "refused"
    assert payload["claims"] == []
    assert list(payload["refusal"]) == ["reason", "explanation"]
    assert payload["refusal"]["reason"] == "out_of_scope"


def test_missing_corpus_is_an_error_not_a_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copytree(ROOT / "corpus", tmp_path / "corpus")
    assert main(["ask", "Article 1", "--root", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "fetch_corpus.py" in captured.err


def test_altered_corpus_is_refused_at_load(tmp_path: Path, mrv_bytes: bytes) -> None:
    shutil.copytree(ROOT / "corpus", tmp_path / "corpus")
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / f"{MRV}.txt").write_bytes(mrv_bytes.replace(b"2017", b"2018"))
    with pytest.raises(CorpusError, match="does not match"):
        load_acts(tmp_path)


def test_bad_usage_exits_two() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["ask"])
    assert raised.value.code == 2


def test_no_network_at_answer_time(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def blocked(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    assert main(["ask", "What must the monitoring plan contain?"]) == 0
    assert "Status: answered" in capsys.readouterr().out


def run_bytes(seed: str, *args: str) -> bytes:
    environment = {**os.environ, "PYTHONHASHSEED": seed}
    command = [sys.executable, "-m", "regcite.cli", "ask", *args]
    return subprocess.run(command, check=True, capture_output=True, env=environment).stdout


@pytest.mark.parametrize("flags", [[], ["--json"]])
@pytest.mark.parametrize("question", ["What must the monitoring plan contain?", "e-invoicing"])
def test_same_question_same_bytes(question: str, flags: list[str], mrv: ParsedAct) -> None:
    first = run_bytes("1", question, *flags)
    assert first == run_bytes("2", question, *flags)
    assert b"\r" not in first
    assert first.decode("utf-8")
