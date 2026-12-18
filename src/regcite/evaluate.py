"""Run the owner's golden set through the answerer and measure what came out (docs/EVALUATION.md).

Nothing here may write the golden set. Relevance: a chunk is relevant if its unit equals or lies
within an expected unit. The ranking measured is the one the answer itself was chosen from
(``search.considered``, at most 20 passages). Every displayed quote is verified here again.

An answerable item passes if every grade-2 unit it expects was cited; an unanswerable one if it was
refused. Passing does not mean the answer is complete, nor that everything else cited is relevant.
"""

import hashlib
import json
import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median
from typing import Any, Protocol

import yaml

from regcite.answer import Answer, Status
from regcite.corpus import CorpusError
from regcite.model import FASTEMBED_VERSION, MODEL_ID, MODEL_REVISION
from regcite.parse import in_unit
from regcite.rerank import CANDIDATES, RERANKER_ID, RERANKER_REVISION
from regcite.verify import Citation, ParsedAct, Verified, by_celex, verify

RESAMPLES = 2000
SEED = 20261203
DIGITS = 6


@dataclass(frozen=True)
class Unit:
    act: str
    path: str
    grade: int = 0

    def __str__(self) -> str:
        return f"{self.act} {self.path}"


@dataclass(frozen=True)
class Item:
    id: str
    question: str
    answerable: bool
    cites: tuple[Unit, ...]


@dataclass(frozen=True)
class ItemResult:
    id: str
    answerable: bool
    status: str
    refusal_reason: str | None
    refusal_explanation: str | None
    retrieval: str
    passed: bool
    detail: str
    required: tuple[Unit, ...]  # expected, grade 2
    supporting: tuple[Unit, ...]  # expected, grade 1
    required_cited: tuple[Unit, ...]
    supporting_cited: tuple[Unit, ...]
    ranks: tuple[int | None, ...]  # of each expected unit, required first; None: not considered
    cited: tuple[Unit, ...]
    cited_expected: int  # citations inside an expected unit, whose quote verifies
    verified: int  # displayed quotes that verified here
    displayed: int
    dropped: int  # quotes the answerer proposed and withheld
    recall_5: float
    recall_10: float
    reciprocal_rank: float
    ndcg_10: float
    reranked: bool = False  # the considered passages were ordered by the reranker

    @property
    def refused(self) -> bool:
        return self.status == Status.REFUSED


@dataclass(frozen=True)
class Metric:
    value: float | None  # None: the denominator is zero
    numerator: float
    denominator: int
    low: float | None  # 95 percent bootstrap interval over items
    high: float | None


