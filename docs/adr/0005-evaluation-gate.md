# ADR 0005: Evaluation gate

Status: accepted, amended: the first gate is as decided (`gate` in `src/regcite/evaluate.py`, run by
`.github/workflows/ci.yml`). The release gate is not built: generated mode is recorded by hand and never gated
on its scores, though an unverified quote or a run too broken to score still fails it (`src/regcite/generated_eval.py`, `run_generated_evaluation` in `src/regcite/cli.py`). The golden set has
no `dev` and `gate` split, and its items were visible while the rules were written (`report` in `src/regcite/evaluate.py`).

## Context
The gate must fail on regressions, use no invented thresholds, and run without secrets. Generation varies between runs.

## Decision
Two gates. PR: deterministic extractive profile, zero tolerance against a committed baseline. Release: generative profile, floor at the worst of five baseline runs *(amended: not built; see Status)*. The owner writes the oracle; `gate` items are never tuned on *(amended: there is no such split)*. Unverified displayed quotes always fail.

## Rejected
- **Round-number thresholds**: taste.
- **LLM judge as gate**: an unvalidated model grading a model.
- **Generative gate per PR**: slow without a key, flaky with one.
- **Assistant-written answers**: circular.
- **Report only**: a screenshot.

## Consequences
A PR can break prompting and stay green until the release gate; deploy is still blocked. Zero tolerance blocks useful trade-offs, so those need an explicit baseline PR. Five-run floors are crude.

## Revisit when
The set exceeds 100 items, repeat runs differ, or baseline PRs become routine.
