"""The agent's two modes. Kept apart so that the command line can name them without importing
LangChain for every other command."""

MODES = ("single", "supervisor")
# The mode `regcite agent` and the agent gate use unless told otherwise: the measurement's
# decision, by the rule in ``agent_eval.decide`` (docs/AGENT-EVAL.md, "Single agent or
# supervisor"). On the offline run of 2026-12-04 the supervisor lost on refusal correctness.
DEFAULT_MODE = "single"
