"""Generated answers (E13): a language model writes sentences over the retrieved passages, and
nothing it writes is shown unless it rests on a quote that verifies.

The passages are the ones retrieval surfaced for the extractive answer: the units it considered,
and those its quotes came from. Each is given to the model under an id, "<CELEX> <path>". The
model replies with sentences, each with the ids it rests on and the words it quotes from them.

Every citation is checked, in this order, and the first failure is its typed reason:
1. it has an id and a quote (``malformed_citation``);
2. the id names a unit of the corpus (``unknown_id``): an article path, or, with annexes indexed,
   an annex, table or row path the act holds, as the row verifier reads it;
3. the id is one of the passages given: any other is a fabrication (``not_retrieved``), even if
   the unit exists and the quote would verify there;
4. the quote verifies verbatim in that unit, by ``verify.verify``, the one verifier (its reasons);
5. the quote lies within the text the model was shown (``outside_retrieved_passage``).
A sentence with no citation left is dropped and counted; its words are never shown. So is a
sentence whose own words its quotes do not hold: at least ``SUPPORT`` (two thirds, the extractive
answerer's threshold) of its content words, folded the same way, must stand in its verified quotes
(``not_supported_by_its_quotes``). Without this, a sentence copied from one article could be shown
under a verified quote from another. If no sentence is left, the answer is a refusal that names
what was searched.

The verified quotes of the sentences shown are the answer's claims, so everything measured on an
extractive answer is measured the same way here. The support check is on words, not on meaning: it
keeps a sentence from saying what its quotes do not contain, not from misreading what they do.

With ``NullProvider`` there is no model and the answer is the extractive one, unchanged. A question
the extractive path refuses as out of scope, or one with nothing retrieved, is refused the same
way; no model is asked.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from typing import Any, Protocol

from regcite import observe
from regcite.annex import is_annex_path
from regcite.answer import (
    SUPPORT,
    Answer,
    Claim,
    Dropped,
    Refusal,
    RefusalReason,
    Status,
    _content_terms,
    _stem,
    render,
    searched_units,
)
from regcite.llm_providers import Completion, Generator, NullProvider
from regcite.parse import Chunk
from regcite.verify import Citation, ParsedAct, Rejected, unit_of, verify

SYSTEM = """\
You answer questions about EU legislation from the passages you are given, and from nothing else.

Rules:
1. Quote the legal text; do not paraphrase it. Every sentence of your answer must rest on at least
   one passage: give that passage's id exactly as written, and the words you rely on, copied
   character for character from that passage: a phrase or one sentence of it, never more than
   one sentence in one quote, and never words joined from different places.
2. Cite only the ids of the passages given. Never invent an id, a quote, an article or a number.
3. If the passages do not answer the question, refuse: give no sentences.
4. Keep the answer short: at most five sentences.

Reply with one JSON object and nothing else, in one of these two forms:
{"refuse": false, "sentences": [{"text": "your sentence", "citations": [{"id": "<passage id>",
"quote": "<exact words from that passage>"}]}]}
{"refuse": true, "reason": "why the passages do not answer the question", "sentences": []}"""

# The shape of a reply. Where the endpoint supports it, decoding is held to it, so that a reply
# cannot leave out its citations; it says nothing about whether they are right.
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "refuse": {"type": "boolean"},
        "reason": {"type": "string"},
        "sentences": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "citations": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {"id": {"type": "string"}, "quote": {"type": "string"}},
                            "required": ["id", "quote"],
                        },
                    },
                },
                "required": ["text", "citations"],
            },
        },
    },
    "required": ["refuse", "sentences"],
}

# Changes to the instructions or the shape change the measurement; the baseline records this.
PROMPT_DIGEST = hashlib.sha256(
    (SYSTEM + json.dumps(SCHEMA, sort_keys=True)).encode("utf-8")
).hexdigest()[:16]


class Rejection(StrEnum):
    """Why a model's citation was refused before or after the verifier."""

    MALFORMED = "malformed_citation"
    UNKNOWN_ID = "unknown_id"
    NOT_RETRIEVED = "not_retrieved"
    OUTSIDE_PASSAGE = "outside_retrieved_passage"
    # Of a sentence, not a citation: its words are not in its verified quotes.
    UNSUPPORTED = "not_supported_by_its_quotes"


