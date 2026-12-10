"""Annex tables (RC-03): the tables of an act's annexes, one chunk per row, or excluded with why.

Read from the act's source XHTML, which must normalise to the pinned text (the manifest's digest),
so the XHTML is the same document the articles come from. Every row that is kept is then found in
the pinned text itself: its offsets index that text, and a quote from it is verified there like any
other. A table is never repaired, guessed at or flattened into prose; it is kept whole or excluded,
and every exclusion is listed with its reasons (``docs/ANNEXES.md``, written by
``scripts/annex_report.py``).

What the source says, and nothing else, decides:

- An annex starts at its heading ("ANNEX IIb"), which the pinned text holds as a line of its own.
- A header row is marked by the source: bold cells in a consolidated text, ``oj-tbl-hdr`` in the
  Official Journal. A table without one is a list or a formula laid out as a table, not data.
- The first column holds the row's label, as in every table these acts print.
- A column's unit is what its header writes in square brackets ("[MW]"), or else the unit that
  every value of the column carries ("53 %"), or none.
- A row of the consolidation's amendment markers (``▼M4``) or of a repealed row (``—————``) is not
  a row of the law. It is dropped and counted; any other cell that spans is a reason to exclude.

Reasons to exclude, all that apply are listed: the table holds another table (nested); it has no
marked header row; a header of more than one row; an image in a cell (a formula or a symbol whose
words and units cannot be read); a cell that spans rows or columns; rows of unequal length; a row
without a label; a row that continues the list of the row above; a unit that cannot be read; no
rows; a row that cannot be found, exactly and in order, in the pinned text.

Paths: ``annex IIb table 1 row 8``. Tables are numbered within their annex, counting only tables
with a marked header row (what a reader sees as a table); rows from 1, in order, without the dropped
ones. A row is quoted whole (``verify``): a value alone is too short to be evidence and says nothing
without its row and its column.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from regcite.normalise import IMAGE, normalise, normalise_line
from regcite.parse import Chunk, is_deleted_marker

_NS = "{http://www.w3.org/1999/xhtml}"
_HEADING = re.compile(r"ANNEX ([IVXLC]+[a-z]*)")
_HEADING_CLASSES = frozenset({"title-annex-1", "oj-doc-ti"})
_BLOCKS = frozenset(
    "address blockquote br dd div dl dt h1 h2 h3 h4 h5 h6 hr li ol p table tbody td tfoot th"
    " thead tr ul".split()
)
_HEADER_CLASS = "oj-tbl-hdr"
_BRACKETED = re.compile(r"\[([^\[\]]+)\]")
_VALUE_WITH_UNIT = re.compile(r"[<>≤≥]?\s?[0-9][0-9 ]*(?:[.,][0-9]+)? (\S+)")
# A row whose label opens like a point of a list continues the list of the row above it.
_LIST_LABEL = re.compile(r"(?:\((?:[a-z]{1,4}|[0-9]+)\)|[\u2014\u2013-]) ")
_PATH = re.compile(r"annex ([IVXLC]+[a-z]*)(?: table ([0-9]+)(?: row ([0-9]+))?)?")


class Reason(StrEnum):
    NESTED = "nested: it holds another table"
    NO_HEADER = "no header row marked in the source (a list or a formula laid out as a table)"
    HEADER_ROWS = "a header of more than one row"
    IMAGE = "an image in a cell: a formula or symbol whose words or units cannot be read"
    SPANS = "a cell spans rows or columns"
    RAGGED = "rows of unequal length"
    UNLABELLED = "a row without a label"
    CONTINUES = "a row continues the list of the row above"
    UNITS = "a unit in a header cannot be read"
    EMPTY = "no rows"
    NOT_FOUND = "a row cannot be found, exactly and in order, in the pinned text"


@dataclass(frozen=True)
class Column:
    header: str  # "" when the source prints none (the column of row labels often has none)
    unit: str  # "" when neither the header nor every value states one


@dataclass(frozen=True)
class Row:
    number: int
    label: str
    values: tuple[str, ...]  # one per column, the label's own cell first
    start: int
    end: int


@dataclass(frozen=True)
class Table:
    annex: str
    ordinal: int  # among all the tables of the annex, nested ones included, from 1
    number: int | None  # among the tables with a marked header row, from 1; None without one
    caption: str
    first_line: str  # the source's first row, as text, so that a reader can find it
    source_rows: int
    columns: tuple[Column, ...] = ()
    rows: tuple[Row, ...] = ()
    dropped: int = 0  # rows of amendment markers or repealed rows
    reasons: tuple[Reason, ...] = ()
    details: tuple[str, ...] = ()

    @property
    def kept(self) -> bool:
        return not self.reasons

    @property
    def path(self) -> str:
        return f"annex {self.annex} table {self.number}" if self.number else f"annex {self.annex}"


@dataclass(frozen=True)
class Annex:
    name: str
    title: str
    tables: tuple[Table, ...]


@dataclass(frozen=True)
class Annexes:
    celex: str
    version: str
    xhtml_sha256: str
    annexes: tuple[Annex, ...]
    chunks: tuple[Chunk, ...] = field(default=())

    def tables(self) -> list[Table]:
        return [t for a in self.annexes for t in a.tables]


class AnnexError(ValueError):
    """The source XHTML is not the pinned text, or its annexes do not match it."""


def is_annex_path(path: str) -> bool:
    return path.startswith("annex ")


def row_path(path: str) -> bool:
    """True if ``path`` names a row, the only quotable unit of a table."""
    found = _PATH.fullmatch(path)
    return bool(found and found[3])


def _tag(element: ET.Element) -> str:
    return element.tag.removeprefix(_NS) if isinstance(element.tag, str) else ""


def _text(element: ET.Element) -> str:
    """A cell's words as the normaliser writes them: blocks apart, markers out, images marked."""
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        tag = _tag(node)
        if tag == "img":
            parts.append(f" {IMAGE} ")
        elif tag in _BLOCKS:
            parts.append(" ")
        parts.append(node.text or "")
        for child in node:
            walk(child)
            parts.append(child.tail or "")
        if tag in _BLOCKS:
            parts.append(" ")

    walk(element)
    return normalise_line("".join(parts))


