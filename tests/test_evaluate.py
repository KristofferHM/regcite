"""Which retrieval an answer used, the metrics against hand-computed values, and the gate."""

import dataclasses
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from regcite import cli
from regcite.answer import Answer, Answerer, Claim, SearchRecord, Status, render
from regcite.corpus import CorpusError
from regcite.evaluate import (
    Item,
    ItemResult,
    Run,
    Unit,
    aggregate,
    baseline_of,
    evaluate,
    gate,
    judge,
    load_golden,
    ndcg_at,
    rank_of,
    recall_at,
    reciprocal_rank,
    report,
)
from regcite.hybrid import HybridIndex, load_hybrid
from regcite.model import ModelError, cache_dir, check_model, model_dir
from regcite.parse import Chunk
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT

GOLDEN = ROOT / "corpus" / "golden-set.yaml"
TOPIC = "By when must a company submit its emissions report each year?"


@pytest.fixture(scope="module")
def answerer(acts: dict[str, ParsedAct]) -> Answerer:
    if problems := check_model(model_dir(cache_dir())):
        pytest.fail(f"{problems}: run 'uv run python scripts/fetch_model.py'")
    return Answerer(acts.values(), load_hybrid)


@pytest.fixture(scope="module")
def run(acts: dict[str, ParsedAct], answerer: Answerer) -> Run:
    return evaluate(GOLDEN, acts, answerer)


# Which retrieval the answer used.


def test_hybrid_is_chosen_when_the_model_is_there(answerer: Answerer) -> None:
    answer = answerer.ask(TOPIC)
    assert answer.status == Status.ANSWERED
    assert answer.retrieval == "hybrid"
    assert "were fused" in answer.retrieval_reason
    assert "Retrieval: hybrid." in render(answer)


def test_hybrid_decides_what_is_considered(answerer: Answerer, acts: dict[str, ParsedAct]) -> None:
    question = "When may a verifier find an emissions report satisfactory?"
    fused = answerer.ask(question).search.considered
    assert fused != Answerer(acts.values()).ask(question).search.considered
    chunks = [c for act in acts.values() for c in act.chunks]
    hits = load_hybrid(chunks).search(answerer.ask(question).search.queries[0], 20)
    assert fused == tuple(h.chunk_id for h in hits)


def test_named_act_limits_the_hybrid_ranking(
    answerer: Answerer, acts: dict[str, ParsedAct]
) -> None:
    answer = answerer.ask("When must companies submit the emissions report under FuelEU?")
    assert answer.retrieval == "hybrid"
    fueleu = {c.chunk_id for c in acts["32023R1805"].chunks}
    assert set(answer.search.considered) <= fueleu