@dataclass(frozen=True)
class Sentence:
    """A sentence of the model's that survived: its words, the units it rests on, and the numbers
    (1-based) of its claims in the answer."""

    text: str
    units: tuple[str, ...]
    claims: tuple[int, ...]


@dataclass(frozen=True)
class Generation:
    """A generated answer and what it cost. ``answer`` is what is shown and measured."""

    answer: Answer
    sentences: tuple[Sentence, ...] = ()
    sentences_proposed: int = 0
    sentences_dropped: int = 0
    model_asked: bool = False
    model_refused: bool = False
    unreadable: bool = False  # the reply was not the JSON asked for
    model: str | None = None
    passages: int = 0  # how many were given to the model
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    attempts: int = 0
    sentences_unsupported: int = 0  # of those dropped: words not held by their own quotes

    def to_json(self) -> str:
        shown = asdict(self) | {"answer": self.answer.as_dict()}
        return json.dumps(shown, ensure_ascii=False, indent=2) + "\n"


def supported(text: str, quotes: Iterable[str]) -> bool:
    """True if ``SUPPORT`` of the sentence's content words stand in its quotes. A sentence with
    no content word of its own says nothing its quotes do not."""
    own = {_stem(t) for t in _content_terms(text)}
    if not own:
        return True
    held = {_stem(t) for quote in quotes for t in _content_terms(quote)}
    return len(own & held) / len(own) >= SUPPORT


@dataclass(frozen=True)
class Passage:
    id: str
    celex: str
    version: str
    path: str
    chunks: tuple[Chunk, ...]

    @property
    def text(self) -> str:
        return "\n".join(c.text.rstrip("\n") for c in self.chunks)


def unit_id(celex: str, path: str) -> str:
    return f"{celex} {path}"


def passages(answer: Answer, acts: Mapping[str, ParsedAct]) -> list[Passage]:
    """The units retrieval surfaced, in the order considered, then those quoted from."""
    chunks = {c.chunk_id: c for act in acts.values() for c in act.chunks}
    surfaced = [chunks[i] for i in answer.search.considered if i in chunks]
    for claim in answer.claims:
        act = acts[claim.celex]
        surfaced += [c for c in act.chunks if c.start < claim.end and c.end > claim.start]
    grouped: dict[str, list[Chunk]] = {}
    for chunk in surfaced:
        held = grouped.setdefault(unit_id(chunk.celex, chunk.path), [])
        if chunk not in held:
            held.append(chunk)
    found = []
    for name, held in grouped.items():
        first = held[0]
        ordered = tuple(sorted(held, key=lambda c: c.start))
        found.append(Passage(name, first.celex, first.version, first.path, ordered))
    return found


def prompt(question: str, given: Sequence[Passage]) -> str:
    parts = [f"Question: {question}", "", "Passages:"]
    for passage in given:
        parts += ["", f"[id: {passage.id}]", passage.text]
    parts += ["", "Answer in the JSON form asked for."]
    return "\n".join(parts)


def read_reply(text: str) -> dict[str, Any] | None:
    """The JSON object in a reply, fenced or not; None if there is none."""
    cleaned = re.sub(r"```(?:json)?", "", text)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _shown(passage: Passage, start: int, end: int) -> bool:
    """True if [start, end) lies inside the passage's text, adjacent chunks joined."""
    spans: list[list[int]] = []
    for chunk in passage.chunks:
        if spans and chunk.start <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], chunk.end)
        else:
            spans.append([chunk.start, chunk.end])
    return any(a <= start and end <= b for a, b in spans)


@dataclass(frozen=True)
class Checked:
    claim: Claim | None
    dropped: Dropped | None


