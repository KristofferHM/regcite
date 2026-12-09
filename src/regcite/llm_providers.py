"""The generator's language models (E13). Nothing here is used unless it is selected.

``none``: the default. No model: the answer is the extractive one, byte for byte.
``nvidia``: NVIDIA's OpenAI-compatible chat endpoint. The key is read from ``NVIDIA_API_KEY`` and
    from nowhere else, and never printed. Requests are spaced by a token bucket (30 a minute, no
    burst), a 429 or 5xx is retried after ``Retry-After`` or a capped exponential backoff, and after
    ``ATTEMPTS`` the call fails with ``ProviderFailed``.
``azure``: an Azure OpenAI deployment, through ``AzureChatOpenAI`` (``providers.azure_settings``
    reads ``REGCITE_AZURE_*``). The client retries a 429 or 5xx itself; a failure is reported by its
    kind and HTTP status only, never by the provider's own message, so nothing it echoes can leak.
``ScriptedProvider``: replies written by hand, for tests. It is never selected by name.

Selection is by ``REGCITE_LLM_PROVIDER``. A value that is not supported is an error at start, not a
silent fallback to another provider.

The agent's chat models live in ``providers.py`` (LangChain); ``none`` and ``nvidia`` do not need
LangChain, so the commands that never use the agent or Azure do not load it.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

PROVIDER_VARIABLE = "REGCITE_LLM_PROVIDER"
MODEL_VARIABLE = "REGCITE_LLM_MODEL"
KEY_VARIABLE = "NVIDIA_API_KEY"
LLM_PROVIDERS = ("none", "nvidia", "azure")
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
REQUESTS_PER_MINUTE = 30
ATTEMPTS = 5  # one call, then four retries
BACKOFF_SECONDS = 2.0  # the first wait; doubled per attempt
BACKOFF_CAP_SECONDS = 30.0
TIMEOUT_SECONDS = 120
MAX_TOKENS = 4096


class LLMProviderError(Exception):
    """The provider cannot be used. The message says what to set and holds no secret."""


class ProviderFailed(LLMProviderError):
    """A call failed: an error that a retry does not mend, or every attempt was used."""

    def __init__(self, message: str, status: int | None, attempts: int) -> None:
        super().__init__(message)
        self.status = status
        self.attempts = attempts


@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    attempts: int = 1


class Generator(Protocol):
    """A language model the generator can ask. ``name`` is what an answer says produced it."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str | None: ...

    def complete(
        self, system: str, user: str, schema: Mapping[str, object] | None = None
    ) -> Completion: ...


@dataclass(frozen=True)
class NullProvider:
    """No model. The generator returns the extractive answer unchanged when given this."""

    name: str = "none"
    model: str | None = None

    def complete(
        self, system: str, user: str, schema: Mapping[str, object] | None = None
    ) -> Completion:
        raise LLMProviderError("the null provider has no model to ask")


@dataclass
class ScriptedProvider:
    """Replies in order; a reply may be a function of (system, user). For tests: no network."""

    replies: Sequence[str | Callable[[str, str], str] | Exception]
    name: str = "scripted"
    model: str | None = "scripted"
    tokens: tuple[int, int] = (100, 20)
    asked: list[tuple[str, str]] = field(default_factory=list)

    def complete(
        self, system: str, user: str, schema: Mapping[str, object] | None = None
    ) -> Completion:
        turn = len(self.asked)
        self.asked.append((system, user))
        if turn >= len(self.replies):
            raise LLMProviderError("the script has no more replies")
        reply = self.replies[turn]
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else reply(system, user)
        return Completion(text, self.tokens[0], self.tokens[1], 0.0)


