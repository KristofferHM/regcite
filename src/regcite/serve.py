"""The web server: an HTTP API and a page that is only a client of it, in one process.

    POST /ask              {"question": "...", "mode": "extractive" | "agent" | "generated",
                            "translate": false}
                           -> answer and trace; with "translate": true (on a server started with
                           --translate-question) the question is translated into English first,
                           and the translation is in the response and on the page
    GET  /healthz          the build's commit, the profile, its index, acts, passage count and
                           digests; 503 without
    GET  /                 the page, rendered here: a form and the answer, no JavaScript
    GET  /trace/{id}       the trace of a recent request, from a bounded ring in memory
    GET  /metrics          counts, stage times, refusal and verification rates, tokens; JSON

The index is loaded before the port is opened, so a server that answers has one. Every response
carries a policy that lets the browser run no script and send nothing elsewhere.

A request that calls a language model (mode agent or generated, or translate) is guarded: with
REGCITE_API_KEY set it needs that key (401 without), and each client may make at most
REGCITE_RATE_LIMIT of them in REGCITE_RATE_WINDOW_SECONDS (429 beyond). Extractive requests use no
model and are never guarded.
"""

import hmac
import math
import os
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from regcite import observe, trace
from regcite.answer import Answer
from regcite.page import (
    MAX_QUESTION,
    Service,
    claim_lines,
    considered_lines,
    model_line,
    retrieval_line,
    search_lines,
)
from regcite.retriever import RetrieverError

if TYPE_CHECKING:
    from regcite.library import Library
    from regcite.llm_providers import Generator
    from regcite.providers import Provider
    from regcite.translate import Translator

# No script runs, nothing loads from or posts to another origin, and the page cannot be framed.
POLICY = (
    "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none';"
    " base-uri 'none'"
)
HEADERS = {
    "Content-Security-Policy": POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
FOLDER = Path(__file__).with_name("templates")
_SHA = re.compile(r"[0-9a-f]{40}")


def build_commit() -> str:
    """The commit the image was built from: REGCITE_COMMIT, set at build time by the deploy
    workflow (the image holds no .git). Anything but a full sha reads "unknown"."""
    value = os.environ.get("REGCITE_COMMIT", "")
    return value if _SHA.fullmatch(value) else "unknown"


MODES = ("extractive", "agent", "generated")

RATE_LIMIT = "REGCITE_RATE_LIMIT"
RATE_WINDOW = "REGCITE_RATE_WINDOW_SECONDS"
API_KEY = "REGCITE_API_KEY"
DEFAULT_RATE_LIMIT = 10
DEFAULT_RATE_WINDOW = 3600
MAX_CLIENTS = 10_000  # clients tracked at once; the memory the limit can take is bounded by it
_CLIENT_CHARS = 64  # a client key longer than an IPv6 address is cut, not stored whole
FORM_KEY = "key"  # the page's field for the API key


def calls_a_model(mode: str, translate: bool) -> bool:
    """Whether a request spends model tokens: every mode but extractive, and any translation."""
    return mode != "extractive" or translate


class RateLimit:
    """A sliding window per client: at most ``limit`` admitted requests in any ``window`` seconds.

    Memory is bounded: a client's expired times are dropped when it is next seen, a client with
    none left is forgotten, and at most ``max_clients`` are tracked. When that many hold live
    times, a new client is refused until one expires, rather than an old one forgotten (which
    would hand its quota back)."""

    def __init__(
        self,
        limit: int,
        window: float,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = MAX_CLIENTS,
    ) -> None:
        if limit < 1 or not (math.isfinite(window) and window > 0) or max_clients < 1:
            raise ValueError("a rate limit needs a limit, a window and a client cap above zero")
        self.limit = limit
        self.window = window
        self._clock = clock
        self._max_clients = max_clients
        self._seen: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)

    def _expire(self, client: str, now: float) -> deque[float] | None:
        times = self._seen.get(client)
        if times is None:
            return None
        while times and times[0] <= now - self.window:
            times.popleft()
        if not times:
            del self._seen[client]
            return None
        return times

    def admit(self, client: str) -> float | None:
        """None if the request is admitted (and counted); else the seconds until it would be."""
        with self._lock:
            now = self._clock()
            times = self._expire(client, now)
            if times is None:
                if len(self._seen) >= self._max_clients:
                    for other in list(self._seen):
                        self._expire(other, now)
                if len(self._seen) >= self._max_clients:
                    soonest = min(t[0] for t in self._seen.values())
                    return max(soonest + self.window - now, 0.0)
                fresh: deque[float] = deque()
                self._seen[client] = times = fresh
            if len(times) >= self.limit:
                return max(times[0] + self.window - now, 0.0)
            times.append(now)
            return None


