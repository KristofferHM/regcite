import re

import pytest

from regcite.corpus import digest, load_manifest
from regcite.parse import gaps, parse_act, rejoin
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT

SAMPLE = """Preamble
Article 1
Scope
1. First.
(a) point
2. Second.
CHAPTER II
NEXT
Article 1a
Terms
Text.
This Regulation shall be binding in its entirety.
ANNEX I
Table
"""


def test_sample_chunks() -> None:
    chunks = parse_act(SAMPLE, MRV, "v")
    assert [c.path for c in chunks] == [
        "article 1",
        "article 1(1)",
        "article 1(1)(a)",
        "article 1(2)",
        "article 1a",
    ]
    assert [c.heading for c in chunks] == ["Scope"] * 4 + ["Terms"]
    assert rejoin(chunks, "1") == "Article 1\nScope\n1. First.\n(a) point\n2. Second.\n"
    assert rejoin(chunks, "1a") == "Article 1a\nTerms\nText.\n"


def test_chapter_in_mixed_case_is_not_part_of_the_article() -> None:
    text = "Article 1\nScope\nText.\nChapter II\nNext\nArticle 2\nTerms\nMore.\n"
    assert rejoin(parse_act(text, MRV, "v"), "1") == "Article 1\nScope\nText.\n"


def test_rejoin_refuses_a_lost_chunk() -> None:
    chunks = parse_act(SAMPLE, MRV, "v")
    with pytest.raises(ValueError, match="gap or overlap"):
        rejoin([c for c in chunks if c.path != "article 1(1)"], "1")


def test_rejoin_refuses_unknown_article() -> None:
    with pytest.raises(ValueError, match="no chunks"):
        rejoin(parse_act(SAMPLE, MRV, "v"), "99")


def test_repeated_article_is_refused() -> None:
    with pytest.raises(ValueError, match="repeated"):
        parse_act(SAMPLE + "Article 1\nAgain\n", MRV, "v")


def independent_articles(text: str) -> dict[str, str]:
    """A second, line-based reading of the source, sharing no code with the parser."""
    articles: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines(keepends=True):
        words = line.split()
        if len(words) == 2 and words[0] == "Article" and words[1][0].isdigit():
            current = articles.setdefault(words[1], [])
        elif len(words) == 2 and words[0] in {"CHAPTER", "SECTION", "ANNEX"}:
            current = None
        elif line.startswith("This Regulation shall be binding"):
            current = None
        if current is not None:
            current.append(line)
    return {number: "".join(lines) for number, lines in articles.items()}


def paths(body: str) -> list[str]:
    return [c.path for c in parse_act(f"Article 1\nTitle\n{body}", MRV, "v")][1:]


def test_letter_i_is_told_from_roman_i() -> None:
    body = "1. List:\n(h) sub:\n(i) one,\n(ii) two;\n(i) letter;\n(j) next.\n"
    assert paths(body) == [
        "article 1(1)",
        "article 1(1)(h)",
        "article 1(1)(h)(i)",
        "article 1(1)(h)(ii)",
        "article 1(1)(i)",
        "article 1(1)(j)",
    ]
    assert paths("1. List:\n(h) plain;\n(i) letter.\n")[-1] == "article 1(1)(i)"


def test_long_roman_list_does_not_become_letters() -> None:
    body = "1. L:\n(a) s:\n" + "".join(f"({r}) x\n" for r in "i ii iii iv v vi".split())
    assert paths(body)[-2:] == ["article 1(1)(a)(v)", "article 1(1)(a)(vi)"]


def test_text_after_a_list_returns_to_its_paragraph() -> None:
    assert paths("1. List:\n(a) point.\nClosing words.\n") == [
        "article 1(1)",
        "article 1(1)(a)",
        "article 1(1)",
    ]


@pytest.mark.parametrize("body", ["1. A\n1. B\n", "1. A:\n(a) x\n(a) y\n"])
def test_label_that_occurs_twice_is_refused(body: str) -> None:
    with pytest.raises(ValueError, match="twice"):
        paths(body)


def test_mrv_is_the_pinned_text(mrv_bytes: bytes) -> None:
    pinned = {a.celex: a.sha256 for a in load_manifest(ROOT / "corpus" / "manifest.yaml")}
    assert digest(mrv_bytes.decode("utf-8")) == pinned[MRV]


def test_mrv_has_exactly_these_articles(mrv: ParsedAct) -> None:
    # The id="art_N" elements of the pinned XHTML, read on 2026-12-02.
    expected = [str(n) for n in range(1, 12)] + ["11a"] + [str(n) for n in range(12, 23)]
    expected += ["22a", "23", "24", "25", "26"]
    assert len(expected) == 28
    assert mrv.articles() == expected
    independent = independent_articles(mrv.text)
    assert list(independent) == expected
    for number, source in independent.items():
        assert rejoin(mrv.chunks, number) == source


def test_mrv_is_lossless_byte_for_byte(mrv: ParsedAct, mrv_bytes: bytes) -> None:
    between = gaps(mrv.text, mrv.chunks)
    pieces = [(c.start, c.text) for c in mrv.chunks]
    pieces += [(start, mrv.text[start:end]) for start, end in between]
    assert "".join(text for _, text in sorted(pieces)).encode("utf-8") == mrv_bytes
    # The identity alone would hold if the parser put everything in gaps. So: the first gap is
    # the front matter, the last is the annexes, and the rest are chapter and section headings.
    front, *headings, back = [mrv.text[start:end] for start, end in between]
    assert front.endswith("CHAPTER I\nGENERAL PROVISIONS\n")
    assert back.startswith("This Regulation shall be binding in its entirety")
    for heading in headings:
        lines = heading.splitlines()
        assert len(lines) in {2, 4}
        assert all(re.fullmatch(r"(CHAPTER|SECTION) [IVX0-9]+", x) for x in lines[::2])
        assert all(len(title) < 90 for title in lines[1::2])
    assert len(headings) == 8


def test_mrv_chunk_metadata(mrv: ParsedAct) -> None:
    assert len({c.chunk_id for c in mrv.chunks}) == len(mrv.chunks)
    for chunk in mrv.chunks:
        assert mrv.text[chunk.start : chunk.end] == chunk.text
        assert (chunk.celex, chunk.version) == (MRV, "02015R0757-20250101")
        assert f"Article {chunk.article}\n{chunk.heading}\n" in mrv.text  # printed, not generated
        assert re.fullmatch(
            rf"article {chunk.article}(\([0-9]+[a-z]*\))?(\([a-z]+\)){{0,2}}", chunk.path
        )


def test_mrv_paths_that_need_care(mrv: ParsedAct) -> None:
    first = {c.path: c.text for c in reversed(mrv.chunks)}
    assert first["article 2(1c)(c)"].startswith("(c) with regard to emissions")
    assert first["article 3(i)"].startswith("(i) \u2018other relevant information")
    assert first["article 6(3)(h)(i)"].startswith("(i) the procedures, responsibilities and data")
    assert first["article 6(3)(i)"].startswith("(i) a description of the method")
    assert first["article 11(3)(a)(x)"].startswith("(x) address, telephone")
    assert first["article 21(2)(i)"].startswith("(i) the date of issue")
    assert [c.path for c in mrv.chunks].count("article 2(1c)") == 2
