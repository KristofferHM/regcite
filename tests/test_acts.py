"""Every act: the corpus is what the manifest says, and each act is parsed whole. The three acts of
the maritime profile, and every act of maritime-wide (2026-12-14), which holds them unchanged."""

import hashlib
import importlib.util
import math
import re
from pathlib import Path

import pytest
import yaml

import regcite.answer as answering
from regcite.answer import _ORDINARY, Answer, Answerer, RefusalReason, Status, _stem, load_acts
from regcite.corpus import CorpusError, load_manifest
from regcite.parse import gaps, parse_act, rejoin
from regcite.profiles import MARITIME_WIDE_NAMES, PROFILES
from regcite.verify import Citation, ParsedAct, Reason, Rejected, Verified, by_celex, verify
from tests import added_acts
from tests.conftest import MRV, ROOT

ETS = "32003L0087"
FUELEU = "32023R1805"

# From the id="art_N" elements of the pinned XHTML, read on 2026-12-02. Repealed articles
# (such as 3e and 3f) have no such element.
ETS_ARTICLES = (
    "1 2 3 3a 3b 3c 3d 3g 3ga 3gb 3gc 3gd 3ge 3gf 3gg 3h 4 5 6 7 8 9 9a 10 10a 10b 10c 10ca 10d "
    "10e 10f 11 11a 11b 12 13 14 15 15a 16 17 18 18a 18b 19 20 21 21a 22 22a 23 24 24a 25 25a 26 "
    "27 27a 28 28a 28b 28c 29 29a 30 30a 30b 30c 30d 30e 30f 30g 30h 30i 30j 30k 30l 30m 31 32 33"
).split()
MRV_ARTICLES = (
    "1 2 3 4 5 6 7 8 9 10 11 11a 12 13 14 15 16 17 18 19 20 21 22 22a 23 24 25 26"
).split()
ARTICLES = {ETS: ETS_ARTICLES, MRV: MRV_ARTICLES, FUELEU: [str(n) for n in range(1, 33)]}
FLOOR = {ETS: (81, 600), MRV: (28, 219), FUELEU: (32, 300)}  # articles, chunks
WHERE_BODY_ENDS = {
    ETS: "ANNEX I\n",
    MRV: "This Regulation shall be",
    FUELEU: "This Regulation shall be",
}
# The three acts above open their body with CHAPTER I; the acts maritime-wide adds (2026-12-14)
# are written down, line for line, in tests/added_acts.py.
ARTICLES |= added_acts.ARTICLES
FLOOR |= added_acts.FLOOR
WHERE_BODY_ENDS |= {celex: line + "\n" for celex, line in added_acts.BODY_ENDS.items()}

each_act = pytest.mark.parametrize("celex", list(ARTICLES))


WIDE = PROFILES["maritime-wide"]


@pytest.fixture(scope="module")
def every() -> dict[str, ParsedAct]:
    """Every act of maritime-wide: the three maritime acts and the 45 added on 2026-12-14."""
    return {act.celex: act for act in load_acts(ROOT, WIDE)}


@pytest.fixture(scope="module")
def answerer(acts: dict[str, ParsedAct]) -> Answerer:
    return Answerer(acts.values())


@pytest.fixture(scope="module")
def whole(every: dict[str, ParsedAct]) -> Answerer:
    """The answerer over maritime-wide, as ``regcite ask --corpus maritime-wide`` loads it."""
    return Answerer(every.values(), naming=MARITIME_WIDE_NAMES)


# RC-01b: the corpus is what the manifest says.


def test_manifest_acts_are_exactly_what_the_answerer_indexes(
    answerer: Answerer, whole: Answerer
) -> None:
    # Read without our own loader, so that a fault in it cannot hide an act.
    document = yaml.safe_load((ROOT / "corpus" / "manifest.yaml").read_text(encoding="utf-8"))
    pinned = [entry["celex"] for entry in document["acts"]]
    assert answerer.acts() == pinned == [ETS, MRV, FUELEU]
    wide = yaml.safe_load((ROOT / WIDE.manifest).read_text(encoding="utf-8"))
    widely = [entry["celex"] for entry in wide["acts"]]
    assert whole.acts() == widely
    assert wide["acts"][:3] == document["acts"]
    # A new act needs its articles written down here before this passes.
    assert set(widely) == set(ARTICLES) == set(FLOOR) == set(WHERE_BODY_ENDS)


