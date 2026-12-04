"""Chat models for the agent. Nothing here is used unless it is selected by name.

``scripted``: a fixed list of replies, for tests and offline runs. It is not a language model.
``openai``: any endpoint that speaks the OpenAI chat API, configured by environment variables.
"""

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field, SkipValidation

PROVIDERS = ("scripted", "openai")
BASE_URL, API_KEY, MODEL = (
    "REGCITE_OPENAI_BASE_URL",
    "REGCITE_OPENAI_API_KEY",
    "REGCITE_OPENAI_MODEL",
)
TIMEOUT_SECONDS = 60
_LOCAL = {"localhost", "127.0.0.1", "::1"}

Step = AIMessage | Callable[[list[BaseMessage]], AIMessage]


class ProviderError(Exception):
    """The provider cannot be used. The message says what to set and holds no secret."""


@dataclass(frozen=True)
class Provider:
    name: str
    model: BaseChatModel
    is_language_model: bool


class ScriptedChatModel(BaseChatModel):
    """Replies with its steps, in order. A step may be a function of the messages so far, so that
    a test can act out a model that believes what it reads."""

    # Pydantic would try to make a message of a function.
    steps: SkipValidation[list[Step]]
    seen: list[list[BaseMessage]] = Field(default_factory=list)
    offered: list[list[str]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        names = [tool.name for tool in tools if isinstance(tool, BaseTool)]
        return cast("Runnable[LanguageModelInput, AIMessage]", self.bind(tool_names=names))

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        turn = len(self.seen)
        self.seen.append(list(messages))
        self.offered.append(list(kwargs.get("tool_names", [])))
        if turn >= len(self.steps):
            raise ProviderError("the script has no more steps")
        step = self.steps[turn]
        message = step if isinstance(step, AIMessage) else step(list(messages))
        return ChatResult(generations=[ChatGeneration(message=message)])


def read_script(path: Path) -> list[Step]:
    """Steps from JSON: a list of {"tool_calls": [{"name", "args"}, ...]} or {"final": ...}."""
    try:
        return steps_of(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ProviderError(f"the script {path} cannot be read: {error}") from error


def steps_of(data: object) -> list[Step]:
    """The steps in the form of ``read_script``. Raises ValueError, KeyError or TypeError."""
    if not isinstance(data, list):
        raise ValueError("not a list of steps")
    steps: list[Step] = []
    for turn, step in enumerate(data, 1):
        if "final" in step:
            final = step["final"]
            steps.append(AIMessage(final if isinstance(final, str) else json.dumps(final)))
            continue
        calls = [
            {"name": c["name"], "args": c["args"], "id": f"call-{turn}-{n}"}
            for n, c in enumerate(step["tool_calls"], 1)
        ]
        steps.append(AIMessage("", tool_calls=calls))
    return steps


def _openai(environment: Mapping[str, str], temperature: float | None) -> Provider:
    unset = [name for name in (BASE_URL, API_KEY, MODEL) if not environment.get(name, "").strip()]
    if unset:
        raise ProviderError(f"provider 'openai' needs these variables set: {', '.join(unset)}")
    base, model = environment[BASE_URL].strip(), environment[MODEL].strip()
    try:
        address = urlsplit(base)
        host = address.hostname
    except ValueError:
        raise ProviderError(f"{BASE_URL} is not a URL") from None
    if not host or address.scheme not in ("http", "https"):
        raise ProviderError(f"{BASE_URL} must be an http(s) URL, such as https://host/v1")
    if address.scheme == "http" and host not in _LOCAL:
        raise ProviderError(f"{BASE_URL} must be https, or the key would be sent in the clear")
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:
        raise ProviderError(
            "provider 'openai' needs langchain-openai: uv sync --extra openai"
        ) from None
    chat = ChatOpenAI(
        model=model,
        base_url=base,
        api_key=lambda: environment[API_KEY].strip(),
        timeout=TIMEOUT_SECONDS,
        max_retries=1,
        temperature=temperature,
    )
    return Provider(f"openai:{model}", chat, True)


def provider(
    name: str | None,
    script: Path | None = None,
    environment: Mapping[str, str] = os.environ,
    temperature: float | None = None,
) -> Provider:
    """The named provider, ready to use. Never another one in its place."""
    if not name:
        raise ProviderError(f"no provider was selected: pass --provider ({' or '.join(PROVIDERS)})")
    if name == "scripted":
        if script is None:
            raise ProviderError("provider 'scripted' needs --script FILE")
        return Provider("scripted", ScriptedChatModel(steps=read_script(script)), False)
    if name == "openai":
        return _openai(environment, temperature)
    raise ProviderError(f"there is no provider {name!r}; there are: {', '.join(PROVIDERS)}")
