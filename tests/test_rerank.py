"""Reranking (RC-05): deterministic, switchable back to today's order, logged without the
question, a declared fallback without its model, and both variants in the evaluation report."""

import json
import logging
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from regcite import cli
from regcite.answer import Answerer, render
from regcite.dense import passage_text
from regcite.evaluate import Comparison, Run, Variant, aggregate, evaluate, gate, helps, report
from regcite.hybrid import load_hybrid
from regcite.model import cache_dir, check_model
from regcite.rerank import (
    CANDIDATES,
    DEFAULT,
    FETCH,
    RERANKER_FILES,
    RERANKER_ID,
    RERANKER_REVISION,
    OnnxReranker,
    load_reranker,
    rerank,
    reranker_dir,
)
from regcite.verify import ParsedAct
from tests.conftest import ROOT
from tests.test_evaluate import GOLDEN, A, a_run, made

QUESTION = "When may a verifier find an emissions report satisfactory?"
# The 20 passages considered for QUESTION, in order, by the code before reranking existed
# (commit 72a445a, run from a clean worktree). Reranking off must give exactly these.
TODAY = (
    "32015R0757/02015R0757-20250101/article 13(3)@29936",
    "32015R0757/02015R0757-20250101/article 11(3)(b)@26415",
    "32015R0757/02015R0757-20250101/article 13(5)@31260",
    "32015R0757/02015R0757-20250101/article 21(2)(j)@45297",
    "32015R0757/02015R0757-20250101/article 14(2)@32638",
    "32015R0757/02015R0757-20250101/article 13(2)@29750",
    "32023R1805/original/article 16(2)@107837",
    "32015R0757/02015R0757-20250101/article 17(1)@37698",
    "32015R0757/02015R0757-20250101/article 13(4)@30307",
    "32015R0757/02015R0757-20250101/article 15(6)@36088",
    "32015R0757/02015R0757-20250101/article 15(1)@34664",
    "32015R0757/02015R0757-20250101/article 11(1)@24118",
    "32023R1805/original/article 16(4)@109119",
    "32003L0087/02003L0087-20240301/article 15@159497",
    "32023R1805/original/article 16(1)@107521",
    "32015R0757/02015R0757-20250101/article 14(3)@33520",
    "32015R0757/02015R0757-20250101/article 14(4)@34305",
    "32023R1805/original/article 16(5)@109885",
    "32023R1805/original/article 16(3)@108268",
    "32023R1805/original/article 15(3)@106234",
)


class Fake:
    """Scores by a fixed table; counts its calls."""

    identity = "fake"

    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.table = scores or {}
        self.calls = 0

    def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls += 1
        return [self.table.get(t, 0.0) for t in texts]


@pytest.fixture(scope="module")
def reranker() -> OnnxReranker:
    if problems := check_model(reranker_dir(cache_dir()), RERANKER_FILES):
        pytest.fail(f"{problems}: run '{FETCH}'")
    return load_reranker(cache_dir())


@pytest.fixture(scope="module")
def hybrid_answerers(
    acts: dict[str, ParsedAct], reranker: OnnxReranker
) -> tuple[Answerer, Answerer]:
    chunks = [c for act in acts.values() for c in act.chunks]
    index = load_hybrid(chunks)
    off = Answerer(acts.values(), lambda _chunks: index)
    on = Answerer(acts.values(), lambda _chunks: index, lambda: reranker)
    return off, on


# The function.


def test_only_the_first_candidates_are_reordered_and_ties_keep_the_fused_order() -> None:
    ranking = [f"c{i}" for i in range(CANDIDATES + 5)]
    texts = {name: name for name in ranking}
    fake = Fake({"c3": 2.0, "c7": 2.0, "c1": 1.0, f"c{CANDIDATES + 2}": 9.0})
    order, record = rerank("q", ranking, texts.__getitem__, fake)
    assert order[:3] == ["c3", "c7", "c1"]  # the tie of c3 and c7 in fused order
    assert order[3:CANDIDATES] == [n for n in ranking[:CANDIDATES] if n not in ("c3", "c7", "c1")]
    assert order[CANDIDATES:] == ranking[CANDIDATES:]  # past the candidates: not scored, not moved
    assert record.candidates == CANDIDATES
    assert record.order[:3] == (4, 8, 2)
    assert sorted(record.order) == list(range(1, CANDIDATES + 1))


def test_a_reranker_that_miscounts_is_an_error() -> None:
    class Short(Fake):
        def scores(self, query: str, texts: Sequence[str]) -> list[float]:
            return [1.0]

    with pytest.raises(ValueError, match="one score per candidate"):
        rerank("q", ["a", "b"], str, Short())


