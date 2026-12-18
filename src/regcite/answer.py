"""Extractive answers: the act's own words, verified, or a refusal. No language model, no network.

Two separate questions are asked (provisional until RC-09 calibrates them on the golden set):

(a) Is the question inside the corpus? It is outside if it asks for something RegCite does not
    give (price or cost, advice, drafting, an annex, an act or article not loaded), or if at most
    one of its content words is used by the searched acts and the unused words outnumber it.
(b) Does this passage support an answer? It does if its article holds every *subject word* of
    the question and the passage, with the article's title, holds at least ``SUPPORT`` of the
    question's content words, each weighted by its rarity. Only the best-covered are quoted.
    A subject word is one that some article's title or some definition uses.

Around (b):
- an article reference selects that unit first;
- a question that asks what a term means, or comes down to a defined term, selects its definition;
  one that only says "as defined in" another act yields to one that has the words;
- a question of one word needs a passage whose title has it: anything else merely mentions it;
- an article without paragraphs yields to a paragraph that also supports an answer, and a point is
  quoted under the words that open its list if they support one too;
- what follows for *someone* (``_falls_on``: a penalty, a breach, an act not done, or "if a company
  ...") quotes, first, the enforcement passages of the act in question (that of the passage ranked
  first): the best-covered if they hold more than half of it, with what else their article states
  of a breach and what follows; or else every such statement of the act, if some passage supports
  an answer;
- what follows for a *thing* ("when a plan does not conform") quotes no penalties unless they are
  asked for too, and prefers, among passages that support it equally, those that say it must be
  put right;
- a question about what falls outside, if nothing else supports an answer and the acts use all of
  its words, quotes what an article titled for scope leaves out.

Passages are ranked by hybrid search (``hybrid``), or by lexical search alone if the model is not
there; the answer says which. Dense search only decides what is considered: (b) is judged on words.

Ordinary English (``_FRAMING``, ``_ORDINARY``) counts in neither. Word endings are folded crudely
(``_stem``). Every act of the manifest is searched, unless the question names some of them.
"""

import hashlib
import json
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from regcite import observe
from regcite.annex import AnnexError, is_annex_path, parse_annexes
from regcite.corpus import CorpusError, load_manifest, raw_path, read_xhtml
from regcite.dense import passage_text
from regcite.model import MODEL_ID, ModelError
from regcite.parse import Chunk, in_unit, is_deleted_marker
from regcite.profiles import DEFAULT, MARITIME_NAMES, PROFILES, Naming, Profile
from regcite.rerank import FETCH, RERANKER_ID, Reranker, Reranking, rerank
from regcite.retriever import LOCAL, Retriever, RetrieverError, open_retriever
from regcite.search import Hit, LexicalIndex, defined_terms, tokenise
from regcite.verify import Citation, ParsedAct, Rejected, by_celex, verify

PROVIDER = "extractive"
MAX_PASSAGES = 3  # lexical passages quoted before their lists are added
MAX_CONSIDERED = 20
NOT_RANKED = "Settled by lookup, definition or scope rules; no passages were ranked by topic."
# Chosen by hand between two questions the tests hold apart, not calibrated (RC-09): "the GHG
# intensity limit for trucks" reaches 0.60 on ships and must be refused; "which voyages are covered
# by the scope" reaches 0.82 and must be answered.
SUPPORT = 2 / 3

COVERAGE_NOTE = (
    "Articles only: annexes and tables are not indexed. Pinned snapshot, not necessarily"
    " current law; only the Official Journal is authentic. Not legal advice."
)
# With --include-annexes (RC-03): what is indexed then, and that the snapshot is still not the law.
COVERAGE_NOTE_ANNEXES = (
    "Articles, and the annex tables listed in docs/ANNEXES.md, one passage per row, indexed from"
    " the pinned snapshot; other annex text and the excluded tables are not indexed. Not"
    " necessarily current law; only the Official Journal is authentic. Not legal advice."
)


def coverage_note(acts: Iterable[ParsedAct]) -> str:
    return COVERAGE_NOTE_ANNEXES if any(a.annex_tables for a in acts) else COVERAGE_NOTE


