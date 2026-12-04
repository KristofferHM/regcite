"""What the answer path saw, for a trace: stage times, ranks and scores, verifier results.

The answer path reports here as it goes; nothing is recomputed afterwards. Outside ``observing``
every call is a no-op, so ``regcite ask``, the evaluation and the agent behave as before. A probe
is held in a context variable, so concurrent requests, each in its own thread, do not mix.
No text of the question is ever recorded here.
"""

import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

STAGES = ("index_load", "retrieval", "rerank", "verification")


@dataclass
class Ranked:
    """One chunk as a ranking saw it. ``kind`` says what ``score`` is: "bm25" or "rrf"."""

    lexical_rank: int | None
    dense_rank: int | None
    score: float
    kind: str


@dataclass(frozen=True)
class Checked:
    """One quote the verifier checked. Its words are left out: the act's are in the answer, and a
    model's rejected ones are never shown."""

    celex: str
    path: str
    verified: bool
    start: int | None = None
    end: int | None = None
    reason: str = ""


@dataclass
class Probe:
    milliseconds: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STAGES, 0.0))
    ranks: dict[str, Ranked] = field(default_factory=dict)
    fused_before_rerank: dict[str, int] = field(default_factory=dict)  # chunk id -> fused rank
    checked: list[Checked] = field(default_factory=list)


_probe: ContextVar[Probe | None] = ContextVar("regcite_probe", default=None)


@contextmanager
def observing() -> Iterator[Probe]:
    probe = Probe()
    token = _probe.set(probe)
    try:
        yield probe
    finally:
        _probe.reset(token)


def current() -> Probe | None:
    return _probe.get()


@contextmanager
def timed(stage: str) -> Iterator[None]:
    """Add the time spent inside to ``stage`` of the current probe, if there is one."""
    probe = _probe.get()
    if probe is None:
        yield
        return
    started = time.perf_counter()
    try:
        yield
    finally:
        spent = (time.perf_counter() - started) * 1000
        probe.milliseconds[stage] = probe.milliseconds.get(stage, 0.0) + spent


def lexical(ids_scores: Iterable[tuple[str, float]]) -> None:
    """A lexical ranking, best first. A chunk already ranked by fused search keeps that."""
    if (probe := _probe.get()) is None:
        return
    for rank, (chunk_id, score) in enumerate(ids_scores, 1):
        probe.ranks.setdefault(chunk_id, Ranked(rank, None, score, "bm25"))


def fused(hits: Sequence[tuple[str, int | None, int | None, float]]) -> None:
    """A fused ranking: id, lexical rank, dense rank, RRF score."""
    if (probe := _probe.get()) is None:
        return
    for chunk_id, lexical_rank, dense_rank, score in hits:
        probe.ranks[chunk_id] = Ranked(lexical_rank, dense_rank, score, "rrf")


def reranked(before: Sequence[str]) -> None:
    """The fused order the reranker was given."""
    if (probe := _probe.get()) is None:
        return
    for rank, chunk_id in enumerate(before, 1):
        probe.fused_before_rerank.setdefault(chunk_id, rank)


def checked(result: Checked) -> None:
    if (probe := _probe.get()) is not None:
        probe.checked.append(result)
