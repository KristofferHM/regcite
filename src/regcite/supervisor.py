"""A supervisor over the agent's tools: triage, plan, research per sub-question, audit, respond.

    START -> triage --declined--------------------------------------------> respond -> END
                    --in scope--> plan -> research -> audit --retry--> research
                                                            --done---> respond -> END

- triage    ``Answerer.declines``, the rule the single agent applies too: out of scope is refused
            before any model or tool is asked.
- plan      one reply of the model: ``{"sub_questions": [...]}``. More than ``MAX_SUBQUESTIONS``
            are cut, and the cut is noted; an unreadable plan keeps the question whole.
- research  per sub-question, the single agent's own loop (``agent._converse``) over the same
            tools and dispatch, with that sub-question's share of the turns and of the calls left.
- audit     each proposed quote: first the verifier (an unverifiable quote is dropped and the
            auditor never sees it), then ``Answerer.supports``: does the passage the quote lies in
            support an answer to its sub-question, by the extractive answer's coverage rule? A
            sub-question left with nothing is researched once more, if a round and calls are left.
- respond   ``agent.respond``, the single agent's assembly: only audited claims; what the
            verifier or the auditor dropped is listed; nothing left is a refusal naming the search.

Why coverage and not entailment: the pinned cross-encoder's scores of (question, quote) were
measured first (``scripts/calibrate_entailment.py``, 2026-12-04). The scores of quotes that answer
and of quotes that do not overlap from end to end: below -9 lie 39 of 55 golden-set positives and
101 of 143 golden-set negatives; the scenarios' sensible claims range from -10.87 to +7.00, their
negatives from -11.03 to +2.54. No threshold separates them, so none is shipped. The coverage rule
accepts 40/55 golden positives and 7/143 golden negatives, but only 4/12 of the scenarios' sensible
claims (docs/AGENT-EVAL.md, "Entailment").

Bounds, each a normal end (``unknowns`` or a refusal, never an exception), and where they are kept:
``MAX_SUBQUESTIONS`` in ``plan``; ``agent.MAX_TOOL_CALLS`` over the whole run, in ``agent._Run``
(one run shared by every loop); ``MAX_AUDIT_ROUNDS`` in ``_after_audit``; ``SECONDS`` checked before
every model reply, in ``agent._converse`` and in ``plan``.
"""

import json
import time
from dataclasses import dataclass, field, replace
from typing import Literal, TypedDict, cast

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from regcite.agent import (
    DOES_NOT_ANSWER,
    MAX_TOOL_CALLS,
    MAX_TURNS,
    AgentResponse,
    _claims,
    _converse,
    _Run,
    chat,
    respond,
)
from regcite.answer import Answer, Answerer, Dropped
from regcite.library import Library
from regcite.providers import Provider
from regcite.verify import Citation, Verified

MAX_SUBQUESTIONS = 3
MAX_AUDIT_ROUNDS = 2
SECONDS = 120.0  # the whole run, model replies included
PLANNING = "You split a question about EU law into the questions that must be researched."
PLAN_SYSTEM = (
    PLANNING
    + """ A question about one thing stays one question. A question that asks
about several things, or about the same thing in several acts, becomes one sub-question for each,
at most three. Do not answer anything.

Reply with JSON only: {"sub_questions": ["...", "..."]}"""
)
RETRY = (
    "The quotes you proposed were verified but do not answer this question: {dropped}."
    ' Look for passages that do, or reply {{"claims": []}}.'
)


@dataclass
class _Context:
    """What the nodes share and the graph's state does not carry: one run, one clock."""

    question: str
    library: Library
    chosen: Provider
    answerer: Answerer
    run: _Run
    deadline: float
    turns: int = 0
    declined: Answer | None = None  # triage's refusal, if it refused
    notes: list[str] = field(default_factory=list)
    bounds: list[str] = field(default_factory=list)


class State(TypedDict, total=False):
    declined: bool
    plan: list[str]
    proposed: dict[int, list[Citation]]  # per sub-question, this round
    kept: dict[int, list[Citation]]  # per sub-question, audited, all rounds
    dropped: list[Dropped]  # by the verifier or the auditor, all rounds
    audited: dict[int, list[str]]  # per sub-question, the units the auditor dropped
    rounds: int


def _bound(context: _Context, name: str, note: str) -> None:
    if name not in context.bounds:
        context.bounds.append(name)
        context.notes.append(note)


def _plan_of(text: str, question: str) -> tuple[list[str], str]:
    try:
        data = json.loads(
            text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        )
    except (ValueError, RecursionError):
        return [question], "The plan was not the JSON asked for; the question was kept whole."
    parts = data.get("sub_questions") if isinstance(data, dict) else None
    if not isinstance(parts, list):
        return [question], "The plan was not the JSON asked for; the question was kept whole."
    parts = list(dict.fromkeys(p.strip() for p in parts if isinstance(p, str) and p.strip()))
    if not parts:
        return [question], "The plan had no sub-question; the question was kept whole."
    return parts, ""