def _classes(element: ET.Element) -> set[str]:
    return {c for e in element.iter() for c in (e.get("class") or "").split()}


def _is_header_cell(cell: ET.Element) -> bool:
    bold = "font-weight:bold" in (cell.get("style") or "").replace(" ", "")
    return bold or _HEADER_CLASS in _classes(cell)


def _is_header_row(row: ET.Element) -> bool:
    cells = _cells(row)
    return bool(cells) and all(_is_header_cell(c) for c in cells)


def _spans(cell: ET.Element) -> bool:
    return any(int(cell.get(a) or "1") > 1 for a in ("colspan", "rowspan"))


def _editorial(texts: list[str]) -> bool:
    """A row of amendment markers (empty once they are dropped) or of a repealed row."""
    return all(not t or is_deleted_marker(t) for t in texts)


def _cells(row: ET.Element) -> list[ET.Element]:
    return [c for c in row if _tag(c) in ("td", "th")]


def _own_rows(table: ET.Element, parents: dict[ET.Element, ET.Element]) -> list[ET.Element]:
    def owner(row: ET.Element) -> ET.Element | None:
        node = parents.get(row)
        while node is not None and _tag(node) != "table":
            node = parents.get(node)
        return node

    return [r for r in table.iter() if _tag(r) == "tr" and owner(r) is table]


def _column_unit(header: str, values: list[str]) -> tuple[str, bool]:
    """The column's unit, and whether its header holds one that cannot be read."""
    if "[" in header or "]" in header:
        found = _BRACKETED.findall(header)
        if len(found) != 1 or header.count("[") != 1 or header.count("]") != 1:
            return "", True
        return found[0].strip(), False
    units = {m[1] if (m := _VALUE_WITH_UNIT.fullmatch(v)) else None for v in values if v}
    if len(units) == 1 and None not in units:
        return str(units.pop()), False
    return "", False


def _line_start(text: str, at: int) -> bool:
    return at == 0 or text[at - 1] == "\n"


def _line_end(text: str, at: int) -> bool:
    return at == len(text) or text[at] == "\n"


def _gap_is_editorial(text: str, start: int, end: int) -> bool:
    return all(not line or is_deleted_marker(line) for line in text[start:end].split("\n"))


def _find_row(text: str, flat: str, cells: list[str], start: int, follows: bool) -> int | None:
    """Where the row's line(s) start: at or after ``start``; right after it (but for repealed
    rows) if ``follows``. Whole lines only."""
    wanted = " ".join(c for c in cells if c)
    at = flat.find(wanted, start)
    while at != -1:
        if _line_start(text, at) and _line_end(text, at + len(wanted)):
            if not follows or _gap_is_editorial(text, start, at):
                return at
            return None
        if follows:
            return None
        at = flat.find(wanted, at + 1)
    return None


