"""What an agent may do with the corpus: search it, read a unit, check a quote. Nothing else.

Read-only by construction: no method here writes, sends or runs anything.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from regcite import observe
from regcite.model import ModelError
from regcite.parse import Chunk
from regcite.retriever import LOCAL, Retriever, RetrieverError
from regcite.search import LexicalIndex
from regcite.verify import Citation, ParsedAct, Rejected, Verified, by_celex, unit_of, verify

SNIPPET_CHARS = 240
MAX_HITS = 20


class LibraryError(Exception):
    """The act or unit asked for is not there."""


@dataclass(frozen=True)
class Passage:
    passage_id: str
    act: str
    path: str
    snippet: str
    lexical_rank: int | None
    dense_rank: int | None


@dataclass(frozen=True)
class Unit:
    act: str
    version: str
    path: str
    start: int
    end: int
    text: str
    """Exactly the act's text from ``start`` to ``end``."""


class Library:
    """``load`` opens hybrid search, when first needed; without it, search is lexical."""

    def __init__(
        self,
        acts: Iterable[ParsedAct],
        load: Callable[[list[Chunk]], Retriever] | None = None,
    ) -> None:
        self.acts = by_celex(acts)
        self._chunks = {c.chunk_id: c for act in self.acts.values() for c in act.chunks}
        self._load = load
        self._hybrid: Retriever | None = None
        self._lexical: LexicalIndex | None = None
        self.retrieval = "lexical"
        self.retrieval_reason = "No search was made."

    def _open(self) -> Retriever | None:
        if self._lexical is None:
            self._lexical = LexicalIndex(self._chunks.values())
            self.retrieval_reason = "Lexical search only: hybrid search was not asked for."
        if self._load:
            load, self._load = self._load, None
            try:
                with observe.timed("index_load"):
                    self._hybrid = load(list(self._chunks.values()))
                self.retrieval = "hybrid"
                self.retrieval_reason = (
                    "Lexical and dense rankings were fused."
                    if self._hybrid.name == LOCAL
                    else f"Full-text and dense rankings were fused by {self._hybrid.name}."
                )
            except RetrieverError:
                self._load = load  # so that the next question fails too, not turns lexical
                raise
            except ModelError:
                self.retrieval_reason = (
                    "Lexical search only: the embedding model is missing or not the pinned one"
                    " (run scripts/fetch_model.py)."
                )
            except (ImportError, OSError, ValueError) as error:
                self.retrieval_reason = f"Lexical search only: dense search failed: {error}"
        return self._hybrid

    def _act(self, celex: str) -> ParsedAct:
        if celex not in self.acts:
            raise LibraryError(f"That act is not loaded. Loaded: {', '.join(self.acts)}.")
        return self.acts[celex]

    def search(self, query: str, act: str | None = None, limit: int = 5) -> list[Passage]:
        """Passages by fused rank, or by lexical rank where there is no embedding model."""
        scope = [self._act(act).celex] if act else list(self.acts)
        limit = min(max(limit, 1), MAX_HITS)
        if not query.strip():
            raise LibraryError("The query is empty.")
        hybrid = self._open()
        if hybrid is not None:
            with observe.timed("retrieval"):
                hits = hybrid.search(query, limit, scope)
            observe.fused([(h.chunk_id, h.lexical_rank, h.dense_rank, h.score) for h in hits])
            return [self._passage(h.chunk_id, h.lexical_rank, h.dense_rank) for h in hits]
        if self._lexical is None:  # _open made it
            raise LibraryError("Search is not available.")
        with observe.timed("retrieval"):
            found = self._lexical.search(query, max(1, len(self._chunks)))
            ours = [h for h in found if h.celex in scope][:limit]
        observe.lexical((h.chunk_id, h.score) for h in ours)
        return [self._passage(h.chunk_id, rank, None) for rank, h in enumerate(ours, 1)]

    def _passage(self, chunk_id: str, lexical: int | None, dense: int | None) -> Passage:
        chunk = self._chunks[chunk_id]
        snippet = " ".join(chunk.text.split())[:SNIPPET_CHARS]
        return Passage(chunk_id, chunk.celex, chunk.path, snippet, lexical, dense)

    def read_unit(self, act: str, path: str) -> Unit:
        """The exact text of an article, or of a paragraph or point of one."""
        parsed = self._act(act)
        unit = unit_of(path)
        span = parsed.span(unit) if unit else None
        if unit is None or span is None:
            raise LibraryError(f"{act} has no such unit. Name one like 'article 6(3)(g)'.")
        start, end = span
        return Unit(act, parsed.version, unit, start, end, parsed.text[start:end])

    def citation(self, act: str, path: str, quote: str) -> Citation:
        version = self.acts[act].version if act in self.acts else ""
        return Citation(act, version, path, quote)

    def verify_quote(self, act: str, path: str, quote: str) -> Verified | Rejected:
        with observe.timed("verification"):
            return verify(self.citation(act, path, quote), self.acts)