def load_golden(path: Path, acts: Mapping[str, ParsedAct]) -> list[Item]:
    """Read only. An item that cannot be measured is an error, never skipped."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = document.get("items") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CorpusError(f"{path}: expected a list 'items'")
    items = []
    for entry in entries:
        try:
            cites = tuple(Unit(c["act"], c["path"], c["grade"]) for c in entry["cites"])
            item = Item(entry["id"], entry["question"], entry["answerable"], cites)
        except (KeyError, TypeError) as error:
            raise CorpusError(f"{path}: bad item {entry!r}") from error
        if item.answerable not in (True, False) or any(c.grade not in (1, 2) for c in cites):
            raise CorpusError(f"{path}: {item.id}: bad 'answerable' or grade")
        if item.answerable != any(c.grade == 2 for c in cites):
            raise CorpusError(f"{path}: {item.id}: answerable needs a grade-2 unit, others none")
        for cite in cites:
            act = acts.get(cite.act)
            if act is None or not any(in_unit(c.path, cite.path) for c in act.chunks):
                raise CorpusError(f"{path}: {item.id}: {cite} is not in the corpus")
        items.append(item)
    if len({i.id for i in items}) != len(items):
        raise CorpusError(f"{path}: an id is used twice")
    return items


def relevant(found: Unit, expected: Unit) -> bool:
    return found.act == expected.act and in_unit(found.path, expected.path)


def rank_of(ranking: Sequence[Unit], expected: Unit) -> int | None:
    return next((r for r, unit in enumerate(ranking, 1) if relevant(unit, expected)), None)


def recall_at(ranking: Sequence[Unit], expected: Sequence[Unit], k: int) -> float:
    return sum(rank_of(ranking[:k], e) is not None for e in expected) / len(expected)


def reciprocal_rank(ranking: Sequence[Unit], expected: Sequence[Unit]) -> float:
    ranks = [r for e in expected if (r := rank_of(ranking, e)) is not None]
    return 1 / min(ranks) if ranks else 0.0


def ndcg_at(ranking: Sequence[Unit], expected: Sequence[Unit], k: int) -> float:
    """Gain 2^grade - 1, discount log2(rank + 1). Each expected unit earns once, at the first chunk
    that is relevant to it; one chunk earns for one unit, the highest graded still unearned."""
    left = list(expected)
    gained = 0.0
    for rank, unit in enumerate(ranking[:k], 1):
        matches = [e for e in left if relevant(unit, e)]
        if matches:
            best = max(matches, key=lambda e: e.grade)
            left.remove(best)
            gained += float(2**best.grade - 1) / math.log2(rank + 1)
    grades = sorted((e.grade for e in expected), reverse=True)[:k]
    ideal = math.fsum(float(2**g - 1) / math.log2(r + 1) for r, g in enumerate(grades, 1))
    return gained / ideal


def judge(
    item: Item, answer: Answer, ranking: Sequence[Unit], acts: Mapping[str, ParsedAct]
) -> ItemResult:
    cited = [Unit(c.celex, c.path) for c in answer.claims]
    checked = [
        isinstance(verify(Citation(c.celex, c.version, c.path, c.quote), acts), Verified)
        and acts[c.celex].text[c.start : c.end] == c.quote
        for c in answer.claims
    ]
    required = tuple(c for c in item.cites if c.grade == 2)
    supporting = tuple(c for c in item.cites if c.grade == 1)
    good = [u for u, ok in zip(cited, checked, strict=True) if ok]
    required_cited = tuple(e for e in required if any(relevant(u, e) for u in good))
    supporting_cited = tuple(e for e in supporting if any(relevant(u, e) for u in good))
    cited_expected = sum(any(relevant(u, e) for e in item.cites) for u in good)
    refused = answer.status == Status.REFUSED
    reason = answer.refusal.reason.value if answer.refusal else None
    if not item.answerable:
        passed = refused
        detail = f"refused: {reason}" if refused else f"answered with {len(cited)} citations"
    elif refused:
        passed, detail = False, f"refused: {reason}"
    else:
        lacking = [e for e in required if e not in required_cited]
        passed = not lacking
        detail = f"{cited_expected} of {len(cited)} citations are in expected units"
        if lacking:
            names = ", ".join(str(e) for e in lacking)
            first = ", ".join(str(u) for u in cited[:3])
            more = ", ..." if len(cited) > 3 else ""
            detail = f"not cited: {names}; cited: {first}{more}; {detail}"
    if not all(checked):
        passed, detail = False, f"DISPLAYED QUOTE DOES NOT VERIFY; {detail}"
    expected = required + supporting
    return ItemResult(
        item.id,
        item.answerable,
        answer.status.value,
        reason,
        answer.refusal.explanation if answer.refusal else None,
        answer.retrieval,
        passed,
        detail,
        required,
        supporting,
        required_cited,
        supporting_cited,
        tuple(rank_of(ranking, e) for e in expected),
        tuple(cited),
        cited_expected,
        sum(checked),
        len(checked),
        len(answer.dropped),
        recall_at(ranking, expected, 5) if expected else 0.0,
        recall_at(ranking, expected, 10) if expected else 0.0,
        reciprocal_rank(ranking, expected),
        ndcg_at(ranking, expected, 10) if expected else 0.0,
        answer.reranked.startswith("on"),
    )


Count = tuple[float, int]  # numerator, denominator
_Results = Sequence[ItemResult]


def _answerable(results: _Results) -> list[ItemResult]:
    return [r for r in results if r.answerable]


def _mean(get: Callable[[ItemResult], float]) -> Callable[[_Results], Count]:
    def count(results: _Results) -> Count:
        chosen = _answerable(results)
        return math.fsum(get(r) for r in chosen), len(chosen)

    return count


def _hit(k: int) -> Callable[[_Results], Count]:
    def found(r: ItemResult) -> bool:
        return any(rank is not None and rank <= k for rank in r.ranks[: len(r.required)])

    return _mean(lambda r: float(found(r)))


def _refusals(results: _Results) -> list[ItemResult]:
    return [r for r in results if r.refused]


def _answered(results: _Results) -> list[ItemResult]:
    return [r for r in _answerable(results) if not r.refused]


# Every metric of docs/EVALUATION.md, and those the gate brief adds. Higher is better in all.
METRICS: dict[str, Callable[[_Results], Count]] = {
    "refusal_accuracy": lambda rs: (sum(r.refused != r.answerable for r in rs), len(rs)),
    "refusal_precision": lambda rs: (
        sum(not r.answerable for r in _refusals(rs)),
        len(_refusals(rs)),
    ),
    "refusal_recall": lambda rs: (
        sum(not r.answerable for r in _refusals(rs)),
        sum(not r.answerable for r in rs),
    ),
    "items_citing_all_required": _mean(lambda r: float(r.required_cited == r.required)),
    "items_with_required_hit@5": _hit(5),
    "items_with_required_hit@10": _hit(10),
    "recall@5": _mean(lambda r: r.recall_5),
    "recall@10": _mean(lambda r: r.recall_10),
    "mrr": _mean(lambda r: r.reciprocal_rank),
    "ndcg@10": _mean(lambda r: r.ndcg_10),
    "citation_accuracy": lambda rs: (
        sum(r.cited_expected for r in _answered(rs)),
        sum(r.displayed for r in _answered(rs)),
    ),
    "citation_coverage": lambda rs: (
        sum(len(r.required_cited) for r in _answerable(rs)),
        sum(len(r.required) for r in _answerable(rs)),
    ),
    "verification_rate": lambda rs: (
        sum(r.verified for r in rs),
        sum(r.displayed + r.dropped for r in rs),
    ),
}


def _value(count: Count) -> float | None:
    return round(count[0] / count[1], DIGITS) if count[1] else None


def _interval(
    metric: Callable[[_Results], Count], results: _Results
) -> tuple[float | None, float | None]:
    dice = random.Random(SEED)  # noqa: S311 - resampling, not secrecy
    values = []
    for _ in range(RESAMPLES):
        value = _value(metric(dice.choices(results, k=len(results))))
        if value is not None:
            values.append(value)
    if not values:
        return None, None
    values.sort()
    return values[int(0.025 * (len(values) - 1))], values[int(0.975 * (len(values) - 1))]


def aggregate(results: _Results) -> dict[str, Metric]:
    metrics = {}
    for name, metric in METRICS.items():
        numerator, denominator = metric(results)
        low, high = _interval(metric, results)
        metrics[name] = Metric(
            _value((numerator, denominator)), round(numerator, DIGITS), denominator, low, high
        )
    return metrics


@dataclass(frozen=True)
class Run:
    inputs: dict[str, Any]
    metrics: dict[str, Metric]
    items: tuple[ItemResult, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def corpus_digests(acts: Mapping[str, ParsedAct]) -> dict[str, str]:
    return {
        celex: hashlib.sha256(act.text.encode("utf-8")).hexdigest() for celex, act in acts.items()
    }


def _inputs(golden: Path, acts: Mapping[str, ParsedAct], results: _Results) -> dict[str, Any]:
    # The parsed content, so that line endings and comments do not count as another set.
    content = json.dumps(yaml.safe_load(golden.read_text(encoding="utf-8")), sort_keys=True)
    return {
        "corpus": corpus_digests(acts),
        "golden_set": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "items": len(results),
        # Lexical only if no item was ranked by hybrid search, though some should have been.
        "retrieval": "hybrid" if any(r.retrieval == "hybrid" for r in results) else "lexical",
        "model": f"{MODEL_ID}@{MODEL_REVISION}",
        "fastembed": FASTEMBED_VERSION,
        # Present only when some item was reranked: a baseline without it measured no reranker.
        **(
            {"reranker": f"{RERANKER_ID}@{RERANKER_REVISION}"}
            if any(r.reranked for r in results)
            else {}
        ),
    }


class Asks(Protocol):
    def ask(self, question: str) -> Answer: ...


def evaluate(golden: Path, acts: Mapping[str, ParsedAct], answerer: Asks) -> Run:
    chunks = {c.chunk_id: Unit(c.celex, c.path) for act in acts.values() for c in act.chunks}
    results = []
    for item in load_golden(golden, acts):
        answer = answerer.ask(item.question)
        ranking = [chunks[name] for name in answer.search.considered]
        results.append(judge(item, answer, ranking, by_celex(acts.values())))
    return Run(_inputs(golden, acts, results), aggregate(results), tuple(results))


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def report(run: Run, compared: "Comparison | None" = None) -> str:
    """``compared``, if given, holds ``run`` as its chosen variant: the per-item table then also
    shows where reranking moved an expected unit, and a section compares the two variants."""
    results = run.items
    moved = _moved(compared) if compared and not compared.other.problem else {}
    passed = sum(r.passed for r in results)
    lines = ["# Evaluation of the golden set", ""]
    lines.append(
        f"{passed}/{len(results)} items passed. Retrieval: {run.inputs['retrieval']}"
        f"{f' by {by}' if (by := run.inputs.get('retriever')) else ''}."
        " No language model. Passing means every grade-2 unit was cited (or, for an unanswerable"
        " item, that it was refused); it does not judge the wording or the completeness."
    )
    lines += [
        "",
        "These items were visible while the rules were written, and their failures were used to"
        " change the rules. With so few of them the numbers are optimistic; a larger set from the"
        " owner, and reranking, come next.",
    ]
    lines += [
        "",
        "| Item | Result | Status | Ranked by | Rank of required | of supporting | Detail |"
        + (" Rank moved, off -> on |" if moved else ""),
    ]
    lines.append("|---|---|---|---|---|---|---|" + ("---|" if moved else ""))
    for r in results:
        ranks = [str(rank) if rank else "-" for rank in r.ranks]
        split = len(r.required)
        cells = [
            r.id,
            "PASS" if r.passed else "FAIL",
            r.status,
            r.retrieval,
            ", ".join(ranks[:split]),
            ", ".join(ranks[split:]),
            _cell(r.detail),
        ]
        if moved:
            cells.append(moved[r.id])
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Ranks are among the passages considered, at most 20; '-' is not among them.", ""]
    answerable = _answerable(results)
    unanswerable = [r for r in results if not r.answerable]
    cited = sum(r.required_cited == r.required for r in answerable)
    partly = sum(bool(r.required_cited) for r in answerable)
    verified, displayed = sum(r.verified for r in results), sum(r.displayed for r in results)
    lines += [
        f"- Refusals: {sum(r.refused for r in unanswerable)}/{len(unanswerable)} unanswerable items"
        f" refused; {sum(not r.refused for r in answerable)}/{len(answerable)} answerable items"
        " returned something.",
        f"- Citations: {cited}/{len(answerable)} answerable items cited every required unit;"
        f" {partly}/{len(answerable)} cited at least one.",
        f"- Quotes: {verified}/{displayed} displayed"
        f" quotes verified again here; {sum(r.dropped for r in results)} withheld by the answerer.",
        "",
        "| Metric | Value | Count | 95% bootstrap interval |",
        "|---|---|---|---|",
    ]
    for name, m in run.metrics.items():
        count = f"{m.numerator:g}/{m.denominator}"
        low, high = _number(m.low), _number(m.high)
        lines.append(f"| {name} | {_number(m.value)} | {count} | {low} to {high} |")
    lines.append("")
    for r in unanswerable:
        lines.append(f"- {r.id}: {_cell(r.refusal_explanation or 'not refused')}")
    if compared:
        lines += ["", *comparison_lines(compared)]
    return "\n".join(lines) + "\n"


# Reranking (RC-05): both variants on the same items. Evidence, not a second gate.

# Fixed before the first measurement, in the brief's terms. Reranking helps only if a primary
# metric rises, none falls, and neither guard falls; flat is not a help, since it always costs time.
PRIMARY = ("items_citing_all_required", "citation_coverage")
SECONDARY = ("mrr", "ndcg@10")
GUARDS = ("verification_rate", "refusal_precision")


@dataclass(frozen=True)
class Variant:
    """The golden set answered one way, with its timings. The timings vary from run to run, so
    they are kept out of ``Run`` and its JSON."""

    reranked: bool  # asked for; ``problem`` says why it did not happen
    run: Run
    answer_ms: tuple[float, ...]  # per item, the whole answer
    rerank_ms: tuple[float, ...]  # per reranked item, the reranking stage alone
    load_ms: float | None  # opening the reranker, once, before the first reranked item
    problem: str = ""

    @property
    def name(self) -> str:
        return "on" if self.reranked else "off"


@dataclass(frozen=True)
class Comparison:
    chosen: Variant
    other: Variant

    @property
    def off(self) -> Variant:
        return self.other if self.chosen.reranked else self.chosen

    @property
    def on(self) -> Variant:
        return self.chosen if self.chosen.reranked else self.other


def _below(now: float | None, was: float | None) -> bool:
    return was is not None and (now is None or now < was)


def helps(off: Run, on: Run) -> tuple[bool, str]:
    """Whether reranking met the criterion fixed in advance, and why."""

    def value(run: Run, name: str) -> float | None:
        return run.metrics[name].value

    if value(on, "verification_rate") != 1.0:
        return False, f"verification_rate is {_number(value(on, 'verification_rate'))}, not 1.0000"
    if _below(value(on, "refusal_precision"), value(off, "refusal_precision")):
        return False, "refusal_precision fell"
    down = [n for n in PRIMARY if _below(value(on, n), value(off, n))]
    up = [n for n in PRIMARY if _below(value(off, n), value(on, n))]
    if down:
        return False, "a primary metric fell: " + ", ".join(down)
    if not up:
        return False, "the primary metrics did not move: " + ", ".join(PRIMARY)
    return True, "a primary metric rose (" + ", ".join(up) + ") and none fell; guards held"


def _moved(compared: Comparison) -> dict[str, str]:
    """Per item: each expected unit whose rank among the considered differs, off -> on."""
    on = {r.id: r for r in compared.on.run.items}
    moved = {}
    for r in compared.off.run.items:
        units = r.required + r.supporting
        changes = [
            f"{unit.path}: {a or '-'} -> {b or '-'}"
            for unit, a, b in zip(units, r.ranks, on[r.id].ranks, strict=True)
            if a != b
        ]
        moved[r.id] = _cell("; ".join(changes))
    return moved


def _ms(values: Sequence[float], pick: Callable[[Sequence[float]], float]) -> str:
    return f"{pick(values):.0f}" if values else "-"


def comparison_lines(compared: Comparison) -> list[str]:
    off, on = compared.off, compared.on
    lines = [
        "## Reranking: both variants on the same items",
        "",
        f"The variant gated is **{compared.chosen.name}**; the other is evidence, not a second"
        f" gate. Reranker: {RERANKER_ID}@{RERANKER_REVISION[:12]}, ONNX on CPU, the first"
        f" {CANDIDATES} fused candidates scored one at a time.",
        "",
    ]
    for variant in (off, on):
        if variant.problem:
            problem = _cell(variant.problem)
            return [*lines, f"Not compared: the {variant.name} variant could not run: {problem}"]
    better, why = helps(off.run, on.run)
    lines += [
        "Criterion, fixed before measuring: reranking helps only if "
        + " or ".join(PRIMARY)
        + " rises, neither falls, verification_rate stays exactly 1.0000 and refusal_precision"
        " does not fall; " + " and ".join(SECONDARY) + " are secondary.",
        "",
        f"Result: reranking {'helps' if better else 'does not help'} on this set: {why}.",
        "",
        "| Metric | off | on | on - off |",
        "|---|---|---|---|",
    ]
    for name, metric in off.run.metrics.items():
        was, now = metric.value, on.run.metrics[name].value
        change = "n/a" if was is None or now is None else f"{now - was:+.4f}"
        lines.append(f"| {name} | {_number(was)} | {_number(now)} | {change} |")
    after = {r.id: r for r in on.run.items}
    gained = [r.id for r in off.run.items if not r.passed and after[r.id].passed]
    lost = [r.id for r in off.run.items if r.passed and not after[r.id].passed]
    changed = [
        r.id
        for r in off.run.items
        if (r.status, r.cited) != (after[r.id].status, after[r.id].cited)
    ]
    reranked = sum(r.reranked for r in on.run.items)
    load = "-" if on.load_ms is None else f"{on.load_ms:.0f}"
    lines += [
        "",
        f"- Items reranked: {reranked}/{len(on.run.items)}; the others were settled by lookup,"
        " definition or scope rules, which rank nothing.",
        f"- FAIL -> PASS with reranking: {', '.join(gained) or 'none'}.",
        f"- PASS -> FAIL with reranking: {', '.join(lost) or 'none'}.",
        f"- Answers that changed (status or citations): {', '.join(changed) or 'none'}.",
        "",
        "| Time, ms, this machine | off | on |",
        "|---|---|---|",
        f"| answer, median | {_ms(off.answer_ms, median)} | {_ms(on.answer_ms, median)} |",
        f"| answer, worst | {_ms(off.answer_ms, max)} | {_ms(on.answer_ms, max)} |",
        f"| reranking stage, median | - | {_ms(on.rerank_ms, median)} |",
        f"| reranking stage, worst | - | {_ms(on.rerank_ms, max)} |",
        f"| opening the reranker, once | - | {load} |",
        "",
        "Times are of one run on the machine that ran it, and vary; they are not in result.json.",
    ]
    return lines


# The gate.


def baseline_of(run: Run, measured_on: str, commit: str, reason: str) -> dict[str, Any]:
    return {
        "measured_on": measured_on,
        "commit": commit,
        "reason": reason,
        "inputs": run.inputs,
        "metrics": {name: asdict(m) for name, m in run.metrics.items()},
        "items": {r.id: r.passed for r in run.items},
    }


def unverified_quotes(run: Run) -> list[str]:
    """Each item that displayed a quote that does not verify: a failure with or without a baseline
    (ADR 0005)."""
    return [
        f"{r.id}: {r.displayed - r.verified} displayed quote(s) do not verify"
        for r in run.items
        if r.verified != r.displayed
    ]


def gate(run: Run, baseline: Mapping[str, Any]) -> list[str]:
    """Why the run fails against the baseline; empty when it does not. The tolerance is zero."""
    problems = unverified_quotes(run)
    try:
        was_inputs, was_metrics = dict(baseline["inputs"]), dict(baseline["metrics"])
        was_values = {name: m["value"] for name, m in was_metrics.items()}
        was_items = dict(baseline["items"])
    except (KeyError, TypeError, ValueError) as error:
        return [*problems, f"the baseline is not usable: {error!r}"]
    stale = [
        f"stale baseline, {name}: baseline {was_inputs.get(name)}, actual {run.inputs.get(name)}"
        for name in sorted(was_inputs.keys() | run.inputs.keys())
        if was_inputs.get(name) != run.inputs.get(name)
    ]
    if stale:  # numbers from other inputs are not compared
        return problems + stale
    flipped = [r.id for r in run.items if was_items.get(r.id) is True and not r.passed]
    dropped = []
    for name in sorted(was_values.keys() | run.metrics.keys()):
        if name not in run.metrics or name not in was_values:
            where = "run" if name not in run.metrics else "baseline"
            dropped.append(f"{name}: not in the {where}")
            continue
        was, now = was_values[name], run.metrics[name].value
        if was is not None and (now is None or now < was):
            dropped.append(f"{name}: baseline {_number(was)}, actual {_number(now)}")
    if dropped:
        dropped.append("items that went from PASS to FAIL: " + (", ".join(flipped) or "none"))
    return problems + dropped