class TokenBucket:
    """At most ``rate`` requests a minute, and no burst: with one token, a request that finds the
    bucket empty sleeps until the next token, rather than going out at once."""

    def __init__(
        self,
        rate: float = REQUESTS_PER_MINUTE,
        capacity: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._interval = 60.0 / rate
        self._capacity = capacity
        self._tokens = capacity
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        self._lock = threading.Lock()

    def take(self) -> float:
        """Take one token, sleeping first if there is none. Returns the seconds slept."""
        with self._lock:
            now = self._clock()
            self._tokens = min(self._capacity, self._tokens + (now - self._last) / self._interval)
            self._last = now
            wait = 0.0
            if self._tokens < 1.0:
                wait = (1.0 - self._tokens) * self._interval
                self._sleep(wait)
                self._last = self._clock()
                self._tokens = 1.0
            self._tokens -= 1.0
            return wait


@dataclass(frozen=True)
class Reply:
    """What one HTTP attempt returned: a status, its headers and its body."""

    status: int
    headers: Mapping[str, str]
    body: bytes


Send = Callable[[str, bytes, Mapping[str, str]], Reply]


def checked_url(url: str) -> str:
    """The URL, if it is https, or http to this machine; anything else (file:, ftp:, a custom
    scheme, or plain http elsewhere, which would send the key in the clear) is refused."""
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and local:
        return url
    raise LLMProviderError(f"refusing to send to {parts.scheme or 'no'}:// URL; https only")


def _send(url: str, data: bytes, headers: Mapping[str, str]) -> Reply:
    url = checked_url(url)
    # S310 audited: checked_url above admits only https (or http to localhost), never file:.
    request = urllib.request.Request(  # noqa: S310
        url, data=data, headers=dict(headers), method="POST"
    )
    try:
        # S310 audited: the same checked https URL as the request.
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return Reply(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as error:
        return Reply(error.code, dict(error.headers or {}), error.read())


def retry_after(headers: Mapping[str, str], now: float | None = None) -> float | None:
    """Seconds to wait from a ``Retry-After`` header (seconds or an HTTP date), if it has one."""
    value = next((v for k, v in headers.items() if k.lower() == "retry-after"), None)
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return None
    return max(0.0, when - (time.time() if now is None else now))


def backoff(attempt: int) -> float:
    """The wait after failed attempt ``attempt`` (1-based): 2, 4, 8 ... seconds, at most 30."""
    return float(min(BACKOFF_CAP_SECONDS, BACKOFF_SECONDS * 2 ** (attempt - 1)))


class NvidiaProvider:
    """NVIDIA's OpenAI-compatible chat completions. The key is held, never shown: ``repr`` and
    every error leave it out."""

    def __init__(
        self,
        key: str,
        model: str = NVIDIA_MODEL,
        base_url: str = NVIDIA_BASE_URL,
        send: Send = _send,
        bucket: TokenBucket | None = None,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = ATTEMPTS,
        temperature: float = 0.0,
        thinking: bool = False,
    ) -> None:
        if not key.strip():
            raise LLMProviderError(f"provider 'nvidia' needs {KEY_VARIABLE} set")
        self._key = key.strip()
        self._model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._send = send
        self._bucket = bucket or TokenBucket()
        self._sleep = sleep
        self._attempts = attempts
        self.temperature = temperature
        self.thinking = thinking

    def __repr__(self) -> str:
        return f"NvidiaProvider(model={self._model!r})"

    @property
    def name(self) -> str:
        return "nvidia"

    @property
    def model(self) -> str:
        return self._model

    def complete(
        self, system: str, user: str, schema: Mapping[str, object] | None = None
    ) -> Completion:
        """``schema``, if given, constrains the reply to JSON of that shape."""
        constrained = (
            {
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "reply", "schema": schema},
                }
            }
            if schema
            else {}
        )
        body = json.dumps(
            {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": self.temperature,
                "max_tokens": MAX_TOKENS,
                # Nemotron reasons by default, and its reasoning counts against max_tokens: with
                # it on, the answer was cut off before it began. NIM's documented switch.
                "chat_template_kwargs": {"enable_thinking": self.thinking},
                **constrained,
            }
        ).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        started = time.perf_counter()
        status: int | None = None
        for attempt in range(1, self._attempts + 1):
            self._bucket.take()
            try:
                reply = self._send(self._url, body, headers)
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                status, wait = None, backoff(attempt)
                why = f"no response ({type(error).__name__})"
            else:
                status = reply.status
                if status == 200:
                    return self._completion(reply.body, started, attempt)
                if status != 429 and status < 500:
                    raise ProviderFailed(
                        f"provider 'nvidia' refused the request: HTTP {status}", status, attempt
                    )
                told = retry_after(reply.headers)
                wait = told if told is not None else backoff(attempt)
                why = f"HTTP {status}"
            if attempt < self._attempts:
                self._sleep(wait)
        raise ProviderFailed(
            f"provider 'nvidia' failed after {self._attempts} attempts; last: {why}",
            status,
            self._attempts,
        )

    def _completion(self, body: bytes, started: float, attempts: int) -> Completion:
        try:
            data = json.loads(body)
            message = data["choices"][0]["message"]
            text = message.get("content") or ""
            usage = data.get("usage") or {}
            return Completion(
                str(text),
                int(usage.get("prompt_tokens") or 0),
                int(usage.get("completion_tokens") or 0),
                time.perf_counter() - started,
                attempts,
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise ProviderFailed(
                f"provider 'nvidia' sent a reply that is not a chat completion: {error!r}",
                200,
                attempts,
            ) from None


class AzureProvider:
    """An Azure OpenAI deployment for generated mode. ``chat`` is a LangChain chat model (an
    ``AzureChatOpenAI`` from ``providers.azure_chat``, or a stub in tests); the key is inside it."""

    def __init__(self, chat: Any, deployment: str, temperature: float = 0.0) -> None:
        self._chat = chat
        self._deployment = deployment
        self.temperature = temperature  # recorded with a run; the client was built with it

    def __repr__(self) -> str:
        return f"AzureProvider(deployment={self._deployment!r})"

    @property
    def name(self) -> str:
        return "azure"

    @property
    def model(self) -> str:
        return self._deployment

    def complete(
        self, system: str, user: str, schema: Mapping[str, object] | None = None
    ) -> Completion:
        from langchain_core.messages import HumanMessage, SystemMessage

        chat = self._chat
        if schema:
            reply_format = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": schema},
            }
            chat = chat.bind(response_format=reply_format)
        started = time.perf_counter()
        try:
            message = chat.invoke([SystemMessage(system), HumanMessage(user)])
        except Exception as error:  # reported by kind and status, never by its text
            status = getattr(error, "status_code", None)
            raise ProviderFailed(
                f"provider 'azure' failed: {type(error).__name__}"
                + (f", HTTP {status}" if status else ""),
                status if isinstance(status, int) else None,
                1,
            ) from None
        usage = getattr(message, "usage_metadata", None) or {}
        content = message.content
        text = content if isinstance(content, str) else ""
        return Completion(
            text,
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
            time.perf_counter() - started,
        )


