"""The six rules of RC-08 on a small act whose every word is visible, then on the real MRV text."""

import pytest

from regcite.parse import in_unit
from regcite.verify import (
    MIN_QUOTE_CHARS,
    Citation,
    ParsedAct,
    Reason,
    Rejected,
    Verified,
    by_celex,
    verify,
)

CELEX = "32015R0757"
TEXT = """Preamble words that belong to no article at all.
Article 1
Scope
1. Ships of 5 000 gross tonnage shall report every voyage.
2. Companies shall keep the ship's records for at least 3.5 years:
(a) in a readable form; and
(b) in a well-ordered register.
Article 2
Penalties
1. Member States shall lay down the rules on penalties.
CHAPTER II
REST
Article 3
Formula
1. The result is [image] for every reporting period.
"""
ACTS = by_celex([ParsedAct.from_text(TEXT, CELEX, "v1")])


def cite(quote: str, path: str = "article 1", celex: str = CELEX, version: str = "v1") -> Citation:
    return Citation(celex, version, path, quote)


def rejection(citation: Citation) -> Rejected:
    result = verify(citation, ACTS)
    assert isinstance(result, Rejected), result
    return result


# Rule 1 and 6: verbatim, in the named unit, with exact offsets.


@pytest.mark.parametrize("path", ["article 1", "article 1(1)", "1(1)"])
def test_verbatim_quote_is_verified_with_exact_offsets(path: str) -> None:
    quote = "Ships of 5 000 gross tonnage shall report every voyage."
    result = verify(cite(quote, path), ACTS)
    assert isinstance(result, Verified)
    assert result.path == "article 1(1)"
    assert result.text == quote
    assert TEXT[result.start : result.end] == quote


def test_quote_uses_the_corpus_normaliser() -> None:
    messy = "  Ships of\u00a05 000 \u25baM2 gross\u25c4 tonnage\n shall   report every voyage. "
    result = verify(cite(messy), ACTS)
    assert isinstance(result, Verified)
    assert result.text == "Ships of 5 000 gross tonnage shall report every voyage."


def test_quote_across_points_resolves_to_the_unit_holding_both() -> None:
    result = verify(
        cite("readable form; and (b) in a well-ordered register.", "article 1(2)"), ACTS
    )
    assert isinstance(result, Verified)
    assert result.path == "article 1(2)"
    assert TEXT[result.start : result.end] == "readable form; and\n(b) in a well-ordered register."


# Rule 2: the words exist, but not where the citation says.


def test_quote_from_another_article_is_found_elsewhere_not_here() -> None:
    result = rejection(cite("Member States shall lay down the rules on penalties."))
    assert result.reason.value == "found_elsewhere_not_here"
    assert result.found_in == ("article 2(1)",)


def test_quote_from_another_paragraph_of_the_article_is_found_elsewhere() -> None:
    result = rejection(cite("in a well-ordered register.", "article 1(1)"))
    assert result.reason == Reason.FOUND_ELSEWHERE
    assert result.found_in == ("article 1(2)(b)",)


def test_quote_from_outside_every_article_is_found_elsewhere() -> None:
    result = rejection(cite("Preamble words that belong to no article"))
    assert result.reason == Reason.FOUND_ELSEWHERE
    assert result.found_in == ("outside the articles",)


# Rule 3: tampered.


def test_tampered_quote_is_rejected() -> None:
    """Sprint 0 gate: one changed word."""
    result = rejection(cite("Ships of 5 000 gross tonnage may report every voyage."))
    assert result.reason == Reason.NOT_FOUND


def test_tampered_quote_with_inserted_word_is_rejected() -> None:
    result = rejection(cite("Ships of 5 000 gross tonnage shall not report every voyage."))
    assert result.reason == Reason.NOT_FOUND


@pytest.mark.parametrize(
    "quote",
    [
        "ships of 5 000 gross tonnage shall report",  # case
        "Companies shall keep the ship\u2019s records",  # curly apostrophe
        "shall report every voyage!",  # punctuation
        "Ships of 5 000 gross ... every voyage.",  # ellipsis
        "Ships of 5 000 gr\u200boss tonnage shall report",  # invisible character
    ],
)
def test_near_verbatim_quote_is_rejected(quote: str) -> None:
    assert rejection(cite(quote)).reason == Reason.NOT_FOUND


