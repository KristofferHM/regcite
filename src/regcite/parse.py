"""Split a normalised act into chunks, one per smallest labelled unit, and rejoin them.

Handled: articles, numbered paragraphs, lettered points, roman sub-points. Text that follows
a list without a label of its own belongs to the paragraph (or article) that holds the list,
so a path can occur twice: once before its list and once after.

Repeated labels. One paragraph can hold several lists that each start again, as Article 30d(4)
of Directive 2003/87/EC does. The first keeps the plain path, ``article 30d(4)(a)``; every point
of the Nth such list carries ``.N``, ``article 30d(4)(a).2``. A list counts as restarted only if
its first label repeats *and* unlabelled text has stood since the last label. Any other repeat
raises, because it would be a misparse. The ``.N`` is ours, not the law's, which would say
"paragraph 4, fifth subparagraph, point (a)".

A line of dashes stands where a consolidation shows that something was repealed. It belongs to
the paragraph and neither ends a list nor opens one. A repealed article leaves no heading, so it
has no path and is not found.

Numeric points such as "(1)" share the shape of paragraphs: "Article 3, point (1)" is
``article 3(1)``.

Numbered items inside a paragraph (E12, REACH Article 31(6): "1. identification of the
substance ...") share the shape of paragraphs too. Such a list opens only with "1." in lower case
after a line that ends in a colon, inside a paragraph: there a paragraph 1 could not stand again, so
the old rule raised. An item is ``article 31(6)(1)``; the list goes on while the numbers follow on
in lower case, and the next paragraph ("7. Any actor ...") closes it.

Quotations (E12, the amending Articles 55 to 59 of CLP): a line that opens with U+2018, the left
single quotation mark, after a line ending in a colon starts quoted text, which runs to a line
ending in U+2019 (and ";", "." or "," and "and" or "or"). Quoted text belongs to the unit that
introduces it, and its labels are not the act's. A quotation still open at the article's end is
accepted only if it hid no label; otherwise the article raises, so a lost closing mark cannot
swallow points silently.

Neither rule fires in the three maritime acts; their chunks are byte-for-byte what they were.

Not handled: annexes and tables (RC-03), unlabelled subparagraphs as units of their own, dash
lists, lists inside numeric points (refused), lists inside numbered items (refused), and
references between articles (RC-11).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

_ARTICLE = re.compile(r"^Article ([0-9]+[a-z]*)$", re.MULTILINE)
# Amendments number paragraphs "3a" after 3 and "3-e" before it.
_PARAGRAPH = re.compile(r"([0-9]+(?:-?[a-z]+)?)\. ")
_POINT = re.compile(r"\(([a-z]+|[0-9]+)\) ")
_DELETED = re.compile("\u2014{2,}")
# A numbered item of a list inside a paragraph: "1. identification of the substance". It opens
# in lower case, which no paragraph of these acts does.
_ITEM = re.compile(r"([0-9]+)\. (?=[a-z])")
# A quotation, as amending articles hold: it opens after a colon, and ends at a closing mark.
_OPENS_QUOTE = "\u2018"
_CLOSES_QUOTE = re.compile("\u2019[;.,]?(?: (?:and|or))?$")
_FIRST = frozenset({"a", "i", "1"})  # how a list can start
# What can follow an article without belonging to it.
_AFTER_ARTICLE = re.compile(
    r"^(?:(?:C(?:HAPTER|hapter)|S(?:ECTION|ection)|T(?:ITLE|itle)|ANNEX) [IVXLC0-9]+[a-z]*$"
    r"|ANNEX$|This (?:Regulation|Directive) shall be binding in its entirety"
    # An act with no annex and no binding-effect sentence: its signature block, then footnotes.
    r"|Done at [A-Z][a-z]+, [0-9]{1,2} [A-Z][a-z]+ [0-9]{4}\.$"
    # A consolidation's first footnote, where nothing above has ended the body.
    r"|\( 1 \) )",
    re.MULTILINE,
)
_ROMAN = (
    "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx "
    "xxi xxii xxiii xxiv xxv xxvi xxvii xxviii xxix xxx"
).split()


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

    @property
    def chunk_id(self) -> str:
        """Unique within a corpus: a path may repeat, a start offset cannot."""
        return f"{self.celex}/{self.version}/{self.path}@{self.start}"


def is_deleted_marker(line: str) -> bool:
    return bool(_DELETED.fullmatch(line))


def same_label(path: str) -> str:
    """The path as the law writes it, without the ``.N`` of a repeated list."""
    return re.sub(r"(?<=\))\.[0-9]+", "", path)


def in_unit(path: str, unit: str) -> bool:
    """True if ``path`` is ``unit`` or lies inside it ("article 1" never holds "article 11").
    An annex holds its tables and a table its rows: "annex I table 1 row 3" (RC-03)."""
    if path == unit or path.startswith(unit + "("):
        return True
    return unit.startswith("annex ") and path.startswith(unit + " ")


def _next_letter(point: str) -> str:
    return chr(ord(point) + 1) if len(point) == 1 and point < "z" else ""


class _Labeller:
    """Walks an article's lines and says which unit each line belongs to."""

    def __init__(self, article: str) -> None:
        self._base = f"article {article}"
        self._paragraph = ""
        self._point = ""
        self._sub = ""
        self._opens_list = False
        self._list = 1
        self._text_since_label = False
        self._seen: set[str] = set()
        self._items = 0  # the last numbered item of a list inside the paragraph
        self._quoting = False
        self._quoted_label = ""  # the first line in an open quotation that looks like a label

    def finish(self) -> None:
        """At the article's end. A quotation may stay open only if it hid no label."""
        if self._quoting and self._quoted_label:
            raise ValueError(
                f"{self._path()}: a quotation that never closes holds {self._quoted_label!r}"
            )

    def _quoted(self, line: str) -> bool:
        """Quoted text belongs to the unit that introduces it; its labels are not ours."""
        if self._quoting:
            if not self._quoted_label and (_PARAGRAPH.match(line) or _POINT.match(line)):
                self._quoted_label = line[:40]
        elif line.startswith(_OPENS_QUOTE) and self._opens_list:
            self._quoting = True
        else:
            return False
        if _CLOSES_QUOTE.search(line):
            self._quoting, self._quoted_label = False, ""
        self._opens_list = False
        self._text_since_label = True
        return True

    def _item(self, line: str) -> str:
        """The number of a list item inside a paragraph, or "" if the line is not one."""
        item = _ITEM.match(line)
        if not item or not self._paragraph:
            return ""
        number = int(item[1])
        if self._items:
            return item[1] if number == self._items + 1 else ""
        # A list opens at 1, after a colon, where a paragraph 1 could not stand again.
        return item[1] if number == 1 and self._opens_list and not self._point else ""

    def _path(self) -> str:
        point = f"({self._point})" if self._point else ""
        if point and self._list > 1:
            point += f".{self._list}"
        paragraph = f"({self._paragraph})" if self._paragraph else ""
        return self._base + paragraph + point + (f"({self._sub})" if self._sub else "")

    def path_of(self, line: str) -> str:
        if _DELETED.fullmatch(line):
            # Stands where a unit was repealed: it neither ends the list nor opens another.
            return self._base + (f"({self._paragraph})" if self._paragraph else "")
        if self._quoted(line):
            return self._path()
        item = self._item(line)
        paragraph = None if item else _PARAGRAPH.match(line)
        point = None if item else _POINT.match(line)
        if item:
            self._items = int(item)
            self._point, self._sub, self._list = item, "", 1
        elif paragraph:
            self._paragraph, self._point, self._sub, self._list = paragraph[1], "", "", 1
            self._items = 0
        elif point:
            self._enter_point(point[1])
            if self._path() in self._seen and self._text_since_label and point[1] in _FIRST:
                self._list += 1
        else:
            self._point, self._sub = "", ""
        labelled = bool(item or paragraph or point)
        self._opens_list = line.endswith(":")
        self._text_since_label = not labelled
        path = self._path()
        if labelled:
            if path in self._seen:
                raise ValueError(f"{path}: label occurs twice")
            self._seen.add(path)
        return path

    def _enter_point(self, label: str) -> None:
        """Tell the letter (i) from the roman (i): sequence first, then whether a list opened."""
        if self._point.isdigit() and not label.isdigit():
            # A lettered list under a numbered point, as in a list of definitions: (1) ... (a),
            # (b). The letters must run in sequence from (a); anything else is still refused.
            expected = _next_letter(self._sub) if self._sub else "a"
            if label != expected:
                raise ValueError(f"{self._path()}: ({label}) under a numeric point is not handled")
            self._sub = label
            return
        continues_sub = (
            label in _ROMAN
            and bool(self._sub)
            and _ROMAN.index(label) == _ROMAN.index(self._sub) + 1
        )
        opens_sub = label == "i" and bool(self._point) and not self._sub and self._opens_list
        continues_letters = bool(self._point) and label == _next_letter(self._point)
        if continues_sub and continues_letters:
            raise ValueError(f"{self._path()}: ({label}) could be a letter or a numeral")
        if continues_sub or opens_sub:
            self._sub = label
        else:
            self._point, self._sub = label, ""


