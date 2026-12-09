"""The golden set in generated mode (E13): the same items, the same judge, the same metrics as the
extractive evaluation, and what the model cost.

A run with more than ``ERROR_LIMIT`` of its items ended by a provider error is not scored: its
numbers would describe the endpoint, not the model. Below the limit, an item that ended in an
error is left out of the scores and named in the report; it is never counted as a refusal.

There is no gate on the numbers: a real model drifts, and CI has no key. What is checked on every
run is the invariant: every displayed quote verifies.
"""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean, median
from typing import Any

from regcite.evaluate import (
    ItemResult,
    Run,
    Unit,
    _inputs,
    aggregate,
    judge,
    load_golden,
)
from regcite.generate import PROMPT_DIGEST, GeneratedAnswerer
from regcite.llm_providers import LLMProviderError
from regcite.verify import ParsedAct, by_celex

ERROR_LIMIT = 0.10
# The metrics the brief asks for, per mode, and two that say whether refusing still works.
SIDE_BY_SIDE = (
    "citation_accuracy",
    "citation_coverage",
    "verification_rate",
    "items_citing_all_required",
    "refusal_accuracy",
)


@dataclass(frozen=True)
class Cost:
    """One item's generation: what the model proposed, what survived, and what it cost."""

    id: str
    error: str | None
    model_asked: bool
    sentences_proposed: int
    sentences_dropped: int
    model_refused: bool
    unreadable: bool
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    attempts: int
    rejections: tuple[str, ...]  # the typed reason of every citation refused
    sentences_unsupported: int = 0  # dropped: their words are not in their own quotes


@dataclass(frozen=True)
class GeneratedRun:
    inputs: dict[str, Any]
    run: Run | None  # None: not scored
    costs: tuple[Cost, ...]
    problem: str = ""  # why it was not scored

    @property
    def errors(self) -> list[Cost]:
        return [c for c in self.costs if c.error is not None]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def model_inputs(generator: GeneratedAnswerer) -> dict[str, Any]:
    """What produced the numbers: provider, model, decoding and the prompt's digest."""
    provider = generator.provider
    return {
        "mode": "generated",
        "provider": provider.name,
        "llm_model": provider.model,
        "temperature": getattr(provider, "temperature", None),
        "thinking": getattr(provider, "thinking", None),
        "prompt": PROMPT_DIGEST,
    }


def evaluate_generated(
    golden: Path, acts: Mapping[str, ParsedAct], generator: GeneratedAnswerer
) -> GeneratedRun:
    chunks = {c.chunk_id: Unit(c.celex, c.path) for act in acts.values() for c in act.chunks}
    items = load_golden(golden, acts)
    results: list[ItemResult] = []
    costs: list[Cost] = []
    for item in items:
        try:
            made = generator.generate(item.question)
        except LLMProviderError as error:
            costs.append(Cost(item.id, str(error), True, 0, 0, False, False, 0, 0, 0.0, 0, ()))
            continue
        answer = made.answer
        ranking = [chunks[name] for name in answer.search.considered]
        results.append(judge(item, answer, ranking, by_celex(acts.values())))
        costs.append(
            Cost(
                item.id,
                None,
                made.model_asked,
                made.sentences_proposed,
                made.sentences_dropped,
                made.model_refused,
                made.unreadable,
                made.prompt_tokens,
                made.completion_tokens,
                made.seconds,
                made.attempts,
                tuple(d.reason for d in answer.dropped),
                made.sentences_unsupported,
            )
        )
    errors = sum(c.error is not None for c in costs)
    inputs = model_inputs(generator) | {"provider_errors": errors, "golden_items": len(items)}
    if errors > ERROR_LIMIT * len(items):
        problem = (
            f"NOT SCORED: {errors} of {len(items)} items ({errors / len(items):.0%}) ended in a"
            f" provider error, above the {ERROR_LIMIT:.0%} limit."
        )
        return GeneratedRun(inputs, None, tuple(costs), problem)
    inputs = _inputs(golden, acts, results) | inputs
    return GeneratedRun(inputs, Run(inputs, aggregate(results), tuple(results)), tuple(costs))


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def summary(costs: Sequence[Cost], results: Sequence[ItemResult]) -> dict[str, Any]:
    """The cost of the run, for the report and the baseline."""
    asked = [c for c in costs if c.model_asked and c.error is None]
    seconds = [c.seconds for c in asked]
    refused = [r for r in results if r.refused]
    return {
        "questions": len(costs),
        "model_asked": len(asked),
        "provider_errors": sum(c.error is not None for c in costs),
        "sentences_proposed": sum(c.sentences_proposed for c in costs),
        "sentences_dropped": sum(c.sentences_dropped for c in costs),
        "sentences_not_supported_by_their_quotes": sum(c.sentences_unsupported for c in costs),
        "refusals": len(refused),
        "refused_by_model": sum(c.model_refused for c in costs),
        "refused_out_of_scope_before_the_model": sum(
            r.refusal_reason == "out_of_scope" for r in refused
        ),
        "refused_nothing_verified": sum(r.refusal_reason == "no_verified_claim" for r in refused),
        "unreadable_replies": sum(c.unreadable for c in costs),
        "prompt_tokens_per_question": round(mean(c.prompt_tokens for c in asked), 1)
        if asked
        else None,
        "completion_tokens_per_question": round(mean(c.completion_tokens for c in asked), 1)
        if asked
        else None,
        "seconds_per_question_median": round(median(seconds), 2) if seconds else None,
        "seconds_per_question_mean": round(mean(seconds), 2) if seconds else None,
        "seconds_per_question_max": round(max(seconds), 2) if seconds else None,
        "retries": sum(max(0, c.attempts - 1) for c in asked),
        "rejections": dict(sorted(Counter(r for c in costs for r in c.rejections).items())),
    }