@each_act
def test_loaded_text_is_the_pinned_text(every: dict[str, ParsedAct], celex: str) -> None:
    pinned = {a.celex: a for a in load_manifest(ROOT / WIDE.manifest)}[celex]
    assert every[celex].version == pinned.version
    assert hashlib.sha256(every[celex].text.encode("utf-8")).hexdigest() == pinned.sha256


def test_one_lost_act_stops_the_load(tmp_path: Path) -> None:
    (tmp_path / "corpus").mkdir()
    (tmp_path / "data" / "raw").mkdir(parents=True)
    manifest = ROOT / "corpus" / "manifest.yaml"
    (tmp_path / "corpus" / "manifest.yaml").write_bytes(manifest.read_bytes())
    for celex in (ETS, MRV):
        content = (ROOT / "data" / "raw" / f"{celex}.txt").read_bytes()
        (tmp_path / "data" / "raw" / f"{celex}.txt").write_bytes(content)
    with pytest.raises(CorpusError, match=f"{FUELEU}: missing"):
        load_acts(tmp_path)


def test_fetch_that_silently_loses_an_act_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = importlib.util.spec_from_file_location("fetch", ROOT / "scripts" / "fetch_corpus.py")
    assert spec
    assert spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def loses_fueleu(acts: list[object], root: Path) -> list[str]:
        for celex in (ETS, MRV):
            content = (ROOT / "data" / "raw" / f"{celex}.txt").read_bytes()
            (root / f"{celex}.txt").write_bytes(content)
        return []  # claims that all went well

    monkeypatch.setattr(script, "fetch", loses_fueleu)
    assert script.main(["--raw", str(tmp_path)]) == 1
    assert f"{FUELEU}: missing" in capsys.readouterr().err


# RC-02b: every act parsed whole.


@each_act
def test_no_article_is_missing_or_invented(every: dict[str, ParsedAct], celex: str) -> None:
    act = every[celex]
    assert act.articles() == ARTICLES[celex]
    articles, chunks = FLOOR[celex]
    assert len(act.articles()) >= articles
    assert len(act.chunks) >= chunks


@each_act
def test_lossless_byte_for_byte(every: dict[str, ParsedAct], celex: str) -> None:
    act = every[celex]
    between = gaps(act.text, act.chunks)
    pieces = [(c.start, c.text) for c in act.chunks]
    pieces += [(start, act.text[start:end]) for start, end in between]
    raw = (ROOT / WIDE.raw / f"{celex}.txt").read_bytes()
    assert "".join(text for _, text in sorted(pieces)).encode("utf-8") == raw
    # What may stand outside the chunks: front matter, headings, and everything after the body.
    front, *headings, back = [act.text[start:end] for start, end in between]
    if celex in added_acts.FRONT_ENDS:
        assert front.endswith(f"\n{added_acts.FRONT_ENDS[celex]}\n")
    else:
        assert re.search(r"CHAPTER I\n.+\n$", front, re.IGNORECASE)
    assert back.startswith(WHERE_BODY_ENDS[celex])
    for heading in headings:
        lines = heading.splitlines()
        assert len(lines) in {2, 4}
        # TITLE: 2002/59/EC and 1257/2013 are divided into Titles, not Chapters.
        kinds = r"(CHAPTER|SECTION|TITLE) [IVX0-9]+[a-z]?"
        assert all(re.fullmatch(kinds, x, re.I) for x in lines[::2])


@each_act
def test_chunk_metadata(every: dict[str, ParsedAct], celex: str) -> None:
    act = every[celex]
    assert len({c.chunk_id for c in act.chunks}) == len(act.chunks)
    for chunk in act.chunks:
        assert act.text[chunk.start : chunk.end] == chunk.text
        assert (chunk.celex, chunk.version) == (celex, act.version)
        assert f"Article {chunk.article}\n{chunk.heading}\n" in act.text
        paragraph, point = r"(\([0-9]+(-?[a-z]+)?\))?", r"\(([a-z]+|[0-9]+)\)(\.[0-9]+)?"
        sub = r"(\([ivx]+\))?"
        # A lettered list under a numbered point, (2)(a), as in lists of definitions.
        lettered = r"\([0-9]+\)(\.[0-9]+)?\([a-z]\)"
        assert re.fullmatch(
            rf"article {chunk.article}{paragraph}({point}{sub}|{lettered})?", chunk.path
        )


