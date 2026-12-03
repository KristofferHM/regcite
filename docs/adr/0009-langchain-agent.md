# ADR 0009: LangChain for the agent loop

Status: accepted (supersedes the framework clause of ADR 0008)

Date: 2026-12-03

## Context

ADR 0008 chose a hand-written loop with three read-only tools and no framework, and recorded the cost plainly: *"No
framework experience to point at."* RC-11 is now built, and the cost turned out to be the one thing the decision was
supposed to buy: the role this project supports names **LangChain, LlamaIndex, AutoGen and CrewAI** among the tools a
candidate should have used. A hand-written loop demonstrates the same engineering and signals none of it.

The owner asked for LangChain specifically, having some CrewAI experience already and none with LangChain.

## Decision

The agent loop is built on **`langchain-core`**'s tool-calling interface, with `langchain-openai` as an optional extra
for a real provider. The tools wrap the project's existing primitives:

```
search_regulation(query, act?, limit?)   -> passages with both ranks
read_unit(act, path)                     -> one unit's exact text and offsets
verify_quote(act, path, quote)           -> verified with offsets, or rejected with the reason
```

Everything that made the answer trustworthy stays outside the framework: the **verifier gates every claim the agent
returns**, unverified claims are dropped and listed, and if nothing survives the agent refuses in the same contract as
`ask`. The caps stay (`MAX_TOOL_CALLS = 12`, `MAX_TURNS = 8`, `MAX_CLAIMS = 20`), and a scripted chat model drives the
real dispatch path offline, so CI needs no key and no network.

## Cost, measured

72 packages and 234 MB in the environment before; `langchain-core` adds 21 packages and 19 MB, `langchain-openai` a
further 5 packages and 14 MB (optional extra, also installed for development).

## Rejected

- **Hand-written loop** (ADR 0008's choice): cheaper by 26 packages, and it forfeits exactly the signal the owner needed.
- **LlamaIndex, LangGraph, AutoGen**: heavier and none of them buys anything the three tools need; LangChain is the name
  the market asks for.
- **No scripted provider**: the alternative is CI that needs an API key, which is how an evaluation becomes unrunnable.

## Consequences

- The loop is shallow — two or three calls on a real question — so the honest claim is "a tool-calling agent built on
  LangChain with a verifier gating its claims", never "multi-agent orchestration".
- The framework is a dependency that can break; it is pinned, and the offline tests exercise the real code path, so a
  breaking upgrade fails in CI rather than in a demo.
- ADR 0008's other conclusions still stand: read-only tools, the verifier outside the loop, no calculator, no
  multi-agent design.

## Revisit when

The framework's cost outweighs the signal (a breaking upgrade with no fix inside an evening), or a task appears that
needs branching state that `langchain-core` cannot express — at which point the decision to revisit is LangGraph's, not
this one's.
