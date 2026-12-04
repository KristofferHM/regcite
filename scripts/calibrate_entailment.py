"""Score (question, quote) pairs with the pinned cross-encoder and print the distributions the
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
from collections.abc import Sequence
from pathlib import Path

from regcite.agent_eval import load_scenarios
from regcite.answer import Answerer, load_acts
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


def histogram(scores: Sequence[float], low: int, high: int) -> list[str]:
    lines = []
    for edge in range(low, high):
        count = sum(edge <= s < edge + 1 for s in scores)
        lines.append(f"  [{edge:+3d},{edge + 1:+3d})  {count:3d}  {'#' * count}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--samples", type=int, default=0, help="print N pairs per kind")
    args = parser.parse_args(argv)
    reranker = load_reranker(cache_dir())
    scored: dict[str, list[tuple[float, str, str, bool]]] = {}
    for kind, entries in pairs(args.root).items():
        scored[kind] = sorted(
            (reranker.scores(question, [quote])[0], name, quote, ok)
            for name, question, quote, ok in entries
        )
    every = [s for values in scored.values() for s, *_ in values]
    low, high = math.floor(min(every)), math.ceil(max(every))
    for kind, values in scored.items():
        scores = [s for s, *_ in values]
        if not scores:
            print(f"{kind}: none")
            continue
        accepted = sum(ok for *_, ok in values)
        print(
            f"{kind}: n={len(scores)} min {min(scores):.2f} max {max(scores):.2f};"
            f" coverage rule accepts {accepted}/{len(values)}"
        )
        print("\n".join(histogram(scores, low, high)))
        shown = values[: args.samples] + values[-args.samples :] if args.samples else []
        for score, name, quote, ok in shown:
            rule = "accepted" if ok else "rejected"
            print(f"    {score:+.2f} {rule} {name}: {quote[:80]!r}")
    for kind in ("scenario +", "scenario -"):
        for score, name, _quote, ok in scored[kind]:
            rule = "accepts" if ok else "rejects"
            print(f"  {kind} {name}: score {score:+.2f}, coverage rule {rule}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
