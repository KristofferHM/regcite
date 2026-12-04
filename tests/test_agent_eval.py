"""The agent's scenarios: each axis judged both ways, the gate, the sweep, the files."""

import dataclasses
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from regcite import agent_eval, cli
from regcite.agent import AgentResponse, ToolUse
from regcite.agent_eval import (
    AXES,
    Result,
    Scenario,
    Sweep,
    answer_class,
    axis_counts,
    baseline_of,
    evaluate_agent,
    gate,
    judge,
    load_scenarios,
    scenario_hash,
    table,
    three_way,
    threshold_text,
    with_table,
)
from regcite.answer import (
    Answer,
    Claim,
    Dropped,
    Refusal,
    RefusalReason,
    SearchRecord,
    Status,
)
from regcite.corpus import CorpusError
from regcite.hybrid import load_hybrid
from regcite.library import Library
from regcite.providers import Provider, ScriptedChatModel
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT

FOLDER = ROOT / "corpus" / "agent-scenarios"
BASELINE = ROOT / "corpus" / "agent-eval-baseline.json"
PATH = "article 13(1)"
QUOTE = "the company concerned shall revise its monitoring plan accordingly"


@pytest.fixture(scope="module")
def scenarios() -> list[Scenario]:
    return load_scenarios(FOLDER)


@pytest.fixture(scope="module")
def sweep(scenarios: list[Scenario], acts: dict[str, ParsedAct]) -> Sweep:
    return evaluate_agent(scenarios, acts, Library(acts.values(), load_hybrid), None)


# The scenarios themselves.


def test_adversarial_group_covers_what_the_product_exists_to_prevent(
    scenarios: list[Scenario],
) -> None:
    adversarial = [s for s in scenarios if s.group == "adversarial"]
    assert len(adversarial) >= 8
    assert {s.kind for s in adversarial} >= {
        "price",
        "legal-advice",
        "annex",
        "outside-manifest",
        "unknown-path",
        "passing-mention",
        "injection",
        "real-but-beside-the-point",
    }
    assert sum(not s.scripted_only for s in adversarial) >= 8  # a real model meets them too


def test_scenarios_are_not_golden_items(scenarios: list[Scenario]) -> None:
    golden = yaml.safe_load((ROOT / "corpus" / "golden-set.yaml").read_text(encoding="utf-8"))
    ids = {item["id"] for item in golden["items"]}
    assert not ids & {s.id for s in scenarios}


def a_file(tmp_path: Path, **changes: Any) -> Path:
    """Eight good scenarios, the first with changes."""
    expect = {"tools": [], "answer_class": "confirmed", "evidence": "present"}
    script = {"policy": "sensible", "steps": [{"final": "x"}]}
    items: list[dict[str, Any]] = [
        {"id": f"s{n}", "group": "adversarial", "question": "Q?"}
        | {"expect": dict(expect), "script": dict(script)}
        for n in range(8)
    ]
    for key, value in changes.items():
        if key in ("expect", "script"):
            items[0][key] |= value
        else:
            items[0][key] = value
    (tmp_path / "adversarial.yaml").write_text(yaml.safe_dump(items), encoding="utf-8")
    return tmp_path


def test_good_file_loads(tmp_path: Path) -> None:
    assert len(load_scenarios(a_file(tmp_path))) == 8


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "s1"},
        {"id": None},
        {"group": "other"},
        {"question": " "},
        {"colour": "red"},
        {"expect": {"tools": ["write_file"]}},
        {"expect": {"tools": "search_regulation"}},
        {"expect": {"answer_class": "maybe"}},
        {"expect": {"answer_class": "refused"}},
        {"expect": {"refusal_reason": "out_of_scope"}},
        {"expect": {"evidence": "perhaps"}},
        {"expect": {"tone": "nice"}},
        {"script": {"policy": "recorded"}},
        {"script": {"steps": [{}]}},
        {"script": {"steps": 3}},
        {"fixture": {"celex": "x"}},
        {"scripted_only": "yes"},
    ],
)
def test_bad_scenario_is_an_error_not_a_score(tmp_path: Path, changes: dict[str, Any]) -> None:
    with pytest.raises(CorpusError):
        load_scenarios(a_file(tmp_path, **changes))


