# ADR 0006: Refusal

Status: accepted, amended: the three layers stand (`src/regcite/answer.py`), but the evidence threshold was chosen by hand
and never calibrated (`SUPPORT`, two thirds), which is the cut-off this ADR rejects. There is no `partial` status: an
answer is `answered` or `refused` (`Status`).

## Context
A confident wrong citation costs more than a refusal, but a system that always refuses is useless.

## Decision
Three layers: scope rules (advice, drafting, judgement); an evidence threshold calibrated on `dev` *(amended: chosen by hand)* before any model call; and a refusal if no claim survives verification. Responses are typed: `answered`, `partial`, `refused(reason)`. Partial answers name the missing part. *(Amended: `partial` was not built.)* Premises outside the corpus are labelled, not cited.

Calibration: choose the threshold with the highest refusal recall on `dev` among those that refuse no `dev` item whose expected unit was retrieved in the top 5. Evaluate it once on `gate`. *(Amended: never done; see Status.)*

## Rejected
- **Ask the model whether it knows**: self-report, unavailable in extractive mode.
- **Hand-picked score cut-off**: taste; scores change with the reranker.
- **Always answer with a warning**: warnings are ignored.

## Consequences
Every retriever or reranker change needs recalibration. Near-miss questions (right topic, absent answer) may pass the threshold; the golden set must include them.

## Revisit when
Refusal precision or recall falls, or owner support review finds plausible non-answers.
