"""One JSON trace per request (RC-20): returned with the response, kept in a bounded ring in memory,
and written as one line to the log.

No text of the question is in it unless the server was started with ``--log-questions``: a
keyed hash and the length are enough to tell two requests for the same question apart. The key is
drawn when the process starts, so a hash cannot be reversed by hashing guesses elsewhere, and does
not correlate across restarts. Nothing of the request's headers, cookies or client is in it either.

The ring is memory: it is lost on restart and holds the last ``RING_SIZE`` requests of this
process only. It is a debugging aid, not an audit log.
"""

import hashlib
import hmac
import json
import secrets
import threading
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, TextIO

from regcite.answer import Answer
from regcite.observe import Probe
from regcite.page import Service
from regcite.retriever import LOCAL

TRACE_VERSION = 1
RING_SIZE = 100
_KEY = secrets.token_bytes(32)


def question_hash(question: str, key: bytes = _KEY) -> str:
    return "hmac-sha256:" + hmac.new(key, question.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class AgentRun:
    """What the agent did, as its response states it. Its queries are not here: they are the
    model's words, often the question's."""

    turns: int
    tool_calls: tuple[Mapping[str, Any], ...]
    bounds: tuple[str, ...]
    note: str


def retrieval_of(answer: Answer) -> str:
    if answer.reranked.startswith("on"):
        return "reranked"
    return answer.retrieval


def retriever_of(answer: Answer, service: Service) -> str:
    """Which retriever ranked this request's passages. A question settled by lookup, definition or
    scope rules is served by the lexical index in memory, whichever retriever is selected."""
    if answer.retrieval == "hybrid" and service.index is not None:
        return service.index.name
    return LOCAL


def _chunks(answer: Answer, probe: Probe, service: Service) -> list[dict[str, Any]]:
    rows = []
    for rank, chunk_id in enumerate(answer.search.considered, 1):
        chunk = service.chunks.get(chunk_id)
        seen = probe.ranks.get(chunk_id)
        rows.append(
            {
                "id": chunk_id,
                "act": chunk.celex if chunk else None,
                "path": chunk.path if chunk else None,
                "rank": rank,
                "lexical_rank": seen.lexical_rank if seen else None,
                "dense_rank": seen.dense_rank if seen else None,
                "score": round(seen.score, 6) if seen else None,
                "score_kind": seen.kind if seen else None,
                "fused_rank_before_rerank": probe.fused_before_rerank.get(chunk_id),
            }
        )
    return rows


def _quotes(probe: Probe) -> list[dict[str, Any]]:
    return [
        {
            "status": "verified" if c.verified else "rejected",
            "act": c.celex,
            "path": c.path,
            "start": c.start,
            "end": c.end,
            "reason": c.reason or None,
        }
        for c in probe.checked
    ]


def build(
    *,
    request_id: str,
    started: datetime,
    question: str,
    mode: str,
    answer: Answer,
    probe: Probe,
    total_ms: float,
    service: Service,
    log_questions: bool,
    agent: AgentRun | None = None,
    generated: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The trace of one answered request. Every stage is measured where it happened; only
    ``extraction`` (extractive) and ``model`` (agent) are what is left of the total."""
    ms = probe.milliseconds
    measured = sum(ms.values())
    rest = round(max(0.0, total_ms - measured), 3)
    timings: dict[str, float | None] = {
        "index_load": round(ms["index_load"], 3),
        "retrieval": round(ms["retrieval"], 3),
        "rerank": round(ms["rerank"], 3) if answer.reranked.startswith("on") else None,
        "extraction": rest if agent is None else None,
        "verification": round(ms["verification"], 3),
        "model": rest if agent is not None else None,
        "total": round(total_ms, 3),
    }
    if generated is not None:  # the model's time is measured where it was spent
        model_ms = float(generated.get("model_ms") or 0.0)
        timings["model"] = round(model_ms, 3)
        timings["extraction"] = round(max(0.0, rest - model_ms), 3)
    quotes = _quotes(probe)
    trace: dict[str, Any] = {
        "trace_version": TRACE_VERSION,
        "request_id": request_id,
        "timestamp": started.astimezone(UTC).isoformat(timespec="milliseconds"),
        "question_hash": question_hash(question),
        "question_length": len(question),
        "question_logged": log_questions,
        "mode": mode,
        "retrieval": retrieval_of(answer),
        "retriever": retriever_of(answer, service),
        "timings_ms": timings,
        "chunks": _chunks(answer, probe, service),
        "quotes": quotes,
        "verifier": {
            "checked": len(quotes),
            "verified": sum(q["status"] == "verified" for q in quotes),
            "rejected": sum(q["status"] == "rejected" for q in quotes),
            "claims_shown": len(answer.claims),
        },
        "status": answer.status.value,
        "refusal_reason": answer.refusal.reason.value if answer.refusal else None,
        "provider": answer.provider,
        "language_model_used": answer.language_model_used,
        "model_turns": agent.turns if agent else None,
        "tool_calls": list(agent.tool_calls) if agent else None,
        "bounds": list(agent.bounds) if agent else None,
    }
    if generated is not None:  # the model's words are never in a trace; its counts are
        trace["generation"] = {k: v for k, v in generated.items() if k != "sentences"}
    if log_questions:
        trace["question"] = question
    return trace


class ToolCall(Protocol):
    @property
    def tool(self) -> str: ...
    @property
    def arguments(self) -> Mapping[str, str | int]: ...
    @property
    def outcome(self) -> str: ...


def tool_calls(uses: Iterable[ToolCall], log_questions: bool) -> tuple[dict[str, Any], ...]:
    """The agent's tool calls without the model's query text, unless questions are logged."""
    calls = []
    for use in uses:
        shown = {k: v for k, v in use.arguments.items() if k != "query"}
        if isinstance(query := use.arguments.get("query"), str):
            shown["query_length"] = len(query)
            if log_questions:
                shown["query"] = query
        calls.append({"tool": use.tool, "arguments": shown, "outcome": use.outcome})
    return tuple(calls)


class Traces:
    """The last ``size`` traces, by request id, and the log they are written to."""

    def __init__(
        self, size: int = RING_SIZE, stream: TextIO | None = None, path: Path | None = None
    ) -> None:
        if size < 1:
            raise ValueError("the ring must hold at least one trace")
        self.size = size
        self._ring: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._stream = stream
        self._path = path

    def add(self, trace: dict[str, Any]) -> None:
        line = json.dumps(trace, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._ring[trace["request_id"]] = trace
            while len(self._ring) > self.size:
                self._ring.popitem(last=False)
            if self._stream is not None:
                self._stream.write(line + "\n")
                self._stream.flush()
            if self._path is not None:
                with self._path.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(line + "\n")

    def get(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._ring.get(request_id)

    def __len__(self) -> int:
        with self._lock:
            return len(self._ring)

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._ring)
