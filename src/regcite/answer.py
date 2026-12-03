"""Extractive answers: the act's own words, verified, or a refusal. No language model, no network.

Two separate questions are asked (provisional until RC-09 calibrates them on the golden set):

(a) Is the question inside the corpus? It is outside if it asks for something RegCite does not
    give (price or cost, advice, drafting, an annex, an act or article not loaded), or if at most
    one of its content words is used by the searched acts and the unused words outnumber it.
(b) Does this passage support an answer? It does if its article holds every *subject word* of
    the question and the passage, with the article's title, holds at least ``SUPPORT`` of the
    question's content words, each weighted by its rarity. Only the best-covered are quoted.
    A subject word is one that some article's title or some definition uses.

Around (b): an article reference selects that unit first; a question that comes down to a defined
term selects its definition; a question of one word needs a passage whose title has it, because
anything else merely mentions it; and "what happens if" also looks, at more than half, in the
articles whose title names penalties, sanctions or enforcement.

Passages are ranked by hybrid search (``hybrid``), or by lexical search alone if the model is not
there; the answer says which. Dense search only decides what is considered: (b) is judged on words.

Ordinary English (``_FRAMING``, ``_ORDINARY``) counts in neither. Word endings are folded crudely
(``_stem``). Every act of the manifest is searched, unless the question names some of them.
"""

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path

from regcite.corpus import CorpusError, load_manifest, raw_path
from regcite.hybrid import HybridIndex, load_hybrid
from regcite.model import MODEL_ID, ModelError
from regcite.parse import Chunk, in_unit, is_deleted_marker
from regcite.search import Hit, LexicalIndex, defined_terms, tokenise
from regcite.verify import Citation, ParsedAct, Rejected, by_celex, verify

PROVIDER = "extractive"
MAX_PASSAGES = 3  # lexical passages quoted before their lists are added
MAX_CONSIDERED = 20
NOT_RANKED = "Settled by lookup, definition or scope rules; no passages were ranked by topic."
SUPPORT = 2 / 3  # chosen by hand, not measured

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
# Ordinary English that carries no topic. Extend freely: a test keeps out every word that a title
# or a definition uses, so a word added here can never hide a subject of the law.
_ORDINARY = frozenset(
    """actually am anyone became become becomes been being below but came come comes could currently
    done else ever exactly fall falls gets getting give given gives goes going gone got had
    happen happened happening happens happen having his i'm its itself just keep keeps knew
    know known knows let look looks make makes making might my occur occurred occurs ok okay
    out own please quite really seem seems she he someone something somebody still take takes
    taking tells then though too turn turns up very want wants whether work works yes yet
    your""".split()
)
_NO_TOPIC = _FRAMING | _ORDINARY
# Asked this way, a term's definition is not the answer.
_CIRCUMSTANCE = frozenset("how if when where which who whom whose why will".split())
_REFERENCE = re.compile(
    r"(?:\b(?:articles?|art\.?)\s*([0-9]+[a-z]*)\b((?:\s*\([0-9a-z-]+\))*)"
    r"|(?<![\w/(])([0-9]+[a-z]?)((?:\([0-9a-z-]+\))+))",
    re.IGNORECASE,
)
_BARE_REFERENCE = re.compile(r"[0-9]+[a-z]*(?:\s*\([0-9a-z-]+\))*", re.IGNORECASE)
# "Article 3, point (d)" and "Article 6 paragraph 3" are 3(d) and 6(3).
_SPELLED_PART = re.compile(
    r"(?:(?<=[0-9)])|(?<=[0-9][a-z])),?\s+(?:points?|paragraphs?)\s+\(?([0-9]+[a-z]?|[a-z])\)?(?!\w)",
    re.IGNORECASE,
)
# "Articles 6 and 7" names two articles, not article 6 and the number 7.
_LISTED = re.compile(
    r"(\barticles?\s+[0-9]+[a-z]?(?:\s*\([0-9a-z-]+\))*)\s*(?:,\s*(?:and|or)?|and|or)\s*(?=[0-9])",
    re.IGNORECASE,
)
# How a question names an act. "Directive" alone means the one Directive in the corpus.
_ACT_NAMES = {
    "32003L0087": re.compile(
        r"\b(?:eu\s+)?ets(?:\s+directive)?\b|\bemissions?\s+trading\s+directive\b|\bdirective\b",
        re.IGNORECASE,
    ),
    "32015R0757": re.compile(r"\bmrv(?:\s+maritime)?(?:\s+regulation)?\b", re.IGNORECASE),
    "32023R1805": re.compile(r"\bfueleu(?:\s+maritime)?(?:\s+regulation)?\b", re.IGNORECASE),
}
# "the Waste Directive": a word in front that is neither grammar nor one of the names above.
_NAMED_ACT = re.compile(r"\b([a-z]+)\s+(?:directive|regulation)\b", re.IGNORECASE)
_PLAIN_BEFORE_ACT = frozenset("ets eu fueleu maritime mrv trading".split())
# Well-known instruments that the acts mention but the manifest does not hold.
_OUTSIDE = re.compile(
    r"\b(?:marpol|solas|unclos|paris agreement|kyoto protocol|csrd|cbam|gdpr|corsia)\b",
    re.IGNORECASE,
)
_ANNEX = re.compile(r"\bannex(?:es)?\b", re.IGNORECASE)
_DEFINING = frozenset("define defined definition mean means".split())
_ACT_NUMBER = re.compile(r"\b([0-9]{1,4})/([0-9]{1,4})\b(?:/(?:EC|EEC|EU)\b)?", re.IGNORECASE)
_JUDGEMENT = re.compile(
    r"^\W*should (?:we|i|our|my)\b|\blegal advice\b|^\W*(?:please )?(?:draft|write)\b",
    re.IGNORECASE,
)
# "What does it cost", "the price of": market prices and sums to pay are not in the acts.
_PRICE = re.compile(
    r"\bhow much\b(?! of\b).*\b(?:costs?|price[sd]?|worth)\b|\bhow expensive\b"
    r"|\bwhat (?:would|will|do|does|did|might)\b(?!.*\b(?:say|about|of)\b).*\bcost\b"
    r"|\bwhat(?:'s| is| are| was| will be) the (?:current |market )?(?:price|cost)s? (?:of|for)\b",
    re.IGNORECASE,
)
_CONSEQUENCE_TITLES = frozenset({"penalty", "sanction", "enforcement"})
_CONSEQUENCE = re.compile(r"\bwhat (?:happens|if)\b|\bconsequences?\b", re.IGNORECASE)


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
    retrieval: str = "lexical"  # or "hybrid"
    retrieval_reason: str = NOT_RANKED

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def _stem(token: str) -> str:
    for ending, instead in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        root = token.removesuffix(ending)
        if ending == "ed" and root.endswith("e"):
            continue  # "exceed" is whole
        if root != token and len(root) >= 4 - len(instead):
            token = root + instead
            break
    # A doubled consonant stays, so "shipping" is never mistaken for "ship".
    return token.removesuffix("e")