def _when(baseline: Mapping[str, Any]) -> str:
    return f"measured {baseline.get('measured_on')} at commit {baseline.get('commit')}"


def generated_report(
    made: GeneratedRun,
    measured_on: str,
    commit: str,
    extractive: Mapping[str, Any] | None,
) -> str:
    """The report of a generated run, beside the committed extractive baseline."""
    model = f"{made.inputs.get('provider')}:{made.inputs.get('llm_model')}"
    thinking = made.inputs.get("thinking")
    reasoning = "not set by RegCite" if thinking is None else ("on" if thinking else "off")
    lines = ["# Evaluation of the golden set, generated mode", ""]
    lines.append(
        f"Model {model}, temperature {made.inputs.get('temperature')}, reasoning"
        f" {reasoning}, prompt {made.inputs.get('prompt')};"
        f" measured {measured_on} at commit {commit}."
    )
    lines.append("")
    if made.run is None:
        lines += [made.problem, ""]
        for cost in made.errors:
            lines.append(f"- {cost.id}: {_cell(cost.error or '')}")
        return "\n".join(lines) + "\n"
    run = made.run
    results = run.items
    passed = sum(r.passed for r in results)
    lines.append(
        f"{passed}/{len(results)} items passed. The same judge as extractive mode: an answerable"
        " item passes if every grade-2 unit was cited by a quote that verifies, an unanswerable one"
        " if it was refused. The model's sentences are checked only for being held by their own"
        " quotes, not for being right."
    )
    if made.errors:
        names = ", ".join(c.id for c in made.errors)
        lines.append(f"Not scored, after a provider error: {names}.")
    lines += ["", "## Both modes", ""]
    if extractive:
        lines.append("| Metric | Extractive | Generated |")
        lines.append("|---|---|---|")
        lines.append(f"| produced by | no language model | {model} |")
        lines.append(f"| when | {_when(extractive)} | measured {measured_on} at commit {commit} |")
        for name in SIDE_BY_SIDE:
            was = extractive.get("metrics", {}).get(name, {})
            now = run.metrics[name]
            was_count = f"{was.get('numerator', 0):g}/{was.get('denominator', 0)}" if was else ""
            lines.append(
                f"| {name} | {_number(was.get('value'))} ({was_count}) |"
                f" {_number(now.value)} ({now.numerator:g}/{now.denominator}) |"
            )
    else:
        lines.append("No extractive baseline to compare with.")
    spent = summary(made.costs, results)
    lines += ["", "## What the model did and cost", ""]
    lines += [f"- {name.replace('_', ' ')}: {value}" for name, value in spent.items()]
    lines += [
        "",
        "## Items",
        "",
        "| Item | Result | Status | Sentences kept/proposed | Quotes shown | Citations refused"
        " | Tokens in/out | Seconds | Detail |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    by_id = {c.id: c for c in made.costs}
    for r in results:
        c = by_id[r.id]
        kept = c.sentences_proposed - c.sentences_dropped
        refused = ", ".join(c.rejections) or "none"
        cells = [
            r.id,
            "PASS" if r.passed else "FAIL",
            r.status + (f" ({r.refusal_reason})" if r.refusal_reason else ""),
            f"{kept}/{c.sentences_proposed}" if c.model_asked else "model not asked",
            str(r.displayed),
            refused,
            f"{c.prompt_tokens}/{c.completion_tokens}",
            f"{c.seconds:.1f}",
            _cell(r.detail),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "| Metric | Value | Count | 95% bootstrap interval |", "|---|---|---|---|"]
    for name, m in run.metrics.items():
        lines.append(
            f"| {name} | {_number(m.value)} | {m.numerator:g}/{m.denominator} |"
            f" {_number(m.low)} to {_number(m.high)} |"
        )
    return "\n".join(lines) + "\n"


def generated_baseline_of(
    made: GeneratedRun, measured_on: str, commit: str, reason: str
) -> dict[str, Any]:
    """A record of one run. Not a gate: the page shows it with its model, date and commit."""
    if made.run is None:
        raise ValueError(made.problem)
    run = made.run
    return {
        "measured_on": measured_on,
        "commit": commit,
        "reason": reason,
        "model": f"{made.inputs['provider']}:{made.inputs['llm_model']}",
        "inputs": run.inputs,
        "metrics": {name: asdict(m) for name, m in run.metrics.items()},
        "items": {r.id: r.passed for r in run.items},
        "generation": summary(made.costs, run.items),
    }


def unverified(made: GeneratedRun) -> list[str]:
    """Items that displayed a quote that does not verify: never acceptable."""
    if made.run is None:
        return []
    return [r.id for r in made.run.items if r.verified != r.displayed]