def test_order_and_latency_are_logged_without_the_question(
    acts: dict[str, ParsedAct], caplog: pytest.LogCaptureFixture
) -> None:
    words = "verifier satisfactory emissions report"
    with caplog.at_level(logging.INFO, logger="regcite.rerank"):
        answerer = Answerer(acts.values(), reranker=Fake)
        answer = answerer.ask(f"When may a {words}?")
    (record,) = [r for r in caplog.records if r.name == "regcite.rerank"]
    message = record.getMessage()
    assert "candidates in" in message
    assert " ms;" in message
    assert " ".join(map(str, answerer.rerankings[0].order)) in message
    for logged in caplog.records:
        assert words not in logged.getMessage()
        assert "verifier" not in logged.getMessage()
    assert answer.reranked.startswith("on (")
    assert f"Reranked: {answer.reranked}" in render(answer)


# The pinned model.


def test_pins_agree_with_each_other() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert f"key: reranker-ms-marco-MiniLM-L-6-v2-{RERANKER_REVISION}" in workflow
    assert "scripts/fetch_model.py --reranker" in workflow
    assert reranker_dir(Path("c")).parts[-2:] == (
        RERANKER_ID.replace("/", "--"),
        RERANKER_REVISION,
    )


def test_the_reranker_is_deterministic(
    reranker: OnnxReranker, acts: dict[str, ParsedAct], hybrid_answerers: tuple[Answerer, Answerer]
) -> None:
    chunks = {c.chunk_id: c for act in acts.values() for c in act.chunks}
    texts = [passage_text(chunks[name]) for name in TODAY]
    first = reranker.scores(QUESTION, texts)
    assert reranker.scores(QUESTION, texts) == first
    # One at a time: a passage's score does not depend on its neighbours.
    assert reranker.scores(QUESTION, texts[:1]) == first[:1]
    _off, on = hybrid_answerers
    once, twice = on.ask(QUESTION), on.ask(QUESTION)
    assert once.search.considered == twice.search.considered
    assert once.claims == twice.claims
    assert on.rerankings[-1].order == on.rerankings[-2].order


def test_off_restores_todays_order_and_on_changes_it(
    hybrid_answerers: tuple[Answerer, Answerer],
) -> None:
    off, on = hybrid_answerers
    assert off.ask(QUESTION).search.considered == TODAY
    assert off.ask(QUESTION).reranked == "off"
    reranked = on.ask(QUESTION)
    assert reranked.search.considered != TODAY
    assert reranked.reranked.startswith(f"on ({RERANKER_ID}, ")


def test_a_lookup_is_not_reranked(hybrid_answerers: tuple[Answerer, Answerer]) -> None:
    _off, on = hybrid_answerers
    before = len(on.rerankings)
    assert on.ask("Article 6(4) of MRV").reranked == "off"
    assert len(on.rerankings) == before


def test_the_default_is_the_measured_decision() -> None:
    assert DEFAULT is False
    documented = (ROOT / "docs" / "EVALUATION.md").read_text(encoding="utf-8")
    assert "Reranking ships off" in documented


# Without the model.


def test_a_missing_model_is_the_declared_fallback_not_a_crash(
    acts: dict[str, ParsedAct], tmp_path: Path
) -> None:
    answerer = Answerer(acts.values(), reranker=lambda: load_reranker(tmp_path))
    for _ in range(2):
        answer = answerer.ask(QUESTION)
        assert answer.status.value == "answered"
        assert (
            answer.reranked == f"off: the reranker is missing or not the pinned one (run: {FETCH})"
        )
    assert answerer.rerankings == []
    assert answerer.rerank_problem == answer.reranked


def test_an_altered_model_file_is_refused(tmp_path: Path, acts: dict[str, ParsedAct]) -> None:
    folder = reranker_dir(tmp_path)
    for name in RERANKER_FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"not the model")
    answerer = Answerer(acts.values(), reranker=lambda: load_reranker(tmp_path))
    answerer.ask(QUESTION)
    assert answerer.rerank_problem.startswith("off: the reranker is missing or not the pinned one")


def test_ask_says_so_and_eval_refuses_to_measure_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REGCITE_CACHE", str(tmp_path))
    assert cli.main(["ask", QUESTION, "--rerank", "on"]) == 0
    assert f"Reranked: off: the reranker is missing or not the pinned one (run: {FETCH})" in (
        capsys.readouterr().out
    )
    out = tmp_path / "out"
    assert cli.main(["eval", "--rerank", "on", "--no-gate", "--out", str(out)]) == 1
    assert f"Run: {FETCH}" in capsys.readouterr().err
    assert not out.exists()


def test_rerank_takes_on_or_off_only(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["ask", QUESTION, "--rerank", "yes"])
    assert "'yes' is not on or off" in capsys.readouterr().err


