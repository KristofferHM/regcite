# ADR 0007: Provider abstraction

Status: accepted, amended: the generator's providers are none (extractive, the default), NVIDIA and Azure OpenAI
(`src/regcite/llm_providers.py`); Ollama was not built. A generator takes a prompt and a schema and returns text, and
`src/regcite/generate.py` reads the claims from it; tool calls belong to the agent's own models
(`src/regcite/providers.py`). Selection is by configuration and never fails over, as decided.

## Context
Azure OpenAI may be unavailable, unfunded or without quota. The system must remain whole.

## Decision
A small `Generator` interface: structured claims in, tool calls out *(amended: a prompt in, text out)*, token usage reported. Three implementations: extractive (default), Ollama *(amended: NVIDIA instead; see Status)*, Azure OpenAI. Selected by configuration, never by silent failover; the response names its provider. ASSUMPTION: a small Ollama model can emit valid structured claims on CPU; an RC-10 spike confirms it, otherwise invalid output becomes a refusal.

## Rejected
- **LiteLLM or similar**: many providers we do not need, less explainable.
- **Public OpenAI API fallback**: still needs a key.
- **Automatic failover**: changes answer quality invisibly.
- **Mock as fallback**: not a product.

## Consequences
Extractive answers are passages, not synthesis, and are labelled so. Three providers mean three evaluation columns; Azure may read `not run`.

## Revisit when
Azure quota is confirmed and measured quality justifies another default.
