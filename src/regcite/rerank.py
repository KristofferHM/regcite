"""Reranking (RC-05): a cross-encoder reads the question beside each of the first fused
candidates and orders them again. It sits between fusion and the answerer and changes nothing but
the order of what the answerer considers.

The model is ``Xenova/ms-marco-MiniLM-L-6-v2``, the ONNX export of the cross-encoder ADR 0003
names, run by fastembed on CPU (no torch). Like the embedding model it is named by commit, checked
by SHA-256 at download and at every load, and never downloaded on the answer path:
``uv run python scripts/fetch_model.py --reranker`` fetches it once, outside the repository.

Decided before it was measured: the first ``CANDIDATES`` of the fused ranking are reranked, so a
passage from below the ``MAX_CONSIDERED`` the answerer reads can be brought into them; the rest
keep their fused order below. Ties keep the fused order. Each passage is scored alone (batch of
one), so its score never depends on what else was in its batch.

Whether it is on by default is the measurement's decision, recorded in ``DEFAULT`` and in
docs/EVALUATION.md, not a preference.
"""

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from regcite.model import ModelError, check_model

RERANKER_ID = "Xenova/ms-marco-MiniLM-L-6-v2"
RERANKER_REVISION = "a09144355adeed5f58c8ed011d209bf8ee5a1fec"
RERANKER_FILES = {
    "config.json": "d827779a72d27ae68cf878a6fc2e954542663fe21ca515d9f4783fc96be2d37e",
    "onnx/model.onnx": "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870",
    "special_tokens_map.json": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53",
}
FETCH = "uv run python scripts/fetch_model.py --reranker"
# How many fused candidates are read again. More than the answerer considers (20), so that the
# reranker can bring a passage in, not only reorder; fixed before the first measurement.
CANDIDATES = 50
# Off, as measured on 2026-12-04 (docs/EVALUATION.md, "Reranking"): on the golden set both primary
# metrics fell (mrv-09 went from PASS to FAIL) and the answer took about fifteen times as long.
DEFAULT = False

log = logging.getLogger(__name__)


class Reranker(Protocol):
    @property
    def identity(self) -> str:
        """The model and its revision, as the answer states it."""

    def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        """One score per text, higher is more relevant; the same input gives the same scores."""


def reranker_dir(cache: Path) -> Path:
    return cache / "models" / RERANKER_ID.replace("/", "--") / RERANKER_REVISION


class OnnxReranker:
    """A pinned cross-encoder on CPU, from files that are already there: the reranker unless
    another model's pins are given (E10c scores the auditor's pairs with a second one)."""

    def __init__(
        self,
        folder: Path,
        model: str = RERANKER_ID,
        revision: str = RERANKER_REVISION,
        files: Mapping[str, str] = RERANKER_FILES,
    ) -> None:
        if problems := check_model(folder, files):
            raise ModelError("; ".join(problems))
        # Imported here so that nothing else pays for it.
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._name = f"{model}@{revision[:12]}"
        self._model = TextCrossEncoder(
            model,
            specific_model_path=str(folder),
            local_files_only=True,
            providers=["CPUExecutionProvider"],
        )

    @property
    def identity(self) -> str:
        return self._name

    def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, list(texts), batch_size=1)]


@dataclass(frozen=True)
class Reranking:
    """What one reranking did: ``order`` lists the fused rank (from 1) of each candidate, in the
    new order. No question text."""

    candidates: int
    order: tuple[int, ...]
    milliseconds: float


def rerank(
    query: str,
    ranking: Sequence[str],
    text: Callable[[str], str],
    reranker: Reranker,
    candidates: int = CANDIDATES,
) -> tuple[list[str], Reranking]:
    """``ranking`` (ids, fused order) with its first ``candidates`` ordered by the reranker's
    score, ties in fused order; the rest unchanged below them. Logs the order and the time."""
    head, tail = list(ranking[:candidates]), list(ranking[candidates:])
    started = time.perf_counter()
    scores = reranker.scores(query, [text(name) for name in head]) if head else []
    milliseconds = (time.perf_counter() - started) * 1000
    if len(scores) != len(head):
        raise ValueError("the reranker must give one score per candidate")
    order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
    record = Reranking(len(head), tuple(i + 1 for i in order), round(milliseconds, 1))
    log.info(
        "reranked %d candidates in, %d out, %.1f ms; fused ranks in the new order: %s",
        record.candidates,
        len(order),
        record.milliseconds,
        " ".join(map(str, record.order)),
    )
    return [head[i] for i in order] + tail, record


def load_reranker(cache: Path) -> OnnxReranker:
    return OnnxReranker(reranker_dir(cache))