def _caption(lines: list[tuple[int, str]], title: str) -> str:
    """The heading lines just above the table (all in capitals), or else the annex's title."""
    above: list[str] = []
    for _, line in reversed(lines):
        if not (line == line.upper() and any(ch.isalpha() for ch in line)):
            break
        above.insert(0, line)
    return " ".join(above) or title


def _lines_between(text: str, start: int, end: int) -> list[tuple[int, str]]:
    found, position = [], start
    for line in text[start:end].split("\n"):
        if line:
            found.append((position, line))
        position += len(line) + 1
    return found


def _walk(root: ET.Element) -> Iterator[tuple[str, ET.Element]]:
    """("annex", heading) and ("table", table) in document order."""
    for element in root.iter():
        tag = _tag(element)
        if tag == "p" and _classes(element) & _HEADING_CLASSES:
            if _HEADING.fullmatch(_text(element)):
                yield "annex", element
        elif tag == "table":
            yield "table", element


def _table(
    element: ET.Element,
    parents: dict[ET.Element, ET.Element],
    annex: str,
    ordinal: int,
    number: int | None,
    caption: str,
) -> tuple[Table, list[str], list[list[str]]]:
    """The table judged on its structure alone; its header texts and body rows, if it has any."""
    rows = _own_rows(element, parents)
    texts = [[_text(c) for c in _cells(r)] for r in rows]
    first = " | ".join(next((t for t in texts if not _editorial(t)), [""]))[:90]
    reasons: list[Reason] = []
    details: list[str] = []

    def exclude(reason: Reason, detail: str = "") -> None:
        if reason not in reasons:
            reasons.append(reason)
            if detail:
                details.append(detail)

    if any(_tag(e) == "table" for e in element.iter() if e is not element):
        exclude(Reason.NESTED)
    marked = [_is_header_row(r) for r in rows]
    if not any(marked) or not marked[0]:
        exclude(Reason.NO_HEADER)
    header_rows = 0
    while header_rows < len(rows) and marked[header_rows]:
        header_rows += 1
    if header_rows > 1:
        exclude(Reason.HEADER_ROWS, f"{header_rows} header rows")
    body: list[list[str]] = []
    dropped = 0
    for n, (row, cells) in enumerate(zip(rows, texts, strict=True), 1):
        if any(IMAGE in t for t in cells):
            exclude(Reason.IMAGE, f"row {n}")
        if n <= header_rows:
            if any(_spans(c) for c in _cells(row)):
                exclude(Reason.SPANS, f"header row {n}")
            continue
        if _editorial(cells):
            dropped += 1
            continue
        if any(_spans(c) for c in _cells(row)):
            exclude(Reason.SPANS, f"row {n}: {' | '.join(cells)[:60]}")
        body.append(cells)
    header = texts[0] if header_rows else []
    if header_rows and any(len(cells) != len(header) for cells in body):
        exclude(Reason.RAGGED)
    for cells in body:
        if not cells or not cells[0]:
            exclude(Reason.UNLABELLED, f"a row of {' | '.join(cells)[:60]!r}")
        elif _LIST_LABEL.match(cells[0]):
            exclude(Reason.CONTINUES, f"a row labelled {cells[0][:60]!r}")
    if not body:
        exclude(Reason.EMPTY)
    table = Table(
        annex,
        ordinal,
        number,
        caption,
        first,
        len(rows),
        dropped=dropped,
        reasons=tuple(reasons),
        details=tuple(details),
    )
    return table, header, body