@each_act
def test_no_labelled_unit_has_two_openings(every: dict[str, ParsedAct], celex: str) -> None:
    """A path may come back for unlabelled text, never for a second unit with a label."""
    opened = [
        chunk.path
        for chunk in every[celex].chunks
        if re.match(r"\(([a-z]+|[0-9]+)\) |[0-9]+(-?[a-z]+)?\. ", chunk.text)
    ]
    assert len(opened) == len(set(opened))


@each_act
def test_every_chunk_is_quotable_under_its_own_path(
    every: dict[str, ParsedAct], celex: str
) -> None:
    act = every[celex]
    for chunk in act.chunks:
        quote = chunk.text.strip()
        result = verify(Citation(celex, act.version, chunk.path, quote), every)
        if isinstance(result, Verified):
            assert act.text[result.start : result.end] == quote
        else:
            # A deletion mark or a few words are too short to be evidence, a formula is an image.
            assert result.reason in {Reason.QUOTE_TOO_SHORT, Reason.CONTAINS_PLACEHOLDER}
            assert len(quote) < 15 or "[image]" in quote


def test_ets_article_30d_4_restarts_its_list(acts: dict[str, ParsedAct]) -> None:
    """The real duplicate label: two lists, (a)-(g) and (a)-(e), in one paragraph."""
    act = acts[ETS]
    points = [(c.path, c.text) for c in act.chunks if c.path.startswith("article 30d(4)(")]
    first = [f"article 30d(4)({x})" for x in "abcdefg"]
    second = [f"article 30d(4)({x}).2" for x in "abcde"]
    assert [path for path, _ in points] == first + second
    texts = dict(points)
    assert texts["article 30d(4)(a)"] == "(a) for 2026, EUR 4 000 000 000 ;\n"
    assert texts["article 30d(4)(a).2"] == "(a) for 2028, EUR 11 400 000 000 ;\n"
    good = Citation(ETS, act.version, "article 30d(4)(a).2", "for 2028, EUR 11 400 000 000")
    assert isinstance(verify(good, acts), Verified)
    wrong = Citation(ETS, act.version, "article 30d(4)(a)", "for 2028, EUR 11 400 000 000")
    result = verify(wrong, acts)
    assert isinstance(result, Rejected)
    assert result.reason == Reason.FOUND_ELSEWHERE
    assert result.found_in == ("article 30d(4)(a).2",)
    assert "".join(c.text for c in act.chunks if c.article == "30d") == rejoin(act.chunks, "30d")
    assert [c.path for c in act.chunks if ".2" in c.path.split(" ")[1]] == second


def paths(body: str) -> list[str]:
    return [c.path for c in parse_act(f"Article 1\nTitle\n{body}", ETS, "v")][1:]


def test_second_list_keeps_its_number_for_all_its_points() -> None:
    body = "1. A:\n(a) x\nText:\n(a) y:\n(i) s\n(b) z\nText:\n(a) w\n2. B:\n(a) v\n"
    assert paths(body) == [
        "article 1(1)",
        "article 1(1)(a)",
        "article 1(1)",
        "article 1(1)(a).2",
        "article 1(1)(a).2(i)",
        "article 1(1)(b).2",
        "article 1(1)",
        "article 1(1)(a).3",
        "article 1(2)",
        "article 1(2)(a)",
    ]


def test_list_that_goes_on_after_text_is_not_a_second_list() -> None:
    assert paths("1. A:\n(a) x\nText\n(b) y\n")[-1] == "article 1(1)(b)"


@pytest.mark.parametrize(
    "body",
    [
        "1. A:\n(a) x\n(a) y\n",  # no text between: not a new list
        "1. A:\n(a) x\n\u2014\u2014\u2014\n(a) y\n",  # a deletion mark is not text
        "1. A:\n(a) x\n(b) y\nText\n(b) z\n",  # a list does not start at (b)
        "1. A\nText\n1. B\n",  # paragraphs never repeat
    ],
)
def test_any_other_repeat_is_a_misparse_and_raises(body: str) -> None:
    with pytest.raises(ValueError, match="twice"):
        paths(body)


