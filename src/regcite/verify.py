"""Citation verification: no model, no fuzzy match, no silent repair.

Normalisation: a quote goes through ``normalise_line``, the same function that made every
corpus line (editorial markers dropped, whitespace collapsed, Unicode NFC). Corpus lines are
separated by one "\\n", which is whitespace, so it compares equal to one space. Nothing else
is forgiven: case, punctuation, quotation marks and dashes must match.

A verified quote proves that the words are in the cited unit, not that they support a claim.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from regcite.annex import is_annex_path
from regcite.normalise import IMAGE, normalise_line
from regcite.parse import Chunk, in_unit, parse_act

# Long enough that a stray phrase does not count as evidence, short enough that the shortest
# chunk of the MRV Regulation ("Article 2 Scope") can still be quoted whole (tested).
MIN_QUOTE_CHARS = 15

_PATH = re.compile(r"(?:article )?([0-9]+[a-z]*(?:\([0-9a-z-]+\)(?:\.[0-9]+)?)*)")
_JOINERS = "'\u2019-\u2010\u2011"


class Reason(StrEnum):
    UNKNOWN_ACT = "unknown_act"
    VERSION_MISMATCH = "version_mismatch"
    UNKNOWN_PATH = "unknown_path"
    EMPTY_QUOTE = "empty_quote"
    QUOTE_TOO_SHORT = "quote_too_short"
    CONTAINS_PLACEHOLDER = "contains_placeholder"
    FOUND_ELSEWHERE = "found_elsewhere_not_here"
    SPANS_ARTICLES = "spans_articles"
    TRUNCATED_WORD = "truncated_word"
    PARTIAL_ROW = "partial_table_row"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class Citation:
    celex: str
    version: str
    path: str
    quote: str


@dataclass(frozen=True)
class Verified:
    citation: Citation
    path: str
    """The smallest unit that holds the whole quote."""
    start: int
    end: int
    """Offsets into the act's text, like Chunk's."""
    text: str
    """Exactly ``act.text[start:end]``."""


@dataclass(frozen=True)
class Rejected:
    citation: Citation
    reason: Reason
    found_in: tuple[str, ...] = ()
    """Where the words (or their parts) do stand; empty when nowhere."""


@dataclass(frozen=True)
class ParsedAct:
    celex: str
    version: str
    text: str
    chunks: tuple[Chunk, ...]
    annex_tables: bool = False
    """Whether the rows of its annex tables were loaded (``--include-annexes``, RC-03)."""

    @classmethod
    def from_text(cls, text: str, celex: str, version: str) -> "ParsedAct":
        return cls(celex, version, text, tuple(parse_act(text, celex, version)))

    def articles(self) -> list[str]:
        return list(dict.fromkeys(chunk.article for chunk in self.chunks))

    def span(self, unit: str) -> tuple[int, int] | None:
        inside = [c for c in self.chunks if in_unit(c.path, unit)]
        return (min(c.start for c in inside), max(c.end for c in inside)) if inside else None

    def smallest_unit(self, start: int, end: int) -> str:
        touched = [c.path for c in self.chunks if c.start < end and c.end > start]
        if any(is_annex_path(path) for path in touched):
            return touched[0] if len(touched) == 1 else "outside the articles"
        unit = touched[0]
        while not all(in_unit(path, unit) for path in touched):
            unit = unit[: unit.rindex("(")]
        return unit


def _cuts_word(text: str, position: int) -> bool:
    """True if a quote edge at ``position`` would split a word or a number."""
    if not 0 < position < len(text):
        return False
    left, right = text[position - 1], text[position]
    if left.isalnum() and right.isalnum():
        return True
    before, after = text[max(0, position - 2) : position], text[position : position + 2]
    # The edge may sit on either side of a joiner: ship|'s, under|-estimation, 3|.5
    for pair, joiner in ((left + after, right), (before + right, left)):
        if len(pair) != 3 or not (pair[0].isalnum() and pair[2].isalnum()):
            continue
        if joiner in _JOINERS:
            return True
        if joiner in ".," and pair[0].isdigit() and pair[2].isdigit():
            return True
    # Thousands are printed with a space: 5 000
    spaced = re.compile(r"[0-9] [0-9]{3}(?![0-9])")
    return any(
        m.start() < position < m.end()
        for m in spaced.finditer(text, max(0, position - 5), position + 6)
    )


def _find(flat: str, quote: str, start: int, end: int) -> tuple[int | None, bool]:
    """First whole-word occurrence inside [start, end), and whether a cut-word one was seen."""
    cut = False
    at = flat.find(quote, start, end)
    while at != -1:
        if not _cuts_word(flat, at) and not _cuts_word(flat, at + len(quote)):
            return at, cut
        cut = True
        at = flat.find(quote, at + 1, end)
    return None, cut


def _articles_holding(act: ParsedAct, flat: str, quote: str) -> list[str]:
    found = []
    for article in act.articles():
        span = act.span(f"article {article}")
        if span and _find(flat, quote, *span)[0] is not None:
            found.append(article)
    return found


def _spliced_articles(act: ParsedAct, flat: str, quote: str) -> tuple[str, ...]:
    """Two articles whose words were stitched into one quote, if that is what happened."""
    for space in re.finditer(" ", quote):
        left, right = quote[: space.start()], quote[space.end() :]
        if len(left) < MIN_QUOTE_CHARS or len(right) < MIN_QUOTE_CHARS:
            continue
        first = _articles_holding(act, flat, left)
        if not first:
            return ()  # a longer left part cannot be found either
        second = _articles_holding(act, flat, right)
        if second and not set(first) & set(second):
            return (f"article {first[0]}", f"article {second[0]}")
    return ()


def _explain_absence(act: ParsedAct, flat: str, citation: Citation, quote: str) -> Rejected:
    at, cut = _find(flat, quote, 0, len(flat))
    held_by = []
    for article in act.articles():
        span = act.span(f"article {article}")
        hit = _find(flat, quote, *span)[0] if span else None
        if hit is not None:
            held_by.append(act.smallest_unit(hit, hit + len(quote)))
    if held_by:
        return Rejected(citation, Reason.FOUND_ELSEWHERE, tuple(held_by))
    if at is not None:
        end = at + len(quote)
        touched = dict.fromkeys(c.article for c in act.chunks if c.start < end and c.end > at)
        paths = tuple(a if is_annex_path(a) else f"article {a}" for a in touched)
        if len(paths) > 1:
            return Rejected(citation, Reason.SPANS_ARTICLES, paths)
        return Rejected(citation, Reason.FOUND_ELSEWHERE, (*paths, "outside the articles"))
    if cut:
        return Rejected(citation, Reason.TRUNCATED_WORD)
    spliced = _spliced_articles(act, flat, quote)
    if spliced:
        return Rejected(citation, Reason.SPANS_ARTICLES, spliced)
    return Rejected(citation, Reason.NOT_FOUND)


def by_celex(acts: Iterable[ParsedAct]) -> dict[str, ParsedAct]:
    return {act.celex: act for act in acts}


def unit_of(path: str) -> str | None:
    """A unit's path as chunks write it, or None if it is not the path of a unit."""
    named = _PATH.fullmatch(path)
    return f"article {named[1]}" if named else None


