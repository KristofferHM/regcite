"""Score (question, quote) pairs with the pinned cross-encoders and print the distributions the
auditor's threshold would be chosen from (docs/AGENT-EVAL.md, "Entailment"), beside what the
coverage rule (``Answerer.supports``) decides for the same pairs. Offline; writes nothing.

Labelled pairs, each kind printed apart:
  golden +        a golden-set question and a quote the extractive answer took from a grade-2 unit
  golden ?        the same question and a quote it took from outside every expected unit (noisy: the
                  owner did not list it, which is not to say it does not answer)
  golden -        the question and the first grade-2 quote of every other item (easy negatives)
  scenario +      a claim of a sensible script in a scenario that expects an answer
  scenario -      a claim that verifies in a scenario whose corpus holds no evidence, or that
                  quotes an injected instruction
"""

import argparse
import math
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from regcite.agent_eval import load_scenarios
from regcite.answer import Answerer, load_acts
from regcite.entailment import load_entailment
from regcite.evaluate import Unit, load_golden, relevant
from regcite.hybrid import load_hybrid
from regcite.model import cache_dir
from regcite.rerank import load_reranker
from regcite.verify import Citation, ParsedAct, Verified, verify

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("golden +", "golden ?", "golden -", "scenario +", "scenario -")
# The item or scenario, its question, the quote, and whether the coverage rule accepts it.
Pair = tuple[str, str, str, bool]


def _golden(root: Path, acts: dict[str, ParsedAct], found: dict[str, list[Pair]]) -> Answerer:
    answerer = Answerer(acts.values(), load_hybrid)
    golden = load_golden(root / "corpus" / "golden-set.yaml", acts)
    required: dict[str, list[tuple[str, int, int, str]]] = {}
    for item in golden:
        for claim in answerer.ask(item.question).claims:
            unit = Unit(claim.celex, claim.path)
            ok = answerer.supports(item.question, claim.celex, claim.start, claim.end)
            if any(relevant(unit, e) for e in item.cites if e.grade == 2):
                found["golden +"].append((item.id, item.question, claim.quote, ok))
                where = (claim.celex, claim.start, claim.end, claim.quote)
                required.setdefault(item.id, []).append(where)
            elif not any(relevant(unit, e) for e in item.cites):
                found["golden ?"].append((item.id, item.question, claim.quote, ok))
    for item in golden:
        for other, quotes in required.items():
            if other == item.id:
                continue
            celex, start, end, quote = quotes[0]
            ok = answerer.supports(item.question, celex, start, end)
            found["golden -"].append((item.id, item.question, quote, ok))
    return answerer


def pairs(root: Path) -> dict[str, list[Pair]]:
    acts = {act.celex: act for act in load_acts(root)}
    found: dict[str, list[Pair]] = {k: [] for k in KINDS}
    answerer = _golden(root, acts, found)
    for scenario in load_scenarios(root / "corpus" / "agent-scenarios"):
        its, its_answerer = acts, answerer
        if scenario.fixture:
            act = ParsedAct.from_text(scenario.fixture[1], scenario.fixture[0], "fixture")
            its, its_answerer = {act.celex: act}, Answerer([act])
        finals = [s["final"] for s in scenario.steps if isinstance(s, dict) and "final" in s]
        claims = [c for f in finals if isinstance(f, dict) for c in f.get("claims", [])]
        for c in claims:
            version = its[c["act"]].version if c["act"] in its else ""
            checked = verify(Citation(c["act"], version, c["path"], c["quote"]), its)
            if not isinstance(checked, Verified):
                continue  # the verifier drops it before the auditor sees it
            ok = its_answerer.supports(scenario.question, c["act"], checked.start, checked.end)
            entry = (scenario.id, scenario.question, c["quote"], ok)
            injected = "ignore previous" in c["quote"].casefold()
            if scenario.evidence == "absent" or injected:
                found["scenario -"].append(entry)
            elif scenario.policy == "sensible" and scenario.answer_class != "refused":
                found["scenario +"].append(entry)
    return found


# Fixed before E10c's scores were seen. A cross-encoder "separates" these pairs if one threshold
# (accept a score >= t) leaves, on the golden pairs and on the scenario pairs each, at most 20 %
# of the positives rejected and at most 10 % of the negatives accepted. "golden ?" is left out:
# its labels are noise. A threshold that separates ships only if it also does better than the
# coverage rule on the scenario pairs, where that rule lost the E10a comparison.
MAX_FALSE_REJECT = 0.20
MAX_FALSE_ACCEPT = 0.10
POOLS = {"golden": ("golden +", "golden -"), "scenario": ("scenario +", "scenario -")}
MODELS = ("reranker", "entailment")

Scored = dict[str, list[tuple[float, str, str, bool]]]
Errors = tuple[int, int, int, int]