def _content_terms(text: str) -> list[str]:
    tokens = (t for t in tokenise(text) if t not in _NO_TOPIC and (len(t) > 1 or t.isdigit()))
    return list(dict.fromkeys(tokens))


def _topic(question: str) -> str:
    """The question without its framing at either end: "port of call" keeps its "of"."""
    tokens = tokenise(question)
    while tokens and tokens[0] in _NO_TOPIC:
        tokens.pop(0)
    while tokens and tokens[-1] in _NO_TOPIC:
        tokens.pop()
    return " ".join(tokens)


def _act_numbers(celex: str) -> set[tuple[int, int]]:
    year, number = int(celex[1:5]), int(celex[-4:])
    return {(year, number), (number, year)}


def _body(chunk: Chunk) -> str:
    """The chunk's words without the "Article N" line and the printed title."""
    body = chunk.text.removeprefix(f"Article {chunk.article}\n{chunk.heading}\n").strip()
    lines = body.split("\n")
    while lines and is_deleted_marker(lines[-1]):
        lines.pop()
    return "\n".join(lines)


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


def load_acts(root: Path) -> list[ParsedAct]:
    """Read every act of the manifest, or none: a missing or altered act is an error. Offline."""
    texts, problems = [], []
    for act in load_manifest(root / "corpus" / "manifest.yaml"):
        path = raw_path(root / "data" / "raw", act)
        if not path.is_file():
            problems.append(f"{act.celex}: missing {path}")
            continue
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != act.sha256:
            problems.append(f"{act.celex}: text on disk does not match the manifest")
            continue
        texts.append((act, content.decode("utf-8")))
    if problems:
        raise CorpusError("; ".join(problems))
    return [ParsedAct.from_text(text, act.celex, act.version) for act, text in texts]