def test_deletion_mark_does_not_end_a_list() -> None:
    body = "1. L:\n(a) s:\n(i) x\n\u2014\u2014\u2014\n(ii) z\n(b) y\n"
    assert paths(body) == [
        "article 1(1)",
        "article 1(1)(a)",
        "article 1(1)(a)(i)",
        "article 1(1)",  # the mark itself
        "article 1(1)(a)(ii)",
        "article 1(1)(b)",
    ]


def test_inserted_paragraphs_before_and_after(acts: dict[str, ParsedAct]) -> None:
    found = [c.path for c in acts[ETS].chunks if c.path.startswith("article 12(3")]
    for label in ("3", "3-e", "3-d", "3-c", "3-b", "3-a", "3a", "3b"):
        assert f"article 12({label})" in found


def test_numeric_points(acts: dict[str, ParsedAct]) -> None:
    found = [c.path for c in acts[FUELEU].chunks if c.article == "3"]
    assert found == ["article 3", *(f"article 3({n})" for n in range(1, 43))]
    # Since 2026-12-14 a lettered list under a numbered point is read, in sequence from (a)
    # (2013/1257, 2023/1804 and others define terms this way); any other letter still stops it.
    assert paths("(1) x:\n(a) y\n(b) z\n(2) w\n") == [
        "article 1(1)",
        "article 1(1)(a)",
        "article 1(1)(b)",
        "article 1(2)",
    ]
    with pytest.raises(ValueError, match="numeric point"):
        paths("(1) x:\n(b) y\n")
    with pytest.raises(ValueError, match="numeric point"):
        paths("(1) x:\n(a) y\n(c) z\n")


# Questions reach the right act.


def check_claims(answer: Answer, acts: dict[str, ParsedAct], celex: str) -> None:
    assert answer.status == Status.ANSWERED
    assert answer.dropped == ()
    for claim in answer.claims:
        assert claim.celex == celex
        assert acts[celex].text[claim.start : claim.end] == claim.quote
        cited = Citation(celex, claim.version, claim.path, claim.quote)
        assert isinstance(verify(cited, by_celex(acts.values())), Verified)


def test_ets_question_is_answered_from_the_ets_directive(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    answer = answerer.ask("What does Article 16(3) of the ETS Directive say?")
    check_claims(answer, acts, ETS)
    assert [c.path for c in answer.claims] == ["article 16(3)"]
    assert "excess emissions penalty shall be EUR 100" in answer.claims[0].quote
    assert answer.search.acts == ("32003L0087 (02003L0087-20240301)",)


def test_fueleu_question_is_answered_from_fueleu(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    answer = answerer.ask("What is a compliance deficit under FuelEU?")
    check_claims(answer, acts, FUELEU)
    assert [c.path for c in answer.claims] == ["article 3(37)"]


@pytest.mark.parametrize(
    ("question", "celex", "path"),
    [
        ("What is a shipping company?", ETS, "article 3(w)"),  # no act named
        ("What is the FuelEU document of compliance?", FUELEU, "article 3(28)"),
        ("What does Article 6(1) of Directive 2003/87/EC require?", ETS, "article 6(1)"),
        ("What does Article 4(2) of Regulation (EU) 2023/1805 say?", FUELEU, "article 4(2)"),
        ("What does Article 6(4) of the MRV Regulation say?", MRV, "article 6(4)"),
        ("Article 12(3-e) ETS", ETS, "article 12(3-e)"),
    ],
)
def test_named_act_is_the_act_quoted(
    answerer: Answerer, acts: dict[str, ParsedAct], question: str, celex: str, path: str
) -> None:
    answer = answerer.ask(question)
    check_claims(answer, acts, celex)
    assert answer.claims[0].path == path


def test_repeated_label_is_answered_with_both_readings(answerer: Answerer) -> None:
    answer = answerer.ask("Article 30d(4)(a) of the ETS Directive")
    assert [c.path for c in answer.claims] == ["article 30d(4)(a)", "article 30d(4)(a).2"]


def test_reference_without_an_act_quotes_every_act_that_has_it(answerer: Answerer) -> None:
    answer = answerer.ask("Article 6(1)")
    assert {(c.celex, c.path) for c in answer.claims if c.path == "article 6(1)"} == {
        (ETS, "article 6(1)"),
        (MRV, "article 6(1)"),
        (FUELEU, "article 6(1)"),
    }


def test_missing_article_is_missing_even_if_another_act_has_it(answerer: Answerer) -> None:
    answer = answerer.ask("What does Article 30d of the MRV Regulation say?")
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.OUT_OF_SCOPE
    assert "no article 30d" in answer.refusal.explanation


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("What does the Waste Directive require?", "another act"),
        ("What does Article 5 of the Implementing Regulation say?", "another act"),
        ("What does Regulation (EU) 2023/956 say?", "2023/956"),
        ("When does the B2B e-invoicing mandate bite in Norway?", "never uses"),
        ("What does Annex I of FuelEU say?", "annexes are not indexed"),
        ("What does MRV say about pooling?", "never uses: pooling"),
        ("Article 3e of the ETS Directive", "no article 3e"),  # repealed
    ],
)
def test_still_out_of_scope(answerer: Answerer, question: str, words: str) -> None:
    answer = answerer.ask(question)
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.OUT_OF_SCOPE
    assert words in answer.refusal.explanation


