import re
from pathlib import Path

import pytest

from regcite.corpus import digest, load_manifest
from regcite.parse import Chunk, parse_act, rejoin

ROOT = Path(__file__).resolve().parent.parent
MRV = "32015R0757"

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


@pytest.fixture(scope="module")
def mrv() -> str:
    """The pinned MRV text. Absence is a failure, not a skip: run scripts/fetch_corpus.py."""
    path = ROOT / "data" / "raw" / f"{MRV}.txt"
    if not path.is_file():
        pytest.fail(f"{path} missing: run 'uv run python scripts/fetch_corpus.py'")
    text = path.read_bytes().decode("utf-8")
    pinned = {a.celex: a.sha256 for a in load_manifest(ROOT / "corpus" / "manifest.yaml")}
    assert digest(text) == pinned[MRV]
    return text


def test_sample_chunks() -> None:
    chunks = parse_act(SAMPLE, MRV, "v")
    assert [c.path for c in chunks] == ["1", "1(1)", "1(2)", "1a"]
    assert [c.heading for c in chunks] == ["Scope", "Scope", "Scope", "Terms"]
    assert rejoin(chunks, "1") == "Article 1\nScope\n1. First.\n(a) point\n2. Second.\n"
    assert rejoin(chunks, "1a") == "Article 1a\nTerms\nText.\n"


def test_chapter_in_mixed_case_is_not_part_of_the_article() -> None:
    text = "Article 1\nScope\nText.\nChapter II\nNext\nArticle 2\nTerms\nMore.\n"
    assert rejoin(parse_act(text, MRV, "v"), "1") == "Article 1\nScope\nText.\n"


def test_rejoin_refuses_a_lost_chunk() -> None:
    chunks = parse_act(SAMPLE, MRV, "v")
    with pytest.raises(ValueError, match="gap or overlap"):
        rejoin([c for c in chunks if c.path != "1(1)"], "1")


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


def test_mrv_round_trip(mrv: str) -> None:
    chunks = parse_act(mrv, MRV, "02015R0757-20250101")
    expected = independent_articles(mrv)
    # 28 elements with id="art_N" were counted in the pinned XHTML on 2026-12-02.
    assert len(expected) == 28
    assert list(dict.fromkeys(c.article for c in chunks)) == list(expected)
    for number, source in expected.items():
        assert rejoin(chunks, number) == source


def test_mrv_chunk_metadata(mrv: str) -> None:
    chunks: list[Chunk] = parse_act(mrv, MRV, "02015R0757-20250101")
    assert len({c.path for c in chunks}) == len(chunks)
    for chunk in chunks:
        assert mrv[chunk.start : chunk.end] == chunk.text
        assert chunk.celex == MRV
        assert chunk.version == "02015R0757-20250101"
        assert chunk.heading
        assert re.fullmatch(r"[0-9]+[a-z]*(\([0-9]+[a-z]*\))?", chunk.path)