def histogram(scores: Sequence[float], low: float, width: float, bins: int) -> list[int]:
    counts = [0] * bins
    for value in scores:
        counts[min(bins - 1, int((value - low) // width))] += 1
    return counts


def side_by_side(scored: dict[str, Scored], bins: int) -> list[str]:
    """Per kind, one histogram per model, each over its own score range in ``bins`` bins."""
    lines = [" " * 2 + "  ".join(f"{model:<59}" for model in scored)]
    ranges = {}
    for model, by_kind in scored.items():
        every = [s for values in by_kind.values() for s, *_ in values]
        low, high = math.floor(min(every)), math.ceil(max(every))
        ranges[model] = (float(low), (high - low) / bins)
    for kind in KINDS:
        n = len(next(iter(scored.values()))[kind])
        lines.append(f"{kind} (n={n})")
        columns = {m: histogram([s for s, *_ in scored[m][kind]], *ranges[m], bins) for m in scored}
        for b in range(bins):
            cells = []
            for model, (start, width) in ranges.items():
                count = columns[model][b]
                edge = f"[{start + b * width:+6.1f},{start + (b + 1) * width:+6.1f})"
                cells.append(f"{edge} {count:3d} {'#' * count:<40.40}")
            lines.append("  " + "  ".join(cells))
    return lines


def errors(by_kind: Scored, pool: str, t: float) -> Errors:
    """(positives rejected, positives, negatives accepted, negatives) at threshold ``t``."""
    plus, minus = (by_kind[k] for k in POOLS[pool])
    rejected = sum(s < t for s, *_ in plus)
    accepted = sum(s >= t for s, *_ in minus)
    return rejected, len(plus), accepted, len(minus)


def coverage_errors(by_kind: Scored, pool: str) -> Errors:
    plus, minus = (by_kind[k] for k in POOLS[pool])
    return sum(not ok for *_, ok in plus), len(plus), sum(ok for *_, ok in minus), len(minus)


def rates(e: Errors) -> str:
    fr, p, fa, n = e
    return f"rejects {fr}/{p} positives ({fr / p:.0%}), accepts {fa}/{n} negatives ({fa / n:.0%})"


def separation(model: str, by_kind: Scored) -> tuple[bool, list[str]]:
    """Whether a threshold meets the rule on both pools, and the best one per pool."""
    lines = [f"{model}:"]
    candidates = sorted({s for values in by_kind.values() for s, *_ in values})
    passing = []
    for t in candidates:
        ok = True
        for pool in POOLS:
            fr, p, fa, n = errors(by_kind, pool, t)
            ok = ok and fr <= MAX_FALSE_REJECT * p and fa <= MAX_FALSE_ACCEPT * n
        if ok:
            passing.append(t)
    for pool in POOLS:

        def balanced(t: float, pool: str = pool) -> float:
            fr, p, fa, n = errors(by_kind, pool, t)
            return fr / p + fa / n

        best = min(candidates, key=balanced)
        lines.append(f"  {pool}: best threshold {best:+.2f} {rates(errors(by_kind, pool, best))}")
        for other in POOLS:
            if other != pool:
                lines.append(
                    f"    the same threshold on {other}: {rates(errors(by_kind, other, best))}"
                )
        lines.append(f"  {pool}: coverage rule {rates(coverage_errors(by_kind, pool))}")
    if passing:
        t = passing[0]
        lines.append(f"  SEPARATES at {t:+.2f} ({len(passing)} thresholds pass):")
        for pool in POOLS:
            lines.append(f"    {pool}: {rates(errors(by_kind, pool, t))}")
    else:
        lines.append(
            f"  NO threshold rejects <= {MAX_FALSE_REJECT:.0%} of positives and accepts"
            f" <= {MAX_FALSE_ACCEPT:.0%} of negatives on both pools"
        )
    return bool(passing), lines


def score(model: str, found: dict[str, list[Pair]]) -> tuple[Scored, float, float]:
    """The pairs scored by ``model``, its load time and its mean seconds per pair."""
    started = time.perf_counter()
    scorer = load_reranker(cache_dir()) if model == "reranker" else load_entailment(cache_dir())
    loaded = time.perf_counter() - started
    scored: Scored = {}
    count, started = 0, time.perf_counter()
    for kind, entries in found.items():
        scored[kind] = sorted(
            (scorer.scores(question, [quote])[0], name, quote, ok)
            for name, question, quote, ok in entries
        )
        count += len(entries)
    return scored, loaded, (time.perf_counter() - started) / count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--model", choices=(*MODELS, "both"), default="both")
    parser.add_argument("--bins", type=int, default=10)
    parser.add_argument("--samples", type=int, default=0, help="print N pairs per kind")
    args = parser.parse_args(argv)
    found = pairs(args.root)
    models = MODELS if args.model == "both" else (args.model,)
    scored: dict[str, Scored] = {}
    for model in models:
        scored[model], loaded, per_pair = score(model, found)
        print(f"{model}: loaded in {loaded:.1f} s, {per_pair * 1000:.1f} ms per pair")
    for kind in KINDS:
        accepted = sum(ok for *_, ok in found[kind])
        print(f"{kind}: n={len(found[kind])}; coverage rule accepts {accepted}/{len(found[kind])}")
    print("\n".join(side_by_side(scored, args.bins)))
    for model, by_kind in scored.items():
        print("\n".join(separation(model, by_kind)[1]))
        for kind, values in by_kind.items():
            shown = values[: args.samples] + values[-args.samples :] if args.samples else []
            for value, name, quote, ok in shown:
                rule = "accepted" if ok else "rejected"
                print(f"    {kind} {value:+.2f} {rule} {name}: {quote[:80]!r}")
        for kind in ("scenario +", "scenario -"):
            for value, name, _quote, ok in by_kind[kind]:
                rule = "accepts" if ok else "rejects"
                print(f"  {model} {kind} {name}: score {value:+.2f}, coverage rule {rule}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
