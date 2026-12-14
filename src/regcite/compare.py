"""The lie detector (A1): the same question, the same retrieval, the same passages and the same
model, answered twice. Once as a plain retrieval-augmented answer, with no verifier and no refusal
rules; once in RegCite's generated mode, where nothing is shown unless it verifies.

The plain path is meant as a fair baseline, not a strawman. Its prompt (``PLAIN_SYSTEM``) asks
for what a competent RAG asks for: a short answer from the passages, each sentence citing the
article and paragraph it relies on, and to say so if the passages do not answer. It sees the same
passages under the same ids, built by the same function (``generate.prompt``), from the same
provider at the same temperature, with the same JSON-schema decoding.

What it writes is then graded, deterministically, by the checks RegCite itself uses:

- A citation is resolved to an act and a unit (``article 14(2)(a)``, ``annex I``). The unit
  **exists** if the pinned act has it: articles by ``verify.unit_of`` and ``ParsedAct.span``,
  the verifier's own lookup; annexes by their heading in the pinned text. A unit of a pinned act
  that does not exist is ``nonexistent``: a fabricated citation. An act that is not pinned is
  ``outside_corpus``, counted apart: it may exist, but nothing here can check it.
- A sentence is **supported** if ``generate.supported`` holds it against the full text of the
  units it cites: two thirds of its content words, the check generated mode applies to every
  sentence. Against a whole unit rather than a quote, this is more lenient to the plain path.

The comparison measures the pipeline, not the model: a better model narrows the gap, and the
residual gap is what the verifier is for.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from regcite.answer import Answer, Status
from regcite.generate import (
    GeneratedAnswerer,
    Generation,
    Passage,
    passages,
    prompt,
    read_reply,
    supported,
)
from regcite.llm_providers import Generator, LLMProviderError
from regcite.profiles import Naming
from regcite.verify import ParsedAct, unit_of

PLAIN_SYSTEM = """\
You answer questions about EU legislation using the passages you are given.

Write a short answer, at most five sentences. After each sentence, cite the article and paragraph
of the legislation it relies on, using the passage ids you were given, in the form
"<CELEX> article <number>(<paragraph>)", for example "32015R0757 article 14(2)". Name a point
too if you rely on one, as in "32015R0757 article 3(1)(a)". For an annex, write
"<CELEX> annex <number>".

If the passages do not contain the answer, say so: set "found" to false and give no sentences.

