import math

import pytest

from regcite.parse import Chunk
from regcite.search import LexicalIndex
from regcite.verify import ParsedAct


def chunk(text: str, start: int, celex: str = "32015R0757", heading: str = "") -> Chunk:
    return Chunk(celex, "v", str(start), f"article {start}", heading, start, start + 1, text)


# Toy corpus. k1 = 1.2, b = 0.75, so k1 + 1 = 2.2.
#   D1 "ship ship port"   length 3
#   D2 "ship"             length 1
#   D3 "port fuel"        length 2     N = 3, average length (3 + 1 + 2) / 3 = 2
TOY = [chunk("ship ship port", 1), chunk("ship", 2), chunk("port fuel", 3)]


def test_bm25_matches_hand_computed_scores() -> None:
    """Query "ship": df = 2, idf = ln(1 + (3 - 2 + 0.5) / (2 + 0.5)) = ln 1.6 = 0.4700036.

    norm(D) = 1.2 * (0.25 + 0.75 * length / 2)
      D1: 1.2 * (0.25 + 1.125) = 1.65   tf 2: 2 * 2.2 / (2 + 1.65) = 4.4 / 3.65 = 1.2054795
      D2: 1.2 * (0.25 + 0.375) = 0.75   tf 1: 1 * 2.2 / (1 + 0.75) = 2.2 / 1.75 = 1.2571429
    score D1 = 0.4700036 * 1.2054795 = 0.5665797
    score D2 = 0.4700036 * 1.2571429 = 0.5908617   so D2 ranks first
    """
    hits = LexicalIndex(TOY).search("ship")
    assert [h.article for h in hits] == ["2", "1"]
    assert hits[0].score == pytest.approx(0.5908617, abs=1e-6)
    assert hits[1].score == pytest.approx(0.5665797, abs=1e-6)


def test_bm25_sums_over_terms() -> None:
    """Query "port fuel" on D3 (length 2, norm 1.2, so tf 1 gives 2.2 / 2.2 = 1).

    idf(port): df 2 = ln 1.6 = 0.4700036
    idf(fuel): df 1 = ln(1 + 2.5 / 1.5) = ln 2.6666667 = 0.9808293
    score D3 = 1.4508329; D1 has "port" once: 0.4700036 * 2.2 / 2.65 = 0.3901917
    """
    hits = LexicalIndex(TOY).search("port fuel")
    assert [h.article for h in hits] == ["3", "1"]
    assert hits[0].score == pytest.approx(math.log(1.6) + math.log(8 / 3))
    assert hits[0].score == pytest.approx(1.4508329, abs=1e-6)
    assert hits[1].score == pytest.approx(0.3901917, abs=1e-6)


def test_ties_break_on_celex_then_position_whatever_the_input_order() -> None:
    chunks = [
        chunk("same words", 9),
        chunk("same words", 4),
        chunk("same words", 7, celex="32003L0087"),
    ]
    expected = [("32003L0087", "7"), ("32015R0757", "4"), ("32015R0757", "9")]
    for ordering in (chunks, chunks[::-1]):
        hits = LexicalIndex(ordering).search("words same")
        assert len({h.score for h in hits}) == 1
        assert [(h.celex, h.article) for h in hits] == expected


@pytest.mark.parametrize("query", ["zeppelin", "", "   ", "?!"])
def test_no_match_is_an_empty_list(query: str) -> None:
    assert LexicalIndex(TOY).search(query) == []


def test_empty_index_and_bad_limit() -> None:
    assert LexicalIndex([]).search("ship") == []
    with pytest.raises(ValueError, match="limit"):
        LexicalIndex(TOY).search("ship", limit=0)


def test_title_is_searchable_from_every_chunk() -> None:
    index = LexicalIndex([chunk("1. Text.", 1, heading="Penalties"), chunk("2. Other.", 2)])
    assert [h.article for h in index.search("penalties")] == ["1"]


@pytest.fixture(scope="module")
def index(mrv: ParsedAct) -> LexicalIndex:
    return LexicalIndex(mrv.chunks)


@pytest.mark.parametrize("query", ["Article 6", "article 6", "art. 6", "6", " ARTICLE 6 "])
def test_article_reference_puts_that_article_first(index: LexicalIndex, query: str) -> None:
    hits = index.search(query)
    assert hits[0].path == "article 6"
    assert {h.article for h in hits} == {"6"}
    assert {h.match for h in hits} == {"reference"}


@pytest.mark.parametrize("query", ["article 6(3)", "6(3)", "Article 6 (3)"])
def test_paragraph_reference(index: LexicalIndex, query: str) -> None:
    hits = index.search(query, limit=50)
    assert hits[0].path == "article 6(3)"
    assert all(h.path.startswith("article 6(3)") for h in hits)


def test_point_reference_and_lettered_article(index: LexicalIndex) -> None:
    assert [h.path for h in index.search("6(3)(h)(ii)")] == ["article 6(3)(h)(ii)"]
    assert {h.article for h in index.search("Article 11a", limit=50)} == {"11a"}
    assert {h.article for h in index.search("Article 11", limit=50)} == {"11"}


@pytest.mark.parametrize("query", ["Article 99", "article 6(99)"])
def test_missing_article_gives_nothing_rather_than_noise(index: LexicalIndex, query: str) -> None:
    assert index.search(query) == []


@pytest.mark.parametrize(
    ("term", "path"),
    [
        ("company", "article 3(d)"),
        ("port of call", "article 3(b)"),
        ("Reporting period", "article 3(m)"),
        ("gross tonnage", "article 3(e)"),
        ("monitoring plan", "article 6(3)"),
    ],
)
def test_defined_term_surfaces_its_definition_first(
    index: LexicalIndex, term: str, path: str
) -> None:
    hit = index.search(term)[0]
    assert (hit.path, hit.match) == (path, "definition")


def test_shipping_company_surfaces_the_definition_that_refers_to_it(index: LexicalIndex) -> None:
    """MRV defines 'company' *as* the shipping company; the term's own definition is in the ETS."""
    assert index.search("shipping company")[0].path == "article 3(d)"


def test_hit_fields_and_snippet(index: LexicalIndex, mrv: ParsedAct) -> None:
    by_id = {c.chunk_id: c for c in mrv.chunks}
    assert len(by_id) == len(mrv.chunks)
    for hit in index.search("greenhouse gas emissions at berth", limit=50):
        source = by_id[hit.chunk_id]
        assert (hit.celex, hit.version, hit.path) == (source.celex, source.version, source.path)
        assert hit.snippet
        assert len(hit.snippet) <= 160
        assert hit.snippet in source.text.replace("\n", " ")


def test_search_is_repeatable(mrv: ParsedAct) -> None:
    first = LexicalIndex(mrv.chunks).search("verifier report", limit=50)
    assert first == LexicalIndex(reversed(mrv.chunks)).search("report verifier", limit=50)