def check_citation(
    cited: object, given: Mapping[str, Passage], acts: Mapping[str, ParsedAct]
) -> Checked:
    """One citation of the model's, through the checks in the module's order, recorded for the
    trace like every quote the verifier sees."""
    with observe.timed("verification"):
        checked = _check(cited, given, acts)
    if checked.claim is not None:
        c = checked.claim
        observe.checked(observe.Checked(c.celex, c.path, True, c.start, c.end))
    elif checked.dropped is not None:
        d = checked.dropped
        observe.checked(observe.Checked(d.celex, d.path, False, reason=d.reason))
    return checked


def _check(cited: object, given: Mapping[str, Passage], acts: Mapping[str, ParsedAct]) -> Checked:
    if not isinstance(cited, dict):
        return Checked(None, Dropped("", "", Rejection.MALFORMED.value))
    name = str(cited.get("id") or "").strip().strip("[]").strip()
    quote = cited.get("quote")
    celex, _, path = name.partition(" ")
    if not name or not isinstance(quote, str) or not quote.strip():
        return Checked(None, Dropped(celex, path, Rejection.MALFORMED.value))
    act = acts.get(celex)
    unit = _unit(path) if act else None
    if act is None or unit is None or act.span(unit) is None:
        return Checked(None, Dropped(celex, path, Rejection.UNKNOWN_ID.value))
    passage = given.get(unit_id(celex, unit))
    if passage is None:
        return Checked(None, Dropped(celex, unit, Rejection.NOT_RETRIEVED.value))
    result = verify(Citation(celex, passage.version, unit, quote), acts)
    if isinstance(result, Rejected):
        return Checked(None, Dropped(celex, unit, result.reason.value))
    if not _shown(passage, result.start, result.end):
        return Checked(None, Dropped(celex, unit, Rejection.OUTSIDE_PASSAGE.value))
    article = result.path.removeprefix("article ").split("(", 1)[0]
    row = ""
    if is_annex_path(result.path):  # as the extractive answerer names a row
        row = next(c.heading for c in act.chunks if c.path == result.path)
        article = result.path.rsplit(" row ", 1)[0]
    claim = Claim(
        celex, passage.version, article, result.path, result.text, result.start, result.end, row
    )
    return Checked(claim, None)


def _unit(path: str) -> str | None:
    """The unit an id's path names: an annex path is its own unit, as ``verify`` and
    ``ParsedAct.span`` read it (RC-28); anything else goes through ``unit_of``. Whether the act
    holds it is the caller's check, so an invented row is still ``unknown_id``."""
    return path if is_annex_path(path) else unit_of(path)


def _searched(answer: Answer) -> str:
    return f"Searched: {', '.join(answer.search.acts)}, {searched_units(answer.coverage_note)}."


class Retrieves(Protocol):
    """What retrieves for the generator: the extractive answerer, or the server's locked one."""

    def ask(self, question: str) -> Answer: ...


