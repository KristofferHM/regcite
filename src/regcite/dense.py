"""Dense search: exact cosine similarity between the query's vector and every chunk's.

Every chunk is scanned; the corpus is far too small for an approximate index. Ties break on CELEX,
then on position in the act, as in lexical search.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from regcite.model import Embedder, Vectors
from regcite.parse import Chunk


@dataclass(frozen=True)
class DenseHit:
    chunk_id: str
    score: float


def passage_text(chunk: Chunk) -> str:
    """What is embedded: the printed title is context for every chunk, as in lexical search."""
    return chunk.text if chunk.heading in chunk.text else f"{chunk.heading}\n{chunk.text}"


def index_digest(texts: list[str], embedder: Embedder) -> str:
    """The model and every text it embedded: what the vectors are of. Names the cache file."""
    digest = hashlib.sha256(embedder.identity.encode("utf-8"))
    for text in texts:
        digest.update(hashlib.sha256(text.encode("utf-8")).digest())
    return digest.hexdigest()


def _cached_vectors(
    texts: list[str], embedder: Embedder, folder: Path | None, digest: str
) -> Vectors:
    if folder is None:
        return embedder.passages(texts)
    path = folder / f"{digest}.npy"
    if path.is_file():
        try:
            stored: Vectors = np.load(path, allow_pickle=False)
        except (ValueError, EOFError) as error:
            raise ValueError(f"{path} is damaged; delete it: {error}") from error
        return stored
    vectors = embedder.passages(texts)
    folder.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    with partial.open("wb") as file:
        np.save(file, vectors, allow_pickle=False)
    partial.replace(path)
    return vectors


class DenseIndex:
    """``vectors`` is a folder for computed vectors, outside the repository; None keeps none."""

    def __init__(
        self, chunks: Iterable[Chunk], embedder: Embedder, vectors: Path | None = None
    ) -> None:
        self._chunks = sorted(chunks, key=lambda c: (c.celex, c.start))
        self._embedder = embedder
        texts = [passage_text(c) for c in self._chunks]
        self.digest = index_digest(texts, embedder)
        self._vectors = _cached_vectors(texts, embedder, vectors, self.digest)
        if self._vectors.ndim != 2 or len(self._vectors) != len(texts):
            raise ValueError("there must be one vector for each chunk")
        if not np.isfinite(self._vectors).all():
            raise ValueError("a vector holds a value that is not a number")

    def rows(self) -> tuple[list[Chunk], Vectors]:
        """The chunks in order, and the vector of each: what RC-23 uploads."""
        return self._chunks, self._vectors

    def search(self, query: str, limit: int = 10) -> list[DenseHit]:
        """Every chunk has a similarity, so this gives ``limit`` hits for any words at all."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if not query.strip() or not self._chunks:
            return []
        scores = self._vectors @ self._embedder.query(query.strip())[0]
        order = np.argsort(-scores, kind="stable")[:limit]
        return [DenseHit(self._chunks[i].chunk_id, float(scores[i])) for i in order]
