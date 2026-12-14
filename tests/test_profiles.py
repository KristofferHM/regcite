"""Corpus profiles: maritime by default and unchanged, reach beside it, and never the one reading
the other's files. The reach acts are parsed whole, as test_acts.py asks of the maritime ones."""

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from regcite import cli, serve
from regcite.answer import Answer, RefusalReason, Status, answerer_for, load_acts
from regcite.cli import main
from regcite.corpus import CorpusError, load_manifest
from regcite.model import cache_dir
from regcite.page import open_service
from regcite.parse import gaps, parse_act
from regcite.profiles import (
    DEFAULT,
    MARITIME_NAMES,
    PROFILES,
    REACH_NAMES,
    Profile,
    ProfileError,
    profile,
)
from regcite.verify import Citation, ParsedAct, Verified, by_celex, verify
from tests.conftest import ROOT
from tests.test_page import toy

MARITIME, REACH = PROFILES["maritime"], PROFILES["reach"]
REACH_ACT, CLP = "32006R1907", "32008R1272"

# From the id="art_N" elements of the pinned XHTML, read on 2026-12-04. REACH articles 112 to 116
# were repealed and have no such element.
ARTICLES = {
    REACH_ACT: [str(n) for n in [*range(1, 112), *range(117, 142)]],
    CLP: (
        "1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33"
        " 34 34a 34b 35 36 37 38 39 40 41 42 43 44 45 46 47 48 48a 49 50 51 52 53 53a 53b 53c 54"
        " 54a 55 56 57 58 59 60 61 62"
    ).split(),
}
CHUNKS = {REACH_ACT: 1028, CLP: 616}  # floors, as test_acts.py keeps them
FRONT_ENDS = {
    REACH_ACT: "TITLE I\nGENERAL ISSUES\nCHAPTER 1\nAim, scope and application\n",
    CLP: "TITLE I\nGENERAL ISSUES\n",
}
each_act = pytest.mark.parametrize("celex", list(ARTICLES))


@pytest.fixture(scope="session")
def reach_acts() -> dict[str, ParsedAct]:
    """Absence is a failure, not a skip: run scripts/fetch_corpus.py --corpus reach."""
    try:
        return {act.celex: act for act in load_acts(ROOT, REACH)}
    except CorpusError as error:
        pytest.fail(f"{error}: run 'uv run python scripts/fetch_corpus.py --corpus reach'")


# Choosing a profile.


def test_the_default_profile_is_the_maritime_corpus_as_it_was() -> None:
    assert DEFAULT == "maritime"
    assert profile(DEFAULT) is MARITIME
    assert (MARITIME.manifest, MARITIME.raw) == (Path("corpus/manifest.yaml"), Path("data/raw"))
    assert MARITIME.naming is MARITIME_NAMES
    assert MARITIME.golden == Path("corpus/golden-set.yaml")
    assert MARITIME.eval_baseline == Path("corpus/eval-baseline.json")
    assert MARITIME.agent_baseline == Path("corpus/agent-eval-baseline.json")
    assert MARITIME.unmeasured() == ""
    assert MARITIME.unmeasured(agent=True) == ""


def test_an_unknown_profile_fails_and_lists_the_profiles(
    capsys: pytest.CaptureFixture[str],
) -> None:
    listed = r"unknown corpus profile 'ships'; profiles: maritime, maritime-wide, reach"
    with pytest.raises(ProfileError, match=listed):
        profile("ships")
    with pytest.raises(SystemExit) as stopped:
        main(["ask", "--corpus", "ships", "What is a ship?"])
    assert stopped.value.code == 2
    assert (
        "unknown corpus profile 'ships'; profiles: maritime, maritime-wide, reach"
        in capsys.readouterr().err
    )


COMMANDS = {
    "ask": ["ask", "What is a ship?"],
    "search": ["search", "ship"],
    "agent": ["agent", "What is a ship?"],
    "serve": ["serve"],
    "eval": ["eval"],
    "agent-eval": ["agent-eval"],
}