def _verify_row(citation: Citation, act: ParsedAct) -> Verified | Rejected:
    """A table row is quoted whole, exactly: a value alone is too short to be evidence and means
    nothing without its row and column, and the whole row is a stricter test than any part of it.
    A row of the named unit (an annex, a table or the row itself) must equal the quote."""
    rows = [c for c in act.chunks if is_annex_path(c.path) and in_unit(c.path, citation.path)]
    if not rows or not any(c.path.count(" row ") for c in rows):
        return Rejected(citation, Reason.UNKNOWN_PATH)
    quote = normalise_line(citation.quote)
    if not quote:
        return Rejected(citation, Reason.EMPTY_QUOTE)
    if IMAGE in quote:
        return Rejected(citation, Reason.CONTAINS_PLACEHOLDER)
    for row in rows:
        if normalise_line(row.text) == quote:
            return Verified(citation, row.path, row.start, row.end, row.text)
    if any(quote in normalise_line(row.text) for row in rows):
        return Rejected(citation, Reason.PARTIAL_ROW)
    elsewhere = tuple(
        c.path
        for c in act.chunks
        if is_annex_path(c.path)
        and not in_unit(c.path, citation.path)
        and normalise_line(c.text) == quote
    )
    return Rejected(citation, Reason.FOUND_ELSEWHERE if elsewhere else Reason.NOT_FOUND, elsewhere)


def verify(citation: Citation, acts: Mapping[str, ParsedAct]) -> Verified | Rejected:
    """Accept only a verbatim quote from the unit the citation names."""
    act = acts.get(citation.celex)
    if act is None:
        return Rejected(citation, Reason.UNKNOWN_ACT)
    if act.version != citation.version:
        return Rejected(citation, Reason.VERSION_MISMATCH)
    if is_annex_path(citation.path):
        return _verify_row(citation, act)
    unit = unit_of(citation.path)
    span = act.span(unit) if unit else None
    if span is None:
        return Rejected(citation, Reason.UNKNOWN_PATH)
    quote = normalise_line(citation.quote)
    if not quote:
        return Rejected(citation, Reason.EMPTY_QUOTE)
    if len(quote) < MIN_QUOTE_CHARS:
        return Rejected(citation, Reason.QUOTE_TOO_SHORT)
    if IMAGE in quote:
        return Rejected(citation, Reason.CONTAINS_PLACEHOLDER)
    flat = act.text.replace("\n", " ")  # same length, so offsets carry over
    at, cut = _find(flat, quote, *span)
    if at is not None:
        end = at + len(quote)
        return Verified(citation, act.smallest_unit(at, end), at, end, act.text[at:end])
    rejected = _explain_absence(act, flat, citation, quote)
    if cut and rejected.reason is Reason.NOT_FOUND:
        return Rejected(citation, Reason.TRUNCATED_WORD)
    return rejected