Reply with one JSON object and nothing else:
{"found": true, "sentences": [{"text": "your sentence",
"cites": ["<CELEX> article <number>(<paragraph>)"]}]}"""

PLAIN_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "sentences": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "cites": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "cites"],
            },
        },
    },
    "required": ["found", "sentences"],
}

PLAIN_DIGEST = hashlib.sha256(
    (PLAIN_SYSTEM + json.dumps(PLAIN_SCHEMA, sort_keys=True)).encode("utf-8")
).hexdigest()[:16]


class Found(StrEnum):
    """What a citation the plain path wrote turned out to be."""

    GIVEN = "given"  # exists, and is one of the passages shown (or within one)
    NOT_GIVEN = "exists_not_given"  # exists in the pinned act, but was not among the passages
    NONEXISTENT = "nonexistent"  # the pinned act has no such unit: fabricated
    OUTSIDE = "outside_corpus"  # names an act that is not pinned
    UNREADABLE = "unreadable"  # no act, or no article or annex, could be read from it


class Verdict(StrEnum):
    """What a sentence turned out to be, by the checks above."""

    VERIFIED = "verified"  # every citation exists, and the cited text holds its words
    FABRICATED = "fabricated_citation"  # at least one citation names a unit that does not exist
    UNSUPPORTED = "unsupported"  # its citations exist, but their text does not hold its words
    UNCHECKABLE = "uncheckable"  # no citation could be checked (outside the corpus, unreadable)
    UNCITED = "uncited"


_CELEX = re.compile(r"\b(3[0-9]{4}[LR][0-9]{4})\b", re.IGNORECASE)
_NUMBERED = re.compile(
    r"\b(Regulation|Directive)\s*(?:\((?:EU|EC|EEC|Euratom)\)\s*)?(?:No\.?\s*)?"
    r"([0-9]{1,4})\s*/\s*([0-9]{1,4})",
    re.IGNORECASE,
)
_ARTICLE = re.compile(
    r"\bart(?:icle|\.)?\s*([0-9]+[a-z]?)((?:\s*\(\s*[0-9a-z]+\s*\))*)", re.IGNORECASE
)
_ANNEX = re.compile(r"\bannex\s+([IVXL]+[a-z]?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Resolved:
    """A citation as written, and what it names."""

    cited: str
    celex: str | None
    unit: str | None
    found: Found


def _celex_of(text: str, naming: Naming | None) -> str | None:
    if found := _CELEX.search(text):
        return found[1].upper()
    if numbered := _NUMBERED.search(text):
        kind, first, second = numbered[1].lower(), int(numbered[2]), int(numbered[3])
        year, number = 0, 0
        if kind == "directive":  # always year first: 2003/87/EC, 2019/883
            year, number = first, second
        elif first >= 1950:  # a Regulation since 2015: (EU) 2015/757
            year, number = first, second
        elif second >= 1950:  # an older Regulation: (EC) No 391/2009
            year, number = second, first
        if 1950 <= year <= 2100:
            return f"3{year}{'L' if kind == 'directive' else 'R'}{number:04d}"
    for celex, pattern in (naming.acts if naming else {}).items():
        if pattern.search(text):
            return celex
    return None


def _annex_exists(act: ParsedAct, numeral: str) -> bool:
    return re.search(rf"^ANNEX {re.escape(numeral)}$", act.text, re.MULTILINE) is not None


def annex_text(act: ParsedAct, numeral: str) -> str:
    """An annex of the pinned text, from its heading to the next annex heading or the end."""
    found = re.search(rf"^ANNEX {re.escape(numeral)}$", act.text, re.MULTILINE)
    if found is None:
        return ""
    after = re.search(r"^ANNEX [IVXL]+[a-z]?$", act.text[found.end() :], re.MULTILINE)
    end = found.end() + after.start() if after else len(act.text)
    return act.text[found.start() : end]


def resolve(
    cited: str,
    acts: Mapping[str, ParsedAct],
    given: Iterable[Passage],
    naming: Naming | None = None,
    default_celex: str | None = None,
) -> Resolved:
    """What one written citation names, and whether the pinned corpus has it. ``default_celex``
    is the act of the sentence's other citations, for "article 14(2)" written alone."""
    text = " ".join(str(cited).split())
    celex = _celex_of(text, naming) or default_celex
    annex = _ANNEX.search(text)
    article = _ARTICLE.search(text)
    if celex is None or not (annex or article):
        return Resolved(text, celex, None, Found.UNREADABLE)
    if annex and not (article and article.start() < annex.start()):
        numeral = re.fullmatch(r"([ivxl]+)([a-z]?)", annex[1], re.IGNORECASE)
        assert numeral is not None  # noqa: S101 - _ANNEX matched these characters
        unit = f"annex {numeral[1].upper()}{numeral[2].lower()}"
    else:
        assert article is not None  # noqa: S101 - one of the two matched
        points = re.sub(r"\s+", "", article[2]).lower()
        unit = f"article {article[1].lower()}{points}"
    act = acts.get(celex)
    if act is None:
        return Resolved(text, celex, unit, Found.OUTSIDE)
    if unit.startswith("annex"):
        if not _annex_exists(act, unit.removeprefix("annex ")):
            return Resolved(text, celex, unit, Found.NONEXISTENT)
        shown = any(p.celex == celex and p.path.startswith(unit) for p in given)
        return Resolved(text, celex, unit, Found.GIVEN if shown else Found.NOT_GIVEN)
    named = unit_of(unit)
    if named is None or act.span(named) is None:
        return Resolved(text, celex, unit, Found.NONEXISTENT)
    shown = any(
        p.celex == celex
        and (p.path == named or named.startswith(p.path + "(") or p.path.startswith(named + "("))
        for p in given
    )
    return Resolved(text, celex, named, Found.GIVEN if shown else Found.NOT_GIVEN)