def test_article_number_with_two_acts_named_is_not_guessed(answerer: Answerer) -> None:
    answer = answerer.ask("Article 12 of MRV and the ETS")
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.INSUFFICIENT_EVIDENCE
    assert "one at a time" in answer.refusal.explanation


def test_deletion_marks_are_not_quoted(answerer: Answerer) -> None:
    for article in ("3c", "10", "12", "25"):
        answer = answerer.ask(f"Article {article} of the ETS Directive")
        assert answer.claims
        assert not any(c.quote.endswith("\u2014\u2014") for c in answer.claims)
        assert answer.dropped == ()


# The refusal gate: what is outside the corpus, and what a passage supports.


def refusal_of(answer: Answer, reason: RefusalReason) -> str:
    assert answer.status == Status.REFUSED
    assert answer.claims == ()
    assert answer.refusal is not None
    assert answer.refusal.reason == reason
    return answer.refusal.explanation


def test_ets_scope_question_is_answered(answerer: Answerer, acts: dict[str, ParsedAct]) -> None:
    answer = answerer.ask("Which voyages are covered by the ETS scope for maritime transport?")
    check_claims(answer, acts, ETS)
    assert [c.path for c in answer.claims] == ["article 3ga(1)"]
    assert "fifty percent (50 %) of the emissions from ships" in answer.claims[0].quote


def test_ordinary_verb_does_not_make_a_question_out_of_scope(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    answer = answerer.ask("What happens if a ship exceeds its GHG intensity limit?")
    check_claims(answer, acts, FUELEU)
    # What follows from missing the limit, then the limit.
    assert [c.path for c in answer.claims] == ["article 23(1)", "article 23(2)", "article 4(1)"]


@pytest.mark.parametrize(
    ("question", "reason", "words"),
    [
        ("What does MARPOL say?", RefusalReason.OUT_OF_SCOPE, "MARPOL, which is not loaded"),
        (
            "What does MARPOL require on ship electrical power demand?",
            RefusalReason.OUT_OF_SCOPE,
            "MARPOL, which is not loaded",
        ),
        # Not on the list of outside instruments, or asked of an act that mentions one.
        ("What does FuelEU say about MARPOL?", RefusalReason.INSUFFICIENT_EVIDENCE, "passing"),
        ("What does MEPC say?", RefusalReason.INSUFFICIENT_EVIDENCE, "passing"),
        ("Tell me about hydrogen", RefusalReason.INSUFFICIENT_EVIDENCE, "passing"),
    ],
)
def test_passing_mention_is_not_an_answer(
    answerer: Answerer, question: str, reason: RefusalReason, words: str
) -> None:
    assert words in refusal_of(answerer.ask(question), reason)


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("How much ETS allowance does a Klaipeda\u2013Karlshamn crossing cost in 2026?", "cost"),
        ("How much does an allowance cost?", "cost"),  # every word is in the acts
        ("What is the price of an allowance?", "price"),
        ("Should I appeal the verifier's decision, and what would it cost?", "advice"),
        ("What does Article 99 of FuelEU say?", "no article 99"),
        ("What does the Waste Directive require?", "another act"),
        ("What does Regulation (EU) 2023/956 say?", "2023/956"),
        ("Who bakes bread?", "never uses: bakes, bread"),
    ],
)
def test_correct_refusals_still_refuse(answerer: Answerer, question: str, words: str) -> None:
    assert words in refusal_of(answerer.ask(question), RefusalReason.OUT_OF_SCOPE)


