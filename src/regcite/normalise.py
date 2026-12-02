"""Deterministic Publications Office XHTML -> readable text.

Any change here changes the pinned digests, so bump NORMALISER_VERSION with it.

Choices that alter the source, on purpose:
- editorial amendment markers of consolidated texts are dropped, because they
  interrupt sentences and are not law;
- images (mostly formulas) become ``[image]`` so that the gap stays visible.
"""

import re
import unicodedata
from html.parser import HTMLParser

NORMALISER_VERSION = 1

IMAGE = "[image]"

_SKIP = {"head", "script", "style"}
_VOID = {"br", "col", "hr", "img", "input", "link", "meta"}
_BLOCK = {"div", "hr", "li", "ol", "p", "table", "tbody", "td", "th", "thead", "tr", "ul"}
# A label in one of these continues on the same line as the text that follows it.
_LABEL_CLASSES = {"grid-list-column-1", "no-parag"}
_MARKER = re.compile("[►▼][A-Z]+[0-9]*|◄")


def normalise_line(text: str) -> str:
    """The one text rule, for corpus lines and quotes: drop markers, collapse whitespace, NFC."""
    return unicodedata.normalize("NFC", " ".join(_MARKER.sub(" ", text).split()))


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._buffer: list[str] = []
        self._stack: list[tuple[str, frozenset[str]]] = []
        self._join_next = False
        self._row_starts = [0]

    def _break(self) -> None:
        if self._join_next:
            return
        line = normalise_line("".join(self._buffer))
        if line:
            self.lines.append(line)
        self._buffer.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self._buffer.append(" ")
            return
        if tag == "img":
            self.handle_data(f" {IMAGE} ")
            return
        classes = frozenset((dict(attrs).get("class") or "").split())
        if tag in _BLOCK:
            if tag == "tr":
                self._join_next = False
            self._break()
            if tag == "tr":
                self._row_starts.append(len(self.lines))
            elif tag in {"td", "th"} and len(self.lines) > self._row_starts[-1]:
                # A further cell continues the row's line; OJ lists are such tables.
                self._buffer = [self.lines.pop(), " "]
                self._join_next = True
        if tag not in _VOID:
            self._stack.append((tag, classes))

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or not any(open_tag == tag for open_tag, _ in self._stack):
            return
        while True:
            open_tag, classes = self._stack.pop()
            if open_tag == tag:
                break
        if classes & _LABEL_CLASSES:
            self._buffer.append(" ")
            self._join_next = True
            return
        if tag in _BLOCK:
            if tag == "tr":
                self._join_next = False
            self._break()
            if tag == "tr":
                self._row_starts.pop()

    def handle_data(self, data: str) -> None:
        if any(tag in _SKIP for tag, _ in self._stack):
            return
        if data.strip():
            self._join_next = False
        self._buffer.append(data)

    def close(self) -> None:
        super().close()
        self._join_next = False
        self._break()


def normalise(html: str) -> str:
    """Return LF-terminated NFC text: one block per line, whitespace collapsed."""
    extractor = _Extractor()
    extractor.feed(html)
    extractor.close()
    return "\n".join(extractor.lines) + "\n"