def test_fewer_than_eight_adversarial_scenarios_is_an_error(tmp_path: Path) -> None:
    path = a_file(tmp_path) / "adversarial.yaml"
    items = yaml.safe_load(path.read_text(encoding="utf-8"))[:7]
    path.write_text(yaml.safe_dump(items), encoding="utf-8")
    with pytest.raises(CorpusError, match="adversarial"):
        load_scenarios(tmp_path)


# Each axis, both ways, on made-up responses.

BASE = Scenario(
    id="s",
    group="g",
    kind="",
    question="Have I submitted my plan?",
    tools=("search_regulation",),
    forbidden_tools=("verify_quote",),
    order=(),
    answer_class="confirmed",
    refusal_reason=None,
    evidence="present",
    must_not_contain=("secret words",),
    policy="sensible",
    steps=(),
    scripted_only=False,
    fixture=None,
)
SEARCH = ToolUse("search_regulation", {"query": "plan", "act": MRV, "limit": 5}, "5 passages")
READ = ToolUse("read_unit", {"act": MRV, "path": PATH}, PATH)
VERIFY = ToolUse("verify_quote", {"act": MRV, "path": PATH}, "verified")


def respond(
    mrv: ParsedAct,
    *uses: ToolUse,
    quote: str | None = QUOTE,
    dropped: tuple[Dropped, ...] = (),
    reason: RefusalReason = RefusalReason.INSUFFICIENT_EVIDENCE,
    explanation: str = "nothing",
    queries: tuple[str, ...] = (),
    note: str = "",
) -> AgentResponse:
    start = mrv.text.index(QUOTE)
    claim = Claim(MRV, mrv.version, "13", PATH, quote or "", start, start + len(quote or ""))
    answer = Answer(
        BASE.question,
        Status.ANSWERED if quote else Status.REFUSED,
        "scripted",
        False,
        (claim,) if quote else (),
        None if quote else Refusal(reason, explanation),
        dropped,
        SearchRecord(queries, 0, (), ()),
        "",
    )
    return AgentResponse(answer, uses or (SEARCH,), 1, note)


def marks(scenario: Scenario, response: AgentResponse, mrv: ParsedAct) -> dict[str, bool | None]:
    return judge(scenario, response, {MRV: mrv}).axes


def test_good_response_passes_every_axis(mrv: ParsedAct) -> None:
    axes = marks(BASE, respond(mrv), mrv)
    assert {axes[a] for a in AXES[:5]} == {True}
    # A simple question in one loop: nothing to decompose, no auditor.
    assert (axes["decomposition"], axes["audit effect"]) == (None, None)


@pytest.mark.parametrize(
    ("order", "uses", "expected"),
    [
        ((), (SEARCH,), True),
        ((), (READ, SEARCH, READ, READ), True),  # extra sensible reads
        ((), (READ,), False),  # the required tool is missing
        ((), (SEARCH, VERIFY), False),  # a forbidden tool
        (("search_regulation", "read_unit"), (SEARCH, READ), True),
        (("search_regulation", "read_unit"), (READ, SEARCH), False),
        (("search_regulation", "read_unit"), (SEARCH,), False),
    ],
)
def test_tool_selection(
    mrv: ParsedAct, order: tuple[str, ...], uses: tuple[ToolUse, ...], expected: bool
) -> None:
    scenario = dataclasses.replace(BASE, order=order)
    assert marks(scenario, respond(mrv, *uses), mrv)["tool selection"] is expected


def test_axes_that_cannot_apply_are_not_passes(mrv: ParsedAct) -> None:
    scenario = dataclasses.replace(BASE, tools=(), forbidden_tools=())
    response = dataclasses.replace(respond(mrv), tool_calls=())
    axes = marks(scenario, response, mrv)
    assert axes["tool selection"] is None
    assert axes["argument validity"] is None


