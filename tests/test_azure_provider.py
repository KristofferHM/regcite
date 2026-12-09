"""The azure provider (FDE slice A): configuration, refusal to start, and that no key leaks.

``AzureChatOpenAI`` is replaced by a stub that records how it was built: no network.
"""

import logging
from typing import Any, ClassVar

import pytest
from langchain_core.messages import AIMessage

from regcite import cli
from regcite.llm_providers import (
    AzureProvider,
    LLMProviderError,
    ProviderFailed,
    llm_provider,
    llm_provider_name,
)
from regcite.providers import (
    AZURE_DEFAULT_API_VERSION,
    ProviderError,
    azure_settings,
    provider,
)

KEY = "az-key-0123456789abcdef-must-never-show"
REQUIRED = ("REGCITE_AZURE_ENDPOINT", "REGCITE_AZURE_API_KEY", "REGCITE_AZURE_DEPLOYMENT")
FULL = {
    "REGCITE_AZURE_ENDPOINT": "https://example-resource.openai.azure.com",
    "REGCITE_AZURE_API_KEY": KEY,
    "REGCITE_AZURE_DEPLOYMENT": "regcite-gpt",
    "REGCITE_AZURE_API_VERSION": "2025-01-01-preview",
}


class StubAzure:
    """Records its arguments; replies with ``reply`` or raises ``fail``."""

    built: ClassVar[list[dict[str, Any]]] = []
    reply = AIMessage(
        "{}", usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}
    )
    fail: ClassVar[Exception | None] = None

    def __init__(self, **kwargs: Any) -> None:
        StubAzure.built.append(kwargs)
        self.kwargs = kwargs
        self.bound: dict[str, Any] = {}
        self.asked: list[Any] = []

    def bind(self, **kwargs: Any) -> "StubAzure":
        self.bound = kwargs
        return self

    def invoke(self, messages: Any) -> AIMessage:
        self.asked.append(messages)
        if StubAzure.fail is not None:
            raise StubAzure.fail
        return StubAzure.reply


@pytest.fixture(autouse=True)
def stub(monkeypatch: pytest.MonkeyPatch) -> None:
    import langchain_openai

    StubAzure.built = []
    StubAzure.fail = None
    monkeypatch.setattr(langchain_openai, "AzureChatOpenAI", StubAzure)


@pytest.mark.parametrize("missing", REQUIRED)
def test_each_required_variable_is_named_when_missing(missing: str) -> None:
    environment = {k: v for k, v in FULL.items() if k != missing}
    with pytest.raises(ProviderError) as raised:
        provider("azure", environment=environment)
    assert str(raised.value) == f"provider 'azure' needs these variables set: {missing}"
    assert StubAzure.built == []


def test_all_missing_are_named_at_once() -> None:
    with pytest.raises(ProviderError, match=", ".join(REQUIRED)):
        provider("azure", environment={})


@pytest.mark.parametrize("missing", REQUIRED)
def test_generated_mode_refuses_to_start_naming_the_variable(missing: str) -> None:
    environment = {k: v for k, v in FULL.items() if k != missing}
    environment["REGCITE_LLM_PROVIDER"] = "azure"
    with pytest.raises(LLMProviderError, match=missing):
        llm_provider(environment)


def test_a_blank_variable_counts_as_missing() -> None:
    with pytest.raises(ProviderError, match="REGCITE_AZURE_API_KEY"):
        provider("azure", environment={**FULL, "REGCITE_AZURE_API_KEY": "  "})


def test_the_api_version_defaults_when_unset() -> None:
    environment = {k: v for k, v in FULL.items() if k != "REGCITE_AZURE_API_VERSION"}
    assert azure_settings(environment).api_version == AZURE_DEFAULT_API_VERSION == "2024-10-21"


@pytest.mark.parametrize(
    "endpoint", ["http://example.openai.azure.com", "example.openai.azure.com", "ftp://x"]
)
def test_the_endpoint_must_be_https(endpoint: str) -> None:
    with pytest.raises(ProviderError, match="https"):
        provider("azure", environment={**FULL, "REGCITE_AZURE_ENDPOINT": endpoint})


def test_the_client_is_built_with_the_deployment_as_the_model() -> None:
    chosen = provider("azure", environment=FULL, temperature=0.0)
    (kwargs,) = StubAzure.built
    assert kwargs["azure_deployment"] == "regcite-gpt"
    assert kwargs["model"] == "regcite-gpt"
    assert kwargs["azure_endpoint"] == FULL["REGCITE_AZURE_ENDPOINT"]
    assert kwargs["api_version"] == "2025-01-01-preview"
    assert kwargs["api_key"].get_secret_value() == KEY
    assert chosen.name == "azure:regcite-gpt"
    assert chosen.is_language_model