def fused_by(retriever: str) -> str:
    """How the passages were ranked, as an answer says it."""
    if retriever == LOCAL:
        return f"Lexical and dense ({MODEL_ID}) rankings were fused."
    return f"Full-text and dense ({MODEL_ID}) rankings were fused by {retriever}."


def searched_units(note: str) -> str:
    """What was searched, as a refusal says it."""
    return "articles and indexed annex tables" if note == COVERAGE_NOTE_ANNEXES else "articles only"


# Words that frame a question without saying what it is about.
_FRAMING = frozenset(
    """a about according act all an and any apply applies are article articles as at be by can
    cite contain contained contains content contents cover define defined definition describe
    directive
    did do does eu explain for from give has have how i if in include included includes is it
    kind list many may me mean means mentioned mrv much must need needed needs not of on or our
    paragraph paragraphs point points
    please regulation require required requirement requirements requires say says shall should
    show state stated tell that the their them there these they this to under us was we were
    what when where which who whom whose why will with would you""".split()
)
# Ordinary English that carries no topic. Extend freely: a test keeps out every word that a title
# or a definition uses, so a word added here can never hide a subject of the law.
_ORDINARY = frozenset(
    """actually am anyone became become becomes been being below but came come comes consequence
    consequences could count counted counts currently done else ever exactly fail failed
    failing fails fall falls find finds found gets getting give given gives goes going
    gone got had happen happened happening happens having he his i'm its itself just keep
    keeps knew know known knows let look looks make makes making might my occur occurred
    occurs ok okay out own please quite really seem seems she somebody someone something
    still take takes taking tells then though too treat treated treats turn turns up very
    want wants whether work works yes yet your""".split()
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
# How a question names an act is the profile's (regcite.profiles).
# "the Waste Directive": a word in front that is neither grammar nor one of the profile's names.
_NAMED_ACT = re.compile(r"\b([a-z]+)\s+(?:directive|regulation)\b", re.IGNORECASE)
# Well-known instruments that the acts mention but the manifest does not hold.
_OUTSIDE = re.compile(
    r"\b(?:marpol|solas|unclos|paris agreement|kyoto protocol|csrd|cbam|gdpr|corsia)\b",
    re.IGNORECASE,
)
_ANNEX = re.compile(r"\bannex(?:es)?\b", re.IGNORECASE)
_NAMED_ANNEX = re.compile(r"\bannex\s+([IVXLC]+)([ab]?)\b", re.IGNORECASE)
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
_CONSEQUENCE = re.compile(
    r"\bwhat (?:happens|if)\b|\bconsequences?\b|\bpenalt|\bsanction|\bnon-?complian"
    r"|\bfail(?:s|ed|ing)? to\b",
    re.IGNORECASE,
)
# Whom or what a consequence falls on. Someone: the question names a penalty, a breach, or an act
# not done (the verifier is left out: it finds faults, the penalties are for others).
_PENALTY_WORD = re.compile(
    r"\b(?:penalt|sanction|fine[sd]?\b|expulsion|expelled|detain|detention)", re.IGNORECASE
)
_HAPPENS = re.compile(r"\bwhat (?:happens|if)\b|\bconsequences?\b", re.IGNORECASE)
_LIABLE = re.compile(
    _PENALTY_WORD.pattern
    + r"|\bnon-?complian|\bfail(?:s|ed|ing)? to\b|\bbreach|\binfring|\bviolat|\bexceed"
    r"|(?:\bnot|n't)\s+(?:been\s+)?\w+(?:ed|paid)\b|\b(?:late|missed|missing|overdue|unpaid)\b",
    re.IGNORECASE,
)
# Or whoever must comply is the subject: "if a shipping company ...", not "if a company's plan ...".
_SUBJECT = re.compile(r"\b(?:if|when|where|once|after|to|for|of)\s+(.+)", re.IGNORECASE)
_SOMEONE = re.compile(
    r"(?:(?!(?:of|for|by|in|on|is|are|was|were|does|do|has|that)\b)[\w-]+\s+){0,3}"
    r"(?:company|companies|ships?|shipowners?|operators?|owners?|i|we|you|they)\b"
    r"(?!['\u2019]|\s+(?:(?:monitoring|emissions?|compliance)\s+)?(?:plan|report|document|balance)\b)",
    re.IGNORECASE,
)
# A passage that says a thing must be put right.
_PUT_RIGHT = re.compile(
    r"\b(?:shall|required)\b[^.;]*?\b(?:revis|resubmit|correct|rectif|remed|reassess|amend)",
    re.IGNORECASE,
)
_ENFORCEMENT_TITLE = re.compile(r"\b(?:penalt|sanction|enforcement)", re.IGNORECASE)
_BREACH = re.compile(r"\b(?:fail|infring|breach)", re.IGNORECASE)
_PENALTY = re.compile(r"\b(?:penalt|sanction|expulsion|fine[sd]?\b)", re.IGNORECASE)
# What lies outside an act: asked, and stated.
_OUTSIDE_SCOPE = re.compile(
    r"\b(?:fall|falls|falling|lie|lies|are|is) outside\b|\bexempt|\bexclu[ds]"
    r"|\bnot (?:covered|subject)\b|\b(?:not|n't) apply\b",
    re.IGNORECASE,
)
_OUTSIDE_WORD = re.compile(r"outside|exempt\w*|exclu[ds]\w*|covered|subject")
_LEAVES_OUT = re.compile(r"\bnot apply\b|\bexempt|\bexclu[ds]", re.IGNORECASE)
_SCOPE_TITLE = re.compile(r"\bscope\b", re.IGNORECASE)
# Asking what a term means; what follows is the term, and at most where or for what it is used.
_ASKS_MEANING = re.compile(
    r"^\W*(?:what (?:counts|qualifies) as|what is meant by|what does|how (?:is|are)"
    r"|(?:what is )?the (?:definition|meaning) of|define|what (?:is|are))"
    r"\s+(?:an?\s+|the\s+)?(.+)$",
    re.IGNORECASE,
)
_AFTER_TERM = frozenset("according as for in under within".split())
_ASKED_VERB = frozenset("defined mean".split())
# "'voyage' means voyage as defined in Article 3 ... of Regulation": no meaning of its own.
_REFERRAL = re.compile(
    r"\u2018([^\u2019]+)\u2019[^;]{0,40}? means (?:an? |the )?\1 as defined in ([^;]+)"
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
    row: str = ""
    """For a table row (RC-03): the annex, table, columns, units and row, as the chunk states
    them; "" for an article. Not part of the quote, which is the row's text alone."""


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
    reranked: str = "off"  # "on (model, ms)", or "off" with why, when it was asked for

    def as_dict(self) -> dict[str, Any]:
        shown = asdict(self)
        for claim in shown["claims"]:
            if not claim["row"]:
                del claim["row"]  # an article's claim keeps the shape it always had
        return shown

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, indent=2) + "\n"


def _stem(token: str) -> str:
    for ending, instead in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        root = token.removesuffix(ending)
        if ending == "ed" and root.endswith("e"):
            continue  # "exceed" is whole
        if root != token and len(root) >= 4 - len(instead):
            token = root + instead
            break
    # "conformity" and "conform", "calculation" and "calculating".
    for ending in ("ity", "ion"):
        root = token.removesuffix(ending)
        if root != token and len(root) >= 4:
            return root
    # A doubled consonant stays, so "shipping" is never mistaken for "ship".
    return token.removesuffix("e")


def _falls_on(question: str) -> tuple[bool, bool]:
    """Whether the consequence asked about falls on someone, and whether on a thing."""
    subject = _SUBJECT.search(question)
    thing = subject is not None and not _SOMEONE.match(subject[1])
    if not _LIABLE.search(question):
        return not thing, thing
    both = _PENALTY_WORD.search(question) and _HAPPENS.search(question)
    return True, thing and both is not None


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
        with observe.timed("verification"):
            result = verify(candidate, acts)
        if isinstance(result, Rejected):
            dropped.append(Dropped(candidate.celex, candidate.path, result.reason.value))
            observe.checked(
                observe.Checked(candidate.celex, candidate.path, False, reason=result.reason.value)
            )
            continue
        observe.checked(
            observe.Checked(candidate.celex, result.path, True, result.start, result.end)
        )
        article = result.path.removeprefix("article ").split("(", 1)[0]
        row = ""
        if is_annex_path(result.path):
            row = next(c.heading for c in acts[candidate.celex].chunks if c.path == result.path)
            article = result.path.rsplit(" row ", 1)[0]
        claim = Claim(
            candidate.celex,
            candidate.version,
            article,
            result.path,
            result.text,
            result.start,
            result.end,
            row,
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
        coverage_note(acts.values()),
    )


def _refuse(
    question: str,
    reason: RefusalReason,
    explanation: str,
    search: SearchRecord,
    note: str = COVERAGE_NOTE,
) -> Answer:
    return Answer(
        question,
        Status.REFUSED,
        PROVIDER,
        False,
        (),
        Refusal(reason, explanation),
        (),
        search,
        note,
    )


def load_acts(root: Path, chosen: Profile | None = None, annexes: bool = False) -> list[ParsedAct]:
    """Read every act of the profile's manifest, or none: a missing or altered act is an error.
    Offline. Only the profile's own files are read. With ``annexes`` (``--include-annexes``,
    RC-03), each act also gets a chunk per kept row of its annex tables, from its source XHTML,
    which must normalise to the pinned text."""
    chosen = chosen or PROFILES[DEFAULT]
    texts, problems = [], []
    pinned = load_manifest(root / chosen.manifest)
    for act in pinned:
        path = raw_path(root / chosen.raw, act)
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
    parsed = [ParsedAct.from_text(text, act.celex, act.version) for act, text in texts]
    if not annexes:
        return parsed
    with_tables = []
    for act, articles in zip(pinned, parsed, strict=True):
        xhtml = read_xhtml(root / chosen.xhtml, act)
        try:
            rows = parse_annexes(xhtml, articles.text, act.celex, act.version).chunks
        except AnnexError as error:
            raise CorpusError(str(error)) from error
        with_tables.append(replace(articles, chunks=articles.chunks + rows, annex_tables=True))
    return with_tables


class Answerer:
    """``load`` opens hybrid search, when first needed; without it, search is lexical.
    ``reranker`` opens the reranker, when first needed; without it, nothing is reranked. If it
    cannot be opened, nothing is reranked and the answer says why."""

    def __init__(
        self,
        acts: Iterable[ParsedAct],
        load: Callable[[list[Chunk]], Retriever] | None = None,
        reranker: Callable[[], Reranker] | None = None,
        naming: Naming = MARITIME_NAMES,
    ) -> None:
        self._naming = naming
        self._load = load
        self._hybrid: Retriever | None = None
        self._retrieval_reason = "Lexical search only: hybrid search was not asked for."
        self._open = reranker
        self._rerank_asked = reranker is not None
        self._reranker: Reranker | None = None
        self._rerank_problem = ""
        self.rerankings: list[Reranking] = []  # one per reranked question, in order asked
        self.reranker_load_ms: float | None = None
        self._acts = by_celex(acts)
        self._note = coverage_note(self._acts.values())
        chunks = [c for act in self._acts.values() for c in act.chunks]
        # Annexes with an indexed table, by act: a question may name only these (RC-03).
        self._annexes = {
            (c.celex, c.path.split(" table ", 1)[0]) for c in chunks if is_annex_path(c.path)
        }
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
        # A subject word is one an article's title uses; a table row's description is no title.
        self._subjects = set().union(
            *(t for n, t in self._titles.items() if not is_annex_path(self._chunks[n].path))
        )
        self._defined: dict[tuple[str, ...], str] = {}  # a term's stems, and how it is written
        for c in chunks:
            for term in sorted(defined_terms(c)):
                self._defined.setdefault(tuple(_stem(t) for t in tokenise(term)), term)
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
        # The order considered, by its lexical score; a fused rank, if there is one, stays.
        observe.lexical((h.chunk_id, h.score) for h in hits[:considered])
        return SearchRecord(tuple(queries), len(hits), ids, self._names(scope))

    def _search(self, query: str, scope: Sequence[str]) -> list[Hit]:
        with observe.timed("retrieval"):
            found = self._index.search(query, limit=max(1, len(self._chunks)))
            return [hit for hit in found if hit.celex in scope]

    def _open_hybrid(self) -> Retriever | None:
        if self._load:
            load, self._load = self._load, None
            try:
                with observe.timed("index_load"):
                    self._hybrid = load(list(self._chunks.values()))
                self._retrieval_reason = fused_by(self._hybrid.name)
            except RetrieverError:
                self._load = load  # so that the next question fails too, not turns lexical
                raise
            except ModelError:
                self._retrieval_reason = (
                    "Lexical search only: the embedding model is missing or not the pinned one"
                    " (run scripts/fetch_model.py)."
                )
            except (ImportError, OSError, ValueError) as error:
                self._retrieval_reason = f"Lexical search only: dense search failed: {error}"
        return self._hybrid

    @property
    def rerank_problem(self) -> str:
        """Why reranking was asked for and could not be done; empty if it could."""
        return self._rerank_problem

    def _open_reranker(self) -> Reranker | None:
        if self._open:
            open_it, self._open = self._open, None
            started = time.perf_counter()
            try:
                self._reranker = open_it()
                self.reranker_load_ms = round((time.perf_counter() - started) * 1000, 1)
            except ModelError:
                self._rerank_problem = (
                    f"off: the reranker is missing or not the pinned one (run: {FETCH})"
                )
            except (ImportError, OSError, ValueError) as error:
                self._rerank_problem = f"off: the reranker could not be opened: {error}"
        return self._reranker

    def _reranked(self, question: str, hits: list[Hit]) -> tuple[list[Hit], str]:
        """The fused order, read again by the reranker if there is one; and what to say of it."""
        reranker = self._open_reranker()
        if reranker is None:
            return hits, self._rerank_problem if self._rerank_asked else "off"
        by_id = {h.chunk_id: h for h in hits}
        observe.reranked([h.chunk_id for h in hits])
        try:
            with observe.timed("rerank"):
                order, record = rerank(
                    question,
                    [h.chunk_id for h in hits],
                    lambda name: passage_text(self._chunks[name]),
                    reranker,
                )
        except (OSError, ValueError, RuntimeError) as error:
            return hits, f"off: reranking failed: {error}"
        self.rerankings.append(record)
        return [by_id[name] for name in order], f"on ({RERANKER_ID}, {record.milliseconds:.0f} ms)"

    def _ranked(self, query: str, scope: Sequence[str], lexical: list[Hit]) -> list[Hit]:
        """By fused rank, then what only lexical search found, further down."""
        hybrid = self._open_hybrid()
        if hybrid is None:
            return lexical
        known = {h.chunk_id: h for h in lexical}
        fused = []
        with observe.timed("retrieval"):
            ranked = hybrid.search(query, max(1, len(self._chunks)), scope)
        observe.fused([(h.chunk_id, h.lexical_rank, h.dense_rank, h.score) for h in ranked])
        for h in ranked:
            dense_only = Hit(
                h.chunk_id, h.celex, h.version, h.article, h.path, h.score, "dense", ""
            )
            fused.append(known.pop(h.chunk_id, dense_only))
        return fused + list(known.values())

    def _without_acts(self, question: str, scope: Iterable[str]) -> str:
        text = _ACT_NUMBER.sub(" ", question)
        for celex in scope:
            if celex in self._naming.acts:
                text = self._naming.acts[celex].sub(" ", text)
        return text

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
            if match[1].lower() not in _NO_TOPIC | self._naming.plain:
                return list(self._acts), f"The question names another act ({match[0]})."
        for celex, names in self._naming.acts.items():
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

    def _supporting(
        self, hits: Iterable[Hit], terms: Sequence[str], smallest: bool = False
    ) -> list[Hit]:
        """The best-covered of the hits that support an answer: rule (b) of the module."""
        subjects = {_stem(t) for t in terms} & self._subjects
        graded = [
            (self._coverage(h.chunk_id, terms), h)
            for h in hits
            if _body(self._chunks[h.chunk_id]) and subjects <= self._by_article[h.celex, h.article]
        ]
        supporting = [(grade, h) for grade, h in graded if grade >= SUPPORT]
        if smallest:
            # An undivided article yields where a paragraph supports an answer as well.
            supporting = [(g, h) for g, h in supporting if "(" in h.path] or supporting
        best = max((grade for grade, _ in supporting), default=0.0)
        return [h for grade, h in supporting if grade == best]

    def _enforcement(
        self, terms: Sequence[str], act: str, supported: bool, scope: Sequence[str]
    ) -> list[Chunk]:
        """What the act's enforcement articles say on the question: the best-covered if they hold
        more than half of it, with what else their article states of a breach and what follows
        from it; or else every such statement."""
        chunks = [
            c for c in self._acts[act].chunks if _ENFORCEMENT_TITLE.search(c.heading) and _body(c)
        ]
        grades = {c.chunk_id: self._coverage(c.chunk_id, terms) for c in chunks}
        best = max(grades.values(), default=0.0)
        stated = [c for c in chunks if _BREACH.search(_body(c)) and _PENALTY.search(_body(c))]
        if best > 0.5 and (supported or self._all_known(terms, scope)):
            found = [c for c in chunks if grades[c.chunk_id] == best]
            articles = {c.article for c in found}
            found += [c for c in stated if c.article in articles and c not in found]
        else:
            found = stated if supported else []
        return found[:MAX_PASSAGES]

    def _all_known(self, terms: Sequence[str], scope: Sequence[str]) -> bool:
        vocabulary = set().union(*(self._vocabulary[celex] for celex in scope))
        return all(_stem(t) in vocabulary for t in terms)

    def _left_out(self, terms: Sequence[str], scope: Sequence[str]) -> list[Chunk]:
        """What an article titled for scope leaves out, if it speaks of what was asked about first
        ("which *ships* fall outside ...")."""
        if not terms or not self._all_known(terms, scope):
            return []
        return [
            c
            for c in self._chunks.values()
            if c.celex in scope
            and _SCOPE_TITLE.search(c.heading)
            and _LEAVES_OUT.search(_body(c))
            and _stem(terms[0]) in self._bodies[c.chunk_id]
        ]

    def _opening(self, chunk: Chunk, terms: Sequence[str]) -> Chunk:
        """The words that open the list a point stands in, if they too support an answer."""
        before = [
            c
            for c in self._acts[chunk.celex].chunks
            if c.start < chunk.start
            and c.path != chunk.path
            and in_unit(chunk.path, c.path)
            and c.text.rstrip().endswith(":")
            and "(" in c.path
        ]
        if before and self._coverage(before[-1].chunk_id, terms) >= SUPPORT:
            return before[-1]
        return chunk

    def _asked_term(self, question: str) -> str | None:
        """The defined term whose meaning is asked, as the act writes it."""
        asked = _ASKS_MEANING.match(question)
        if not asked:
            return None
        lead = question[: asked.start(1)].lower()
        words = tokenise(asked[1])
        verb = "what does" in lead or "how " in lead  # needs "mean" or "defined" after the term
        plain = re.search(r"what (?:is|are)\s", lead) and "of" not in lead and "by" not in lead
        for length in range(len(words), 0, -1):
            term = self._defined.get(tuple(_stem(w) for w in words[:length]))
            if term is None:
                continue
            after = words[length:]
            if verb:
                if not after or after[0] not in _ASKED_VERB:
                    continue
                after = after[1:]
            if not after or (after[0] in _AFTER_TERM and not plain):
                return term
        return None

    def _own_meaning(self, definitions: Sequence[Hit]) -> list[Hit]:
        """Leave out a definition that only repeats the term and sends the reader to another act,
        when that act's own definition is among them."""
        acts = {h.celex for h in definitions}

        def refers(hit: Hit) -> bool:
            referral = _REFERRAL.search(self._chunks[hit.chunk_id].text)
            return referral is not None and any(
                (int(number[1]), int(number[2])) in _act_numbers(celex)
                for number in _ACT_NUMBER.finditer(referral[2])
                for celex in acts - {hit.celex}
            )

        return [h for h in definitions if not refers(h)] or list(definitions)

    def supports(self, question: str, celex: str, start: int, end: int) -> bool:
        """Whether the quote at ``start:end`` of the act lies in a passage that supports an
        answer to ``question`` by rule (b) of the module, and is not a mere mention. Used by the
        supervisor's auditor (``supervisor.py``); the extractive path does not call it."""
        if celex not in self._acts:
            return False
        terms = _content_terms(self._without_acts(question, self._acts))
        if not terms:
            return False
        subjects = {_stem(t) for t in terms} & self._subjects
        return any(
            _body(c)
            and subjects <= self._by_article[c.celex, c.article]
            and self._coverage(c.chunk_id, terms) >= SUPPORT
            and not self._mere_mention(c.chunk_id, terms)
            for c in self._acts[celex].chunks
            if c.start < end and start < c.end
        )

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
            if chunk.text.rstrip().endswith(":") and not is_annex_path(chunk.path):
                for other in self._acts[chunk.celex].chunks:
                    if other.start <= chunk.start or not in_unit(other.path, chunk.path):
                        continue
                    if other.path == chunk.path and not is_deleted_marker(other.text.strip()):
                        break  # the list this passage opens has ended
                    wanted[other.chunk_id] = other
        return sorted(wanted.values(), key=lambda c: self._order[c.chunk_id])

    def _citations(self, *groups: Iterable[Chunk]) -> list[Citation]:
        """Group after group, each in the acts' own order."""
        cited = [
            Citation(c.celex, c.version, c.path, _body(c))
            for group in groups
            for c in self._with_lists(group)
            if _body(c)
        ]
        return list(dict.fromkeys(cited))

    def _scope_problem(
        self, question: str, terms: Sequence[str], scope: Sequence[str], referenced: bool
    ) -> str | None:
        if _JUDGEMENT.search(question):
            return "The question asks for judgement, advice or drafting, which RegCite does not do."
        if _PRICE.search(question):
            return "The question asks for a price or a cost, which RegCite does not give."
        if _ANNEX.search(question):
            if not self._annexes:
                return "The question asks about an annex, and annexes are not indexed."
            for named in _NAMED_ANNEX.finditer(question):
                name = f"annex {named[1].upper()}{named[2].lower()}"
                if not any((celex, name) in self._annexes for celex in scope):
                    return (
                        f"The question asks about A{name[1:]}, and none of its tables is indexed"
                        " in the acts searched; only the tables listed in docs/ANNEXES.md are."
                    )
            naming = {"annex", "annexes"} | {
                m[0].split()[-1].lower() for m in _NAMED_ANNEX.finditer(question)
            }
            if terms and set(terms) <= naming:
                return (
                    "The question asks about an annex as a whole; only the rows of its tables"
                    " are indexed, so a question must ask what a row states."
                )
        vocabulary = set().union(*(self._vocabulary[celex] for celex in scope))
        unknown = [t for t in terms if _stem(t) not in vocabulary]
        known = len(terms) - len(unknown)
        if not referenced and known <= 1 and len(unknown) > known:
            return "The indexed text never uses: " + ", ".join(unknown) + "."
        return None

    def declines(self, question: str) -> Answer | None:
        """The refusal, if the question asks for what RegCite never gives or names an act that is
        not loaded, whoever were to answer it."""
        scope, not_ours = self._scope(question)
        problem = not_ours or self._scope_problem(question, (), scope, referenced=True)
        if problem is None:
            return None
        record = self._record((), (), 0, scope)
        explanation = self._explain(problem, scope)
        return _refuse(question, RefusalReason.OUT_OF_SCOPE, explanation, record, self._note)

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
                if celex in self._naming.acts:
                    rest = self._naming.acts[celex].sub(" ", rest)
        terms = _content_terms(rest)
        if not references:
            # "FuelEU document of compliance" is a term, act name and all.
            spoken = self._without_acts(question, scope)
            if term := self._asked_term(question) or self._asked_term(spoken):
                rest, terms = term, _content_terms(term)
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
                question,
                RefusalReason.OUT_OF_SCOPE,
                self._explain(problem, scope),
                record,
                self._note,
            )
        if references and 1 < len(scope) < len(self._acts):
            problem = "Several acts are named beside an article number; ask about one at a time."
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain(problem, scope),
                record,
                self._note,
            )
        if not terms and not references:
            return _refuse(
                question,
                RefusalReason.INSUFFICIENT_EVIDENCE,
                self._explain("The question has no words to search for.", scope),
                record,
                self._note,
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
                    self._note,
                )
            evidence = self._own_meaning(definitions)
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
                self._note,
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
        hits, reranked = self._reranked(question, self._ranked(query, scope, lexical))
        record = self._record([query], hits, MAX_CONSIDERED, scope)
        considered = hits[:MAX_CONSIDERED]
        on_someone = on_thing = False
        if _CONSEQUENCE.search(question) and len(terms) > 1:
            on_someone, on_thing = _falls_on(question)
        if on_thing:
            # Asked for too, a penalty is looked for where penalties are, not beside the duty.
            duty = [t for t in terms if not _PENALTY_WORD.match(t)]
            evidence = self._supporting(considered, duty, smallest=True)
            # Ties only: no passage with less support gets in.
            put_right = [h for h in evidence if _PUT_RIGHT.search(self._chunks[h.chunk_id].text)]
            evidence = put_right or evidence
        else:
            evidence = self._supporting(considered, terms, smallest=True)
        evidence = [h for h in evidence if not self._mere_mention(h.chunk_id, terms)]
        evidence = evidence[:MAX_PASSAGES]
        groups = [[self._opening(self._chunks[h.chunk_id], terms) for h in evidence]]
        if considered and on_someone:
            groups.insert(0, self._enforcement(terms, considered[0].celex, bool(evidence), scope))
        if not any(groups) and _OUTSIDE_SCOPE.search(question):
            about = [t for t in terms if not _OUTSIDE_WORD.fullmatch(t)]
            groups = [self._left_out(about, scope)]
        citations = self._citations(*groups)
        if citations:
            answer = assemble(question, citations, self._acts, record)
        else:
            problem = self._explain(self._missing(considered, terms), scope)
            answer = _refuse(
                question, RefusalReason.INSUFFICIENT_EVIDENCE, problem, record, self._note
            )
        mode = "hybrid" if self._hybrid else "lexical"
        return replace(
            answer, retrieval=mode, retrieval_reason=self._retrieval_reason, reranked=reranked
        )

    def _explain(self, problem: str, scope: Iterable[str]) -> str:
        units = searched_units(self._note)
        return f"{problem} Searched: {', '.join(self._names(scope))}, {units}."


