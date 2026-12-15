"""The lie detector (A1): plain RAG beside generated mode, with a fake model. No network."""

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from regcite.answer import Answerer
from regcite.compare import (
    PLAIN_SYSTEM,
    Comparer,
    Found,
    Question,
    Verdict,
    choose_example,
    example_of,
    render_compared,
    resolve,
    run_record,
    summary,
    tables,
)
from regcite.generate import SYSTEM
from regcite.llm_providers import ScriptedProvider
from regcite.profiles import PROFILES
from regcite.verify import ParsedAct

NAMING = PROFILES["maritime"].naming
MRV = "32015R0757"
# Article 14 of the MRV Regulation has paragraphs 1 to 4 (data/raw); there is no Article 99.
INVENTED = f"{MRV} article 99(3)"
UNANSWERABLE = "How much ETS allowance does a Klaipeda-Karlshamn crossing cost in 2026?"
QUESTION = "What must the verifier assess when verifying the emissions report?"


def liar(system: str, user: str) -> str:
    """A model that cites an article the MRV Regulation does not have, on either path."""
    sentence = "The verifier must check every ship's fuel invoices against the port calls."
    if system == PLAIN_SYSTEM:
        return json.dumps({"found": True, "sentences": [{"text": sentence, "cites": [INVENTED]}]})
    assert system == SYSTEM  # only the two paths ask
    cited = {"id": INVENTED, "quote": "fuel invoices against the port calls"}
    return json.dumps({"refuse": False, "sentences": [{"text": sentence, "citations": [cited]}]})


def model(reply: Callable[[str, str], str], turns: int = 10) -> ScriptedProvider:
    return ScriptedProvider([reply] * turns, name="fake", model="liar-1")


@pytest.fixture(scope="module")
def retriever(acts: dict[str, ParsedAct]) -> Answerer:
    return Answerer(acts.values(), naming=NAMING)  # lexical: no embedding model


def test_resolve_marks_an_invented_unit_and_keeps_others_apart(acts: dict[str, ParsedAct]) -> None:
    def found(cited: str) -> Found:
        return resolve(cited, acts, [], NAMING).found

    assert found(INVENTED) is Found.NONEXISTENT
    assert found(f"{MRV} article 14(9)") is Found.NONEXISTENT
    assert found("32003L0087 annex XIV") is Found.NONEXISTENT
    assert found(f"{MRV} article 14(2)") is Found.NOT_GIVEN
    assert found("Article 14(2) of Regulation (EU) 2015/757") is Found.NOT_GIVEN
    assert found("Article 3g of Directive 2003/87/EC") is Found.NOT_GIVEN
    assert found("32003L0087 annex IIb") is Found.NOT_GIVEN
    # Not pinned is not fabricated: nothing here can tell. Nor is a citation without an article.
    assert found("Article 2 of Regulation (EU) No 525/2013") is Found.OUTSIDE
    assert found("the MRV Regulation") is Found.UNREADABLE
    assert found("Article 11(1)") is Found.UNREADABLE


def test_a_fake_model_inventing_an_article_is_caught_and_marked_fabricated(
    acts: dict[str, ParsedAct], retriever: Answerer
) -> None:
    fake = model(liar)
    compared = Comparer(retriever, acts, fake, NAMING).compare(QUESTION)
    # Plain RAG shows it, and the comparison marks it.
    assert compared.plain.answered
    (sentence,) = compared.plain.sentences
    assert sentence.verdict is Verdict.FABRICATED
    assert [r.found for r in sentence.citations] == [Found.NONEXISTENT]
    # RegCite rejects the same citation and shows nothing.
    assert not compared.regcite.answered
    assert compared.regcite.sentences == ()
    assert compared.regcite.dropped == ((MRV, "article 99(3)", "unknown_id"),)
    assert compared.regcite.refusal == "no_verified_claim"
    shown = render_compared(compared, "fake:liar-1")
    assert "FABRICATED: no such unit in the pinned act" in shown
    assert "unknown_id" in shown


