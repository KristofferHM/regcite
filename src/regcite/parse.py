"""Split a normalised act into chunks and rejoin them. Articles only: annexes are RC-03.

Skeleton (RC-02a starts): chunks are an article's header plus its numbered paragraphs.
Points inside a paragraph are not split yet.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

_ARTICLE = re.compile(r"^Article ([0-9]+[a-z]*)$", re.MULTILINE)
_PARAGRAPH = re.compile(r"^([0-9]+[a-z]*)\. ", re.MULTILINE)
# What can follow an article without belonging to it.
_AFTER_ARTICLE = re.compile(
    r"^(?:(?:C(?:HAPTER|hapter)|S(?:ECTION|ection)|T(?:ITLE|itle)|ANNEX) [IVXLC0-9]+[a-z]*$"
    r"|ANNEX$|This (?:Regulation|Directive) shall be binding in its entirety)",
    re.MULTILINE,
)


@dataclass(frozen=True)
class Chunk:
    celex: str
    version: str
    article: str
    path: str
    heading: str
    start: int
    end: int
    text: str


def parse_act(text: str, celex: str, version: str) -> list[Chunk]:
    """Offsets index ``text``: every chunk satisfies ``text[start:end] == chunk.text``."""
    headers = list(_ARTICLE.finditer(text))
    numbers = [m[1] for m in headers]
    if not headers:
        raise ValueError(f"{celex}: no articles found")
    if len(set(numbers)) != len(numbers):
        # Quoted amendments could look like articles; a wrong split must not pass silently.
        raise ValueError(f"{celex}: repeated article numbers")
    chunks = []
    for i, header in enumerate(headers):
        limit = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        after = _AFTER_ARTICLE.search(text, header.end(), limit)
        end = after.start() if after else limit
        body = text[header.end() + 1 : end]
        heading = body.split("\n", 1)[0]
        paragraphs = list(_PARAGRAPH.finditer(text, header.end(), end))
        article = header[1]
        starts = [(header.start(), article)]
        starts += [(m.start(), f"{article}({m[1]})") for m in paragraphs]
        bounds = [start for start, _ in starts[1:]] + [end]
        for (start, path), stop in zip(starts, bounds, strict=True):
            chunks.append(
                Chunk(celex, version, article, path, heading, start, stop, text[start:stop])
            )
    return chunks


def rejoin(chunks: Iterable[Chunk], article: str) -> str:
    """Return the article's text from its chunks; refuse gaps, overlaps and absence."""
    parts = sorted((c for c in chunks if c.article == article), key=lambda c: c.start)
    if not parts:
        raise ValueError(f"no chunks for article {article}")
    for left, right in pairwise(parts):
        if (left.celex, left.version) != (right.celex, right.version):
            raise ValueError(f"article {article}: chunks from different acts")
        if left.end != right.start:
            raise ValueError(f"article {article}: gap or overlap at {left.end}")
    return "".join(part.text for part in parts)
