"""Deterministic lexical search: BM25 over chunks, built in memory.

Three kinds of hit, in this order:
- ``reference``: the query *is* an article reference. Only that unit's chunks come back, in
  document order; a named article that does not exist gives nothing rather than noise.
- `definition`: the chunk defines exactly the queried term ("'X' means") or, for terms the act
  never defines that way, lays down its content ("The X shall consist of").
- ``lexical``: BM25.

Ties break on CELEX, then on position in the act, so equal scores keep the law's own order.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from regcite.parse import Chunk, in_unit, same_label

K1 = 1.2
B = 0.75
SNIPPET_CHARS = 160

_TOKEN = re.compile(r"[^\W_]+")
_REFERENCE = re.compile(
    r"(?P<word>article|art\.?)?\s*(?P<number>[0-9]+[a-z]*)(?P<parts>(?:\s*\([0-9a-z-]+\))*)",
    re.IGNORECASE,
)
_DEFINITION = re.compile(
    r"\u2018([^\u2019]+)\u2019(?: or \u2018([^\u2019]+)\u2019)?[^;]{0,40}? means "
    r"|\bThe ([a-z][a-z -]{1,60}?) shall consist of "
)

Match = Literal["reference", "definition", "lexical", "dense"]  # dense: found by that alone


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    celex: str
    version: str
    article: str
    path: str
    score: float
    match: Match
    snippet: str


def tokenise(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def reference_unit(query: str) -> tuple[str, bool] | None:
    """The unit a query names if it is an article reference and nothing else, and whether it can be
    nothing but one: "2018" may be a year; "Article 2018" is a missing article."""
    reference = _REFERENCE.fullmatch(query)
    if not reference:
        return None
    unit = f"article {reference['number']}{''.join(reference['parts'].split())}".lower()
    return unit, bool(reference["word"] or reference["parts"])


def defined_terms(chunk: Chunk) -> set[str]:
    return {
        " ".join(tokenise(term))
        for match in _DEFINITION.finditer(chunk.text)
        for term in match.groups()
        if term
    }


def _snippet(text: str, terms: set[str]) -> str:
    first = next((m.start() for m in _TOKEN.finditer(text) if m[0].lower() in terms), 0)
    start = max(0, first - SNIPPET_CHARS // 4)
    if start:
        start = text.find(" ", start, first) + 1 or first
    end = min(len(text), start + SNIPPET_CHARS)
    if end < len(text):
        end = max(text.rfind(" ", start, end), start + 1)
    return text[start:end].replace("\n", " ").strip()


class LexicalIndex:
    def __init__(self, chunks: Iterable[Chunk]) -> None:
        self._chunks = sorted(chunks, key=lambda c: (c.celex, c.start))
        # The printed title is searchable context for every chunk of the article.
        documents = [
            tokenise(c.text if c.heading in c.text else f"{c.heading} {c.text}")
            for c in self._chunks
        ]
        self._counts = [Counter(document) for document in documents]
        self._lengths = [len(document) for document in documents]
        self._average = sum(self._lengths) / len(documents) if documents else 0.0
        self._df = Counter(term for counts in self._counts for term in counts)
        self._definitions = [defined_terms(c) for c in self._chunks]

    def _idf(self, term: str) -> float:
        df = self._df[term]
        return math.log(1 + (len(self._chunks) - df + 0.5) / (df + 0.5))

    def _score(self, position: int, terms: list[str]) -> float:
        counts = self._counts[position]
        norm = K1 * (1 - B + B * self._lengths[position] / self._average)
        return math.fsum(
            self._idf(t) * counts[t] * (K1 + 1) / (counts[t] + norm) for t in terms if counts[t]
        )

    def _hit(self, position: int, score: float, match: Match, terms: set[str]) -> Hit:
        c = self._chunks[position]
        snippet = _snippet(c.text, terms)
        return Hit(c.chunk_id, c.celex, c.version, c.article, c.path, score, match, snippet)

    def _by_reference(self, query: str, terms: list[str]) -> list[Hit] | None:
        reference = reference_unit(query)
        if reference is None:
            return None
        unit, explicit = reference
        hits = [
            self._hit(i, self._score(i, terms), "reference", set())
            for i, chunk in enumerate(self._chunks)
            if in_unit(same_label(chunk.path), unit)  # every list that has this label
        ]
        return hits if hits or explicit else None

    def is_reference(self, query: str) -> bool:
        """Whether the query names an article, existing or not, rather than a topic."""
        query = query.strip()
        return self._by_reference(query, sorted(set(tokenise(query)))) is not None

    def search(self, query: str, limit: int = 10) -> list[Hit]:
        """Ranked hits; an empty list when nothing matches."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        query = query.strip()
        terms = sorted(set(tokenise(query)))
        by_reference = self._by_reference(query, terms)
        if by_reference is not None:
            return by_reference[:limit]
        phrase = " ".join(tokenise(query))
        ranked = []
        for i, chunk in enumerate(self._chunks):
            score = self._score(i, terms)
            if score > 0:
                defines = phrase in self._definitions[i]
                ranked.append((not defines, -score, chunk.celex, chunk.start, i))
        ranked.sort()
        return [
            self._hit(i, -negative, "lexical" if plain else "definition", set(terms))
            for plain, negative, _celex, _start, i in ranked[:limit]
        ]