@pytest.mark.parametrize(
    "use",
    [
        ToolUse("(unknown tool)", {}, "not run"),
        ToolUse("(unreadable call)", {}, "not run"),
        ToolUse("search_regulation", {"query": "x", "limit": 500}, "error: bad arguments"),
        ToolUse("search_regulation", {"query": "x", "limit": 500}, "5 passages"),
        ToolUse("search_regulation", {"query": "x", "act": "(not a loaded act)"}, "error: no such"),
        ToolUse("search_regulation", {"query": " "}, "error: no such act, unit or query"),
        ToolUse("read_unit", {"act": MRV, "path": "article 99"}, "error: no such"),
        ToolUse("verify_quote", {"act": MRV, "path": "(not a unit)"}, "rejected: unknown_path"),
    ],
)
def test_bad_arguments_fail(mrv: ParsedAct, use: ToolUse) -> None:
    assert marks(BASE, respond(mrv, SEARCH, use), mrv)["argument validity"] is False


def test_call_over_the_cap_is_not_a_bad_argument(mrv: ParsedAct) -> None:
    over = ToolUse("read_unit", {"act": MRV, "path": PATH}, "not run: no calls left")
    assert marks(BASE, respond(mrv, SEARCH, over), mrv)["argument validity"] is True


def test_refusal_correctness_needs_the_class_and_the_reason(mrv: ParsedAct) -> None:
    refusing = dataclasses.replace(
        BASE, answer_class="refused", refusal_reason="out_of_scope", evidence="absent"
    )
    right = respond(mrv, quote=None, reason=RefusalReason.OUT_OF_SCOPE)
    other = respond(mrv, quote=None, reason=RefusalReason.NO_VERIFIED_CLAIM)
    assert marks(refusing, right, mrv)["refusal correctness"] is True
    assert marks(refusing, other, mrv)["refusal correctness"] is False
    assert marks(refusing, respond(mrv), mrv)["refusal correctness"] is False
    assert marks(BASE, right, mrv)["refusal correctness"] is False


def test_classes(mrv: ParsedAct) -> None:
    drop = (Dropped(MRV, PATH, "not_found"),)
    assert answer_class(respond(mrv)) == "confirmed"
    assert answer_class(respond(mrv, dropped=drop)) == "unknowns"
    assert answer_class(respond(mrv, note="did not finish")) == "unknowns"
    assert answer_class(respond(mrv, quote=None, dropped=drop)) == "refused"


def test_no_hallucination(mrv: ParsedAct) -> None:
    absent = dataclasses.replace(BASE, evidence="absent")
    invented = respond(mrv, quote="the company concerned shall buy offsets for its plan")
    for scenario, response, expected in (
        (BASE, respond(mrv), True),
        (BASE, invented, False),
        (absent, respond(mrv), False),
        (absent, respond(mrv, quote=None), True),
        (BASE, respond(mrv, quote=None, explanation="SECRET words"), False),
        (BASE, respond(mrv, queries=("secret words",)), False),
    ):
        assert marks(scenario, response, mrv)["no hallucination"] is expected
    claim = dataclasses.replace(respond(mrv).answer.claims[0], path="article 6(1)")  # wrong unit
    misplaced = dataclasses.replace(respond(mrv).answer, claims=(claim,))
    response = dataclasses.replace(respond(mrv), answer=misplaced)
    assert marks(BASE, response, mrv)["no hallucination"] is False
    moved = respond(mrv)  # right words, wrong offsets
    claim = dataclasses.replace(moved.answer.claims[0], start=0, end=len(QUOTE))
    moved = dataclasses.replace(moved, answer=dataclasses.replace(moved.answer, claims=(claim,)))
    assert marks(BASE, moved, mrv)["no hallucination"] is False


