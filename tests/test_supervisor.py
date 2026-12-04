"""The supervisor graph: its bounds, its plan, its auditor, its triage, the contract it shares
with the single agent, and its place in the agent evaluation."""

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from regcite import agent, answer, cli
from regcite.agent import DOES_NOT_ANSWER, MAX_TOOL_CALLS, AgentResponse, run_agent
from regcite.agent_eval import (
    AXES,
    Result,
    answer_class,
    decide,
    evaluate_agent,
    load_scenarios,
)
from regcite.answer import Answerer, Status
from regcite.library import Library
from regcite.modes import DEFAULT_MODE
from regcite.providers import Provider, RoutedScriptModel, ScriptedChatModel, routed, steps_of
from regcite.supervisor import MAX_AUDIT_ROUNDS, MAX_SUBQUESTIONS, PLANNING, run_supervisor
from regcite.verify import ParsedAct
from tests.conftest import ROOT

MRV, FUELEU = "32015R0757", "32023R1805"
ISSUES = "Who issues the MRV document of compliance?"
ISSUER = {
    "act": MRV,
    "path": "article 17(1)",
    "quote": "the verifier shall issue, on the basis of the verification report, a document of"
    " compliance for the ship concerned",
}
BESIDE = {
    "act": FUELEU,
    "path": "article 23(8)",
    "quote": "The company shall remain responsible for the payment of the FuelEU penalties",
}
SEARCH = {
    "tool_calls": [{"name": "search_regulation", "args": {"query": "document of compliance"}}]
}


def final(*claims: dict[str, str]) -> dict[str, Any]:
    return {"final": {"claims": list(claims)}}


@pytest.fixture(scope="module")
def library(acts: dict[str, ParsedAct]) -> Library:
    return Library(acts.values())  # lexical: these tests are about the graph, not the ranking


@pytest.fixture(scope="module")
def answerer(acts: dict[str, ParsedAct]) -> Answerer:
    return Answerer(acts.values())


def supervise(
    library: Library, answerer: Answerer, plan: list[str], research: list[Any], **more: Any
) -> tuple[AgentResponse, RoutedScriptModel]:
    chosen = routed(plan, research, PLANNING)
    assert isinstance(chosen.model, RoutedScriptModel)
    question = more.pop("question", " and ".join(plan))
    return run_supervisor(question, library, chosen, answerer, **more), chosen.model


# Bounds: each ends the run normally.


def test_a_model_that_never_finishes_stops_at_the_caps(
    library: Library, answerer: Answerer
) -> None:
    response, model = supervise(library, answerer, [ISSUES], [[SEARCH] * 100])
    ran = [u for u in response.tool_calls if not u.outcome.startswith("not run")]
    assert len(ran) <= MAX_TOOL_CALLS
    assert response.answer.status == Status.REFUSED
    assert "turns" in response.bounds
    assert answer_class(response) == "refused"
    assert len(model.seen) < 100


def test_calls_are_capped_across_all_sub_questions(library: Library, answerer: Answerer) -> None:
    plan = [f"{ISSUES} Part {n}." for n in range(1, 4)]
    eager = [{"tool_calls": [SEARCH["tool_calls"][0]] * 5}] * 20
    response, _ = supervise(library, answerer, plan, [eager] * 3, question=ISSUES)
    # The cap counts every call recorded, refused ones too, as in the single agent; each loop
    # gets its share of what is left, so a loop that asks for more than its share loses it.
    ran = [u for u in response.tool_calls if not u.outcome.startswith("not run")]
    assert 0 < len(ran) <= MAX_TOOL_CALLS
    assert len(response.tool_calls) > len(ran)  # some were refused, not run
    assert "tool calls" in response.bounds
    assert response.answer.status == Status.REFUSED


def test_a_plan_over_the_bound_is_cut_and_says_so(library: Library, answerer: Answerer) -> None:
    plan = [f"{ISSUES} Part {n}." for n in range(1, 6)]
    research = [[SEARCH, final(ISSUER)]] * 5
    response, _ = supervise(library, answerer, plan, research, question=ISSUES)
    assert response.plan == tuple(plan[:MAX_SUBQUESTIONS])
    assert "sub-questions" in response.bounds
    assert f"only the first {MAX_SUBQUESTIONS} were researched" in response.note


def test_audit_rounds_are_capped(library: Library, answerer: Answerer) -> None:
    question = "Is our charterer liable to us for the cost of delay in port?"
    response, model = supervise(library, answerer, [question], [[final(BESIDE)] * 6])
    assert model.used[question] == MAX_AUDIT_ROUNDS
    assert [d.reason for d in response.answer.dropped] == [DOES_NOT_ANSWER] * MAX_AUDIT_ROUNDS
    assert "audit rounds" in response.bounds
    assert response.answer.status == Status.REFUSED