def ask(
    question: str,
    root: Path,
    reranker: Callable[[], Reranker] | None = None,
    chosen: Profile | None = None,
    annexes: bool = False,
) -> Answer:
    """Load the profile's corpus under ``root`` and answer one question."""
    chosen = chosen or PROFILES[DEFAULT]
    return answerer_for(chosen, load_acts(root, chosen, annexes), reranker).ask(question)


def answerer_for(
    chosen: Profile,
    acts: Iterable[ParsedAct],
    reranker: Callable[[], Reranker] | None = None,
) -> "Answerer":
    """An answerer for the profile: its acts, its own vectors, and how its acts are named."""
    return Answerer(acts, hybrid_loader(chosen), reranker, chosen.naming)


def hybrid_loader(chosen: Profile) -> Callable[[list[Chunk]], Retriever]:
    """Opens the retriever ``REGCITE_RETRIEVER`` selects; unset, the local index."""

    def load(chunks: list[Chunk]) -> Retriever:
        return open_retriever(chunks, chosen)

    return load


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
        lines += [f"    {line}" for line in claim.row.split("\n") if claim.row]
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
    lines.append(f"Reranked: {answer.reranked}")
    lines.append(answer.coverage_note)
    return "\n".join("".join(c if c.isprintable() else " " for c in s) for s in lines) + "\n"