def chosen_by(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> Profile:
    """The profile that the command would load, caught where it is first used."""
    seen: list[Profile] = []

    def record(args: Any) -> int:
        seen.append(args.corpus)
        return 0

    def asked(_question: str, _root: Path, _reranker: object, chosen: Profile) -> Answer:
        seen.append(chosen)
        raise CorpusError("stop here")

    def loaded(_root: Path, chosen: Profile) -> list[ParsedAct]:
        seen.append(chosen)
        raise CorpusError("stop here")

    for name in ("run_evaluation", "run_agent_evaluation", "run_agent_command", "run_server"):
        monkeypatch.setattr(cli, name, record)
    monkeypatch.setattr(cli, "ask", asked)
    monkeypatch.setattr(cli, "load_acts", loaded)
    main(argv)
    (chosen,) = seen
    return chosen


@pytest.mark.parametrize("command", list(COMMANDS))
def test_every_command_loads_the_maritime_profile_unless_told(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert chosen_by(COMMANDS[command], monkeypatch) is MARITIME


@pytest.mark.parametrize("command", ["ask", "search", "agent", "serve"])
def test_corpus_reach_chooses_the_reach_profile(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [*COMMANDS[command], "--corpus", "reach"]
    assert chosen_by(argv, monkeypatch) is REACH


@pytest.mark.parametrize(
    ("command", "words"),
    [
        ("eval", "no golden set and no baseline, so it has no quality numbers at all"),
        ("agent-eval", "no agent scenarios and no agent baseline"),
    ],
)
def test_no_numbers_are_made_for_a_profile_without_a_golden_set(
    command: str, words: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main([command, "--corpus", "reach"])
    assert stopped.value.code == 2
    assert words in capsys.readouterr().err
    assert REACH.golden is None
    assert REACH.eval_baseline is None
    assert "corpus/reach-set.template.yaml" in REACH.unmeasured()


# Isolation: two profiles never share a file.


def test_the_profiles_paths_differ(tmp_path: Path) -> None:
    assert MARITIME.vectors(tmp_path) == tmp_path / "maritime" / "vectors"
    assert REACH.vectors(tmp_path) == tmp_path / "reach" / "vectors"
    for one, other in ((MARITIME, REACH), (REACH, MARITIME)):
        assert not one.vectors(tmp_path).is_relative_to(other.vectors(tmp_path))
        assert not (ROOT / one.raw).is_relative_to(ROOT / other.raw)
        assert one.manifest != other.manifest
    assert not {a.celex for a in load_manifest(ROOT / MARITIME.manifest)} & {
        a.celex for a in load_manifest(ROOT / REACH.manifest)
    }


OPENED: list[str] | None = None


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if event == "open" and OPENED is not None and isinstance(args[0], (str, bytes, os.PathLike)):
        OPENED.append(os.path.normcase(os.path.abspath(os.fsdecode(args[0]))))


sys.addaudithook(_audit)  # cannot be removed; it records only inside ``opened``


@contextmanager
def opened() -> Iterator[list[str]]:
    global OPENED  # the audit hook is process-wide
    OPENED = []
    try:
        yield OPENED
    finally:
        OPENED = None


def under(paths: list[str], folder: Path) -> list[str]:
    root = os.path.normcase(os.path.abspath(folder))
    return [p for p in paths if p == root or p.startswith(root + os.sep)]


@pytest.mark.parametrize(
    ("chosen", "other", "question"),
    [
        (MARITIME, REACH, "What happens when a monitoring plan is found not to conform?"),
        (REACH, MARITIME, "Who must register a substance under REACH?"),
    ],
)
def test_asking_one_profile_never_reads_the_others_files(
    chosen: Profile, other: Profile, question: str
) -> None:
    with opened() as paths:
        answer = answerer_for(chosen, load_acts(ROOT, chosen)).ask(question)
    assert answer.retrieval == "hybrid"  # so the vectors were read, or written
    cache = cache_dir()
    # It does read its own: the hook sees the files.
    assert under(paths, ROOT / chosen.raw)
    assert under(paths, chosen.vectors(cache))
    assert under(paths, ROOT / chosen.manifest)
    # And never the other's.
    assert not under(paths, ROOT / other.raw)
    assert not under(paths, other.vectors(cache))
    assert not under(paths, ROOT / other.manifest)


def test_both_profiles_data_is_ignored_by_git() -> None:
    for chosen in PROFILES.values():
        for act in load_manifest(ROOT / chosen.manifest):
            path = (chosen.raw / f"{act.celex}.txt").as_posix()
            assert path.startswith("data/")
            done = subprocess.run(
                ["git", "check-ignore", "-q", path], cwd=ROOT, check=False, capture_output=True
            )
            assert done.returncode == 0, f"{path} is not ignored"


# The reach acts, parsed whole.


def test_reach_manifest_is_what_the_reach_profile_loads(
    reach_acts: dict[str, ParsedAct],
) -> None:
    document = yaml.safe_load((ROOT / "corpus" / "reach.yaml").read_text(encoding="utf-8"))
    assert [entry["celex"] for entry in document["acts"]] == list(reach_acts) == list(ARTICLES)
    for act in load_manifest(ROOT / REACH.manifest):
        assert reach_acts[act.celex].version == act.version
        assert act.version.startswith("0" + act.celex[1:])  # a consolidated version


@each_act
def test_no_reach_article_is_missing_or_invented(
    reach_acts: dict[str, ParsedAct], celex: str
) -> None:
    act = reach_acts[celex]
    assert act.articles() == ARTICLES[celex]
    assert len(act.chunks) >= CHUNKS[celex]


@each_act
def test_reach_acts_are_lossless_byte_for_byte(
    reach_acts: dict[str, ParsedAct], celex: str
) -> None:
    act = reach_acts[celex]
    between = gaps(act.text, act.chunks)
    pieces = [(c.start, c.text) for c in act.chunks]
    pieces += [(start, act.text[start:end]) for start, end in between]
    raw = (ROOT / REACH.raw / f"{celex}.txt").read_bytes()
    assert "".join(text for _, text in sorted(pieces)).encode("utf-8") == raw
    # Outside the chunks: front matter, headings, and everything after the body.
    front, *headings, back = [act.text[start:end] for start, end in between]
    assert front.endswith(FRONT_ENDS[celex])
    assert back.startswith("This Regulation shall be binding in its entirety")
    for heading in headings:
        lines = heading.splitlines()
        assert len(lines) in {2, 4}
        # CLP prints one heading as "Chapter 3".
        assert all(
            re.fullmatch(r"(TITLE|CHAPTER|SECTION) [IVX0-9]+[a-z]?", x, re.I) for x in lines[::2]
        )


@each_act
def test_every_reach_chunk_is_where_it_says(reach_acts: dict[str, ParsedAct], celex: str) -> None:
    act = reach_acts[celex]
    assert len({c.chunk_id for c in act.chunks}) == len(act.chunks)
    opened_paths = [
        c.path for c in act.chunks if re.match(r"\(([a-z]+|[0-9]+)\) |[0-9]+(-?[a-z]+)?\. ", c.text)
    ]
    assert len(opened_paths) == len(set(opened_paths))
    for chunk in act.chunks:
        assert act.text[chunk.start : chunk.end] == chunk.text
        assert f"Article {chunk.article}\n{chunk.heading}\n" in act.text


def test_reach_article_31_6_lists_the_sixteen_headings(reach_acts: dict[str, ParsedAct]) -> None:
    """Numbered headings inside paragraph 6 reuse the shape of paragraph numbers."""
    chunks = [c for c in reach_acts[REACH_ACT].chunks if c.article == "31"]
    paths = [c.path for c in chunks]
    items = [f"article 31(6)({n})" for n in range(1, 17)]
    start = paths.index("article 31(6)")
    assert paths[start + 1 : start + 17] == items
    assert paths[start + 17] == "article 31(7)"
    texts = {c.path: c.text for c in chunks}
    assert texts["article 31(6)(7)"] == "7. handling and storage;\n"
    assert texts["article 31(7)"].startswith("7. Any actor in the supply chain")


def test_clp_amending_articles_keep_quoted_labels_inside_their_point(
    reach_acts: dict[str, ParsedAct],
) -> None:
    """Article 58 quotes REACH text with its own (a) to (d); they are not points of Article 58."""
    act = reach_acts[CLP]
    paths = [c.path for c in act.chunks if c.article == "58"]
    assert paths[:3] == ["article 58", "article 58(1)", "article 58(2)"]
    first = next(c for c in act.chunks if c.path == "article 58(1)")
    assert "(a) hazard classes 2.1 to 2.4" in first.text
    assert first.text.rstrip().endswith("the following additional steps:\u2019;")


def paths_of(body: str) -> list[str]:
    """The paths of the chunks, in order; lines of one unit in a row make one chunk."""
    return [c.path for c in parse_act(f"Article 1\nTitle\n{body}", CLP, "v")][1:]


def test_a_numbered_list_opens_only_in_lower_case_after_a_colon() -> None:
    assert paths_of("1. A:\n1. x;\n2. y.\n2. B\n") == [
        "article 1(1)",
        "article 1(1)(1)",
        "article 1(1)(2)",
        "article 1(2)",
    ]
    with pytest.raises(ValueError, match="twice"):
        paths_of("1. A:\n1. X\n")  # a paragraph again, as before
    with pytest.raises(ValueError, match="twice"):
        paths_of("1. A.\n1. x\n")  # no colon: no list


def test_a_quotation_holds_its_labels_and_must_close_to_hide_one() -> None:
    body = "1. A is replaced by:\n\u2018(a) x;\n(b) y.\u2019;\n2. B\n"
    assert paths_of(body) == ["article 1(1)", "article 1(2)"]  # the quotation is in paragraph 1
    # Open to the article's end: only if it hid no label (FuelEU Article 31 ends like this).
    assert paths_of("1. A is added:\n\u2018x\n") == ["article 1(1)"]
    with pytest.raises(ValueError, match="never closes"):
        paths_of("1. A:\n\u2018x\n(a) y\n")


# The chemicals profile answers from its own acts, or refuses and says what it searched.


@pytest.fixture(scope="module")
def ask_reach(reach_acts: dict[str, ParsedAct]) -> Any:
    answerer = answerer_for(REACH, reach_acts.values())
    return answerer.ask


def verified(answer: Answer, acts: dict[str, ParsedAct], celex: str) -> None:
    assert answer.status == Status.ANSWERED
    assert answer.dropped == ()
    for claim in answer.claims:
        assert claim.celex == celex
        assert acts[celex].text[claim.start : claim.end] == claim.quote
        cited = Citation(celex, claim.version, claim.path, claim.quote)
        assert isinstance(verify(cited, by_celex(acts.values())), Verified)


def test_reach_registration_question_is_quoted_from_reach(
    ask_reach: Any, reach_acts: dict[str, ParsedAct]
) -> None:
    answer = ask_reach("Who must register a substance under REACH?")
    verified(answer, reach_acts, REACH_ACT)
    first = answer.claims[0]
    assert (first.path, first.start, first.end) == ("article 6(1)", 30645, 30875)
    assert "in quantities of one tonne or more per year shall submit a registration" in first.quote
    assert answer.retrieval == "hybrid"
    assert answer.language_model_used is False


def test_clp_label_question_is_quoted_from_clp(
    ask_reach: Any, reach_acts: dict[str, ParsedAct]
) -> None:
    answer = ask_reach("What information must a CLP hazard label contain?")
    verified(answer, reach_acts, CLP)
    found = [(c.path, c.start, c.end) for c in answer.claims]
    assert found[:2] == [("article 19(1)", 49965, 50090), ("article 32(1)", 69251, 69376)]
    assert "hazard pictogram" in answer.claims[0].quote


def test_a_shipping_question_is_refused_and_says_what_was_searched(ask_reach: Any) -> None:
    answer = ask_reach("Which ships must report emissions under MRV?")
    assert answer.status == Status.REFUSED
    assert answer.claims == ()
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.INSUFFICIENT_EVIDENCE
    assert "lacks: ships, report" in answer.refusal.explanation
    assert (
        "Searched: 32006R1907 (02006R1907-20260622), 32008R1272 (02008R1272-20260701)"
        in answer.refusal.explanation
    )


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("What is the price of a REACH registration?", "price or a cost"),
        ("What does the ETS Directive say about allowances?", "another act (ETS Directive)"),
    ],
)
def test_reach_profile_refuses_what_is_outside_it(
    ask_reach: Any, question: str, words: str
) -> None:
    answer = ask_reach(question)
    assert answer.refusal is not None
    assert answer.refusal.reason == RefusalReason.OUT_OF_SCOPE
    assert words in answer.refusal.explanation


def test_reach_is_an_act_name_only_in_capitals() -> None:
    reach = REACH_NAMES.acts[REACH_ACT]
    assert reach.search("Who must register under REACH?")
    assert reach.search("the REACH Regulation")
    assert not reach.search("when does a substance reach one tonne?")
    # The maritime names never name a chemicals act: its questions behave as before.
    assert REACH_ACT not in MARITIME_NAMES.acts
    assert CLP not in MARITIME_NAMES.acts


# The service reports which profile it holds.


def test_healthz_names_the_reach_profile_and_its_digests(
    reach_acts: dict[str, ParsedAct],
) -> None:
    service = open_service(ROOT, toy, chosen=REACH)
    with TestClient(serve.web_app(service, serve.Options())) as client:
        body = client.get("/healthz").json()
        page = client.get("/").text
    assert body["profile"] == "reach"
    assert body["acts"] == [REACH_ACT, CLP]
    pinned = {a.celex: a for a in load_manifest(ROOT / REACH.manifest)}
    for celex, entry in body["corpus"].items():
        assert entry["sha256"] == pinned[celex].sha256
        assert entry["version"] == pinned[celex].version
    assert body["passages"] == sum(len(a.chunks) for a in reach_acts.values())
    assert "Quotes from REACH and CLP" in page
    assert "no quality numbers at all" in page


def test_healthz_names_the_maritime_profile_by_default(acts: dict[str, ParsedAct]) -> None:
    service = open_service(ROOT, toy)
    with TestClient(serve.web_app(service, serve.Options())) as client:
        assert client.get("/healthz").json()["profile"] == "maritime"


def test_the_reach_template_holds_only_unapproved_candidates() -> None:
    template = yaml.safe_load((ROOT / "corpus" / "reach-set.template.yaml").read_text("utf-8"))
    assert template["approved"] is False
    assert not (ROOT / "corpus" / "reach-set.yaml").exists()
    fields = {"id", "status", "question", "answerable", "cites", "expected", "notes"}
    for item in template["items"]:
        assert set(item) == fields
        assert item["status"] == "candidate, not approved"
        # The oracle is the owner's: nothing the assistant wrote may look like an answer key.
        assert item["answerable"] is None
        assert item["cites"] is None
        assert item["expected"] is None