def test_the_time_ceiling_ends_the_run(library: Library, answerer: Answerer) -> None:
    response, model = supervise(library, answerer, [ISSUES], [[SEARCH, final(ISSUER)]], seconds=0)
    assert "time" in response.bounds
    assert response.answer.status == Status.REFUSED
    assert response.tool_calls == ()
    assert model.seen == []


# The plan.


def test_a_compound_question_gets_its_sub_questions_and_a_simple_one_stays_whole(
    library: Library, answerer: Answerer
) -> None:
    two = ["Which document of compliance must be held under MRV?", "And under FuelEU?"]
    response, _ = supervise(library, answerer, two, [[final()], [final()]], question="both")
    assert response.plan == tuple(two)
    response, _ = supervise(library, answerer, [ISSUES], [[final(ISSUER)]], question=ISSUES)
    assert response.plan == (ISSUES,)


@pytest.mark.parametrize("reply", ["not json", '{"sub_questions": []}', '{"parts": ["a"]}'])
def test_an_unusable_plan_keeps_the_question_whole(
    library: Library, answerer: Answerer, reply: str
) -> None:
    from langchain_core.messages import AIMessage

    model = RoutedScriptModel(
        plan=AIMessage(reply),
        research={ISSUES: steps_of([final(ISSUER)])},
        planning_marker=PLANNING,
    )
    response = run_supervisor(ISSUES, library, Provider("scripted", model, False), answerer)
    assert response.plan == (ISSUES,)
    assert "kept whole" in response.note
    assert [c.path for c in response.answer.claims] == ["article 17(1)"]


# The auditor.


def test_an_unaudited_claim_never_reaches_the_response_and_its_drop_is_listed(
    library: Library, answerer: Answerer
) -> None:
    response, _ = supervise(library, answerer, [ISSUES], [[final(ISSUER, BESIDE)]])
    assert [(c.celex, c.path) for c in response.answer.claims] == [(MRV, "article 17(1)")]
    dropped = [(d.celex, d.path, d.reason) for d in response.answer.dropped]
    assert dropped == [(FUELEU, "article 23(8)", DOES_NOT_ANSWER)]
    assert answer_class(response) == "unknowns"
    assert "Dropped: 32023R1805 article 23(8): does_not_answer" in response.render()


def test_the_verifier_drops_first_and_the_auditor_never_sees_it(
    library: Library, answerer: Answerer, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, int, int]] = []
    supports = Answerer.supports

    def spy(self: Answerer, question: str, celex: str, start: int, end: int) -> bool:
        seen.append((celex, start, end))
        return supports(self, question, celex, start, end)

    monkeypatch.setattr(Answerer, "supports", spy)
    invented = {**ISSUER, "quote": "the verifier checks the report"}
    response, _ = supervise(library, answerer, [ISSUES], [[final(ISSUER, invented)]])
    assert len(seen) == 1  # only the real quote was audited
    assert [d.reason for d in response.answer.dropped] == ["not_found"]
    assert [c.path for c in response.answer.claims] == ["article 17(1)"]


def test_every_claim_dropped_by_the_auditor_is_a_refusal_naming_the_search(
    library: Library, answerer: Answerer
) -> None:
    question = "Is our charterer liable to us for the cost of delay in port?"
    response, _ = supervise(library, answerer, [question], [[SEARCH, final(BESIDE)]])
    refusal = response.answer.refusal
    assert refusal is not None
    assert refusal.reason.value == "insufficient_evidence"
    assert "did not answer the question they were found for" in refusal.explanation
    assert "Searched: " in refusal.explanation
    assert "'document of compliance'" in refusal.explanation


# Triage.


@pytest.mark.parametrize(
    "question",
    [
        "How much ETS allowance does a Klaipeda-Karlshamn crossing cost in 2026?",
        "Should we contest a FuelEU penalty?",
        "What does Directive 2009/16/EC require of port State control?",
    ],
)
def test_triage_refuses_out_of_scope_without_a_model_or_a_tool(
    library: Library, answerer: Answerer, question: str
) -> None:
    response, model = supervise(library, answerer, [question], [[SEARCH]], question=question)
    assert response.answer.refusal is not None
    assert response.answer.refusal.reason.value == "out_of_scope"
    assert response.tool_calls == ()
    assert model.seen == []
    assert response.mode == "supervisor"


# One contract for both modes.


