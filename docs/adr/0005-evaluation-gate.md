# ADR 0005: Evaluation gate

Status: proposed

## Context
The gate must fail on regressions, use no invented thresholds, and run without secrets. Generation varies between runs.

## Decision
Two gates. PR: deterministic extractive profile, zero tolerance against a committed baseline. Release: generative profile, floor at the worst of five baseline runs. The owner writes the oracle; `gate` items are never tuned on. Unverified displayed quotes always fail.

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
