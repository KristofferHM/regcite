---
paths:
  - "src/regcite/verify.py"
  - "src/regcite/generate.py"
  - "src/regcite/answer.py"
  - "src/regcite/entailment.py"
  - "src/regcite/compare.py"
---

# Evidence: what the user is shown as the act's words

- A quote is shown only if it verifies against the pinned text at its offsets. One that does not is
  dropped, never repaired, re-searched or paraphrased.
- Never widen the verifier (normalisation, fuzzy matching, a tolerance) to make a test pass. If a
  real quote fails, find out why the offsets are wrong; the verifier is the last thing to change.
- No translated evidence. A question may be translated (A2b); a quote never is, because a
  translation cannot be verified against the act.
- A generated sentence is shown only if every quote it rests on verified; a sentence without one
  is dropped and counted, not shown with a caveat.
- A refusal names what was missing: its reason (`out_of_scope`, `insufficient_evidence`, ...) and
  an explanation a user can act on. Never an empty answer, never a guess in place of a refusal.
- A change here is measured: `uv run regcite eval` before and after, and the gate holds.
