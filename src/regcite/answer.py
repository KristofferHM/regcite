"""Extractive answers: the act's own words, verified, or a refusal. No language model, no network.

How evidence is chosen (provisional until RC-09 calibrates refusal on the golden set). There is
deliberately no score threshold here, because none has been measured:

- an article reference in the question selects that unit, narrowed by any other words asked;
- a question that comes down to a term the act defines selects the definition;
- otherwise a chunk is evidence only if it holds *every* content word of the question,
  counting its article's printed title. Word endings are folded crudely (``_stem``).

A content word that no loaded act uses puts the question outside the corpus. This refuses too
often rather than too rarely.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

from regcite.corpus import CorpusError, load_manifest, raw_path
from regcite.parse import Chunk, in_unit
from regcite.search import Hit, LexicalIndex, tokenise
from regcite.verify import Citation, ParsedAct, Rejected, by_celex, verify

PROVIDER = "extractive"
MAX_PASSAGES = 3  # lexical passages quoted before their lists are added
MAX_CONSIDERED = 20
LOADED_ACTS = ("32015R0757",)  # RC-02b adds the others once their paths are checked

COVERAGE_NOTE = (
    "Articles only: annexes and tables are not indexed. Pinned snapshot, not necessarily"
    " current law; only the Official Journal is authentic. Not legal advice."
)

# Words that frame a question without saying what it is about.
_FRAMING = frozenset(
    """a about according act all an and any apply applies are article articles as at be by can
    cite contain contained contains content contents cover define defined definition describe
    did do does eu explain for from give has have how i if in include included includes is it
    kind list many may me mean means mentioned mrv much must need needed needs of on or our
    paragraph paragraphs point points
    please regulation require required requirement requirements requires say says shall should
    show state stated tell that the their them there these they this to under us was we were
    what when where which who whom whose why will with would you""".split()
)
# Asked this way, a term's definition is not the answer.
_CIRCUMSTANCE = frozenset("how if when where which who whom whose why will".split())
_REFERENCE = re.compile(
    r"(?:\b(?:articles?|art\.?)\s*([0-9]+[a-z]*)\b((?:\s*\([0-9a-z]+\))*)"
    r"|(?<![\w/(])([0-9]+[a-z]?)((?:\([0-9a-z]+\))+))",
    re.IGNORECASE,
)
_BARE_REFERENCE = re.compile(r"[0-9]+[a-z]*(?:\s*\([0-9a-z]+\))*", re.IGNORECASE)
# "Article 3, point (d)" and "Article 6 paragraph 3" are 3(d) and 6(3).
_SPELLED_PART = re.compile(
    r"(?:(?<=[0-9)])|(?<=[0-9][a-z])),?\s+(?:points?|paragraphs?)\s+\(?([0-9]+[a-z]?|[a-z])\)?(?!\w)",
    re.IGNORECASE,
)
# "Articles 6 and 7" names two articles, not article 6 and the number 7.
_LISTED = re.compile(
    r"(\barticles?\s+[0-9]+[a-z]?(?:\s*\([0-9a-z]+\))*)\s*(?:,\s*(?:and|or)?|and|or)\s*(?=[0-9])",
    re.IGNORECASE,
)
_OTHER_ACT = re.compile(
    r"\b(?:ets|fueleu|directives?|(?:delegated|implementing)\s+(?:regulations?|acts?))\b",
    re.IGNORECASE,
)
_ANNEX = re.compile(r"\bannex(?:es)?\b", re.IGNORECASE)
_DEFINING = frozenset("define defined definition mean means".split())
_ACT_NUMBER = re.compile(r"\b([0-9]{1,4})/([0-9]{1,4})\b")
_JUDGEMENT = re.compile(
    r"^\W*should (?:we|i|our|my)\b|\blegal advice\b|^\W*(?:please )?(?:draft|write)\b",
    re.IGNORECASE,
)


class Status(StrEnum):
    ANSWERED = "answered"
    REFUSED = "refused"


class RefusalReason(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NO_VERIFIED_CLAIM = "no_verified_claim"


@dataclass(frozen=True)
class Claim:
    celex: str
    version: str
    article: str
    path: str
    quote: str
    start: int
    end: int


@dataclass(frozen=True)
class Dropped:
    """A claim the verifier refused. Its words are left out on purpose."""

    celex: str
    path: str
    reason: str


@dataclass(frozen=True)
class SearchRecord:
    queries: tuple[str, ...]
    hits: int
    considered: tuple[str, ...]
    acts: tuple[str, ...]


@dataclass(frozen=True)
class Refusal:
    reason: RefusalReason
    explanation: str


@dataclass(frozen=True)
class Answer:
    question: str
    status: Status
    provider: str
    language_model_used: bool
    claims: tuple[Claim, ...]
    refusal: Refusal | None
    dropped: tuple[Dropped, ...]
    search: SearchRecord
    coverage_note: str

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def _stem(token: str) -> str:
    for ending, instead in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        root = token.removesuffix(ending)
        if root != token and len(root) >= 4 - len(instead):
            token = root + instead
            break
    # A doubled consonant stays, so "shipping" is never mistaken for "ship".
    return token.removesuffix("e")


def _content_terms(text: str) -> list[str]:
    tokens = (t for t in tokenise(text) if t not in _FRAMING and (len(t) > 1 or t.isdigit()))
    return list(dict.fromkeys(tokens))


def _topic(question: str) -> str:
    """The question without its framing at either end: "port of call" keeps its "of"."""
    tokens = tokenise(question)
    while tokens and tokens[0] in _FRAMING:
        tokens.pop(0)
    while tokens and tokens[-1] in _FRAMING:
        tokens.pop()
    return " ".join(tokens)


def _act_numbers(celex: str) -> set[tuple[int, int]]:
    year, number = int(celex[1:5]), int(celex[-4:])
    return {(year, number), (number, year)}


def _body(chunk: Chunk) -> str:
    """The chunk's words without the "Article N" line and the printed title."""
    return chunk.text.removeprefix(f"Article {chunk.article}\n{chunk.heading}\n").strip()