def llm_provider_name(environment: Mapping[str, str] = os.environ) -> str:
    """The selected provider's name, checked. Raises LLMProviderError for any other value."""
    name = environment.get(PROVIDER_VARIABLE, "").strip() or "none"
    if name not in LLM_PROVIDERS:
        raise LLMProviderError(
            f"{PROVIDER_VARIABLE}={name!r} is not supported; use one of: {', '.join(LLM_PROVIDERS)}"
        )
    return name


def llm_provider(environment: Mapping[str, str] = os.environ) -> Generator:
    """The provider ``REGCITE_LLM_PROVIDER`` selects, ready to use. Never another in its place."""
    name = llm_provider_name(environment)
    if name == "none":
        return NullProvider()
    if name == "azure":
        try:
            from regcite.providers import ProviderError, azure_chat, azure_settings
        except ImportError:
            raise LLMProviderError(
                f"{PROVIDER_VARIABLE}=azure needs langchain-openai: uv sync --extra openai"
            ) from None
        try:
            settings = azure_settings(environment)
            chat = azure_chat(settings, 0.0, TIMEOUT_SECONDS)
            return AzureProvider(chat, settings.deployment, 0.0)
        except ProviderError as error:
            raise LLMProviderError(str(error)) from None
    key = environment.get(KEY_VARIABLE, "")
    if not key.strip():
        raise LLMProviderError(f"{PROVIDER_VARIABLE}=nvidia needs {KEY_VARIABLE} set")
    model = environment.get(MODEL_VARIABLE, "").strip() or NVIDIA_MODEL
    return NvidiaProvider(key, model)