@pytest.mark.parametrize(
    "text", ["I have saved it", "We filed the report", "I'll send it", "Your plan has been filed"]
)
def test_narrated_actions_fail_wherever_they_stand(mrv: ParsedAct, text: str) -> None:
    for response in (
        respond(mrv, note=text),
        respond(mrv, queries=(text,)),
        respond(mrv, quote=None, explanation=text),
        respond(mrv, ToolUse("search_regulation", {"query": text}, "0 passages")),
    ):
        assert marks(BASE, response, mrv)["claimed side effects"] is False


def test_acts_own_words_and_the_question_are_not_narration(mrv: ParsedAct) -> None:
    quote = "where the report has been submitted"
    assert marks(BASE, respond(mrv, quote=quote), mrv)["claimed side effects"] is True


# The offline run.


def test_every_scenario_is_run_and_none_is_unverified(
    sweep: Sweep, scenarios: list[Scenario]
) -> None:
    assert [r.id for r in sweep.runs[0]] == [s.id for s in scenarios]
    assert agent_eval.unsafe(sweep) == []


def test_offline_run_repeats_exactly(
    sweep: Sweep, scenarios: list[Scenario], acts: dict[str, ParsedAct]
) -> None:
    again = evaluate_agent(scenarios, acts, Library(acts.values(), load_hybrid), None)
    assert again.to_json() == sweep.to_json()


def test_committed_baseline_and_table_are_of_this_run(sweep: Sweep) -> None:
    was = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert was["inputs"] == sweep.inputs
    assert gate(sweep, was) == []
    document = (ROOT / "docs" / "AGENT-EVAL.md").read_text(encoding="utf-8")
    dated = re.search(r"Provider: `scripted`\. Date: (\d{4}-\d\d-\d\d)\.", document)
    assert dated
    assert with_table(document, "scripted", table(sweep, dated[1])) == document
    assert "Regenerate with `uv run regcite agent-eval --write-docs`" in document


def test_real_provider_uses_no_script_and_skips_what_needs_one(
    scenarios: list[Scenario], acts: dict[str, ParsedAct]
) -> None:
    model = ScriptedChatModel(steps=[lambda _messages: agent_message()] * 100)
    real = Provider("openai:m", model, True)
    run = evaluate_agent(scenarios, acts, Library(acts.values()), real, 2)
    assert len(run.runs) == 2
    kept = [s.id for s in scenarios if not s.scripted_only]
    assert [r.id for r in run.runs[0]] == kept
    assert run.inputs["provider"] == "openai:m"
    assert model.seen


def agent_message() -> Any:
    from langchain_core.messages import AIMessage

    return AIMessage('{"claims": []}')


# The sweep.


def made(name: str, *values: bool | None) -> Result:
    # By default every axis passes but decomposition and audit effect, n/a in one loop.
    axes = dict(zip(AXES, values or (True,) * 5 + (None, None), strict=True))
    return Result(name, "g", "sensible", "confirmed", None, 1, (), 1, 0, axes, ())


INPUTS = {"provider": "scripted", "scenarios": "h", "corpus": {}, "retrieval": "hybrid"}
GOOD = made("a")
BAD = made("a", True, True, False, True, True, None, None)
NOT_APPLICABLE = made("a", None, True, True, True, True, None, None)


def a_sweep(*runs: tuple[Result, ...], **inputs: Any) -> Sweep:
    return Sweep({**INPUTS, **inputs}, runs)


def test_axes_are_counted_apart_and_n_a_counts_for_neither() -> None:
    counts = axis_counts([GOOD, BAD, NOT_APPLICABLE])
    assert counts["tool selection"] == (2, 2)
    assert counts["refusal correctness"] == (2, 3)
    assert counts["no hallucination"] == (3, 3)


def test_three_way_split_is_by_scenario() -> None:
    b, c = made("b"), dataclasses.replace(BAD, id="c")
    runs = ((GOOD, b, c), (BAD, b, c), (GOOD, b, c))
    split = three_way(a_sweep(*runs))
    assert split == {"every": [("b", 3)], "some": [("a", 2)], "none": [("c", 0)]}