def test_no_network_with_the_reranker_on(reranker: OnnxReranker) -> None:
    script = (
        "import sys\n"
        "def hook(event, args):\n"
        "    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):\n"
        "        print('NETWORK', event, args, file=sys.stderr)\n"
        "        raise OSError('network cut off')\n"
        "sys.addaudithook(hook)\n"
        "from regcite.cli import main\n"
        "sys.exit(main(['ask', sys.argv[1], '--json', '--rerank', 'on']))\n"
    )
    command = [sys.executable, "-c", script, QUESTION]
    done = subprocess.run(command, capture_output=True, cwd=ROOT, encoding="utf-8", check=False)
    assert done.returncode == 0, done.stderr
    assert "NETWORK" not in done.stderr
    assert json.loads(done.stdout)["reranked"].startswith("on (")


# The criterion and the report.


def test_helps_only_when_a_primary_metric_rises_and_nothing_guarded_falls() -> None:
    base = a_run(made(id="a"), made(id="b", passed=False, required_cited=()))
    better = a_run(made(id="a"), made(id="b"))
    assert helps(base, better)[0] is True
    assert helps(base, base) == (
        False,
        "the primary metrics did not move: items_citing_all_required, citation_coverage",
    )
    assert helps(better, base)[0] is False
    unverified = a_run(made(id="a", verified=1), made(id="b"))
    assert "verification_rate" in helps(base, unverified)[1]
    refused = made(id="r", answerable=False, status="refused", required=(), required_cited=())
    wrongly = made(id="w", status="refused", refusal_reason="insufficient_evidence")
    precise = a_run(made(id="a", passed=False, required_cited=()), refused)
    imprecise = a_run(made(id="a"), refused, wrongly)
    assert precise.metrics["refusal_precision"].value == 1.0
    assert helps(precise, imprecise) == (False, "refusal_precision fell")


def variant(run: Run, reranked: bool, problem: str = "") -> Variant:
    return Variant(reranked, run, (10.0, 30.0, 20.0), (5.0,) if reranked else (), 7.0, problem)


def test_report_shows_both_variants_side_by_side() -> None:
    off = a_run(made(id="a"), made(id="b", passed=False, required_cited=(), ranks=(4,)))
    on_items = (made(id="a", ranks=(2,)), made(id="b", reranked=True, ranks=(4,)))
    on = Run(off.inputs, aggregate(on_items), on_items)
    text = report(off, Comparison(variant(off, False), variant(on, True)))
    assert "## Reranking: both variants on the same items" in text
    assert "The variant gated is **off**" in text
    assert "| Metric | off | on | on - off |" in text
    assert "| items_citing_all_required | 0.5000 | 1.0000 | +0.5000 |" in text
    assert "FAIL -> PASS with reranking: b." in text
    assert "| answer, median | 20 | 20 |" in text
    assert "| reranking stage, worst | - | 5 |" in text
    # The per-item table keeps its columns and adds where an expected unit moved.
    (row,) = [line for line in text.splitlines() if line.startswith("| a |")]
    assert row.endswith(f"| {A.path}: 3 -> 2 |")
    (row,) = [line for line in text.splitlines() if line.startswith("| b |")]
    assert row.endswith("|  |")
    plain = report(off)  # without a comparison: the table as before
    assert "| Detail |\n|---|---|---|---|---|---|---|\n" in plain
    assert "Rank moved" not in plain
    assert "## Reranking" not in plain


def test_report_says_when_a_variant_could_not_run() -> None:
    run = a_run(made(id="a"))
    text = report(run, Comparison(variant(run, False), variant(run, True, "off: missing")))
    assert "Not compared: the on variant could not run: off: missing" in text
    assert "on - off" not in text


def test_eval_report_holds_both_variants_after_a_run(
    tmp_path: Path, reranker: OnnxReranker
) -> None:
    out = tmp_path / "out"
    assert cli.main(["eval", "--no-gate", "--out", str(out)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## Reranking: both variants on the same items" in text
    assert "The variant gated is **off**" in text
    for name in ("items_citing_all_required", "citation_coverage", "mrr", "ndcg@10"):
        assert sum(line.startswith(f"| {name} |") for line in text.splitlines()) == 2
    assert "| answer, worst |" in text
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert "reranker" not in result["inputs"]  # the gated variant is off
    assert not any(item["reranked"] for item in result["items"])


def test_a_reranked_run_is_stale_against_a_baseline_without_reranking(
    acts: dict[str, ParsedAct],
) -> None:
    run = evaluate(GOLDEN, acts, Answerer(acts.values(), reranker=Fake))
    assert run.inputs["reranker"] == f"{RERANKER_ID}@{RERANKER_REVISION}"
    committed = json.loads((ROOT / "corpus" / "eval-baseline.json").read_text(encoding="utf-8"))
    assert "reranker" not in committed["inputs"]
    stale = f"stale baseline, reranker: baseline None, actual {RERANKER_ID}@{RERANKER_REVISION}"
    assert stale in gate(run, committed)