def parse_annexes(xhtml: str, text: str, celex: str, version: str) -> Annexes:
    """The annexes of the act, their tables, and a chunk per kept row. ``text`` is the pinned text;
    the XHTML must normalise to exactly it."""
    if normalise(xhtml) != text:
        raise AnnexError(f"{celex}: the XHTML does not normalise to the pinned text")
    root = ET.fromstring(xhtml)  # noqa: S314 - a pinned file whose text was verified above
    parents = {child: parent for parent in root.iter() for child in parent}
    flat = text.replace("\n", " ")  # same length, so offsets carry over
    headings = [m for m in re.finditer(r"^ANNEX ([IVXLC]+[a-z]*)$", text, re.MULTILINE)]
    found = list(_walk(root))
    names = [_text(e).removeprefix("ANNEX ") for kind, e in found if kind == "annex"]
    if names != [m[1] for m in headings]:
        raise AnnexError(f"{celex}: the annex headings of the XHTML and the text differ")
    annexes: list[Annex] = []
    chunks: list[Chunk] = []
    current: list[Table] = []
    name, title, index = "", "", -1
    cursor = 0
    ordinal = number = 0

    def close() -> None:
        if name:
            annexes.append(Annex(name, title, tuple(current)))

    for kind, element in found:
        if kind == "annex":
            close()
            index += 1
            heading = headings[index]
            name, current, ordinal, number = heading[1], [], 0, 0
            after = text[heading.end() + 1 :].split("\n", 1)[0]
            title = after if after == after.upper() and any(c.isalpha() for c in after) else ""
            cursor = heading.end()
            continue
        if not name:
            continue  # a table of the articles: theirs to handle
        ordinal += 1
        rows = _own_rows(element, parents)
        marked = bool(rows) and _is_header_row(rows[0])
        if marked:
            number += 1
        limit = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        table, header, body = _table(
            element, parents, name, ordinal, number if marked else None, ""
        )
        if table.kept:
            table = _locate(table, header, body, text, flat, cursor, limit, title)
        if table.kept:
            cursor = table.rows[-1].end
            chunks += _chunks(table, text, celex, version)
        current.append(table)
    close()
    digest = hashlib.sha256(xhtml.encode("utf-8")).hexdigest()
    return Annexes(celex, version, digest, tuple(annexes), tuple(chunks))


def _locate(
    table: Table,
    header: list[str],
    body: list[list[str]],
    text: str,
    flat: str,
    cursor: int,
    limit: int,
    title: str,
) -> Table:
    """The table with its rows found in the pinned text, or excluded because they are not."""
    missing = Table(
        table.annex,
        table.ordinal,
        table.number,
        table.caption,
        table.first_line,
        table.source_rows,
        dropped=table.dropped,
        reasons=(Reason.NOT_FOUND,),
    )
    at = _find_row(text, flat, header, cursor, follows=False)
    if at is None or at >= limit:
        return replace_details(missing, "the header row")
    caption = _caption(_lines_between(text, cursor, at), title)
    position = at + len(" ".join(c for c in header if c))
    rows: list[Row] = []
    for n, cells in enumerate(body, 1):
        start = _find_row(text, flat, cells, position + 1, follows=True)
        if start is None or start >= limit:
            return replace_details(missing, f"row {n}: {' | '.join(cells)[:60]}")
        position = start + len(" ".join(c for c in cells if c))
        rows.append(Row(n, cells[0], tuple(cells), start, position))
    columns = []
    for i, name in enumerate(header):
        unit, unreadable = _column_unit(name, [cells[i] for cells in body])
        if unreadable:
            return Table(
                table.annex,
                table.ordinal,
                table.number,
                caption,
                table.first_line,
                table.source_rows,
                dropped=table.dropped,
                reasons=(Reason.UNITS,),
                details=(name,),
            )
        columns.append(Column(name, unit))
    return Table(
        table.annex,
        table.ordinal,
        table.number,
        caption,
        table.first_line,
        table.source_rows,
        tuple(columns),
        tuple(rows),
        table.dropped,
    )


def replace_details(table: Table, detail: str) -> Table:
    return Table(
        table.annex,
        table.ordinal,
        table.number,
        table.caption,
        table.first_line,
        table.source_rows,
        dropped=table.dropped,
        reasons=table.reasons,
        details=(detail,),
    )


def column_name(column: Column) -> str:
    name = column.header or "(no header)"
    return f"{name} (unit: {column.unit})" if column.unit else name


def describe(table: Table, row: Row) -> str:
    """What a reader of the row alone must know: annex, table, columns, units, row; then each
    value under its column. Every word is the source's but the labels of this description."""
    lines = [
        f"Annex {table.annex}, table {table.number}: {table.caption or '(no caption)'}",
        "Columns: " + " | ".join(column_name(c) for c in table.columns),
        f"Row {row.number} of {len(table.rows)}: {row.label}",
    ]
    for column, value in zip(table.columns[1:], row.values[1:], strict=True):
        lines.append(f"{column.header or '(no header)'}: {value or '(empty)'}")
    return "\n".join(lines)


def _chunks(table: Table, text: str, celex: str, version: str) -> list[Chunk]:
    return [
        Chunk(
            celex,
            version,
            table.path,
            f"{table.path} row {row.number}",
            describe(table, row),
            row.start,
            row.end,
            text[row.start : row.end],
        )
        for row in table.rows
    ]