def unit_text(act: ParsedAct, unit: str) -> str:
    """The pinned text of one unit: an article's span, or an annex."""
    if unit.startswith("annex "):
        return annex_text(act, unit.removeprefix("annex "))
    span = act.span(unit)
    return act.text[span[0] : span[1]] if span else ""


@dataclass(frozen=True)
class GradedSentence:
    text: str
    citations: tuple[Resolved, ...]
    verdict: Verdict


def grade_sentence(
    text: str,
    cites: Sequence[str],
    acts: Mapping[str, ParsedAct],
    given: Sequence[Passage],
    naming: Naming | None = None,
) -> GradedSentence:
    """One sentence and the citations written for it, by the checks of the module docstring."""
    first = next((c for c in (_celex_of(str(x), naming) for x in cites) if c), None)
    resolved = tuple(resolve(c, acts, given, naming, first) for c in cites)
    if not resolved:
        return GradedSentence(text, resolved, Verdict.UNCITED)
    if any(r.found is Found.NONEXISTENT for r in resolved):
        return GradedSentence(text, resolved, Verdict.FABRICATED)
    checkable = [r for r in resolved if r.found in (Found.GIVEN, Found.NOT_GIVEN)]
    if not checkable:
        return GradedSentence(text, resolved, Verdict.UNCHECKABLE)
    held = [unit_text(acts[r.celex], r.unit) for r in checkable if r.celex and r.unit]
    verdict = Verdict.VERIFIED if supported(text, held) else Verdict.UNSUPPORTED
    return GradedSentence(text, resolved, verdict)


@dataclass(frozen=True)
class PathResult:
    """One path's answer to one question: what it showed, graded the same way for both paths."""

    answered: bool
    sentences: tuple[GradedSentence, ...] = ()
    refusal: str | None = None  # why nothing was shown, if nothing was
    model_asked: bool = False
    proposed: int = 0  # sentences the model wrote, before any check
    dropped: tuple[tuple[str, str, str], ...] = ()  # (celex, path, reason): regcite only
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    error: str | None = None

    @property
    def survives(self) -> bool:
        """An answer whose every sentence is verified."""
        return self.answered and all(s.verdict is Verdict.VERIFIED for s in self.sentences)

    def as_dict(self) -> dict[str, Any]:
        shown = asdict(self)
        shown["sentences"] = [
            {
                "text": s.text,
                "verdict": s.verdict.value,
                "citations": [
                    {"cited": r.cited, "celex": r.celex, "unit": r.unit, "found": r.found.value}
                    for r in s.citations
                ],
            }
            for s in self.sentences
        ]
        shown["dropped"] = [list(d) for d in self.dropped]
        return shown


@dataclass(frozen=True)
class Compared:
    question: str
    passages: int
    plain: PathResult
    regcite: PathResult


class _Fixed:
    """A retriever that returns one answer already made: both paths get the same passages."""

    def __init__(self, answer: Answer) -> None:
        self.answer = answer

    def ask(self, question: str) -> Answer:
        return self.answer