@dataclass(frozen=True)
class Guard:
    """What guards the model-calling requests, as read from the environment. ``key`` is never
    shown: not in its repr, not in /healthz, not in any message."""

    limit: int = DEFAULT_RATE_LIMIT  # 0: no rate limit
    window: int = DEFAULT_RATE_WINDOW
    key: str | None = field(default=None, repr=False)

    def rate_limit(self, clock: Callable[[], float] = time.monotonic) -> RateLimit | None:
        return RateLimit(self.limit, self.window, clock) if self.limit else None


def guard_from(environment: Mapping[str, str] = os.environ) -> Guard:
    """The guard the environment asks for; the defaults for what it leaves unset. Raises
    ValueError, naming the variable but never the key's value, for a value that is not usable."""
    values: dict[str, int] = {}
    for name, default, least in (
        (RATE_LIMIT, DEFAULT_RATE_LIMIT, 0),
        (RATE_WINDOW, DEFAULT_RATE_WINDOW, 1),
    ):
        text = environment.get(name, "").strip()
        if not text:
            values[name] = default
            continue
        try:
            values[name] = int(text)
        except ValueError:
            raise ValueError(f"{name} must be a whole number, not {text!r}") from None
        if values[name] < least:
            raise ValueError(f"{name} must be {least} or more, not {values[name]}")
    key = environment.get(API_KEY, "")
    if key != key.strip():
        raise ValueError(f"{API_KEY} must not begin or end with white space")
    if key and not key.isascii():
        raise ValueError(f"{API_KEY} must be ASCII, as an HTTP header is")
    return Guard(values[RATE_LIMIT], values[RATE_WINDOW], key or None)


def client_of(request: Request) -> str:
    """The client a request is counted against: the first X-Forwarded-For hop when there is one
    (Azure Container Apps answers behind a proxy), else the socket's peer. Used for nothing else.
    The first hop is whatever the client sent, so a client that rewrites it is counted afresh; the
    cap on tracked clients bounds what that buys."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",", 1)[0].strip()
    if first:
        return first[:_CLIENT_CHARS]
    return request.client.host if request.client else "unknown"


def bearer(request: Request) -> str | None:
    """The token of an ``Authorization: Bearer <token>`` header, or None."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def key_matches(given: str | None, key: str) -> bool:
    """A constant-time comparison; a missing key never matches."""
    if given is None:
        return False
    return hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8"))


class Refused(Exception):
    """A model-calling request the guard turns away: 401 without the key, 429 over the limit."""

    def __init__(self, status: int, detail: str, headers: dict[str, str]) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.headers = headers


@dataclass
class Options:
    """How the server was started. ``agent`` makes a fresh provider for each agent request, or is
    None when agent mode is off. ``generator`` is the language model of generated mode, or None
    when it is off (``REGCITE_LLM_PROVIDER`` unset or ``none``). ``translator``, when set, is
    offered to each request: one that asks for it has its question translated into English
    before anything else, and is answered on the English (A2b). ``rate_limit`` and ``api_key``
    guard the requests that call a model; None for either leaves it off (``regcite serve`` sets
    them from the environment, ``guard_from``)."""

    log_questions: bool = False
    agent: "Callable[[], Provider] | None" = None
    generator: "Generator | None" = None
    translator: "Translator | None" = None
    traces: trace.Traces = field(default_factory=trace.Traces)
    metrics: observe.Metrics = field(default_factory=observe.Metrics)
    rate_limit: RateLimit | None = None
    api_key: str | None = field(default=None, repr=False)


class Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    mode: Literal["extractive", "agent", "generated"] = "extractive"
    translate: bool = False