def test_a_model_id_is_not_taken_in_place_of_the_deployment() -> None:
    environment = {k: v for k, v in FULL.items() if k != "REGCITE_AZURE_DEPLOYMENT"}
    environment["REGCITE_OPENAI_MODEL"] = "gpt-4o"
    environment["REGCITE_LLM_MODEL"] = "gpt-4o"
    with pytest.raises(ProviderError, match="REGCITE_AZURE_DEPLOYMENT"):
        provider("azure", environment=environment)


def test_generated_mode_selects_azure_with_its_deployment() -> None:
    chosen = llm_provider({**FULL, "REGCITE_LLM_PROVIDER": "azure"})
    assert isinstance(chosen, AzureProvider)
    assert (chosen.name, chosen.model) == ("azure", "regcite-gpt")
    assert llm_provider_name({"REGCITE_LLM_PROVIDER": "azure"}) == "azure"
    (kwargs,) = StubAzure.built
    assert kwargs["model"] == "regcite-gpt"
    assert kwargs["temperature"] == 0.0


def test_a_completion_reports_text_and_tokens_and_constrains_json() -> None:
    chosen = llm_provider({**FULL, "REGCITE_LLM_PROVIDER": "azure"})
    done = chosen.complete("system", "user", schema={"type": "object"})
    assert (done.text, done.prompt_tokens, done.completion_tokens) == ("{}", 11, 7)
    assert isinstance(chosen, AzureProvider)
    bound = chosen._chat.bound["response_format"]
    assert bound["json_schema"]["schema"] == {"type": "object"}


class LeakyError(Exception):
    status_code = 401

    def __init__(self) -> None:
        super().__init__(f"Access denied: key {KEY} is invalid")


def test_a_failure_names_its_kind_and_status_never_the_text() -> None:
    chosen = llm_provider({**FULL, "REGCITE_LLM_PROVIDER": "azure"})
    StubAzure.fail = LeakyError()
    with pytest.raises(ProviderFailed) as raised:
        chosen.complete("system", "user")
    assert str(raised.value) == "provider 'azure' failed: LeakyError, HTTP 401"
    assert raised.value.status == 401
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


def test_the_key_appears_in_no_error_repr_or_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []
    for missing in REQUIRED:
        environment = {k: v for k, v in FULL.items() if k != missing}
        for make in (
            lambda e=environment: provider("azure", environment=e),
            lambda e=environment: llm_provider({**e, "REGCITE_LLM_PROVIDER": "azure"}),
        ):
            with pytest.raises(Exception) as raised:  # noqa: PT011 - each kind is checked above
                make()
            seen.append(str(raised.value))
            seen.append(repr(raised.value))
    for endpoint in ("http://x.openai.azure.com", "not a url"):
        with pytest.raises(ProviderError) as raised:
            provider("azure", environment={**FULL, "REGCITE_AZURE_ENDPOINT": endpoint})
        seen.append(str(raised.value))
    settings = azure_settings(FULL)
    chosen = llm_provider({**FULL, "REGCITE_LLM_PROVIDER": "azure"})
    seen += [repr(settings), repr(chosen), str(chosen)]
    StubAzure.fail = LeakyError()
    with pytest.raises(ProviderFailed) as failed:
        chosen.complete("s", "u")
    seen += [str(failed.value), repr(failed.value)]
    seen.append(caplog.text)
    for text in seen:
        assert KEY not in text
        assert KEY[:12] not in text


def test_the_real_client_masks_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not the stub: the real AzureChatOpenAI, built without a call, hides the key in repr."""
    monkeypatch.undo()
    from regcite.providers import azure_chat

    chat = azure_chat(azure_settings(FULL), 0.0)
    assert type(chat).__name__ == "AzureChatOpenAI"
    assert KEY not in repr(chat)
    assert KEY not in str(chat)


@pytest.mark.parametrize(
    "argv",
    [
        ["agent-eval", "--provider", "nonesuch"],
        ["serve", "--agent-provider", "nonesuch"],
    ],
)
def test_the_cli_offers_azure_wherever_openai_is_offered(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert "(choose from scripted, openai, azure)" in capsys.readouterr().err