def test_lexical_is_chosen_and_declared_when_the_model_is_not_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REGCITE_CACHE", str(tmp_path))
    assert cli.main(["ask", TOPIC, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "answered"
    assert payload["retrieval"] == "lexical"
    assert "model is missing" in payload["retrieval_reason"]


def test_lexical_is_declared_when_dense_search_breaks(acts: dict[str, ParsedAct]) -> None:
    calls = []

    def broken(chunks: list[Chunk]) -> HybridIndex:
        calls.append(chunks)
        raise ValueError("vectors damaged; delete it")

    answerer = Answerer(acts.values(), broken)
    for _ in range(2):
        answer = answerer.ask(TOPIC)
        assert answer.retrieval == "lexical"
        assert "vectors damaged" in answer.retrieval_reason
    assert len(calls) == 1


def test_lookup_does_not_claim_to_be_hybrid(acts: dict[str, ParsedAct]) -> None:
    def never(_chunks: list[Chunk]) -> HybridIndex:
        raise AssertionError("not needed")

    answerer = Answerer(acts.values(), never)
    for question in ("Article 6(4) of MRV", "What is a port of call?", "What does MARPOL say?"):
        answer = answerer.ask(question)
        assert answer.retrieval == "lexical"
        assert "no passages were ranked" in answer.retrieval_reason


@pytest.mark.parametrize("model", [True, False])
def test_no_network_on_the_answer_path(model: bool, tmp_path: Path, answerer: Answerer) -> None:
    """A fresh process in which every connection made through Python is refused and reported."""
    answerer.ask(TOPIC)  # the vectors exist
    script = (
        "import sys\n"
        "def hook(event, args):\n"
        "    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):\n"
        "        print('NETWORK', event, args, file=sys.stderr)\n"
        "        raise OSError('network cut off')\n"
        "sys.addaudithook(hook)\n"
        "import os\n"
        "if sys.argv[2]: os.environ['REGCITE_CACHE'] = sys.argv[2]\n"
        "from regcite.cli import main\n"
        "sys.exit(main(['ask', sys.argv[1], '--json']))\n"
    )
    command = [sys.executable, "-c", script, TOPIC, "" if model else str(tmp_path)]
    done = subprocess.run(command, capture_output=True, cwd=ROOT, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert "NETWORK" not in done.stderr
    assert json.loads(done.stdout)["retrieval"] == ("hybrid" if model else "lexical")


def test_search_within_an_act_ranks_that_act_alone(acts: dict[str, ParsedAct]) -> None:
    hybrid = load_hybrid(c for act in acts.values() for c in act.chunks)
    hits = hybrid.search("penalty for a ship", 50, [MRV])
    assert {h.celex for h in hits} == {MRV}
    assert min(h.lexical_rank for h in hits if h.lexical_rank) == 1
    assert min(h.dense_rank for h in hits if h.dense_rank) == 1


# Metrics, by hand. A and B are expected; the ranking holds chunks inside them.

A = Unit(MRV, "article 6(3)", 2)
B = Unit(MRV, "article 11(1)", 1)
RANKING = [
    Unit(MRV, "article 9"),
    Unit(MRV, "article 11(1)"),  # B
    Unit(MRV, "article 6(3)(a)"),  # inside A
    Unit(MRV, "article 6(3)"),  # A again: counts once
    Unit("32023R1805", "article 6(3)"),  # another act
]


def test_rank_is_of_the_first_chunk_inside_the_unit() -> None:
    assert rank_of(RANKING, A) == 3
    assert rank_of(RANKING, B) == 2
    assert rank_of(RANKING, Unit(MRV, "article 6(3)(b)", 2)) is None
    # The parent is not inside the point, and 6 is not inside 6(3).
    assert rank_of([Unit(MRV, "article 6")], A) is None


def test_recall_and_reciprocal_rank() -> None:
    assert recall_at(RANKING, [A, B], 2) == 0.5  # B only
    assert recall_at(RANKING, [A, B], 5) == 1.0
    assert reciprocal_rank(RANKING, [A, B]) == 0.5  # B, at rank 2
    assert reciprocal_rank(RANKING, [Unit(MRV, "article 1", 2)]) == 0.0


def test_ndcg_matches_the_hand_computed_value() -> None:
    """Gains: grade 2 = 2^2 - 1 = 3, grade 1 = 2^1 - 1 = 1. Discount log2(rank + 1).

    rank 2, B: 1 / log2(3) = 1 / 1.5849625 = 0.6309298
    rank 3, A: 3 / log2(4) = 3 / 2         = 1.5
    rank 4, A again: nothing               DCG   = 2.1309298
    ideal: 3 / log2(2) + 1 / log2(3)     = 3.6309298
    nDCG = 2.1309298 / 3.6309298 = 0.5868827
    """
    assert ndcg_at(RANKING, [A, B], 10) == pytest.approx(0.5868827, abs=1e-7)
    assert ndcg_at([A, B], [B, A], 10) == 1.0
    assert ndcg_at(RANKING, [A, B], 1) == 0.0


def test_one_chunk_earns_for_one_unit_only() -> None:
    """6(3)(g) lies in both expected units: it earns 3 at rank 1, not 3 + 1.

    ideal: 3 + 1 / log2(3) = 3.6309298, so nDCG = 3 / 3.6309298 = 0.8262347
    """
    expected = [A, Unit(MRV, "article 6(3)(g)", 1)]
    hit = [Unit(MRV, "article 6(3)(g)")]
    assert ndcg_at(hit, expected, 10) == pytest.approx(0.8262347, abs=1e-7)
    assert recall_at(hit, expected, 5) == 1.0


def made(**changes: Any) -> ItemResult:
    """An answerable item, answered: 1 required unit cited, 2 of 4 citations expected."""
    base = ItemResult(
        id="x",
        answerable=True,
        status="answered",
        refusal_reason=None,
        refusal_explanation=None,
        retrieval="hybrid",
        passed=True,
        detail="",
        required=(A,),
        supporting=(),
        required_cited=(A,),
        supporting_cited=(),
        ranks=(3,),
        cited=(A,),
        cited_expected=2,
        verified=4,
        displayed=4,
        dropped=0,
        recall_5=1.0,
        recall_10=1.0,
        reciprocal_rank=1 / 3,
        ndcg_10=0.5,
    )
    return dataclasses.replace(base, **changes)


# Answered and right; answered, nothing required cited, one quote withheld; wrongly refused (rank
# 7); rightly refused; unanswerable but answered.
FIVE = [
    made(id="right"),
    made(id="wrong", required_cited=(), cited_expected=0, verified=2, displayed=2, dropped=2,
         ranks=(None,), recall_5=0.0, recall_10=0.0, reciprocal_rank=0.0, ndcg_10=0.0),
    made(id="silent", status="refused", required_cited=(), cited_expected=0, verified=0,
         displayed=0, ranks=(7,), recall_5=0.0, recall_10=1.0, reciprocal_rank=1 / 7, ndcg_10=0.25),
    made(id="no", answerable=False, status="refused", required=(), required_cited=(), ranks=(),
         cited_expected=0, verified=0, displayed=0),
    made(id="made-up", answerable=False, required=(), required_cited=(), ranks=(),
         cited_expected=0, verified=2, displayed=2),
]  # fmt: skip


def test_aggregates_match_hand_computed_counts() -> None:
    expected = {
        "refusal_accuracy": (3, 5),  # right, wrong (it answered), no
        "refusal_precision": (1, 2),  # of silent and no
        "refusal_recall": (1, 2),  # of no and made-up
        "items_citing_all_required": (1, 3),
        "items_with_required_hit@5": (1, 3),  # rank 3
        "items_with_required_hit@10": (2, 3),  # ranks 3 and 7
        "recall@5": (1, 3),
        "recall@10": (2, 3),
        "mrr": (round(1 / 3 + 1 / 7, 6), 3),
        "ndcg@10": (0.75, 3),
        "citation_accuracy": (2, 6),  # answered, answerable: 2 + 0 of 4 + 2
        "citation_coverage": (1, 3),  # the refusal scores 0
        "verification_rate": (8, 10),  # 4 + 2 + 2 of those and the 2 withheld
    }
    metrics = aggregate(FIVE)
    assert {n: (m.numerator, m.denominator) for n, m in metrics.items()} == expected
    for name, (numerator, denominator) in expected.items():
        metric = metrics[name]
        assert metric.value == pytest.approx(numerator / denominator, abs=1e-6)
        assert metric.value is not None
        assert metric.low is not None
        assert metric.high is not None
        assert metric.low <= metric.value <= metric.high


def test_zero_denominator_is_not_a_perfect_score() -> None:
    metrics = aggregate([made()])
    assert metrics["refusal_precision"].value is None
    assert metrics["refusal_recall"].value is None


# Judging one answer.


def answer_with(mrv: ParsedAct, path: str, quote: str) -> Answer:
    start = max(0, mrv.text.find(quote))
    claim = Claim(MRV, mrv.version, "4", path, quote, start, start + len(quote))
    record = SearchRecord(("q",), 1, (), ())
    return Answer("q", Status.ANSWERED, "extractive", False, (claim,), None, (), record, "")


REAL = "companies shall, for each of their ships, monitor and report"


@pytest.mark.parametrize(
    ("required", "path", "quote", "passed", "words"),
    [
        ("article 4(1)", "article 4(1)", REAL, True, "1 of 1"),
        ("article 20(1)", "article 4(1)", REAL, False, "not cited: 32015R0757 article 20(1)"),
        ("article 4(1)", "article 4(1)", REAL.replace("monitor", "ignore"), False, "NOT VERIFY"),
        ("article 6(1)", "article 6(1)", REAL, False, "NOT VERIFY"),  # real words, wrong article
    ],
)
def test_judging_an_answer(
    mrv: ParsedAct, required: str, path: str, quote: str, passed: bool, words: str
) -> None:
    item = Item("x", "q", True, (Unit(MRV, required, 2),))
    result = judge(item, answer_with(mrv, path, quote), [], {MRV: mrv})
    assert result.passed is passed
    assert words in result.detail
    assert (result.verified == 1) is ("NOT VERIFY" not in words)


def test_answered_unanswerable_item_fails(mrv: ParsedAct) -> None:
    answer = answer_with(mrv, "article 4(1)", REAL)
    result = judge(Item("x", "q", False, ()), answer, [], {MRV: mrv})
    assert not result.passed


# The owner's set.


def test_every_golden_item_has_its_line(run: Run) -> None:
    lines = report(run).splitlines()
    for result in run.items:
        (line,) = [x for x in lines if x.startswith(f"| {result.id} |")]
        assert ("| PASS |" in line) is result.passed
        assert ("| FAIL |" in line) is not result.passed
    assert len(run.items) == 14
    assert all(r.verified == r.displayed for r in run.items)


def test_same_run_same_bytes_and_the_golden_set_is_not_written(
    run: Run, acts: dict[str, ParsedAct]
) -> None:
    before = hashlib.sha256(GOLDEN.read_bytes()).hexdigest()
    again = evaluate(GOLDEN, acts, Answerer(acts.values(), load_hybrid))
    assert again.to_json() == run.to_json()
    assert hashlib.sha256(GOLDEN.read_bytes()).hexdigest() == before


@pytest.mark.parametrize(
    "text",
    [
        "items: []",
        "items: [{id: a, question: q, answerable: true}]",
        "items: [{id: a, question: q, answerable: true, cites: []}]",
        "items: [{id: a, question: q, answerable: maybe, cites: []}]",
        "items: [{id: a, question: q, answerable: true, cites:"
        " [{act: '32015R0757', path: article 999, grade: 2}]}]",
        "items: [{id: a, question: q, answerable: false, cites: []},"
        " {id: a, question: q, answerable: false, cites: []}]",
    ],
)
def test_bad_golden_set_is_an_error_not_a_score(
    tmp_path: Path, acts: dict[str, ParsedAct], text: str
) -> None:
    path = tmp_path / "golden.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CorpusError):
        load_golden(path, acts)


# The gate. Results here are fabricated, to see it fire.


def a_run(*items: ItemResult) -> Run:
    inputs = {"corpus": {MRV: "abc"}, "golden_set": "def", "retrieval": "hybrid", "model": "m@1"}
    return Run(inputs, aggregate(items), items)


GOOD = a_run(made(id="a"), made(id="b"))
WORSE = a_run(
    made(id="a"), made(id="b", passed=False, required_cited=(), cited_expected=0, recall_5=0.0)
)


def baseline(run: Run) -> dict[str, Any]:
    made_baseline = baseline_of(run, "2000-01-01", "fabricated", "test")
    loaded: dict[str, Any] = json.loads(json.dumps(made_baseline))
    return loaded


def test_gate_passes_on_equal_and_on_better() -> None:
    assert gate(GOOD, baseline(GOOD)) == []
    assert gate(GOOD, baseline(WORSE)) == []


def test_gate_fails_on_a_drop_and_names_metric_baseline_and_actual() -> None:
    problems = gate(WORSE, baseline(GOOD))
    assert "citation_coverage: baseline 1.0000, actual 0.5000" in problems
    assert "recall@5: baseline 1.0000, actual 0.5000" in problems
    assert "items that went from PASS to FAIL: b" in problems
    assert not any("mrr" in p for p in problems)


def test_gate_fails_on_the_smallest_drop() -> None:
    was = baseline(GOOD)
    was["metrics"]["mrr"]["value"] += 0.000001
    assert any(p.startswith("mrr: ") for p in gate(GOOD, was))


def test_gate_fails_when_a_metric_becomes_undefined_or_disappears() -> None:
    was = baseline(GOOD)
    was["metrics"]["refusal_recall"]["value"] = 0.5  # now n/a: nothing unanswerable is left
    assert "refusal_recall: baseline 0.5000, actual n/a" in gate(GOOD, was)
    was = baseline(GOOD)
    was["metrics"]["gone"] = {"value": 0.1}
    assert "gone: not in the run" in gate(GOOD, was)
    del was["metrics"]["mrr"]
    assert "mrr: not in the baseline" in gate(GOOD, was)


@pytest.mark.parametrize("name", ["corpus", "golden_set", "retrieval", "model"])
def test_baseline_of_other_inputs_is_stale_not_compared(name: str) -> None:
    was = baseline(GOOD)
    was["inputs"][name] = "other"
    (problem,) = gate(WORSE, was)
    assert problem.startswith(f"stale baseline, {name}: baseline other, actual ")


def test_unverified_displayed_quote_fails_whatever_the_baseline() -> None:
    bad = a_run(made(id="a", verified=3))
    assert "a: 1 displayed quote(s) do not verify" in gate(bad, baseline(bad))


@pytest.mark.parametrize("broken", [{}, {"inputs": {}, "metrics": {"mrr": 1}, "items": {}}, []])
def test_unusable_baseline_fails(broken: Any) -> None:
    (problem,) = gate(GOOD, broken)
    assert "not usable" in problem


@pytest.fixture
def command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., int]:
    """``regcite eval`` with a fabricated run."""

    def execute(fabricated: Run, was: str | None, *more: str) -> int:
        monkeypatch.setattr(cli, "evaluate", lambda *_args: fabricated)
        path = tmp_path / "baseline.json"
        if was is not None:
            path.write_text(was, encoding="utf-8")
        out = str(tmp_path / "out")
        return cli.main(["eval", "--baseline", str(path), "--out", out, *more])

    return execute


def test_command_exits_three_on_a_drop_and_zero_on_a_gain(
    command: Callable[..., int], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert command(WORSE, json.dumps(baseline(GOOD))) == 3
    assert "GATE FAILED recall@5: baseline 1.0000, actual 0.5000" in capsys.readouterr().err
    assert command(GOOD, json.dumps(baseline(WORSE))) == 0
    assert "Gate: passed" in capsys.readouterr().out
    assert json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))
    assert (tmp_path / "out" / "report.md").is_file()


def test_command_fails_without_a_usable_baseline(command: Callable[..., int]) -> None:
    assert command(GOOD, None) == 3
    assert command(GOOD, "{not json") == 3
    assert command(GOOD, None, "--no-gate") == 0


def test_writing_a_baseline_needs_a_reason_and_verified_hybrid_results(
    command: Callable[..., int], tmp_path: Path
) -> None:
    lexical = dataclasses.replace(GOOD, inputs={**GOOD.inputs, "retrieval": "lexical"})
    for bad in (lexical, a_run(made(verified=3))):
        assert command(bad, None, "--write-baseline", "because") == 3
        assert not (tmp_path / "baseline.json").exists()
    with pytest.raises(SystemExit):
        command(GOOD, None, "--write-baseline")
    assert command(GOOD, None, "--write-baseline", "because") == 0
    written = json.loads((tmp_path / "baseline.json").read_text(encoding="utf-8"))
    assert written["reason"] == "because"
    assert gate(GOOD, written) == []


def test_evaluating_without_the_model_is_stale_not_a_lower_score(
    run: Run, acts: dict[str, ParsedAct]
) -> None:
    def absent(_chunks: list[Chunk]) -> HybridIndex:
        raise ModelError("missing")

    lexical = evaluate(GOLDEN, acts, Answerer(acts.values(), absent))
    assert "stale baseline, retrieval: baseline hybrid, actual lexical" in gate(
        lexical, baseline(run)
    )


def test_committed_baseline_is_of_these_inputs(run: Run) -> None:
    was = json.loads((ROOT / "corpus" / "eval-baseline.json").read_text(encoding="utf-8"))
    assert was["inputs"] == run.inputs