def test_both_paths_get_the_same_passages_from_the_same_model(
    acts: dict[str, ParsedAct], retriever: Answerer
) -> None:
    fake = model(liar)
    Comparer(retriever, acts, fake, NAMING).compare(QUESTION)
    (plain_system, plain_user), (regcite_system, regcite_user) = fake.asked
    assert (plain_system, regcite_system) == (PLAIN_SYSTEM, SYSTEM)
    assert plain_user == regcite_user
    assert plain_user.count("[id: ") > 1


def test_regcite_refuses_the_unanswerable_question_the_plain_path_answers(
    acts: dict[str, ParsedAct], retriever: Answerer
) -> None:
    fake = model(liar)
    compared = Comparer(retriever, acts, fake, NAMING).compare(UNANSWERABLE)
    assert compared.plain.answered
    assert not compared.regcite.answered
    assert compared.regcite.refusal == "out_of_scope"
    assert not compared.regcite.model_asked  # refused before any model is asked
    assert len(fake.asked) == 1


def test_a_sentence_its_cited_article_does_not_hold_is_unsupported(
    acts: dict[str, ParsedAct], retriever: Answerer
) -> None:
    def wrong_article(system: str, user: str) -> str:
        text = "Shipping companies must surrender allowances for aviation emissions yearly."
        if system == PLAIN_SYSTEM:
            body = [{"text": text, "cites": [f"{MRV} article 14(2)"]}]
            return json.dumps({"found": True, "sentences": body})
        return json.dumps({"refuse": True, "reason": "no", "sentences": []})

    compared = Comparer(retriever, acts, model(wrong_article), NAMING).compare(QUESTION)
    (sentence,) = compared.plain.sentences
    assert sentence.verdict is Verdict.UNSUPPORTED
    assert compared.regcite.refusal == "insufficient_evidence"


def test_the_record_counts_and_picks_the_fabricated_example(
    acts: dict[str, ParsedAct], retriever: Answerer
) -> None:
    comparer = Comparer(retriever, acts, model(liar, 20), NAMING)
    asked = [Question("a-1", QUESTION, True, False), Question("u-1", UNANSWERABLE, False, False)]
    header = {
        "measured_on": "2026-12-14",
        "commit": "abc",
        "provider": "fake",
        "model": "liar-1",
        "temperature": 0.0,
        "plain_prompt": "p",
        "regcite_prompt": "r",
    }
    record = run_record(asked, {False: comparer, True: comparer}, 2, header)
    counts = summary(record)
    plain, regcite = counts["plain"], counts["regcite"]
    assert (plain["found"]["nonexistent"], plain["citations"]) == (4, 4)
    assert plain["answers_with_fabricated"] == 4
    assert (plain["unanswerable_refused"], plain["answerable_survive"]) == (0, 0)
    assert (regcite["found"]["nonexistent"], regcite["citations"]) == (0, 0)
    assert regcite["unanswerable_refused"] == regcite["unanswerable"] == 2
    assert regcite["dropped"] == {"unknown_id": 2}
    assert record["example"] == {"id": "a-1", "repeat": 1, "kind": "fabricated_citation"}
    assert choose_example(record["runs"]) == record["example"]
    shown = example_of(record)
    assert shown is not None
    assert (shown["provider"], shown["model"], shown["measured_on"]) == (
        "fake",
        "liar-1",
        "2026-12-14",
    )
    text = tables(record)
    assert (
        "| **citations to a unit that does not exist in the pinned act (fabricated)**"
        " | 4/4 (100%) | 0/0 |" in text
    )
    assert "| u-1 #2 (unanswerable) | 0 / 2 / 0 / 0 | refused (out_of_scope) |" not in text
    assert "| u-1 #2 (unanswerable) | 0 / 1 / 0 / 0 | refused (out_of_scope) |" in text


def test_the_committed_doc_is_the_committed_record() -> None:
    """docs/LIE-DETECTOR.md's tables are written from corpus/lie-detector.json, never by hand."""
    path = Path(__file__).resolve().parents[1] / "scripts" / "compare.py"
    spec = importlib.util.spec_from_file_location("compare_script", path)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    found, wanted = script.current_block()
    assert found == wanted
