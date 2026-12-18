"""Hybrid search: the lexical and the dense ranking, fused by reciprocal rank fusion (RRF).

    fused score of a chunk = sum, over the rankings that found it, of 1 / (RRF_K + rank)

Ranks start at 1. A chunk that one ranking did not find gets nothing from it. Ties break on CELEX,
then on position in the act.

An article reference is an address, not a topic: it is looked up, never guessed at. The dense
ranking is not asked, so a missing article still gives nothing.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from regcite.dense import DenseIndex
from regcite.model import Embedder, OnnxEmbedder, cache_dir, model_dir
from regcite.parse import Chunk
from regcite.profiles import DEFAULT, PROFILES, Profile
from regcite.search import LexicalIndex

# The constant of the paper that introduced RRF (Cormack, Clarke and Buettcher, SIGIR 2009). It
# damps the top ranks: at 60, first place is worth 1/61 and tenth 1/70. Not tuned here.
RRF_K = 60
# How far down each ranking is read. Dense search ranks every chunk, so there must be an end. It
# is the same for every ``limit``, so that asking for fewer hits never reorders them.
DEPTH = 100


@dataclass(frozen=True)
class HybridHit:
    chunk_id: str
    celex: str
    version: str
    article: str
    path: str
    score: float
    lexical_rank: int | None  # None: not among the first DEPTH of that ranking
    dense_rank: int | None


def rrf(rankings: Iterable[Sequence[str]], k: int = RRF_K) -> dict[str, float]:
    """The fused score of every id in any ranking."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        if len(set(ranking)) != len(ranking):
            raise ValueError("a ranking holds an id twice")
        for rank, name in enumerate(ranking, 1):
            scores[name] = scores.get(name, 0.0) + 1 / (k + rank)
    return scores


def _ranks(ranking: Sequence[str]) -> Mapping[str, int]:
    return {name: rank for rank, name in enumerate(ranking, 1)}


class HybridIndex:
    """The reference ``retriever.Retriever``: in memory, offline."""

    name = "local"

    def __init__(
        self, chunks: Iterable[Chunk], embedder: Embedder, vectors: Path | None = None
    ) -> None:
        self._chunks = {c.chunk_id: c for c in chunks}
        self._lexical = LexicalIndex(self._chunks.values())
        self._dense = DenseIndex(self._chunks.values(), embedder, vectors)
        self.embedder = embedder.identity  # which model made the vectors, for /healthz
        self.digest = self._dense.digest  # what the vectors are of, for /healthz

    def search(
        self, query: str, limit: int = 10, acts: Collection[str] | None = None
    ) -> list[HybridHit]:
        """Ranked hits, from ``acts`` (CELEX numbers) only if given: each ranking is then of those
        acts alone, so that an act not asked about never uses up the depth."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        address = self._lexical.is_reference(query)
        depth = max(limit, DEPTH) if address else DEPTH
        everything = max(1, len(self._chunks))
        found = [hit.chunk_id for hit in self._lexical.search(query, everything)]
        near = [] if address else [h.chunk_id for h in self._dense.search(query, everything)]

        def cut(ranking: list[str]) -> list[str]:
            return [n for n in ranking if acts is None or self._chunks[n].celex in acts][:depth]

        lexical, dense = cut(found), cut(near)
        lexical_ranks, dense_ranks = _ranks(lexical), _ranks(dense)

        def order(item: tuple[str, float]) -> tuple[float, str, int]:
            chunk = self._chunks[item[0]]
            return -item[1], chunk.celex, chunk.start

        hits = []
        for name, score in sorted(rrf([lexical, dense]).items(), key=order)[:limit]:
            c = self._chunks[name]
            hits.append(
                HybridHit(
                    name,
                    c.celex,
                    c.version,
                    c.article,
                    c.path,
                    score,
                    lexical_ranks.get(name),
                    dense_ranks.get(name),
                )
            )
        return hits


def load_hybrid(
    chunks: Iterable[Chunk], cache: Path | None = None, profile: Profile | None = None
) -> HybridIndex:
    """Hybrid search with the pinned model. The first use embeds every chunk and keeps the vectors
    in the profile's own folder of the cache. Offline."""
    cache = cache or cache_dir()
    chosen = profile or PROFILES[DEFAULT]
    return HybridIndex(chunks, OnnxEmbedder(model_dir(cache)), chosen.vectors(cache))