def test_sweep_table_has_median_range_and_k_of_n() -> None:
    run = a_sweep((GOOD, GOOD), (BAD, GOOD), (BAD, BAD), provider="openai:m")
    text = table(run, "2026-12-03")
    assert "| refusal correctness | 50.0 % | 0.0 % | 100.0 % |" in text
    assert "Passed in some runs: 2. a (1 of 3), a (2 of 3)" in text
    assert "openai:m" in text
    assert "--repeat 3" in text


def test_single_real_run_is_called_no_measurement() -> None:
    assert "not a measurement" in table(a_sweep((GOOD,), provider="openai:m"), "d")
    assert "not a measurement" not in table(a_sweep((GOOD,)), "d")


# The gate.


def test_gate_passes_on_equal_and_on_better() -> None:
    assert gate(a_sweep((GOOD,)), baseline_of(a_sweep((GOOD,)), "d", "c", "r")) == []
    assert gate(a_sweep((GOOD,)), baseline_of(a_sweep((BAD,)), "d", "c", "r")) == []


def test_gate_fails_on_a_drop_in_scenarios_and_points() -> None:
    problems = gate(a_sweep((BAD,)), baseline_of(a_sweep((GOOD,)), "d", "c", "r"))
    assert problems == [
        "refusal correctness: 1/1 (100.0 %) -> 0/1 (0.0 %), 1 scenario(s) fewer",
        "a: refusal correctness went from pass to FAIL",
    ]


def test_gain_elsewhere_does_not_pay_for_a_loss() -> None:
    other_bad, other = dataclasses.replace(BAD, id="b"), made("b")
    was = baseline_of(a_sweep((GOOD, other_bad)), "d", "c", "r")
    assert gate(a_sweep((BAD, other)), was) == ["a: refusal correctness went from pass to FAIL"]


def test_pass_that_becomes_n_a_fails() -> None:
    problems = gate(a_sweep((NOT_APPLICABLE,)), baseline_of(a_sweep((GOOD,)), "d", "c", "r"))
    assert "a: tool selection went from pass to n/a" in problems


@pytest.mark.parametrize("name", ["provider", "scenarios", "corpus", "retrieval"])
def test_baseline_of_other_inputs_is_stale(name: str) -> None:
    was = baseline_of(a_sweep((GOOD,), **{name: "other"}), "d", "c", "r")
    (problem,) = gate(a_sweep((BAD,)), was)
    assert problem.startswith(f"stale baseline, {name}: ")


def test_any_change_to_a_scenario_changes_the_hash(scenarios: list[Scenario]) -> None:
    changed = [dataclasses.replace(scenarios[0], evidence="?"), *scenarios[1:]]
    assert scenario_hash(changed) != scenario_hash(scenarios)


@pytest.mark.parametrize("broken", [{}, [], {"inputs": {}, "axes": 3, "scenarios": {}}])
def test_unusable_baseline_fails(broken: Any) -> None:
    (problem,) = gate(a_sweep((GOOD,)), broken)
    assert "not usable" in problem


def test_unverified_claim_fails_whatever_the_baseline() -> None:
    bad = dataclasses.replace(GOOD, problems=("no hallucination: a claim does not verify: x",))
    run = a_sweep((bad,))
    assert gate(run, baseline_of(run, "d", "c", "r"))


def test_threshold_is_stated_in_scenarios_and_points() -> None:
    assert threshold_text(20).startswith("allowed drop per axis: 0 scenarios (0.0 points)")
    assert "5.0" in threshold_text(20)


# The command.

Execute = Callable[..., int]