@pytest.mark.parametrize(
    ("question", "lacks"),
    [
        ("What is the GHG intensity limit for trucks?", "trucks"),  # in no act
        ("What is the GHG intensity limit for aircraft?", "aircraft"),  # in another act
        ("What happens if a ship steals a cargo of bananas?", "steals, bananas"),
        ("How much of a voyage's emissions is covered on a Klaipeda-Karlshamn crossing?", "klai"),
    ],
)
def test_passage_about_another_subject_is_not_support(
    answerer: Answerer, question: str, lacks: str
) -> None:
    explanation = refusal_of(answerer.ask(question), RefusalReason.INSUFFICIENT_EVIDENCE)
    assert re.search(rf"lacks: .*{lacks}", explanation)
    assert "Searched:" in explanation


def test_one_word_question_quotes_the_article_titled_for_it(answerer: Answerer) -> None:
    answer = answerer.ask("What are the FuelEU penalties?")
    assert {c.article for c in answer.claims} == {"23"}


def test_ordinary_words_are_never_words_of_a_title_or_a_definition(answerer: Answerer) -> None:
    assert {"happens", "its"} <= _ORDINARY
    assert not {word for word in _ORDINARY if _stem(word) in answerer._subjects}


def test_question_about_costs_in_an_act_is_not_a_price_question(answerer: Answerer) -> None:
    answer = answerer.ask("What does Article 3gc of the ETS Directive say about costs?")
    assert answer.status == Status.ANSWERED


# Rules, each from a class of failure the harness found. The questions here are not golden items.