def build(context: _Context) -> "StateGraph[State]":
    """The graph for one question. Its nodes close over ``context``."""

    def triage(state: State) -> State:
        context.declined = context.answerer.declines(context.question)
        return {"declined": context.declined is not None}

    def plan(state: State) -> State:
        if time.monotonic() >= context.deadline:
            _bound(context, "time", "The time ceiling was reached before planning.")
            return {"plan": [context.question], "kept": {}, "dropped": [], "rounds": 0}
        messages = [SystemMessage(PLAN_SYSTEM), HumanMessage(context.question)]
        context.turns += 1
        parts, note = _plan_of(chat(context.chosen, messages), context.question)
        if note:
            context.notes.append(note)
        if len(parts) > MAX_SUBQUESTIONS:
            _bound(
                context,
                "sub-questions",
                f"The plan had {len(parts)} sub-questions; only the first"
                f" {MAX_SUBQUESTIONS} were researched.",
            )
            parts = parts[:MAX_SUBQUESTIONS]
        return {"plan": parts, "kept": {}, "dropped": [], "audited": {}, "rounds": 0}

    def research(state: State) -> State:
        plan, kept, audited = state["plan"], state["kept"], state.get("audited", {})
        pending = [i for i in range(len(plan)) if not kept.get(i)]
        turns = max(2, MAX_TURNS // len(plan))
        proposed: dict[int, list[Citation]] = {}
        run = context.run
        for position, index in enumerate(pending):
            left = MAX_TOOL_CALLS - len(run.uses)
            if left <= 0:
                _bound(context, "tool calls", "No tool calls were left for every sub-question.")
            run.limit = len(run.uses) + max(0, left // (len(pending) - position))
            before = len(run.verified)
            more = [RETRY.format(dropped=", ".join(audited[index]))] if audited.get(index) else []
            final, used = _converse(run, plan[index], context.chosen, turns, context.deadline, more)
            context.turns += used
            if time.monotonic() >= context.deadline:
                _bound(context, "time", "The time ceiling was reached during research.")
            if final is None:
                _bound(context, "turns", "A research loop did not finish within its turns.")
                proposed[index] = list(dict.fromkeys(run.verified[before:]))
            elif (read := _claims(final)) is None:
                context.notes.append("A research loop's final message was not the JSON asked for.")
                proposed[index] = []
            else:
                claims, _malformed = read
                proposed[index] = [
                    context.library.citation(c["act"], c["path"], c["quote"]) for c in claims
                ]
        run.limit = MAX_TOOL_CALLS
        if any(u.outcome == "not run: no calls left" for u in run.uses):
            _bound(context, "tool calls", "A research loop ran out of tool calls.")
        return {"proposed": proposed}

    def audit(state: State) -> State:
        kept = {i: list(c) for i, c in state["kept"].items()}
        dropped = list(state["dropped"])
        audited: dict[int, list[str]] = {}
        for index, candidates in state["proposed"].items():
            question = state["plan"][index]
            for citation in candidates:
                checked = context.library.verify_quote(
                    citation.celex, citation.path, citation.quote
                )
                # The verifier first: what it rejects, the auditor never sees.
                if not isinstance(checked, Verified):
                    dropped.append(Dropped(citation.celex, citation.path, checked.reason.value))
                elif context.answerer.supports(
                    question, citation.celex, checked.start, checked.end
                ):
                    kept.setdefault(index, []).append(citation)
                else:
                    dropped.append(Dropped(citation.celex, citation.path, DOES_NOT_ANSWER))
                    audited.setdefault(index, []).append(f"{citation.celex} {checked.path}")
        return {"kept": kept, "dropped": dropped, "audited": audited, "rounds": state["rounds"] + 1}

    def after_triage(state: State) -> Literal["plan", "respond"]:
        return "respond" if state["declined"] else "plan"

    def after_audit(state: State) -> Literal["research", "respond"]:
        empty = [i for i in range(len(state["plan"])) if not state["kept"].get(i)]
        if not empty:
            return "respond"
        if state["rounds"] >= MAX_AUDIT_ROUNDS:
            _bound(
                context,
                "audit rounds",
                "Some sub-question has no audited claim after the last round.",
            )
            return "respond"
        if len(context.run.uses) >= MAX_TOOL_CALLS or time.monotonic() >= context.deadline:
            return "respond"
        return "research"

    def respond_node(state: State) -> State:
        return {}

    graph: StateGraph[State] = StateGraph(State)
    graph.add_node("triage", triage)
    graph.add_node("plan", plan)
    graph.add_node("research", research)
    graph.add_node("audit", audit)
    graph.add_node("respond", respond_node)
    graph.add_edge(START, "triage")
    graph.add_conditional_edges("triage", after_triage)
    graph.add_edge("plan", "research")
    graph.add_edge("research", "audit")
    graph.add_conditional_edges("audit", after_audit)
    graph.add_edge("respond", END)
    return graph


def run_supervisor(
    question: str,
    library: Library,
    chosen: Provider,
    answerer: Answerer,
    seconds: float = SECONDS,
) -> AgentResponse:
    """Answer one question through the graph. Raises ProviderError if the model cannot be
    reached; a bound never raises."""
    context = _Context(
        question, library, chosen, answerer, _Run(library), time.monotonic() + seconds
    )
    with tracing_context(enabled=False):
        final = cast("State", build(context).compile().invoke({}, {"recursion_limit": 25}))
    if context.declined is not None:
        # Triage: the single agent's refusal, and no model or tool asked.
        declined = replace(context.declined, provider=chosen.name)
        response = AgentResponse(declined, (), 0, "Refused unasked.")
        return replace(response, mode="supervisor")
    plan = final.get("plan", [question])
    kept = [c for i in range(len(plan)) for c in final.get("kept", {}).get(i, [])]
    response = respond(
        question,
        list(dict.fromkeys(kept)),
        final.get("dropped", []),
        context.run,
        chosen,
        context.turns,
        " ".join(context.notes),
    )
    return replace(response, mode="supervisor", plan=tuple(plan), bounds=tuple(context.bounds))