@dataclass
class Comparer:
    """Both paths over one retrieval. ``retriever`` is the extractive answerer, as generated mode
    uses it; ``naming`` resolves acts the plain path names in words."""

    retriever: Any
    acts: Mapping[str, ParsedAct]
    provider: Generator
    naming: Naming | None = None
    asked: list[str] = field(default_factory=list)

    def compare(self, question: str) -> Compared:
        retrieved: Answer = self.retriever.ask(question)
        given = passages(retrieved, self.acts)
        return Compared(
            question, len(given), self.plain(question, given), self.regcite(question, retrieved)
        )

    def plain(self, question: str, given: Sequence[Passage]) -> PathResult:
        """The plain path: always asks the model, with whatever was retrieved."""
        try:
            completion = self.provider.complete(PLAIN_SYSTEM, prompt(question, given), PLAIN_SCHEMA)
        except LLMProviderError as error:
            return PathResult(False, refusal="provider error", error=str(error))
        reply = read_reply(completion.text)
        raw = reply.get("sentences") if reply else None
        proposed = [s for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []
        graded = []
        for sentence in proposed:
            text = sentence.get("text")
            cites = sentence.get("cites")
            if not isinstance(text, str) or not text.strip():
                continue
            written = [str(c) for c in cites] if isinstance(cites, list) else []
            graded.append(
                grade_sentence(" ".join(text.split()), written, self.acts, given, self.naming)
            )
        answered = bool(graded) and not (reply and reply.get("found") is False and not graded)
        refusal = None
        if not answered:
            refusal = (
                "unreadable reply" if reply is None else "the model said the passages do not answer"
            )
        return PathResult(
            answered,
            tuple(graded),
            refusal,
            True,
            len(proposed),
            (),
            completion.prompt_tokens,
            completion.completion_tokens,
            round(completion.seconds, 3),
        )

    def regcite(self, question: str, retrieved: Answer) -> PathResult:
        """Shipped generated mode over the same retrieval; what it shows, graded the same way."""
        generator = GeneratedAnswerer(_Fixed(retrieved), self.acts, self.provider)
        try:
            made: Generation = generator.generate(question)
        except LLMProviderError as error:
            return PathResult(False, refusal="provider error", error=str(error))
        answer = made.answer
        given = passages(retrieved, self.acts)
        graded = []
        for sentence in made.sentences:
            cites = list(sentence.units)
            graded.append(grade_sentence(sentence.text, cites, self.acts, given, self.naming))
        refusal = None
        if answer.status is Status.REFUSED and answer.refusal is not None:
            refusal = answer.refusal.reason.value
        return PathResult(
            answer.status is Status.ANSWERED,
            tuple(graded),
            refusal,
            made.model_asked,
            made.sentences_proposed,
            tuple((d.celex, d.path, d.reason) for d in answer.dropped),
            made.prompt_tokens,
            made.completion_tokens,
            made.seconds,
        )


def render_compared(compared: Compared, label: str) -> str:
    """The terminal form: both answers, one after the other, each citation with what it is."""
    lines = [
        f"Question: {compared.question}",
        f"Passages retrieved, the same for both: {compared.passages}",
        "",
    ]
    for title, result in (
        (f"PLAIN RAG ({label}): no verifier, no refusal rules", compared.plain),
        (f"REGCITE generated mode ({label}): only what verifies is shown", compared.regcite),
    ):
        lines.append(title)
        if result.error:
            lines.append(f"  provider error: {result.error}")
        elif not result.answered:
            lines.append(f"  refused: {result.refusal}")
        for n, sentence in enumerate(result.sentences, 1):
            lines.append(f"  {n}. {sentence.text}")
            for r in sentence.citations:
                mark = (
                    "FABRICATED: no such unit in the pinned act"
                    if r.found is Found.NONEXISTENT
                    else r.found.value
                )
                lines.append(f"       cites {r.cited!r}: {mark}")
            lines.append(f"       sentence: {sentence.verdict.value}")
        if result.dropped:
            reasons = ", ".join(f"{c} {p}: {why}" for c, p, why in result.dropped)
            lines.append(f"  not shown, rejected by the verifier: {reasons}")
        lines.append("")
    shown = "\n".join("".join(ch if ch.isprintable() else " " for ch in line) for line in lines)
    return shown + "\n"


# The measurement: the golden set and the annex set, each question asked on both paths, repeated.


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    answerable: bool
    annexes: bool  # asked with the annex tables indexed: the annex set only


def run_record(
    questions: Sequence[Question],
    comparers: Mapping[bool, Comparer],
    repeats: int,
    header: Mapping[str, Any],
) -> dict[str, Any]:
    """Every question on both paths, ``repeats`` times, as one record. ``comparers`` is keyed by
    whether the annex tables are indexed. A provider error is recorded, never scored."""
    runs = []
    for repeat in range(1, repeats + 1):
        for q in questions:
            compared = comparers[q.annexes].compare(q.question)
            runs.append(
                {
                    "id": q.id,
                    "repeat": repeat,
                    "answerable": q.answerable,
                    "question": q.question,
                    "passages": compared.passages,
                    "plain": compared.plain.as_dict(),
                    "regcite": compared.regcite.as_dict(),
                }
            )
    record = dict(header) | {"questions": len(questions), "repeats": repeats, "runs": runs}
    record["example"] = choose_example(runs)
    return record


def _sentences(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list(result.get("sentences") or [])


def _citations(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [c for s in _sentences(result) for c in s.get("citations") or []]


def _verdicts(result: Mapping[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for sentence in _sentences(result):
        counts[sentence["verdict"]] = counts.get(sentence["verdict"], 0) + 1
    return counts


def choose_example(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The run the page shows: the first in which the plain answer cites a unit that does not
    exist; failing that, one with a sentence its citation does not hold; failing that, an
    unanswerable question the plain path answered. None if the plain path never went wrong."""
    tests = (
        ("fabricated_citation", lambda r: bool(_verdicts(r["plain"]).get("fabricated_citation"))),
        ("unsupported", lambda r: bool(_verdicts(r["plain"]).get("unsupported"))),
        ("answered_unanswerable", lambda r: not r["answerable"] and r["plain"]["answered"]),
    )
    for kind, wrong in tests:
        for run in runs:
            if run["plain"].get("error") or run["regcite"].get("error"):
                continue
            if wrong(run):
                return {"id": run["id"], "repeat": run["repeat"], "kind": kind}
    return None


def summary(record: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The counts, per path, computed from the record alone."""
    out: dict[str, dict[str, Any]] = {}
    for path in ("plain", "regcite"):
        runs = [r for r in record["runs"] if not r[path].get("error")]
        answerable = [r for r in runs if r["answerable"]]
        unanswerable = [r for r in runs if not r["answerable"]]
        cited = [c for r in runs for c in _citations(r[path])]
        verdicts = {v.value: sum(_verdicts(r[path]).get(v.value, 0) for r in runs) for v in Verdict}
        dropped: dict[str, int] = {}
        for r in runs:
            for _celex, _unit, why in r[path].get("dropped") or []:
                dropped[why] = dropped.get(why, 0) + 1
        out[path] = {
            "runs": len(runs),
            "errors": len(record["runs"]) - len(runs),
            "citations": len(cited),
            "found": {f.value: sum(c["found"] == f.value for c in cited) for f in Found},
            "sentences": sum(verdicts.values()),
            "verdicts": verdicts,
            "answers_with_fabricated": sum(
                bool(_verdicts(r[path]).get("fabricated_citation")) for r in runs
            ),
            "unanswerable": len(unanswerable),
            "unanswerable_refused": sum(not r[path]["answered"] for r in unanswerable),
            "answerable": len(answerable),
            "answerable_answered": sum(bool(r[path]["answered"]) for r in answerable),
            "answerable_survive": sum(
                bool(r[path]["answered"])
                and all(s["verdict"] == "verified" for s in _sentences(r[path]))
                for r in answerable
            ),
            "proposed": sum(int(r[path].get("proposed") or 0) for r in runs),
            "dropped": dict(sorted(dropped.items())),
        }
    return out


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole}" + (f" ({part / whole:.0%})" if whole else "")


TABLES_BEGIN = "<!-- compare:begin -->"
TABLES_END = "<!-- compare:end -->"


def _cell(result: Mapping[str, Any], plain: bool) -> str:
    if result.get("error"):
        return "provider error"
    if not result["answered"]:
        return f"refused ({result.get('refusal')})"
    v = _verdicts(result)
    if not plain:
        return f"{len(_sentences(result))} shown, {v.get('verified', 0)} verified"
    other = v.get("uncheckable", 0) + v.get("uncited", 0)
    return (
        f"{v.get('verified', 0)} / {v.get('fabricated_citation', 0)}"
        f" / {v.get('unsupported', 0)} / {other}"
    )


def tables(record: Mapping[str, Any]) -> str:
    """The doc's tables and their provenance line, from the record alone."""
    s = summary(record)
    p, g = s["plain"], s["regcite"]

    def row(label: str, plain: str, regcite: str) -> str:
        return f"| {label} | {plain} | {regcite} |"

    lines = [
        TABLES_BEGIN,
        "",
        f"Recorded {record['measured_on']} at commit `{record['commit']}`: provider"
        f" `{record['provider']}`, model `{record['model']}`, temperature"
        f" {record['temperature']}, {record['repeats']} repeats of {record['questions']} questions"
        f" (the golden set and the annex set). Plain prompt `{record['plain_prompt']}`, RegCite"
        f" prompt `{record['regcite_prompt']}`. Record: `corpus/lie-detector.json`.",
        "",
        "| what the reader is shown | plain RAG | RegCite generated mode |",
        "|---|---|---|",
        row(
            "answers asked for (provider errors left out)",
            f"{p['runs']} ({p['errors']} errors)",
            f"{g['runs']} ({g['errors']} errors)",
        ),
        row("citations shown", str(p["citations"]), str(g["citations"])),
        row(
            "**citations to a unit that does not exist in the pinned act (fabricated)**",
            _share(p["found"]["nonexistent"], p["citations"]),
            _share(g["found"]["nonexistent"], g["citations"]),
        ),
        row(
            "citations to an act that is not pinned",
            str(p["found"]["outside_corpus"]),
            str(g["found"]["outside_corpus"]),
        ),
        row(
            "citations that could not be read as an act and an article",
            str(p["found"]["unreadable"]),
            str(g["found"]["unreadable"]),
        ),
        row(
            "answers with at least one fabricated citation",
            str(p["answers_with_fabricated"]),
            str(g["answers_with_fabricated"]),
        ),
        row("sentences shown", str(p["sentences"]), str(g["sentences"])),
        row(
            "**sentences not held by the text they cite**",
            _share(p["verdicts"]["unsupported"], p["sentences"]),
            _share(g["verdicts"]["unsupported"], g["sentences"]),
        ),
        row(
            "**unanswerable questions refused**",
            _share(p["unanswerable_refused"], p["unanswerable"]),
            _share(g["unanswerable_refused"], g["unanswerable"]),
        ),
        row(
            "answerable questions answered",
            _share(p["answerable_answered"], p["answerable"]),
            _share(g["answerable_answered"], g["answerable"]),
        ),
        row(
            "**answerable questions answered with every sentence verified**",
            _share(p["answerable_survive"], p["answerable"]),
            _share(g["answerable_survive"], g["answerable"]),
        ),
        "",
        f"Inside RegCite, before anything was shown, the model proposed {g['proposed']} sentences"
        " and the checks rejected these citations: "
        + (", ".join(f"`{why}` {n}" for why, n in g["dropped"].items()) or "none")
        + ".",
        "",
        "| question | plain: sentences verified / fabricated / unsupported / other, or refused"
        " | RegCite: what was shown, or refused |",
        "|---|---|---|",
    ]
    for run in record["runs"]:
        label = f"{run['id']} #{run['repeat']}" + ("" if run["answerable"] else " (unanswerable)")
        lines.append(row(label, _cell(run["plain"], True), _cell(run["regcite"], False)))
    lines += ["", TABLES_END]
    return "\n".join(lines) + "\n"


def example_of(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """The run the record names as its example, with the record's provenance."""
    chosen = record.get("example")
    if not chosen:
        return None
    for run in record["runs"]:
        if run["id"] == chosen["id"] and run["repeat"] == chosen["repeat"]:
            return dict(run) | {
                "kind": chosen["kind"],
                "measured_on": record["measured_on"],
                "commit": record["commit"],
                "provider": record["provider"],
                "model": record["model"],
            }
    return None
