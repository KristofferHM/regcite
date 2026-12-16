"""Translate the question, never the evidence (A2b).

A question asked in another language is turned into English by a language model before anything
else happens. Retrieval, the extractive answerer, generated mode, the verifier and every refusal
then run on the English question exactly as they do for a question typed in English. Every quote
stays the act's English text, verified at its offsets: nothing the corpus says is translated.

The translation is shown beside the answer, always, refusals included. A mistranslated question
gets a correct answer to the wrong question, and that is only survivable if the asker can see what
was searched for.

Off unless asked for (``--translate-question`` on ``ask``, ``eval`` and ``serve``). It needs a
configured model (``REGCITE_LLM_PROVIDER``); without one it is an error, never a silent skip.
"""

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Protocol, TypeVar

from regcite.llm_providers import PROVIDER_VARIABLE, Generator, LLMProviderError, NullProvider

FLAG = "--translate-question"
ENVIRONMENT = "REGCITE_TRANSLATE_QUESTION"  # serve only: the flag's default, for a container
SYSTEM = (
    "You translate a question about EU law into English, so that it can be searched for in the"
    " English text of the acts. Reply with the English question only: do not answer it, explain"
    " it or add anything. Keep the names and numbers of acts, articles, annexes and tables as they"
    " are. Use the terms the English text of EU legislation uses. If the question is already in"
    " English, reply with it unchanged."
)
LONGEST = 2000  # characters; a reply longer than this is not a translation of a question
NOT_CONFIGURED = (
    f"{FLAG} needs a language model to translate the question: set {PROVIDER_VARIABLE}=azure and"
    " the REGCITE_AZURE_* variables, or =nvidia and NVIDIA_API_KEY. Nothing was translated."
)
_QUOTES = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb\u201e"  # straight, curly, guillemets, low


class TranslationFailed(LLMProviderError):
    """The model gave no usable translation. Nothing is answered rather than the original."""


@dataclass(frozen=True)
class Translation:
    """The question as typed, and the English one that was searched for and answered."""

    asked: str
    english: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    milliseconds: float

    def as_dict(self) -> dict[str, Any]:
        shown = asdict(self)
        shown["milliseconds"] = round(self.milliseconds, 3)
        return shown

    def lines(self) -> list[str]:
        """The terminal's form: printed above the answer, whatever the answer is."""
        return [
            f"Asked: {self.asked}",
            f"Searched for and answered as (machine translation by {self.model}): {self.english}",
            "The quotes below are the act's English text; the translation is of the question only.",
        ]


def model_label(model: Generator) -> str:
    return f"{model.name}:{model.model}" if model.model else model.name


def cleaned(reply: str) -> str:
    """The reply as one line, without quotation marks around it."""
    text = " ".join(reply.split())
    while len(text) >= 2 and text[0] in _QUOTES and text[-1] in _QUOTES:
        text = text[1:-1].strip()
    return text


def required(model: Generator | None) -> Generator:
    """The model, if there is one to ask. Raises LLMProviderError, which says what to set."""
    if model is None or isinstance(model, NullProvider):
        raise LLMProviderError(NOT_CONFIGURED)
    return model


class Translator:
    """Asks the model for each question. With ``remember``, once per distinct question, kept for
    the run, so that two passes over the same questions search for the same English (an
    evaluation); a server does not remember, so it holds no question."""

    def __init__(self, model: Generator, remember: bool = True) -> None:
        self.model = required(model)
        self.remember = remember
        self._made: dict[str, Translation] = {}

    def __call__(self, question: str) -> Translation:
        if question in self._made:
            return self._made[question]
        started = time.perf_counter()
        completion = self.model.complete(SYSTEM, question)
        milliseconds = (time.perf_counter() - started) * 1000
        english = cleaned(completion.text)
        if not english:
            raise TranslationFailed(f"{model_label(self.model)} returned no translation")
        if len(english) > LONGEST:
            raise TranslationFailed(
                f"{model_label(self.model)} returned {len(english)} characters, not a question"
            )
        made = Translation(
            question,
            english,
            model_label(self.model),
            completion.prompt_tokens,
            completion.completion_tokens,
            milliseconds,
        )
        if self.remember:
            self._made[question] = made
        return made

    def made(self) -> list[Translation]:
        """What was translated, one per distinct question, in the order first asked."""
        return list(self._made.values())


A = TypeVar("A", covariant=True)


class Asks(Protocol[A]):
    def ask(self, question: str) -> A: ...


class Translating:
    """An answerer that is asked the English translation of each question. The answerer itself is
    the English one, unchanged; ``translations`` keeps what each question became, in order."""

    def __init__(self, answerer: Asks[Any], translate: Callable[[str], Translation]) -> None:
        self.answerer = answerer
        self.translate = translate
        self.translations: list[Translation] = []

    def ask(self, question: str) -> Any:
        made = self.translate(question)
        self.translations.append(made)
        return self.answerer.ask(made.english)