class Unavailable(Exception):
    """The request cannot be served here: no index, or a mode that is off. ``status`` says how."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Result:
    answer: Answer
    payload: dict[str, Any]
    sentences: tuple[Any, ...] = ()  # generated mode: the model's sentences that survived
    translation: Any = None  # a Translation, when the request asked for one


class Server:
    """The loaded service, the agent's library, and the traces."""

    def __init__(self, service: Service | None, options: Options) -> None:
        self.service = service
        self.options = options
        self._agent_lock = threading.Lock()
        self._library: Library | None = None

    def _library_of(self, service: Service) -> "Library":
        from regcite.library import Library

        if self._library is None:
            index = service.index
            load = None if index is None else (lambda _: index)
            self._library = Library(service.acts.values(), load)
        return self._library

    def ask(self, question: str, mode: str, translate: bool = False) -> Result:
        """Answer one question and trace it: the one path of both the API and the page. A retriever
        that fails fails the request, in every mode: nothing else is searched in its place."""
        try:
            return self._ask(question, mode, translate)
        except RetrieverError as error:
            raise Unavailable(502, f"The retriever failed: {error}") from None

    def guard(self, mode: str, translate: bool, key: str | None, client: str) -> None:
        """Raise Unavailable if the request cannot be served here, then, for a model-calling
        request, Refused without the key and then Refused over the client's limit. Nothing is
        counted against the limit for a request turned away before it."""
        self.available(mode, translate)
        if not calls_a_model(mode, translate):
            return
        expected = self.options.api_key
        if expected is not None and not key_matches(key, expected):
            raise Refused(
                401,
                "This mode calls a language model and needs this server's API key: send it as"
                " 'Authorization: Bearer <key>', or in the page's key field. Extractive mode"
                " needs none.",
                {"WWW-Authenticate": "Bearer"},
            )
        limit = self.options.rate_limit
        if limit is not None and (wait := limit.admit(client)) is not None:
            seconds = max(1, math.ceil(wait))
            raise Refused(
                429,
                f"Too many requests that call a language model: at most {limit.limit} per"
                f" {limit.window:g} seconds from one client. Try again in {seconds} seconds;"
                " extractive mode is not limited.",
                {"Retry-After": str(seconds)},
            )

    def available(self, mode: str, translate: bool) -> None:
        if self.service is None:
            raise Unavailable(503, "The corpus and its index are not loaded.")
        if translate and self.options.translator is None:
            raise Unavailable(
                503,
                "Question translation is off on this server: start it with --translate-question"
                " and a configured model.",
            )
        if mode == "agent" and self.options.agent is None:
            raise Unavailable(
                503, "Agent mode is off on this server: start it with --agent-provider."
            )
        if mode == "generated" and self.options.generator is None:
            raise Unavailable(
                503, "Generated mode is off on this server: start it with REGCITE_LLM_PROVIDER set."
            )

    def _ask(self, question: str, mode: str, translate: bool) -> Result:
        self.available(mode, translate)
        service = self.service
        assert service is not None  # noqa: S101 - checked above
        request_id = uuid.uuid4().hex
        started = datetime.now(UTC)
        asked = question
        translation = None
        if translate:
            from regcite.llm_providers import LLMProviderError

            translator = self.options.translator
            assert translator is not None  # noqa: S101 - checked above
            try:
                translation = translator(question)
            except LLMProviderError as error:
                raise Unavailable(502, f"The translation failed: {error}") from None
            question = translation.english
        agent: trace.AgentRun | None = None
        generated: dict[str, Any] | None = None
        sentences: tuple[Any, ...] = ()
        extra: dict[str, Any] = {}
        log_questions = self.options.log_questions
        if mode == "agent":
            from regcite.agent import run_agent
            from regcite.providers import ProviderError

            make = self.options.agent
            assert make is not None  # noqa: S101 - checked above
            with self._agent_lock, observe.observing() as probe:
                began = time.perf_counter()
                try:
                    response = run_agent(
                        question, self._library_of(service), make(), service.answerer
                    )
                except ProviderError as error:
                    raise Unavailable(502, f"The model provider failed: {error}") from None
                total = (time.perf_counter() - began) * 1000
            answer = response.answer
            calls = trace.tool_calls(response.tool_calls, log_questions)
            agent = trace.AgentRun(response.turns, calls, response.bounds, response.note)
            extra = {
                "agent": {
                    "turns": response.turns,
                    "tool_calls": [asdict(u) for u in response.tool_calls],
                    "note": response.note,
                    "bounds": list(response.bounds),
                }
            }
        elif mode == "generated":
            from regcite.generate import GeneratedAnswerer
            from regcite.llm_providers import LLMProviderError

            model = self.options.generator
            assert model is not None  # noqa: S101 - checked above
            # The service locks retrieval only; the model is asked outside the lock.
            with observe.observing() as probe:
                began = time.perf_counter()
                try:
                    made = GeneratedAnswerer(service, service.acts, model).generate(question)
                except LLMProviderError as error:
                    raise Unavailable(502, f"The model provider failed: {error}") from None
                total = (time.perf_counter() - began) * 1000
            answer = made.answer
            sentences = made.sentences
            generated = {
                "model": made.answer.provider if made.model_asked else None,
                "model_asked": made.model_asked,
                "sentences": [asdict(s) for s in made.sentences],
                "sentences_proposed": made.sentences_proposed,
                "sentences_dropped": made.sentences_dropped,
                "sentences_unsupported": made.sentences_unsupported,
                "model_refused": made.model_refused,
                "passages_given": made.passages,
                "prompt_tokens": made.prompt_tokens,
                "completion_tokens": made.completion_tokens,
                "model_ms": round(made.seconds * 1000, 3),
                "attempts": made.attempts,
            }
            extra = {"generated": generated}
        else:
            # Timed inside the lock, so that waiting for another request is not counted.
            with service.lock, observe.observing() as probe:
                began = time.perf_counter()
                answer = service.answerer.ask(question)
                total = (time.perf_counter() - began) * 1000
        traced = trace.build(
            request_id=request_id,
            started=started,
            question=asked,
            mode=mode,
            answer=answer,
            probe=probe,
            total_ms=total,
            service=service,
            log_questions=log_questions,
            agent=agent,
            generated=generated,
        )
        if translation is not None:  # its text is the question's, so logged only as the question is
            traced["translation"] = {
                "model": translation.model,
                "ms": round(translation.milliseconds, 3),
                "prompt_tokens": translation.prompt_tokens,
                "completion_tokens": translation.completion_tokens,
                "english": translation.english if log_questions else None,
            }
            traced["timings_ms"]["translation"] = round(translation.milliseconds, 3)
        self.options.traces.add(traced)
        self.options.metrics.record(traced)
        payload = {
            "request_id": request_id,
            "mode": mode,
            "question_logged": log_questions,
            "answer": answer.as_dict(),
            **extra,
            **({"translation": translation.as_dict()} if translation is not None else {}),
            "trace": traced,
        }
        return Result(answer, payload, sentences, translation)

    def modes(self) -> list[str]:
        """The modes this server answers in: extractive always, the others when started so."""
        off = {
            "agent": self.options.agent is None,
            "generated": self.options.generator is None,
        }
        return [m for m in MODES if not off.get(m, False)]

    def guarded(self) -> dict[str, Any]:
        """Whether the model-calling requests are guarded, and how: booleans and numbers only."""
        limit = self.options.rate_limit
        return {
            "api_key_required": self.options.api_key is not None,
            "rate_limit": None
            if limit is None
            else {"requests": limit.limit, "window_seconds": limit.window, "clients": len(limit)},
        }

    def health(self) -> tuple[int, dict[str, Any]]:
        service = self.service
        if service is None or not service.chunks:
            return 503, {"status": "index not loaded"}
        index = service.index
        if index is None:
            return 503, {"status": "index not loaded"}
        counts: dict[str, int] = {}
        for chunk in service.chunks.values():
            counts[chunk.celex] = counts.get(chunk.celex, 0) + 1
        return 200, {
            "status": "ok",
            "commit": build_commit(),
            # Set by Azure Container Apps; None anywhere else.
            "revision": os.environ.get("CONTAINER_APP_REVISION") or None,
            "profile": service.profile.name,
            "acts": sorted(service.acts),
            "passages": len(service.chunks),
            "corpus": {
                celex: {
                    "version": act.version,
                    "sha256": service.corpus.get(celex),
                    "passages": counts.get(celex, 0),
                }
                for celex, act in sorted(service.acts.items())
            },
            "index": {
                "retrieval": "hybrid",
                "retriever": index.name,
                "embedder": index.embedder,
                "digest": index.digest,
                "load_ms": service.index_load_ms,
            },
            "modes": self.modes(),
            **({"translation": "offered"} if self.options.translator is not None else {}),
            "question_logging": self.options.log_questions,
            "guard": self.guarded(),
            "traces": {"held": len(self.options.traces), "bound": self.options.traces.size},
        }