def assemble(
    question: str,
    candidates: Iterable[Citation],
    acts: Mapping[str, ParsedAct],
    search: SearchRecord,
) -> Answer:
    """Verify every candidate; keep only what passes; refuse if nothing does."""
    claims: list[Claim] = []
    dropped: list[Dropped] = []
    for candidate in candidates:
        result = verify(candidate, acts)
        if isinstance(result, Rejected):
            dropped.append(Dropped(candidate.celex, candidate.path, result.reason.value))
            continue
        article = result.path.removeprefix("article ").split("(", 1)[0]
        claim = Claim(
            candidate.celex,
            candidate.version,
            article,
            result.path,
            result.text,
            result.start,
            result.end,
        )
        if claim not in claims:
            claims.append(claim)
    refusal = None
    if not claims:
        refusal = Refusal(
            RefusalReason.NO_VERIFIED_CLAIM,
            f"None of {len(dropped)} candidate quotes passed verification against the text.",
        )
    return Answer(
        question,
        Status.ANSWERED if claims else Status.REFUSED,
        PROVIDER,
        False,
        tuple(claims),
        refusal,
        tuple(dropped),
        search,
        COVERAGE_NOTE,
    )


def _refuse(question: str, reason: RefusalReason, explanation: str, search: SearchRecord) -> Answer:
    return Answer(
        question,
        Status.REFUSED,
        PROVIDER,
        False,
        (),
        Refusal(reason, explanation),
        (),
        search,
        COVERAGE_NOTE,
    )


def load_acts(root: Path, celexes: Sequence[str] = LOADED_ACTS) -> list[ParsedAct]:
    """Read pinned acts from ``root`` and check each against the manifest. Offline."""
    pinned = {act.celex: act for act in load_manifest(root / "corpus" / "manifest.yaml")}
    loaded = []
    for celex in celexes:
        if celex not in pinned:
            raise CorpusError(f"{celex}: not in the manifest")
        act = pinned[celex]
        content = raw_path(root / "data" / "raw", act).read_bytes()
        if hashlib.sha256(content).hexdigest() != act.sha256:
            raise CorpusError(f"{celex}: text on disk does not match the manifest")
        loaded.append(ParsedAct.from_text(content.decode("utf-8"), celex, act.version))
    return loaded