@pytest.mark.parametrize(
    "quote",
    [
        "Ships of 5 000 gross tonn",
        "hips of 5 000 gross tonnage",
        "Companies shall keep the ship",  # ship's
        "records for at least 3",  # 3.5
        "s records for at least 3.5 years",  # ship's
        "5 years:\n(a) in a readable form",  # 3.5
        "000 gross tonnage shall report",  # 5 000
        "in a readable form; and (b) in a well",  # well-ordered
    ],
)
def test_truncated_word_or_number_is_rejected(quote: str) -> None:
    assert rejection(cite(quote)).reason == Reason.TRUNCATED_WORD


def test_number_cut_at_its_thousands_space_is_rejected() -> None:
    acts = by_celex(
        [ParsedAct.from_text("Article 1\nS\nLarge ships of 5 000 tonnes.\n", CELEX, "v1")]
    )
    result = verify(cite("Large ships of 5"), acts)
    assert isinstance(result, Rejected)
    assert result.reason == Reason.TRUNCATED_WORD


# Rule 4: too little to be evidence.


@pytest.mark.parametrize("quote", ["", "   \n\t\u00a0", "\u25baM2 \u25c4"])
def test_empty_quote_is_rejected(quote: str) -> None:
    assert rejection(cite(quote)).reason == Reason.EMPTY_QUOTE


def test_short_quote_is_rejected() -> None:
    assert rejection(cite("gross tonnage")).reason == Reason.QUOTE_TOO_SHORT
    assert len("gross tonnage") < MIN_QUOTE_CHARS


def test_padding_does_not_lift_a_short_quote_over_the_minimum() -> None:
    assert rejection(cite("gross" + " " * 30 + "tonnage")).reason == Reason.QUOTE_TOO_SHORT


# Rule 5: two articles in one quote.


@pytest.mark.parametrize("path", ["article 1", "article 2"])
def test_quote_running_from_one_article_into_the_next_is_rejected(path: str) -> None:
    quote = "well-ordered register. Article 2 Penalties 1. Member States shall lay down"
    result = rejection(cite(quote, path))
    assert result.reason == Reason.SPANS_ARTICLES
    assert result.found_in == ("article 1", "article 2")


def test_quote_running_across_a_chapter_heading_is_rejected() -> None:
    result = rejection(cite("on penalties. CHAPTER II REST Article 3 Formula", "article 2"))
    assert result.reason == Reason.SPANS_ARTICLES
    assert result.found_in == ("article 2", "article 3")


def test_quote_stitched_from_two_articles_is_rejected() -> None:
    result = rejection(cite("shall report every voyage. Member States shall lay down the rules"))
    assert result.reason == Reason.SPANS_ARTICLES
    assert result.found_in == ("article 1", "article 2")


# What a citation itself can get wrong.


def test_unknown_act_version_and_path_are_rejected() -> None:
    quote = "shall report every voyage."
    assert rejection(cite(quote, celex="32023R1805")).reason == Reason.UNKNOWN_ACT
    assert rejection(cite(quote, version="v2")).reason == Reason.VERSION_MISMATCH
    for path in ("article 9", "article 1(7)", "annex I", "", "article 1 "):
        assert rejection(cite(quote, path)).reason == Reason.UNKNOWN_PATH


def test_placeholder_is_never_a_quote() -> None:
    result = rejection(cite("The result is [image] for every reporting period.", "article 3"))
    assert result.reason == Reason.CONTAINS_PLACEHOLDER


# The real text.


def test_every_mrv_chunk_verifies_whole_and_only_under_its_own_article(mrv: ParsedAct) -> None:
    acts = by_celex([mrv])
    for chunk in mrv.chunks:
        quote = chunk.text.strip()
        result = verify(Citation(mrv.celex, mrv.version, chunk.path, quote), acts)
        assert isinstance(result, Verified), (chunk.path, result)
        assert mrv.text[result.start : result.end] == quote
        # Identical sentences do recur, so only demand that the named unit holds the words.
        assert in_unit(result.path, chunk.path)


def test_tampered_mrv_quote_is_rejected(mrv: ParsedAct) -> None:
    acts = by_celex([mrv])
    good = "companies shall, for each of their ships, monitor and report"
    assert isinstance(
        verify(Citation(mrv.celex, mrv.version, "article 4(1)", good), acts), Verified
    )
    bad = good.replace("shall", "may")
    result = verify(Citation(mrv.celex, mrv.version, "article 4(1)", bad), acts)
    assert isinstance(result, Rejected)
    assert result.reason == Reason.NOT_FOUND
