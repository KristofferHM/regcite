"""Annex tables (RC-03): a row per chunk that states where it stands, tables that cannot be read
excluded and listed, the flag that keeps the old behaviour by default, and a verifier that does not
relax for a table. Needs the source XHTML: run 'uv run python scripts/fetch_corpus.py --xhtml'."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from regcite.annex import Reason, describe, parse_annexes
from regcite.answer import (
    COVERAGE_NOTE,
    COVERAGE_NOTE_ANNEXES,
    Answerer,
    RefusalReason,
    Status,
    load_acts,
    render,
)
from regcite.corpus import CorpusError
from regcite.evaluate import evaluate
from regcite.generate import GeneratedAnswerer, _check, _unit
from regcite.generated_eval import evaluate_generated
from regcite.llm_providers import ScriptedProvider
from regcite.normalise import normalise
from regcite.parse import in_unit
from regcite.profiles import PROFILES
from regcite.search import LexicalIndex
from regcite.verify import Citation, ParsedAct, Rejected, Verified, unit_of, verify
from regcite.verify import Reason as Why
from tests.conftest import ROOT

ETS = "32003L0087"
ANNEX_GOLDEN = ROOT / "corpus" / "golden-annex.yaml"
POLAND_A = "annex IIb table 1 row 8"


def _script(name: str) -> object:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def with_tables() -> dict[str, ParsedAct]:
    folder = ROOT / PROFILES["maritime"].xhtml
    if not folder.is_dir():
        pytest.fail(f"{folder} missing: run 'uv run python scripts/fetch_corpus.py --xhtml'")
    return {act.celex: act for act in load_acts(ROOT, annexes=True)}


def _row(acts: dict[str, ParsedAct], path: str) -> str:
    (chunk,) = [c for c in acts[ETS].chunks if c.path == path]
    return chunk.text


# The chunk of a row.


def test_a_row_states_its_annex_table_columns_unit_and_row(
    with_tables: dict[str, ParsedAct],
) -> None:
    (chunk,) = [c for c in with_tables[ETS].chunks if c.path == POLAND_A]
    assert chunk.text == "Poland 43,41 %"
    assert with_tables[ETS].text[chunk.start : chunk.end] == chunk.text
    lines = chunk.heading.split("\n")
    assert lines[0].startswith("Annex IIb, table 1: PART A DISTRIBUTION OF FUNDS FROM THE")
    assert "THIRD SUBPARAGRAPH" in lines[0]
    assert lines[1] == "Columns: (no header) | Share (unit: %)"
    assert lines[2] == "Row 8 of 10: Poland"
    assert lines[3] == "Share: 43,41 %"


def test_a_header_unit_in_brackets_is_the_columns_unit() -> None:
    xhtml = _page(
        _table(
            [("Activity", "Threshold [MW]")],
            [("Combustion of fuels", "20"), ("Refining of oil", "25")],
        )
    )
    text = normalise(xhtml)
    (table,) = parse_annexes(xhtml, text, "x", "v").tables()
    assert table.kept
    assert [(c.header, c.unit) for c in table.columns] == [
        ("Activity", ""),
        ("Threshold [MW]", "MW"),
    ]
    assert describe(table, table.rows[1]).split("\n")[1:] == [
        "Columns: Activity | Threshold [MW] (unit: MW)",
        "Row 2 of 2: Refining of oil",
        "Threshold [MW]: 25",
    ]


def test_every_kept_row_is_whole_lines_of_the_pinned_text(
    with_tables: dict[str, ParsedAct],
) -> None:
    text = with_tables[ETS].text
    rows = [c for c in with_tables[ETS].chunks if c.path.startswith("annex ")]
    assert len(rows) == 53
    for chunk in rows:
        assert text[chunk.start : chunk.end] == chunk.text
        assert text[chunk.start - 1] == "\n"
        assert text[chunk.end] == "\n"


# Tables that cannot be read.


def _table(header: list[tuple[str, ...]], body: list[tuple[str, ...]], extra: str = "") -> str:
    rows = "".join(
        "<tr>" + "".join(f'<td style="font-weight: bold"><p>{c}</p></td>' for c in r) + "</tr>"
        for r in header
    )
    rows += "".join("<tr>" + "".join(f"<td><p>{c}</p></td>" for c in r) + "</tr>" for r in body)
    return f"<table><tbody>{rows}{extra}</tbody></table>"


def _page(*tables: str) -> str:
    body = '<p class="title-annex-1">ANNEX I</p><p>THE TABLES</p>' + "".join(tables)
    return f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>'


UNREADABLE = (
    "<table><tbody>"
    '<tr><td style="font-weight: bold"><p>Fuel</p></td>'
    '<td style="font-weight: bold"><p><img src="x.png"/></p></td></tr>'
    '<tr><td rowspan="2"><p>LNG</p></td><td><p>3,1 for Otto</p></td></tr>'
    "<tr><td><p>1,7 for Diesel</p></td></tr>"
    "</tbody></table>"
)


def test_an_unparseable_table_is_excluded_and_reported() -> None:
    xhtml = _page(_table([("State", "Share")], [("Malta", "2 %")]), UNREADABLE)
    text = normalise(xhtml)
    parsed = parse_annexes(xhtml, text, "x", "v")
    kept, unreadable = parsed.tables()
    assert kept.kept
    assert not unreadable.kept
    assert Reason.IMAGE in unreadable.reasons
    assert Reason.SPANS in unreadable.reasons
    assert Reason.RAGGED in unreadable.reasons
    assert unreadable.rows == ()
    # Never flattened into a passage: no chunk holds its words.
    assert [c.text for c in parsed.chunks] == ["Malta 2 %"]
    assert all("Otto" not in c.text + c.heading for c in parsed.chunks)
    page = _script("annex_report").report([("Test act", parsed)], "test")  # type: ignore[attr-defined]
    assert "| 2 | table 2 | 3 | excluded | an image in a cell" in page
    assert "a cell spans rows or columns" in page
    assert "**kept**: 1 rows" in page


def test_a_nested_table_and_one_without_a_header_are_excluded() -> None:
    nested = "<table><tbody><tr><td><p>6.</p></td><td>" + _table([("A", "B")], [("c", "d")])
    nested += "</td></tr></tbody></table>"
    xhtml = _page(nested)
    parsed = parse_annexes(xhtml, normalise(xhtml), "x", "v")
    outer, inner = parsed.tables()
    assert Reason.NESTED in outer.reasons
    assert Reason.NO_HEADER in outer.reasons
    assert inner.kept  # its own grid is whole; the list it stands in is no table of data
    assert [c.path for c in parsed.chunks] == ["annex I table 1 row 1"]


def test_a_row_that_continues_a_list_excludes_its_table() -> None:
    xhtml = _page(_table([("Activity", "Gases")], [("Fuels", "CO2"), ("(b) road", "")]))
    (table,) = parse_annexes(xhtml, normalise(xhtml), "x", "v").tables()
    assert Reason.CONTINUES in table.reasons


def test_the_pinned_corpus_keeps_three_tables_and_lists_every_other(
    with_tables: dict[str, ParsedAct],
) -> None:
    doc = (ROOT / "docs" / "ANNEXES.md").read_text(encoding="utf-8")
    assert doc == _script("annex_report").build(ROOT)  # type: ignore[attr-defined]
    assert "- Kept: 3 tables, 53 rows." in doc
    assert doc.count("**kept**") == 3
    # The MRV and FuelEU data tables are excluded, and say why.
    assert "| 2 | table 2 | 37 | excluded | an image in a cell" in doc


def test_xhtml_that_is_not_the_pinned_text_is_refused(tmp_path: Path) -> None:
    chosen = PROFILES["maritime"]
    for folder in (chosen.manifest.parent, chosen.raw, chosen.xhtml):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    (tmp_path / chosen.manifest).write_bytes((ROOT / chosen.manifest).read_bytes())
    for source in (ROOT / chosen.raw).iterdir():
        (tmp_path / chosen.raw / source.name).write_bytes(source.read_bytes())
    for source in (ROOT / chosen.xhtml).iterdir():
        body = source.read_bytes()
        if source.name.startswith(ETS):
            body = body.replace(b"43,41", b"44,41", 1)
        (tmp_path / chosen.xhtml / source.name).write_bytes(body)
    with pytest.raises(CorpusError, match="does not normalise to the pinned text"):
        load_acts(tmp_path, chosen, annexes=True)


# The flag.


def test_with_the_flag_off_no_annex_text_is_retrievable(acts: dict[str, ParsedAct]) -> None:
    assert not any(c.path.startswith("annex ") for a in acts.values() for c in a.chunks)
    chunks = [c for a in acts.values() for c in a.chunks]
    hits = LexicalIndex(chunks).search("Poland share Modernisation Fund 43,41", 50)
    assert hits
    assert all(
        "Poland 43,41 %" not in next(c for c in chunks if c.chunk_id == h.chunk_id).text
        for h in hits
    )
    answerer = Answerer(acts.values())
    answer = answerer.ask(
        "What share of the Modernisation Fund does Poland receive under Annex IIb?"
    )
    assert answer.status is Status.REFUSED
    assert answer.refusal is not None
    assert "annexes are not indexed" in answer.refusal.explanation
    assert answer.refusal.explanation.endswith("articles only.")
    assert answer.coverage_note == COVERAGE_NOTE
    assert "annexes and tables are not indexed" in render(answer)


def test_with_the_flag_on_the_scope_sentence_changes(with_tables: dict[str, ParsedAct]) -> None:
    answer = Answerer(with_tables.values()).ask("What must a monitoring plan contain?")
    assert answer.coverage_note == COVERAGE_NOTE_ANNEXES
    assert "annex tables" in answer.coverage_note
    assert "indexed from the pinned snapshot" in answer.coverage_note
    assert "only the Official Journal is authentic" in answer.coverage_note
    assert "not indexed" in answer.coverage_note  # what is still excluded is said too


def test_with_the_flag_on_the_annex_items_are_answered(
    with_tables: dict[str, ParsedAct],
) -> None:
    run = evaluate(ANNEX_GOLDEN, with_tables, Answerer(with_tables.values()))
    assert [(r.id, r.passed) for r in run.items] == [
        ("annex-01", True),
        ("annex-02", True),
        ("annex-03", True),
    ]
    assert all(r.verified == r.displayed for r in run.items)


def test_with_the_flag_on_an_annex_without_an_indexed_table_is_still_refused(
    with_tables: dict[str, ParsedAct],
) -> None:
    answerer = Answerer(with_tables.values())
    for question, said in (
        ("What does Annex I of FuelEU say?", "none of its tables is indexed"),
        ("What does Annex I require?", "an annex as a whole"),
    ):
        answer = answerer.ask(question)
        assert answer.status is Status.REFUSED
        assert answer.refusal is not None
        assert answer.refusal.reason is RefusalReason.OUT_OF_SCOPE
        assert said in answer.refusal.explanation
        assert answer.refusal.explanation.endswith("articles and indexed annex tables.")


def test_a_row_claim_carries_its_description(with_tables: dict[str, ParsedAct]) -> None:
    answer = Answerer(with_tables.values()).ask(
        "Which greenhouse gases does Annex I of the ETS Directive list for the production of"
        " nitric acid?"
    )
    (claim,) = answer.claims
    assert claim.path == "annex I table 1 row 19"
    assert claim.quote == "Production of nitric acid Carbon dioxide and nitrous oxide"
    assert "Greenhouse gases: Carbon dioxide and nitrous oxide" in claim.row
    assert '"row": "Annex I, table 1:' in answer.to_json()
    assert "Columns: Activities | Greenhouse gases" in render(answer)


# The verifier does not relax for a table.


def _cite(acts: dict[str, ParsedAct], path: str, quote: str) -> Verified | Rejected:
    return verify(Citation(ETS, acts[ETS].version, path, quote), acts)


def test_the_row_quoted_whole_verifies(with_tables: dict[str, ParsedAct]) -> None:
    result = _cite(with_tables, POLAND_A, "Poland 43,41 %")
    assert isinstance(result, Verified)
    assert result.path == POLAND_A
    assert with_tables[ETS].text[result.start : result.end] == "Poland 43,41 %"
    # Named by its table or its annex, the row is found the same way.
    for unit in ("annex IIb table 1", "annex IIb"):
        found = _cite(with_tables, unit, "Poland 43,41 %")
        assert isinstance(found, Verified)
        assert found.path == POLAND_A


@pytest.mark.parametrize(
    ("path", "quote", "reason"),
    [
        (POLAND_A, "Poland 43,42 %", Why.NOT_FOUND),  # one digit changed
        (POLAND_A, "Poland 34,2 %", Why.FOUND_ELSEWHERE),  # Part B's value
        (POLAND_A, "43,41 %", Why.PARTIAL_ROW),  # a value without its row
        (POLAND_A, "Poland 43,41 % of the Fund", Why.NOT_FOUND),  # words added
        ("annex IIb table 1 row 99", "Poland 43,41 %", Why.UNKNOWN_PATH),
        ("annex IIa", "Bulgaria 53 %", Why.UNKNOWN_PATH),  # excluded, so not quotable
    ],
)
def test_a_tampered_annex_quote_is_rejected(
    with_tables: dict[str, ParsedAct], path: str, quote: str, reason: Why
) -> None:
    result = _cite(with_tables, path, quote)
    assert isinstance(result, Rejected)
    assert result.reason is reason


def test_without_the_flag_an_annex_row_cannot_be_cited(acts: dict[str, ParsedAct]) -> None:
    result = _cite(acts, POLAND_A, "Poland 43,41 %")
    assert isinstance(result, Rejected)
    assert result.reason is Why.UNKNOWN_PATH


def test_tables_hold_their_rows_and_annexes_their_tables() -> None:
    assert in_unit("annex I table 1 row 3", "annex I table 1")
    assert in_unit("annex I table 1 row 3", "annex I")
    assert not in_unit("annex II table 1 row 3", "annex I")
    assert not in_unit("annex I table 10 row 3", "annex I table 1")
    assert not in_unit("article 1(a)", "annex I")


# The measurement.


def test_the_annex_golden_set_resolves_and_the_main_one_is_untouched() -> None:
    check = _script("check_golden_set")
    data = check.load_set(ANNEX_GOLDEN)  # type: ignore[attr-defined]
    known = check.paths_by_act(ROOT, annexes=True)  # type: ignore[attr-defined]
    assert check.check_set(data, known) == []  # type: ignore[attr-defined]
    assert len(data["items"]) == 3
    main = check.load_set(ROOT / "corpus" / "golden-set.yaml")  # type: ignore[attr-defined]
    assert len(main["items"]) == 14
    assert not check.cites_annexes(main)  # type: ignore[attr-defined]


def test_the_committed_ablation_has_an_annex_block_beside_the_original() -> None:
    ablation = _script("ablation")
    text = (ROOT / "docs" / "ABLATION.md").read_text(encoding="utf-8")
    assert text.count(ablation.ANNEX_BEGIN) == 1  # type: ignore[attr-defined]
    assert text.count(ablation.ANNEX_END) == 1  # type: ignore[attr-defined]
    block = text.split(ablation.ANNEX_BEGIN)[1].split(ablation.ANNEX_END)[0]  # type: ignore[attr-defined]
    assert "scripts/ablation.py --include-annexes" in block
    for name in ("1. dense only", "2. bm25 only", "3. hybrid (RRF)", "4. hybrid + rerank"):
        assert f"| {name} |" in block
    assert "| 5. hybrid + rerank + verifier |" in block
    for item in ("annex-01", "annex-02", "annex-03"):
        assert f"| {item} |" in block


# Generated mode cites a row (RC-28): an id resolves as the row verifier reads it.

ANNEX_ROWS = {
    "annex-01": "annex I table 1 row 19",
    "annex-02": POLAND_A,
    "annex-03": "annex I table 1 row 7",
}


def _row_model(tables: dict[str, ParsedAct]) -> ScriptedProvider:
    """A model that answers each annex golden question with its expected row, quoted whole as the
    pinned text has it, whether or not that row was among the passages it was given."""
    items = yaml.safe_load(ANNEX_GOLDEN.read_text(encoding="utf-8"))["items"]
    rows = {item["question"]: ANNEX_ROWS[item["id"]] for item in items}

    def reply(_system: str, user: str) -> str:
        question = user.split("\n", 1)[0].removeprefix("Question: ")
        row = rows[question]
        text = _row(tables, row)
        cited = {"id": f"{ETS} {row}", "quote": text}
        return json.dumps({"refuse": False, "sentences": [{"text": text, "citations": [cited]}]})

    return ScriptedProvider([reply] * 10)


def test_generated_mode_answers_the_annex_items_with_annexes_on(
    with_tables: dict[str, ParsedAct],
) -> None:
    model = _row_model(with_tables)
    generator = GeneratedAnswerer(Answerer(with_tables.values()), with_tables, model)
    scored = evaluate_generated(ANNEX_GOLDEN, with_tables, generator).run
    assert scored is not None
    assert [(r.id, r.passed) for r in scored.items] == [(i, True) for i in ANNEX_ROWS]
    assert all(r.verified == r.displayed for r in scored.items)
    assert len(model.asked) == 3


def test_a_generated_row_claim_is_named_as_the_extractive_one(
    with_tables: dict[str, ParsedAct],
) -> None:
    question = "What share of the Modernisation Fund does Poland receive under Part A of Annex IIb?"
    generator = GeneratedAnswerer(
        Answerer(with_tables.values()), with_tables, _row_model(with_tables)
    )
    answer = generator.ask(question)
    assert answer.status is Status.ANSWERED
    (claim,) = answer.claims
    assert (claim.path, claim.quote, claim.article) == (
        POLAND_A,
        "Poland 43,41 %",
        "annex IIb table 1",
    )
    extractive = Answerer(with_tables.values()).ask(question)
    assert claim.row == next(c.row for c in extractive.claims if c.path == POLAND_A)


def test_with_annexes_off_generated_mode_still_refuses_the_annex_items(
    acts: dict[str, ParsedAct], with_tables: dict[str, ParsedAct]
) -> None:
    generator = GeneratedAnswerer(Answerer(acts.values()), acts, _row_model(with_tables))
    for item in yaml.safe_load(ANNEX_GOLDEN.read_text(encoding="utf-8"))["items"]:
        answer = generator.ask(item["question"])
        assert answer.status is Status.REFUSED, item["id"]
        assert not answer.claims
        # Refused before the model when the question names an annex; else the row is unknown.
        assert answer.refusal is not None
        reasons = {d.reason for d in answer.dropped}
        assert answer.refusal.reason is RefusalReason.OUT_OF_SCOPE or reasons == {"unknown_id"}


def test_article_ids_resolve_as_before(acts: dict[str, ParsedAct]) -> None:
    """Nothing but an annex path changes: every article path resolves as ``unit_of`` reads it."""
    paths = {c.path for act in acts.values() for c in act.chunks}
    assert paths
    assert all(_unit(p) == unit_of(p) for p in paths)
    assert _unit("annex I table 1 row 19") == "annex I table 1 row 19"
    assert unit_of("annex I table 1 row 19") is None


@pytest.mark.parametrize(
    "row", ["annex IIb table 1 row 99", "annex IIb table 9 row 1", "annex IX table 1 row 1"]
)
def test_a_fabricated_row_id_is_still_rejected(with_tables: dict[str, ParsedAct], row: str) -> None:
    checked = _check({"id": f"{ETS} {row}", "quote": "Poland 43,41 %"}, {}, with_tables)
    assert checked.claim is None
    assert checked.dropped is not None
    assert checked.dropped.reason == "unknown_id"