def test_support_threshold_from_both_sides(
    answerer: Answerer, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = "Which voyages are covered by the ETS scope for maritime transport?"
    (claim,) = answerer.ask(question).claims
    chunk = next(
        c for c in answerer._chunks.values() if (c.celex, c.path) == (claim.celex, claim.path)
    )
    terms = ["voyages", "covered", "scope", "maritime", "transport"]
    coverage = answerer._coverage(chunk.chunk_id, terms)
    assert answering.SUPPORT == 2 / 3
    assert 0.8 < coverage < 0.85
    monkeypatch.setattr(answering, "SUPPORT", coverage)  # exactly enough
    assert answerer.ask(question).status == Status.ANSWERED
    monkeypatch.setattr(answering, "SUPPORT", math.nextafter(coverage, 1))  # a hair too little
    refusal_of(answerer.ask(question), RefusalReason.INSUFFICIENT_EVIDENCE)


def test_word_forms_are_the_same_word() -> None:
    assert len({_stem(w) for w in ("conform", "conforms", "conformity", "conformities")}) == 1
    assert len({_stem(w) for w in ("calculated", "calculating", "calculation")}) == 1
    assert _stem("shipping") != _stem("ship")


@pytest.mark.parametrize(
    ("question", "celex", "paths"),
    [
        # FuelEU says only "voyage as defined in" MRV.
        ("What is a voyage?", MRV, ["article 3(c)"]),
        ("What is meant by a voyage?", MRV, ["article 3(c)"]),
        ("What is the definition of gross tonnage?", MRV, ["article 3(e)"]),
        # Asked of FuelEU, its own words are the answer.
        ("What does voyage mean under FuelEU?", FUELEU, ["article 3(11)"]),
        ("What counts as a containership?", FUELEU, ["article 3(31)"]),
    ],
)
def test_meaning_comes_from_the_act_that_defines_it(
    answerer: Answerer, question: str, celex: str, paths: list[str]
) -> None:
    claims = answerer.ask(question).claims
    assert [(c.celex, c.path) for c in claims] == [(celex, p) for p in paths]


def test_definition_by_another_term_is_kept(answerer: Answerer) -> None:
    """MRV: 'company' means the *shipping company* as defined in the ETS Directive."""
    found = {(c.celex, c.path) for c in answerer.ask("What is a company?").claims}
    assert found == {(MRV, "article 3(d)"), (FUELEU, "article 3(13)")}


def test_question_about_a_defined_term_is_not_a_question_about_its_meaning(
    answerer: Answerer,
) -> None:
    answer = answerer.ask("What is the penalty for a ship at berth?")
    assert [(c.celex, c.article) for c in answer.claims] == [(FUELEU, "23")]


def test_paragraph_is_preferred_to_an_undivided_article(answerer: Answerer) -> None:
    """Article 8 of MRV and a point of 9(1) both support this; the point comes with its list."""
    answer = answerer.ask("Which emissions must the report show for each voyage?")
    paths = [c.path for c in answer.claims]
    assert paths[:2] == ["article 9(1)", "article 9(1)(a)"]
    assert "article 8" not in paths
    # With no paragraph to prefer, the undivided article is the answer.
    whole = answerer.ask("What does MRV say about the obligation to carry a valid document?")
    assert "article 18" in [c.path for c in whole.claims]


@pytest.mark.parametrize(
    ("question", "celex", "first", "also"),
    [
        (
            "What happens if an operator fails to surrender allowances?",
            ETS,
            "article 16(1)",
            "article 16(3)",
        ),
        (
            "What are the consequences if a company does not submit the emissions report?",
            MRV,
            "article 20(1)",
            "article 20(3)",
        ),
    ],
)
def test_consequences_come_before_obligations(
    answerer: Answerer, question: str, celex: str, first: str, also: str
) -> None:
    claims = answerer.ask(question).claims
    assert (claims[0].celex, claims[0].path) == (celex, first)
    assert also in [c.path for c in claims]
    articles = [c.article for c in claims]
    assert articles == sorted(articles, key=lambda a: a != articles[0])  # enforcement, then rest


@pytest.mark.parametrize(
    "question",
    [
        "What happens if the verifier finds that the monitoring plan is not in conformity?",
        "What happens if a company's monitoring plan does not conform?",
        "What are the consequences when the monitoring plan is non-conforming under MRV?",
        "Under MRV, what happens to a monitoring plan with non-conformities?",
    ],
)
def test_what_happens_to_a_plan_is_the_duty_to_revise_it(answerer: Answerer, question: str) -> None:
    claims = answerer.ask(question).claims
    assert (MRV, "article 13(1)") in [(c.celex, c.path) for c in claims]
    assert not any("penalt" in c.quote or "expulsion" in c.quote for c in claims)


def test_penalty_does_not_displace_the_duty_when_both_are_asked(answerer: Answerer) -> None:
    claims = answerer.ask(
        "Under MRV, what happens and which penalties apply when a monitoring plan does not conform?"
    ).claims
    paths = [c.path for c in claims]
    assert paths[0] == "article 20(1)"
    assert "article 13(1)" in paths


@pytest.mark.parametrize(
    ("question", "on_someone", "on_thing"),
    [
        ("What happens if a company submits nothing?", True, False),
        ("What happens if a shipping company is idle?", True, False),
        ("What happens if a company reports wrongly?", True, False),
        ("What happens to ships that ignore this?", True, False),
        ("What happens if the report is not submitted?", True, False),
        ("What happens if allowances aren't surrendered?", True, False),
        ("What happens if the limit is exceeded?", True, False),
        ("What is the penalty for a defective plan?", True, False),
        ("What happens if a company's plan is defective?", False, True),
        ("What happens if a company monitoring plan is defective?", False, True),
        ("What happens if the plan of a ship is defective?", False, True),
        ("What happens when a verifier finds an error?", False, True),
        ("What happens, and what is the fine, if a plan is defective?", True, True),
    ],
)
def test_whom_or_what_a_consequence_falls_on(
    question: str, on_someone: bool, on_thing: bool
) -> None:
    assert answering._falls_on(question) == (on_someone, on_thing)


def test_passage_with_less_support_is_not_preferred_for_its_duty(answerer: Answerer) -> None:
    """Nothing that supports an answer says "revise" here, so what supports it is quoted."""
    answer = answerer.ask("What happens when a verified emissions report is satisfactory?")
    assert answer.status == Status.ANSWERED
    assert {c.celex for c in answer.claims} == {MRV}


@pytest.mark.parametrize(
    "question",
    [
        "What is the penalty for speeding cars?",
        "What happens if a hospital fails to report emissions?",
        "What happens if a ship steals a cargo of bananas?",
        "Which ships are exempt in Norway?",
    ],
)
def test_cue_words_alone_do_not_make_an_answer(answerer: Answerer, question: str) -> None:
    refusal_of(answerer.ask(question), RefusalReason.INSUFFICIENT_EVIDENCE)


def test_what_falls_outside_comes_from_the_scope_article(answerer: Answerer) -> None:
    answer = answerer.ask("Which ships fall outside the MRV Regulation's obligations?")
    assert [(c.celex, c.path) for c in answer.claims] == [(MRV, "article 2(2)")]
    assert "warships" in answer.claims[0].quote


def test_answerer_does_not_know_the_golden_set() -> None:
    source = (ROOT / "src" / "regcite" / "answer.py").read_text(encoding="utf-8")
    golden = yaml.safe_load((ROOT / "corpus" / "golden-set.yaml").read_text(encoding="utf-8"))
    assert "golden-set" not in source
    for item in golden["items"]:
        assert item["id"] not in source
        assert item["question"] not in source


# maritime-wide (2026-12-14): what the added acts change, asserted from their texts.


def test_whole_reference_without_an_act_quotes_every_act_that_has_it(
    whole: Answerer, every: dict[str, ParsedAct]
) -> None:
    having = {
        (c.celex, c.path) for a in every.values() for c in a.chunks if c.path == "article 6(1)"
    }
    assert len(having) > 3
    answer = whole.ask("Article 6(1)")
    assert {(c.celex, c.path) for c in answer.claims if c.path == "article 6(1)"} == having


@pytest.mark.parametrize(
    ("question", "celex"),
    [
        ("What must the port State control directive require of an inspection?", "32009L0016"),
        ("What does the ship recycling regulation say about hazardous materials?", "32013R1257"),
        ("What does AFIR require for shore-side electricity in maritime ports?", "32023R1804"),
        ("What does Directive 2005/35/EC say about penalties?", "32005L0035"),
        ("What does the MRV Regulation say about the monitoring plan?", MRV),
    ],
)
def test_whole_a_named_act_is_the_act_searched(
    whole: Answerer, every: dict[str, ParsedAct], question: str, celex: str
) -> None:
    answer = whole.ask(question)
    check_claims(answer, every, celex)
    assert {c.celex for c in answer.claims} == {celex}


def test_whole_an_act_not_loaded_is_still_out_of_scope(whole: Answerer) -> None:
    answer = whole.ask("What does the Waste Directive require?")
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.OUT_OF_SCOPE
    assert "another act" in answer.refusal.explanation


def test_whole_a_term_defined_in_many_acts_is_quoted_from_their_definitions(
    whole: Answerer, every: dict[str, ParsedAct]
) -> None:
    """MRV and FuelEU still answer "company"; the acts added since that define it answer too,
    and nothing that is not a definition of it does."""
    claims = whole.ask("What is a company?").claims
    found = {(c.celex, c.path) for c in claims}
    assert {(MRV, "article 3(d)"), (FUELEU, "article 3(13)")} <= found
    for claim in claims:
        opening, closing = "\u2018'", "\u2019'"
        defines = rf"[{opening}]compan(y|ies)[{closing}]\s+means"
        assert re.search(defines, claim.quote, re.IGNORECASE), claim.path


def test_whole_hydrogen_is_answered_from_the_alternative_fuels_regulation(
    whole: Answerer, every: dict[str, ParsedAct]
) -> None:
    """On the three acts "hydrogen" was a passing mention and refused; AFIR has whole articles
    on hydrogen refuelling stations."""
    answer = whole.ask("Tell me about hydrogen")
    assert answer.status == Status.ANSWERED
    assert "32023R1804" in {c.celex for c in answer.claims}
    assert all("hydrogen" in c.quote.lower() for c in answer.claims)