class Answerer:
    def __init__(self, acts: Iterable[ParsedAct]) -> None:
        self._acts = by_celex(acts)
        chunks = [c for act in self._acts.values() for c in act.chunks]
        self._chunks = {c.chunk_id: c for c in chunks}
        self._order = {c.chunk_id: i for i, c in enumerate(chunks)}
        self._index = LexicalIndex(chunks)
        self._stems = {
            c.chunk_id: {_stem(t) for t in tokenise(f"{c.heading} {c.text}")} for c in chunks
        }
        self._vocabulary = set().union(*self._stems.values())
        self._names = tuple(f"{a.celex} ({a.version})" for a in self._acts.values())

    def _record(self, queries: Sequence[str], hits: Sequence[Hit], considered: int) -> SearchRecord:
        ids = tuple(h.chunk_id for h in hits[:considered])
        return SearchRecord(tuple(queries), len(hits), ids, self._names)

    def _search(self, query: str) -> list[Hit]:
        return self._index.search(query, limit=max(1, len(self._chunks)))

    def _holds(self, hit: Hit, terms: Iterable[str]) -> bool:
        return all(_stem(t) in self._stems[hit.chunk_id] for t in terms)

    def _with_lists(self, chunks: Iterable[Chunk]) -> list[Chunk]:
        """Add the points under any passage that opens a list, in the act's own order."""
        wanted: dict[str, Chunk] = {}
        for chunk in chunks:
            wanted[chunk.chunk_id] = chunk
            if chunk.text.rstrip().endswith(":"):
                for other in self._acts[chunk.celex].chunks:
                    if other.start > chunk.start and in_unit(other.path, chunk.path):
                        wanted[other.chunk_id] = other
        return sorted(wanted.values(), key=lambda c: self._order[c.chunk_id])

    def _citations(self, chunks: Iterable[Chunk]) -> list[Citation]:
        return [
            Citation(c.celex, c.version, c.path, _body(c))
            for c in self._with_lists(chunks)
            if _body(c)
        ]

    def _scope_problem(self, question: str, terms: Sequence[str]) -> str | None:
        if _JUDGEMENT.search(question):
            return "The question asks for judgement, advice or drafting, which RegCite does not do."
        if _ANNEX.search(question):
            return "The question asks about an annex, and annexes are not indexed."
        known = set().union(*(_act_numbers(celex) for celex in self._acts))
        for match in _ACT_NUMBER.finditer(question):
            if (int(match[1]), int(match[2])) not in known:
                return f"The question names act {match[0]}, which is not loaded."
        if other := _OTHER_ACT.search(question):
            # Only the MRV Regulation is loaded. Revisit with RC-02b.
            return f"The question names another act ({other[0]}), which is not loaded."
        unknown = [t for t in terms if _stem(t) not in self._vocabulary]
        if unknown:
            return "The indexed text never uses: " + ", ".join(unknown) + "."
        return None

    def ask(self, question: str) -> Answer:
        spelled = question
        while (folded := _SPELLED_PART.sub(r"(\1)", spelled)) != spelled:
            spelled = folded
        while (folded := _LISTED.sub(r"\1 article ", spelled)) != spelled:
            spelled = folded
        references = [
            f"article {m[1] or m[3]}{''.join((m[2] or m[4] or '').split())}".lower()
            for m in _REFERENCE.finditer(spelled)
        ]
        bare = question.strip(" ?.\t\n")
        if not references and _BARE_REFERENCE.fullmatch(bare):
            references = [f"article {''.join(bare.split())}".lower()]
        rest = _ACT_NUMBER.sub(" ", _REFERENCE.sub(" ", spelled))
        if references and bare and _BARE_REFERENCE.fullmatch(bare):
            rest = ""
        terms = _content_terms(rest)
        queries = list(dict.fromkeys(references)) or [_topic(rest)]
        hits = [hit for query in queries for hit in self._search(query)]
        shown = len(hits) if references else MAX_CONSIDERED
        record = self._record(queries, hits, shown)

        problem = self._scope_problem(question, terms)
        missing = [query for query in queries if references and not self._search(query)]
        if not problem and missing:
            problem = "The indexed text has no " + ", ".join(missing) + "."
        if problem:
            return _refuse(question, RefusalReason.OUT_OF_SCOPE, self._explain(problem), record)
        if not terms and not references:
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain("The question has no words to search for."),
                record,
            )

        if references:
            evidence = [h for h in hits if self._holds(h, terms)]
        elif definitions := [h for h in hits if h.match == "definition"]:
            # "Who needs a monitoring plan?": only the term is left to search for, and what the
            # term means does not answer who, when or how.
            words = set(tokenise(question))
            if words & _CIRCUMSTANCE and not words & _DEFINING:
                return _refuse(
                    question,
                    RefusalReason.INSUFFICIENT_EVIDENCE,
                    self._explain("Only a defined term is left to search for, not its context."),
                    record,
                )
            evidence = definitions
        else:
            full = [h for h in hits[:MAX_CONSIDERED] if self._holds(h, terms)]
            evidence = [h for h in full if _body(self._chunks[h.chunk_id])][:MAX_PASSAGES]
        citations = self._citations(self._chunks[h.chunk_id] for h in evidence)
        if not citations:
            problem = f"{len(record.considered)} passages were considered; none holds all of: "
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain(problem + ", ".join(terms) + "."),
                record,
            )
        return assemble(question, citations, self._acts, record)

    def _explain(self, problem: str) -> str:
        return f"{problem} Searched: {', '.join(self._names)}, articles only."


def ask(question: str, root: Path) -> Answer:
    """Load the corpus under ``root`` and answer one question."""
    return Answerer(load_acts(root)).ask(question)


def render(answer: Answer) -> str:
    """The terminal form. Control characters are blanked so that text cannot drive a terminal."""
    lines = [f"Question: {answer.question}", f"Status: {answer.status.value}"]
    model = "a language model was used" if answer.language_model_used else "NO language model used"
    lines.append(f"Produced by: {answer.provider} ({model})")
    for number, claim in enumerate(answer.claims, 1):
        lines.append("")
        lines.append(
            f"[{number}] {claim.celex} ({claim.version}), {claim.path},"
            f" characters {claim.start}-{claim.end}"
        )
        lines += (
            [f'    "{claim.quote}"']
            if "\n" not in claim.quote
            else [f"    | {line}" for line in claim.quote.split("\n")]
        )
    if answer.refusal:
        lines += ["", f"Refused: {answer.refusal.reason.value}", answer.refusal.explanation]
    lines.append("")
    if answer.dropped:
        lines.append(f"Dropped by the verifier: {len(answer.dropped)}")
    queries = "; ".join(answer.search.queries)
    lines.append(
        f"Search: {queries!r}, {answer.search.hits} hits,"
        f" {len(answer.search.considered)} considered"
    )
    lines.append(answer.coverage_note)
    return "\n".join("".join(c if c.isprintable() else " " for c in s) for s in lines) + "\n"