def _article_chunks(
    text: str, celex: str, version: str, article: str, start: int, end: int
) -> list[Chunk]:
    title = text[start:end].split("\n")[1]
    if not title:
        raise ValueError(f"{celex}: article {article} has no title")
    labeller = _Labeller(article)
    spans: list[tuple[str, int, int]] = []
    position = start
    for number, line in enumerate(text[start:end].splitlines(keepends=True)):
        # The "Article N" line and the printed title are never labels.
        path = f"article {article}" if number < 2 else labeller.path_of(line.rstrip("\n"))
        stop = position + len(line)
        if spans and spans[-1][0] == path:
            spans[-1] = (path, spans[-1][1], stop)
        else:
            spans.append((path, position, stop))
        position = stop
    labeller.finish()
    return [Chunk(celex, version, article, p, title, a, b, text[a:b]) for p, a, b in spans]


def parse_act(text: str, celex: str, version: str) -> list[Chunk]:
    """Offsets index ``text``: every chunk satisfies ``text[start:end] == chunk.text``."""
    headers = list(_ARTICLE.finditer(text))
    numbers = [m[1] for m in headers]
    if not headers:
        raise ValueError(f"{celex}: no articles found")
    if len(set(numbers)) != len(numbers):
        # Quoted amendments could look like articles; a wrong split must not pass silently.
        raise ValueError(f"{celex}: repeated article numbers")
    chunks: list[Chunk] = []
    for i, header in enumerate(headers):
        limit = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        after = _AFTER_ARTICLE.search(text, header.end(), limit)
        end = after.start() if after else limit
        chunks += _article_chunks(text, celex, version, header[1], header.start(), end)
    return chunks


def gaps(text: str, chunks: Iterable[Chunk]) -> list[tuple[int, int]]:
    """The stretches of ``text`` outside every chunk, in order. Refuses overlapping chunks."""
    found = []
    position = 0
    for chunk in sorted(chunks, key=lambda c: c.start):
        if chunk.start < position:
            raise ValueError(f"{chunk.chunk_id}: overlaps the chunk before it")
        if chunk.start > position:
            found.append((position, chunk.start))
        position = chunk.end
    if position < len(text):
        found.append((position, len(text)))
    return found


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
