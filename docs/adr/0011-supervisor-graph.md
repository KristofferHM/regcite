# ADR 0011: A LangGraph supervisor beside the single agent, not instead of it

Status: accepted

Date: 2026-12-04

## Context

The single agent (ADR 0009) is one loop with three read-only tools; the verifier makes every quote real but nothing
checks that a real quote answers the question (`beside-the-point`, `passing-mention-quoted` in the agent scenarios), and
a question that spans two acts depends on the model remembering to research both. ADR 0009 named the condition for
revisiting: a task that needs branching state `langchain-core` cannot express. A plan, a loop per sub-question, an audit
that may send work back, and bounds on all of it is that task.

## Decision

`src/regcite/supervisor.py` is a **LangGraph** `StateGraph` of five nodes: triage, plan, research, audit, respond. The
control flow is the graph's edges and fits one screen. It reuses the single agent's contract rather than a copy of it:
the same tools and dispatch (`agent._Run`, `build_tools`), the same loop (`agent._converse`), the same claim parsing
and the same response assembly (`agent.respond`, which calls `assemble` and so the verifier). The auditor adds one
question after the verifier, never before it: does the passage the quote lies in support an answer to its
sub-question?

Bounds, enforced in code and tested, each ending in `unknowns` or a refusal: at most 3 sub-questions, 12 tool calls in
the whole run (one `_Run` shared by every loop), 2 audit rounds, 120 seconds.

`--mode single|supervisor` on `regcite agent` and `regcite agent-eval`. **The default stays `single`**, because the
measurement said so (docs/AGENT-EVAL.md): the supervisor removed two hallucinations and lost ten correct answers to
its auditor.

## The auditor's rule

A cross-encoder entailment threshold was measured first and not shipped: on the golden set and the scenarios, the
scores of quotes that answer and of quotes that do not overlap from end to end (docs/AGENT-EVAL.md, "Entailment"). The
auditor uses the extractive answer's coverage rule instead (`Answerer.supports`), which separates the golden set well
and the scenarios' paraphrased questions badly.

## Cost, measured

`langgraph` 1.2.25 adds 5 packages (`langgraph`, `-checkpoint`, `-prebuilt`, `-sdk`, `ormsgpack`), 2.6 MB on disk. It is
a core dependency, because the supervisor is part of `regcite agent`.

## Rejected

- **A hand-written state machine**: smaller by 5 packages, and the branching (audit back to research) is exactly what a
  graph library exists to make readable; the owner's target role names LangChain's family.
- **Replacing the single agent**: the comparison has to be able to lose, and it did.
- **An LLM judge as auditor**: cost and drift, and the offline run would not exercise it.

## Consequences

- The offline comparison measures the plumbing and the auditor, not planning: the plans are scripted. Which mode a real
  model does better in is `unconfirmed:` until `--provider openai --repeat 5` is run.
- The auditor's coverage rule fails on correct quotes whose question is worded unlike the passage. A better relevance
  test (a labelled set larger than 12 sensible claims, or a model calibrated on it) is the work that would change the
  default.

## Revisit when

A real-model run of both modes exists, or a relevance rule separates the scenarios' labelled pairs.