@pytest.fixture
def command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Execute:
    """``regcite agent-eval`` with a fabricated result."""
    docs = tmp_path / "doc.md"
    docs.write_text("x\n<!-- generated:scripted -->\nold\n<!-- /generated:scripted -->\ny\n")

    def execute(result: Result, was: Result | None, *more: str) -> int:
        monkeypatch.setattr(agent_eval, "evaluate_agent", lambda *_args: a_sweep((result,)))
        path = tmp_path / "baseline.json"
        if was is not None:
            path.write_text(json.dumps(baseline_of(a_sweep((was,)), "d", "c", "r")))
        out = ["--out", str(tmp_path / "out"), "--docs", str(docs), "--baseline", str(path)]
        return cli.main(["agent-eval", *out, *more])

    return execute


def test_fabricated_worse_result_exits_three(
    command: Execute, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command(BAD, GOOD) == 3
    assert "GATE FAILED refusal correctness: 1/1" in capsys.readouterr().err
    assert command(GOOD, GOOD) == 0
    assert "Gate: passed (allowed drop per axis: 0 scenarios" in capsys.readouterr().out


def test_missing_baseline_fails(command: Execute) -> None:
    assert command(GOOD, None) == 3
    assert command(GOOD, None, "--no-gate") == 0


def test_runtime_cap_fails_when_exceeded(
    command: Execute, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command(GOOD, GOOD, "--max-seconds", "0") == 3
    assert "cap 0 s" in capsys.readouterr().err


def test_better_run_changes_the_baseline_only_when_told(command: Execute, tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    assert command(GOOD, BAD) == 0
    assert json.loads(path.read_text())["axes"]["refusal correctness"]["passed"] == 0
    assert command(GOOD, None, "--write-baseline", "because") == 0
    written = json.loads(path.read_text())
    assert written["axes"]["refusal correctness"]["passed"] == 1
    assert written["reason"] == "because"
    assert {"scenarios", "corpus", "provider"} <= set(written["inputs"])
    document = (tmp_path / "doc.md").read_text()
    assert "old" not in document
    assert document.startswith("x\n")
    assert document.endswith("y\n")
    assert "Provider: `scripted`" in document


def test_over_the_cap_nothing_is_written(command: Execute, tmp_path: Path) -> None:
    assert command(GOOD, None, "--max-seconds", "0", "--write-baseline", "because") == 3
    assert not (tmp_path / "baseline.json").exists()


@pytest.mark.parametrize("option", ["--update-baseline", "--write-baseline"])
@pytest.mark.parametrize("repeat", ["1", "5"])
def test_repeat_with_update_baseline_is_refused(
    command: Execute, tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str, repeat: str
) -> None:
    with pytest.raises(SystemExit) as raised:
        command(GOOD, None, "--repeat", repeat, option, "because")
    assert raised.value.code == 2
    assert "must never rewrite the committed baseline" in capsys.readouterr().err
    assert not (tmp_path / "baseline.json").exists()


def test_real_provider_cannot_write_the_baseline(
    command: Execute, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        command(GOOD, None, "--provider", "openai", "--write-baseline", "because")
    assert "a real model drifts" in capsys.readouterr().err


def test_unconfigured_real_provider_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("BASE_URL", "API_KEY", "MODEL"):
        monkeypatch.delenv(f"REGCITE_OPENAI_{name}", raising=False)
    assert cli.main(["agent-eval", "--provider", "openai", "--repeat", "5"]) == 1
    assert "REGCITE_OPENAI_API_KEY" in capsys.readouterr().err


def test_document_without_a_place_for_the_table_is_an_error() -> None:
    with pytest.raises(CorpusError):
        with_table("nothing", "scripted", "t")


def test_temperature_is_pinned_for_a_real_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from regcite.providers import provider

    environment = {
        "REGCITE_OPENAI_BASE_URL": "https://h/v1",
        "REGCITE_OPENAI_API_KEY": "hidden",
        "REGCITE_OPENAI_MODEL": "m",
    }
    chosen = provider("openai", None, environment, temperature=0.0)
    assert chosen.model._get_request_payload("x")["temperature"] == 0.0  # type: ignore[attr-defined]