class GeneratedAnswerer:
    """Answers with ``provider`` over what ``answerer`` retrieves. ``ask`` returns the answer only,
    as the evaluation wants; ``generate`` returns it with what it cost."""

    def __init__(
        self,
        answerer: Retrieves,
        acts: Mapping[str, ParsedAct] | Iterable[ParsedAct],
        provider: Generator,
    ) -> None:
        self.answerer = answerer
        self.acts = dict(acts) if isinstance(acts, Mapping) else {a.celex: a for a in acts}
        self.provider = provider

    @property
    def label(self) -> str:
        """The name an answer gives its producer: provider and model."""
        model = self.provider.model
        return f"{self.provider.name}:{model}" if model else self.provider.name

    def ask(self, question: str) -> Answer:
        return self.generate(question).answer

    def generate(self, question: str) -> Generation:
        retrieved = self.answerer.ask(question)
        if isinstance(self.provider, NullProvider):
            return Generation(retrieved)
        if (probe := observe.current()) is not None:
            # The extractive quotes found while retrieving are not shown here: the trace's quotes
            # are the model's, as checked below.
            probe.checked.clear()
        out_of_scope = (
            retrieved.refusal is not None and retrieved.refusal.reason is RefusalReason.OUT_OF_SCOPE
        )
        given = passages(retrieved, self.acts)
        if out_of_scope or not given:
            return Generation(retrieved, model=self.provider.model)
        completion = self.provider.complete(SYSTEM, prompt(question, given), SCHEMA)
        return self._judged(retrieved, given, completion)

    def _judged(
        self, retrieved: Answer, given: Sequence[Passage], completion: Completion
    ) -> Generation:
        by_id = {p.id: p for p in given}
        reply = read_reply(completion.text)
        raw = reply.get("sentences") if reply else None
        proposed = raw if isinstance(raw, list) else []
        refused_by_model = bool(reply and reply.get("refuse") is True and not proposed)
        claims: list[Claim] = []
        dropped: list[Dropped] = []
        kept: list[Sentence] = []
        unsupported = 0
        for sentence in proposed:
            text = sentence.get("text") if isinstance(sentence, dict) else None
            cited = sentence.get("citations") if isinstance(sentence, dict) else None
            numbers: list[int] = []
            units: list[str] = []
            for one in cited if isinstance(cited, list) else []:
                checked = check_citation(one, by_id, self.acts)
                if checked.dropped:
                    dropped.append(checked.dropped)
                    continue
                assert checked.claim is not None  # noqa: S101 - one of the two is set
                if checked.claim not in claims:
                    claims.append(checked.claim)
                number = claims.index(checked.claim) + 1
                if number not in numbers:
                    numbers.append(number)
                name = unit_id(checked.claim.celex, checked.claim.path)
                if name not in units:
                    units.append(name)
            if not (numbers and isinstance(text, str) and text.strip()):
                continue
            if not supported(text, (claims[n - 1].quote for n in numbers)):
                unsupported += 1
                continue
            kept.append(Sentence(" ".join(text.split()), tuple(units), tuple(numbers)))
        # A sentence without text has nothing to show; its claims are kept only if another has them.
        used = sorted({n for s in kept for n in s.claims})
        renumber = {old: new for new, old in enumerate(used, 1)}
        claims = [claims[n - 1] for n in used]
        kept = [replace(s, claims=tuple(renumber[n] for n in s.claims)) for s in kept]
        refusal = None
        if not kept:
            if reply is None:
                why = "The model's reply was not the JSON asked for, so nothing could be checked."
                reason = RefusalReason.NO_VERIFIED_CLAIM
            elif refused_by_model:
                why = f"The model found no answer in the {len(given)} passages retrieved."
                reason = RefusalReason.INSUFFICIENT_EVIDENCE
            else:
                why = (
                    f"None of the model's {len(proposed)} sentences rested on a quote that"
                    " verifies in the passages retrieved and holds its words."
                )
                reason = RefusalReason.NO_VERIFIED_CLAIM
            refusal = Refusal(reason, f"{why} {_searched(retrieved)}")
        answer = replace(
            retrieved,
            status=Status.ANSWERED if kept else Status.REFUSED,
            provider=self.label,
            language_model_used=True,
            claims=tuple(claims),
            refusal=refusal,
            dropped=tuple(dropped),
        )
        return Generation(
            answer,
            tuple(kept),
            len(proposed),
            len(proposed) - len(kept),
            True,
            refused_by_model,
            reply is None,
            self.provider.model,
            len(given),
            completion.prompt_tokens,
            completion.completion_tokens,
            round(completion.seconds, 3),
            completion.attempts,
            unsupported,
        )


def render_generation(made: Generation) -> str:
    """The terminal form: the model's sentences, each with the numbers of its quotes, then the
    quotes and everything else as ``render`` prints an answer."""
    if not made.model_asked:
        return render(made.answer)
    lines = [f"Generated by {made.answer.provider}. Only the quotes are verified; the sentences"]
    lines.append("around them are the model's words.")
    for sentence in made.sentences:
        numbers = "".join(f"[{n}]" for n in sentence.claims)
        lines.append(f"  {sentence.text} {numbers}")
    lines.append(
        f"Sentences dropped for want of a verified quote that holds their words:"
        f" {made.sentences_dropped}"
        f" of {made.sentences_proposed}. Tokens {made.prompt_tokens} in,"
        f" {made.completion_tokens} out; {made.seconds:.1f} s."
    )
    shown = "\n".join("".join(c if c.isprintable() else " " for c in s) for s in lines)
    return shown + "\n\n" + render(made.answer)