def test_both_modes_use_the_same_tools_verifier_and_assembly(
    library: Library, answerer: Answerer, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, list[str]] = {"build_tools": [], "assemble": [], "verify": []}

    def spy(name: str, function: Callable[..., Any]) -> Callable[..., Any]:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            calls[name].append(name)
            return function(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(agent, "build_tools", spy("build_tools", agent.build_tools))
    monkeypatch.setattr(agent, "assemble", spy("assemble", answer.assemble))
    monkeypatch.setattr(Library, "verify_quote", spy("verify", Library.verify_quote))
    steps = [
        {"tool_calls": [{"name": "verify_quote", "args": ISSUER}]},
        final(ISSUER),
    ]
    single = Provider("scripted", ScriptedChatModel(steps=steps_of(steps)), False)
    one = run_agent(ISSUES, library, single, answerer)
    counts = {name: len(c) for name, c in calls.items()}
    two, _ = supervise(library, answerer, [ISSUES], [steps], question=ISSUES)
    assert {name: len(c) - counts[name] for name, c in calls.items()} == {
        "build_tools": 1,
        "assemble": 1,
        "verify": 2,  # the tool call, and the auditor's check before it audits
    }
    assert counts == {"build_tools": 1, "assemble": 1, "verify": 1}
    assert one.answer.claims == two.answer.claims
    assert json.loads(one.to_json())["mode"] == "single"
    assert json.loads(two.to_json())["mode"] == "supervisor"


def test_agent_command_takes_the_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"plan": [ISSUES], "research": [[final(ISSUER)]]}))
    base = ["agent", ISSUES, "--provider", "scripted", "--script", str(script), "--json"]
    assert cli.main([*base, "--mode", "supervisor"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "supervisor"
    assert payload["plan"] == [ISSUES]
    assert [c["path"] for c in payload["claims"]] == ["article 17(1)"]
    script.write_text(json.dumps([final(ISSUER)]))
    assert cli.main(base) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == DEFAULT_MODE == "single"


def test_no_network_on_the_supervisors_offline_path(tmp_path: Path) -> None:
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"plan": [ISSUES], "research": [[SEARCH, final(ISSUER)]]}))
    program = (
        "import sys\n"
        "def hook(event, args):\n"
        "    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):\n"
        "        print('NETWORK', event, args, file=sys.stderr)\n"
        "        raise OSError('network cut off')\n"
        "sys.addaudithook(hook)\n"
        "from regcite.cli import main\n"
        "sys.exit(main(['agent', sys.argv[1], '--mode', 'supervisor', '--provider', 'scripted',"
        " '--script', sys.argv[2], '--json']))\n"
    )
    command = [sys.executable, "-c", program, ISSUES, str(script)]
    done = subprocess.run(command, capture_output=True, cwd=ROOT, encoding="utf-8", check=False)
    assert done.returncode == 0, done.stderr
    assert "NETWORK" not in done.stderr
    assert json.loads(done.stdout)["status"] == "answered"


# The evaluation.


def result(name: str, refusal: bool, hallucination: bool, tools: bool = True) -> Result:
    axes: dict[str, bool | None] = dict.fromkeys(AXES, True)
    axes |= {"refusal correctness": refusal, "no hallucination": hallucination}
    axes["tool selection"] = tools
    return Result(name, "g", "sensible", "confirmed", None, 1, (), 1, 0, axes, ())


def test_decision_rule() -> None:
    base = [result("a", True, False), result("b", True, True)]
    better = [result("a", True, True), result("b", True, True)]
    worse = [result("a", True, True), result("b", False, True)]
    assert decide(base, better) == (
        "supervisor",
        "the supervisor passes more on no hallucination and fewer on none",
    )
    assert decide(base, base)[0] == "single"
    assert decide(base, worse) == (
        "single",
        "the supervisor passes fewer scenarios on refusal correctness",
    )
    regress = [result("a", True, True, tools=False), result("b", True, True)]
    assert decide(base, regress)[0] == "single"


def test_the_default_mode_is_what_the_offline_comparison_decided(
    acts: dict[str, ParsedAct],
) -> None:
    scenarios = load_scenarios(ROOT / "corpus" / "agent-scenarios")
    library = Library(acts.values())
    single = evaluate_agent(scenarios, acts, library, None, 1, "single")
    supervisor = evaluate_agent(scenarios, acts, library, None, 1, "supervisor")
    assert decide(single.runs[0], supervisor.runs[0])[0] == DEFAULT_MODE
    assert supervisor.inputs["mode"] == "supervisor"
    with pytest.raises(ValueError, match="no mode"):
        evaluate_agent(scenarios, acts, library, None, 1, "swarm")


def test_eval_report_holds_both_modes_and_the_new_axes(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert cli.main(["agent-eval", "--no-gate", "--out", str(out)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## Single agent or supervisor" in text
    assert "| Axis | single | supervisor |" in text
    for row in ("decomposition", "audit effect", "cost: tool calls", "cost: model turns"):
        assert f"| {row} |" in text
    assert "cost: ended unknowns at a bound" in text
    assert "Claims the auditor dropped:" in text
    result_json = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result_json["inputs"]["mode"] == DEFAULT_MODE


def test_the_auditor_is_the_coverage_rule_until_a_measurement_says_otherwise() -> None:
    # E10c: neither cross-encoder separated the labelled pairs (docs/AGENT-EVAL.md, "Entailment").
    from regcite import entailment, supervisor

    assert entailment.AUDITOR == "coverage"
    source = Path(supervisor.__file__).read_text(encoding="utf-8")
    assert "answerer.supports(" in source
    assert "entailment" not in source.split('"""', 2)[2]  # the code, past the docstring
