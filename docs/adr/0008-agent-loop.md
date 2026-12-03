# ADR 0008: Agent loop

Status: superseded in part by ADR 0009 — the hand-written loop was replaced by `langchain-core`; the caps, the read-only
tools and the verifier outside the loop still stand.

## Context
Acts refer to each other, so one search may not suffice. The role asks for agentic tool use; the budget is two points.

## Decision
A hand-written loop with three read-only tools (`search`, `get_article`, `follow_reference`), at most four calls, every call traced. The verifier and refusal sit outside it. It is off in extractive mode.

## Rejected
- **LangGraph, Semantic Kernel or similar**: useful for branching workflows, heavy for three tools, and it hides what the demo should explain.
- **Single-shot only**: simpler, and the fallback if RC-11 is cut.
- **Multi-agent**: no task here needs it.
- **Calculator tools**: emissions calculation is a non-goal.

## Consequences
No framework experience to point at; the owner says so. More latency and tokens, limited by the caps.

## Revisit when
The loop does not improve citation coverage on `dev` (then ship it off), or a fourth tool is needed.