class Answerer:
    """``load`` opens hybrid search, when first needed; without it, search is lexical."""

    def __init__(
        self,
        acts: Iterable[ParsedAct],
        load: Callable[[list[Chunk]], HybridIndex] | None = None,
    ) -> None:
        self._load = load
        self._hybrid: HybridIndex | None = None
        self._retrieval_reason = "Lexical search only: hybrid search was not asked for."
        self._acts = by_celex(acts)
        chunks = [c for act in self._acts.values() for c in act.chunks]
        self._chunks = {c.chunk_id: c for c in chunks}
        self._order = {c.chunk_id: i for i, c in enumerate(chunks)}
        self._index = LexicalIndex(chunks)
        self._stems = {
            c.chunk_id: {_stem(t) for t in tokenise(f"{c.heading} {c.text}")} for c in chunks
        }
        self._titles = {c.chunk_id: {_stem(t) for t in tokenise(c.heading)} for c in chunks}
        self._bodies = {c.chunk_id: {_stem(t) for t in tokenise(_body(c))} for c in chunks}
        self._by_article: dict[tuple[str, str], set[str]] = {}
        for c in chunks:
            whole = self._by_article.setdefault((c.celex, c.article), set())
            whole |= self._stems[c.chunk_id]
        self._subjects = set().union(*self._titles.values())
        for c in chunks:
            for term in defined_terms(c):
                self._subjects |= {_stem(t) for t in tokenise(term)}
        self._rarity = Counter(stem for stems in self._stems.values() for stem in stems)
        self._vocabulary = {
            celex: set().union(*(self._stems[c.chunk_id] for c in act.chunks))
            for celex, act in self._acts.items()
        }

    def acts(self) -> list[str]:
        """The acts that are searched, by CELEX."""
        return list(self._acts)

    def _names(self, scope: Iterable[str]) -> tuple[str, ...]:
        return tuple(f"{celex} ({self._acts[celex].version})" for celex in scope)

    def _record(
        self, queries: Sequence[str], hits: Sequence[Hit], considered: int, scope: Iterable[str]
    ) -> SearchRecord:
        ids = tuple(h.chunk_id for h in hits[:considered])
        return SearchRecord(tuple(queries), len(hits), ids, self._names(scope))

    def _search(self, query: str, scope: Sequence[str]) -> list[Hit]:
        found = self._index.search(query, limit=max(1, len(self._chunks)))
        return [hit for hit in found if hit.celex in scope]

    def _open_hybrid(self) -> HybridIndex | None:
        if self._load:
            load, self._load = self._load, None
            try:
                self._hybrid = load(list(self._chunks.values()))
                self._retrieval_reason = f"Lexical and dense ({MODEL_ID}) rankings were fused."
            except ModelError:
                self._retrieval_reason = (
                    "Lexical search only: the embedding model is missing or not the pinned one"
                    " (run scripts/fetch_model.py)."
                )
            except (ImportError, OSError, ValueError) as error:
                self._retrieval_reason = f"Lexical search only: dense search failed: {error}"
        return self._hybrid

    def _ranked(self, query: str, scope: Sequence[str], lexical: list[Hit]) -> list[Hit]:
        """By fused rank, then what only lexical search found, further down."""
        hybrid = self._open_hybrid()
        if hybrid is None:
            return lexical
        known = {h.chunk_id: h for h in lexical}
        fused = []
        for h in hybrid.search(query, max(1, len(self._chunks)), scope):
            dense_only = Hit(
                h.chunk_id, h.celex, h.version, h.article, h.path, h.score, "dense", ""
            )
            fused.append(known.pop(h.chunk_id, dense_only))
        return fused + list(known.values())

    def _scope(self, question: str) -> tuple[list[str], str | None]:
        """The loaded acts the question names (all of them if none), or why it is out of scope."""
        named = set()
        numbers = {pair: celex for celex in self._acts for pair in _act_numbers(celex)}
        for match in _ACT_NUMBER.finditer(question):
            celex = numbers.get((int(match[1]), int(match[2])))
            if celex is None:
                return list(self._acts), f"The question names act {match[0]}, which is not loaded."
            named.add(celex)
        spoken = _ACT_NUMBER.sub(" ", question)
        for match in _NAMED_ACT.finditer(spoken):
            if match[1].lower() not in _NO_TOPIC | _PLAIN_BEFORE_ACT:
                return list(self._acts), f"The question names another act ({match[0]})."
        for celex, names in _ACT_NAMES.items():
            # "Directive (EU) 2023/959" was settled by its number.
            if found := names.search(spoken):
                if celex not in self._acts:
                    if named and found[0].lower() == "directive":
                        continue
                    return list(self._acts), (
                        f"The question names another act ({found[0]}), which is not loaded."
                    )
                named.add(celex)
        if not named and (found := _OUTSIDE.search(spoken)):
            return list(self._acts), (f"The question names {found[0]}, which is not loaded.")
        return [celex for celex in self._acts if not named or celex in named], None

    def _weight(self, stem: str) -> float:
        n = self._rarity[stem]
        return math.log(1 + (len(self._chunks) - n + 0.5) / (n + 0.5))

    def _coverage(self, chunk_id: str, terms: Iterable[str]) -> float:
        """The share of the question's words, weighted by rarity, that the passage holds."""
        stems = sorted({_stem(t) for t in terms})
        held = math.fsum(self._weight(s) for s in stems if s in self._stems[chunk_id])
        total = math.fsum(self._weight(s) for s in stems)
        return held / total if total else 1.0

    def _supporting(self, hits: Iterable[Hit], terms: Sequence[str]) -> list[Hit]:
        """The best-covered of the hits that support an answer: rule (b) of the module."""
        subjects = {_stem(t) for t in terms} & self._subjects
        graded = [
            (self._coverage(h.chunk_id, terms), h)
            for h in hits
            if _body(self._chunks[h.chunk_id]) and subjects <= self._by_article[h.celex, h.article]
        ]
        best = max((grade for grade, _ in graded), default=0.0)
        return [h for grade, h in graded if grade == best >= SUPPORT]

    def _consequences(self, hits: Iterable[Hit], terms: Sequence[str]) -> list[Hit]:
        """Passages on penalties, sanctions or enforcement that share most of the question."""
        graded = [
            (self._coverage(h.chunk_id, terms), h)
            for h in hits
            if self._titles[h.chunk_id] & _CONSEQUENCE_TITLES and _body(self._chunks[h.chunk_id])
        ]
        best = max((grade for grade, _ in graded), default=0.0)
        return [h for grade, h in graded if grade == best > 0.5]

    def _mere_mention(self, chunk_id: str, terms: Sequence[str]) -> bool:
        stems = {_stem(t) for t in terms}
        if len(stems) != 1:
            return False
        return not stems <= self._titles[chunk_id] & self._bodies[chunk_id]

    def _missing(self, hits: Sequence[Hit], terms: Sequence[str]) -> str:
        """Why no passage was enough: what the closest one lacks."""
        looked = f"{len(hits)} passages were considered; "
        bodied = [h for h in hits if _body(self._chunks[h.chunk_id])]
        if not bodied:
            return looked + "none has any of: " + ", ".join(terms) + "."
        closest = max(bodied, key=lambda h: self._coverage(h.chunk_id, terms))
        lacks = [t for t in terms if _stem(t) not in self._stems[closest.chunk_id]]
        if lacks:
            return (
                f"{looked}the closest, {closest.celex} {closest.path}, lacks: {', '.join(lacks)}."
            )
        return (
            f"{looked}none that mentions {', '.join(terms)} is in an article titled for it,"
            " so a passing mention cannot be told from an answer."
        )

    def _with_lists(self, chunks: Iterable[Chunk]) -> list[Chunk]:
        """Add the points under any passage that opens a list, in the act's own order."""
        wanted: dict[str, Chunk] = {}
        for chunk in chunks:
            wanted[chunk.chunk_id] = chunk
            if chunk.text.rstrip().endswith(":"):
                for other in self._acts[chunk.celex].chunks:
                    if other.start <= chunk.start or not in_unit(other.path, chunk.path):
                        continue
                    if other.path == chunk.path and not is_deleted_marker(other.text.strip()):
                        break  # the list this passage opens has ended
                    wanted[other.chunk_id] = other
        return sorted(wanted.values(), key=lambda c: self._order[c.chunk_id])

    def _citations(self, chunks: Iterable[Chunk]) -> list[Citation]:
        return [
            Citation(c.celex, c.version, c.path, _body(c))
            for c in self._with_lists(chunks)
            if _body(c)
        ]

    def _scope_problem(
        self, question: str, terms: Sequence[str], scope: Sequence[str], referenced: bool
    ) -> str | None:
        if _JUDGEMENT.search(question):
            return "The question asks for judgement, advice or drafting, which RegCite does not do."
        if _PRICE.search(question):
            return "The question asks for a price or a cost, which RegCite does not give."
        if _ANNEX.search(question):
            return "The question asks about an annex, and annexes are not indexed."
        vocabulary = set().union(*(self._vocabulary[celex] for celex in scope))
        unknown = [t for t in terms if _stem(t) not in vocabulary]
        known = len(terms) - len(unknown)
        if not referenced and known <= 1 and len(unknown) > known:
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
        scope, not_ours = self._scope(question)
        rest = _ACT_NUMBER.sub(" ", _REFERENCE.sub(" ", spelled))
        if references and bare and _BARE_REFERENCE.fullmatch(bare):
            rest = ""
        whole = _topic(rest)
        if not any(h.match == "definition" for h in self._search(whole, scope)):
            # "FuelEU document of compliance" is a term; elsewhere the name only says which act.
            for celex in scope:
                if celex in _ACT_NAMES:
                    rest = _ACT_NAMES[celex].sub(" ", rest)
        terms = _content_terms(rest)
        queries = list(dict.fromkeys(references)) or [_topic(rest)]
        hits = [hit for query in queries for hit in self._search(query, scope)]
        shown = len(hits) if references else MAX_CONSIDERED
        record = self._record(queries, hits, shown, scope)

        problem = not_ours or self._scope_problem(question, terms, scope, bool(references))
        missing = [query for query in queries if references and not self._search(query, scope)]
        if not problem and missing:
            problem = "The indexed text has no " + ", ".join(missing) + "."
        if problem:
            return _refuse(
                question, RefusalReason.OUT_OF_SCOPE, self._explain(problem, scope), record
            )
        if references and 1 < len(scope) < len(self._acts):
            problem = "Several acts are named beside an article number; ask about one at a time."
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain(problem, scope),
                record,
            )
        if not terms and not references:
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain("The question has no words to search for.", scope),
                record,
            )

        if references:
            evidence = self._supporting(hits, terms)
        elif definitions := [h for h in hits if h.match == "definition"]:
            # "Who needs a monitoring plan?": only the term is left to search for, and what the
            # term means does not answer who, when or how.
            words = set(tokenise(question))
            if words & _CIRCUMSTANCE and not words & _DEFINING:
                return _refuse(
                    question,
                    RefusalReason.INSUFFICIENT_EVIDENCE,
                    self._explain(
                        "Only a defined term is left to search for, not its context.", scope
                    ),
                    record,
                )
            evidence = definitions
        else:
            return self._by_topic(question, queries[0], terms, scope, hits)
        citations = self._citations(self._chunks[h.chunk_id] for h in evidence)
        if not citations:
            problem = self._missing(hits[:shown], terms)
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain(problem, scope),
                record,
            )
        return assemble(question, citations, self._acts, record)

    def _by_topic(
        self,
        question: str,
        query: str,
        terms: Sequence[str],
        scope: Sequence[str],
        lexical: list[Hit],
    ) -> Answer:
        hits = self._ranked(query, scope, lexical)
        record = self._record([query], hits, MAX_CONSIDERED, scope)
        considered = hits[:MAX_CONSIDERED]
        evidence = self._supporting(considered, terms)
        evidence = [h for h in evidence if not self._mere_mention(h.chunk_id, terms)]
        evidence = evidence[:MAX_PASSAGES]
        if _CONSEQUENCE.search(question) and len(terms) > 1:
            evidence += self._consequences(hits, terms)[:MAX_PASSAGES]
        citations = self._citations(self._chunks[h.chunk_id] for h in evidence)
        if citations:
            answer = assemble(question, citations, self._acts, record)
        else:
            problem = self._explain(self._missing(considered, terms), scope)
            answer = _refuse(question, RefusalReason.INSUFFICIENT_EVIDENCE, problem, record)
        mode = "hybrid" if self._hybrid else "lexical"
        return replace(answer, retrieval=mode, retrieval_reason=self._retrieval_reason)

    def _explain(self, problem: str, scope: Iterable[str]) -> str:
        return f"{problem} Searched: {', '.join(self._names(scope))}, articles only."


def ask(question: str, root: Path) -> Answer:
    """Load the corpus under ``root`` and answer one question."""
    return Answerer(load_acts(root), load_hybrid).ask(question)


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
    lines.append(f"Retrieval: {answer.retrieval}. {answer.retrieval_reason}")
    lines.append(answer.coverage_note)
    return "\n".join("".join(c if c.isprintable() else " " for c in s) for s in lines) + "\n"
