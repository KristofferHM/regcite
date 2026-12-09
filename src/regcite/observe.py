"""What the answer path saw, for a trace: stage times, ranks and scores, verifier results.

The answer path reports here as it goes; nothing is recomputed afterwards. Outside ``observing``
every call is a no-op, so ``regcite ask``, the evaluation and the agent behave as before. A probe
is held in a context variable, so concurrent requests, each in its own thread, do not mix.
No text of the question is ever recorded here.

``Metrics`` sums the traces of the requests a server answered, for ``GET /metrics``: counts, the
median and p95 of each stage, the refusal and verification rates, and tokens and an estimated cost
per question where a model was used. It holds numbers only, of the last ``WINDOW`` requests; it is
lost on restart, like the ring of traces. A cost is estimated only from prices the operator sets.
"""

import math
import os
import threading
import time
from collections import Counter, deque
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

STAGES = ("index_load", "retrieval", "rerank", "verification")
# The stages of a trace's timings_ms, in the order a request passes them.
TIMINGS = ("index_load", "retrieval", "rerank", "extraction", "model", "verification", "total")
WINDOW = 1000
PRICE_INPUT, PRICE_OUTPUT = "REGCITE_PRICE_INPUT_PER_MTOK", "REGCITE_PRICE_OUTPUT_PER_MTOK"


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


@dataclass(frozen=True)
class Prices:
    """US dollars per million tokens, as the deployment's owner states them. No price is assumed."""

    input_per_mtok: float
    output_per_mtok: float


def prices_from(environment: Mapping[str, str] = os.environ) -> Prices | None:
    """Both prices, or None if neither is set. Raises ValueError for one alone or a bad number."""
    given = {name: environment.get(name, "").strip() for name in (PRICE_INPUT, PRICE_OUTPUT)}
    if not any(given.values()):
        return None
    if not all(given.values()):
        missing = [name for name, value in given.items() if not value]
        raise ValueError(f"set both prices or neither; missing: {', '.join(missing)}")
    try:
        values = [float(given[PRICE_INPUT]), float(given[PRICE_OUTPUT])]
    except ValueError:
        raise ValueError(f"{PRICE_INPUT} and {PRICE_OUTPUT} must be numbers") from None
    if not all(math.isfinite(v) and v >= 0 for v in values):
        raise ValueError(f"{PRICE_INPUT} and {PRICE_OUTPUT} must be zero or more")
    return Prices(values[0], values[1])


def percentile(values: Sequence[float], share: float) -> float | None:
    """Nearest rank: the smallest value at or above ``share`` of them; None for none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


@dataclass(frozen=True)
class Seen:
    """What ``Metrics`` keeps of one request: numbers and labels, never words."""

    mode: str
    status: str
    refusal_reason: str | None
    timings: Mapping[str, float]
    checked: int
    verified: int
    model_asked: bool
    prompt_tokens: int
    completion_tokens: int
    sentences_proposed: int = 0
    sentences_dropped: int = 0


def seen_of(trace: Mapping[str, Any]) -> Seen:
    timings = trace.get("timings_ms") or {}
    verifier = trace.get("verifier") or {}
    generation = trace.get("generation") or {}
    kept = {k: float(v) for k, v in timings.items() if k in TIMINGS and v is not None}
    if generation and not generation.get("model_asked"):
        kept.pop("model", None)  # refused before the model: no model time to count, not zero
    return Seen(
        str(trace.get("mode")),
        str(trace.get("status")),
        trace.get("refusal_reason"),
        kept,
        int(verifier.get("checked") or 0),
        int(verifier.get("verified") or 0),
        bool(generation.get("model_asked")),
        int(generation.get("prompt_tokens") or 0),
        int(generation.get("completion_tokens") or 0),
        int(generation.get("sentences_proposed") or 0),
        int(generation.get("sentences_dropped") or 0),
    )


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 6) if whole else None


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


class Metrics:
    """Thread-safe sums over the last ``window`` requests, and a count of every request."""

    def __init__(self, window: int = WINDOW, prices: Prices | None = None) -> None:
        if window < 1:
            raise ValueError("the window must hold at least one request")
        self._seen: deque[Seen] = deque(maxlen=window)
        self._total = 0
        self._lock = threading.Lock()
        self.prices = prices
        self.since = datetime.now(UTC).isoformat(timespec="seconds")

    def record(self, trace: Mapping[str, Any]) -> None:
        seen = seen_of(trace)
        with self._lock:
            self._seen.append(seen)
            self._total += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            seen, total = list(self._seen), self._total
        refused = [s for s in seen if s.status == "refused"]
        checked = sum(s.checked for s in seen)
        verified = sum(s.verified for s in seen)
        stages: dict[str, dict[str, float | int | None]] = {}
        for stage in TIMINGS:
            values = [s.timings[stage] for s in seen if stage in s.timings]
            if values:
                stages[stage] = {
                    "count": len(values),
                    "p50": _rounded(percentile(values, 0.5)),
                    "p95": _rounded(percentile(values, 0.95)),
                }
        reasons = Counter(str(s.refusal_reason) for s in refused)
        return {
            "since": self.since,
            "requests_total": total,
            "window": {"held": len(seen), "bound": self._seen.maxlen},
            "by_mode": dict(sorted(Counter(s.mode for s in seen).items())),
            "by_status": dict(sorted(Counter(s.status for s in seen).items())),
            "refusal_rate": _rate(len(refused), len(seen)),
            "refusal_reasons": dict(sorted(reasons.items())),
            "verification": {
                "checked": checked,
                "verified": verified,
                "rate": _rate(verified, checked),
            },
            "stages_ms": stages,
            "model": self._model([s for s in seen if s.model_asked]),
        }

    def _model(self, asked: list[Seen]) -> dict[str, Any]:
        n = len(asked)
        prompt = sum(s.prompt_tokens for s in asked) / n if n else None
        completion = sum(s.completion_tokens for s in asked) / n if n else None
        cost: float | None = None
        if self.prices is None:
            basis = f"no price configured: set {PRICE_INPUT} and {PRICE_OUTPUT} (USD)"
        else:
            basis = (
                f"USD {self.prices.input_per_mtok:g} in and {self.prices.output_per_mtok:g} out"
                " per million tokens, as configured"
            )
            if prompt is not None and completion is not None:
                spent = (
                    prompt * self.prices.input_per_mtok + completion * self.prices.output_per_mtok
                )
                cost = round(spent / 1_000_000, 6)
        proposed = sum(s.sentences_proposed for s in asked)
        dropped = sum(s.sentences_dropped for s in asked)
        return {
            "questions": n,
            # A sentence its own verified quotes do not hold is dropped, never shown: counted
            # here so that the dropping is seen, not only done.
            "sentences_proposed": proposed,
            "sentences_dropped": dropped,
            "sentences_dropped_rate": _rate(dropped, proposed),
            "prompt_tokens_per_question": None if prompt is None else round(prompt, 1),
            "completion_tokens_per_question": None if completion is None else round(completion, 1),
            "estimated_cost_per_question_usd": cost,
            "price_basis": basis,
        }