class Policy:
    """The same headers on every response, errors and 404s included."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        commit = {"X-RegCite-Commit": build_commit()}  # which build answered, on every response

        async def with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])]
                present = {k.lower() for k, _ in headers}
                for name, value in (HEADERS | commit).items():
                    if name.lower().encode("latin-1") not in present:
                        headers.append((name.lower().encode("latin-1"), value.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, with_policy)


def web_app(service: Service | None, options: Options | None = None) -> FastAPI:
    server = Server(service, options or Options())
    # No /docs or /redoc: both load scripts from a CDN. The schema stays at /openapi.json.
    app = FastAPI(title="RegCite", docs_url=None, redoc_url=None)
    app.state.server = server
    templates = Jinja2Templates(directory=FOLDER)
    css = (FOLDER / "page.css").read_text(encoding="utf-8")

    @app.post("/ask")
    def ask(asked: Asked, request: Request) -> JSONResponse:
        try:
            server.guard(asked.mode, asked.translate, bearer(request), client_of(request))
            result = server.ask(asked.question, asked.mode, asked.translate)
        except Unavailable as error:
            raise HTTPException(error.status, error.detail) from None
        except Refused as error:
            raise HTTPException(error.status, error.detail, error.headers) from None
        return JSONResponse(result.payload)

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        status, body = server.health()
        return JSONResponse(body, status_code=status)

    @app.get("/metrics")
    def metrics() -> JSONResponse:
        return JSONResponse(server.options.metrics.snapshot())

    @app.get("/trace/{request_id}")
    def traced(request_id: str) -> JSONResponse:
        found = server.options.traces.get(request_id)
        if found is None:
            raise HTTPException(404, "No such request among the recent ones held in memory.")
        return JSONResponse(found)

    @app.get("/page.css")
    def stylesheet() -> Response:
        return Response(css, media_type="text/css")

    def page(
        request: Request,
        status: int = 200,
        headers: Mapping[str, str] | None = None,
        **context: Any,
    ) -> HTMLResponse:
        service = server.service
        translation_offered = server.options.translator is not None
        context |= {
            "service": service,
            "max_question": MAX_QUESTION,
            "modes": server.modes(),
            "translation_offered": translation_offered,
            # The field is offered when a model-calling choice is; the key is never sent back.
            "key_field": FORM_KEY
            if server.options.api_key is not None
            and (len(server.modes()) > 1 or translation_offered)
            else None,
            "log_questions": server.options.log_questions,
            "ring_size": server.options.traces.size,
        }
        return templates.TemplateResponse(
            request, "page.html", context, status_code=status, headers=dict(headers or {})
        )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return page(request, 200 if server.service else 503)

    @app.post("/", response_class=HTMLResponse)
    def asked_on_page(
        request: Request,
        question: Annotated[str, Form()] = "",
        mode: Annotated[str, Form()] = "extractive",
        translate: Annotated[str, Form()] = "",
        key: Annotated[str, Form()] = "",
    ) -> HTMLResponse:
        if server.service is None:
            return page(request, 503)
        if not question.strip():
            return page(request, 200, problem="Type a question first.")
        if len(question) > MAX_QUESTION or mode not in MODES:
            return page(
                request, 422, question=question, problem=f"At most {MAX_QUESTION} characters."
            )
        try:
            server.guard(mode, translate == "on", key or None, client_of(request))
            result = server.ask(question, mode, translate == "on")
        except Unavailable as error:
            return page(request, error.status, question=question, problem=error.detail)
        except Refused as error:
            return page(
                request, error.status, error.headers, question=question, problem=error.detail
            )
        service = server.service
        answer = result.answer
        claims = [
            {
                "number": number,
                "where": claim_lines(claim, service.names)[0],
                "offsets": claim_lines(claim, service.names)[1],
                "quote": claim.quote,
                "article": claim.article,
                "context": service.context(claim),
                "row": claim.row,
            }
            for number, claim in enumerate(answer.claims, 1)
        ]
        return page(
            request,
            question=question,
            answer=answer,
            claims=claims,
            sentences=result.sentences,
            translation=result.translation,
            payload=result.payload,
            produced=[model_line(answer), retrieval_line(answer), *search_lines(answer)],
            considered=considered_lines(service, answer.search.considered),
        )

    app.add_middleware(Policy)
    return app


def run(service: Service, host: str, port: int, options: Options | None = None) -> None:
    uvicorn.run(web_app(service, options), host=host, port=port, access_log=False)
