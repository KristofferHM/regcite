"""The retrieval ablation (FDE slice A): what each stage of retrieval earns, on the golden set.

    uv run python scripts/ablation.py            # rewrites the measured block of docs/ABLATION.md
    uv run python scripts/ablation.py --print    # prints it instead
    uv run python scripts/ablation.py --include-annexes   # RC-03: off and on, and the annex items
    uv run python scripts/ablation.py --print --corpus maritime-wide   # another profile, printed

Offline; needs the corpus, the embedding model and the reranker (scripts/fetch_corpus.py,
scripts/fetch_model.py, scripts/fetch_model.py --reranker). Changes nothing it measures: the golden
set, the corpus, the verifier and the answerer are used as committed.

Five configurations, all on the same 14 questions with the same query per question (the one the
answer path itself searches for):

1. dense only            the embedding ranking alone
2. bm25 only             the lexical ranking alone
3. hybrid                both, fused by RRF, no reranking
4. hybrid + rerank       the fused order read again by the cross-encoder
5. hybrid + rerank + verifier   the full extractive answer path, refusals included

Rows 1 to 4 are retrieval only: they rank passages and compose no answer, so they have no answer
coverage and cannot refuse. Row 5 is judged by the evaluation harness itself (``evaluate``), as are
two more full-path rows given for attribution: the answer path on bm25 alone and on hybrid without
the reranker (the shipped default). No configuration calls a language model, so none has tokens.

Only the block between the markers in docs/ABLATION.md is rewritten; the prose around it is kept.
Latency is wall clock on the machine that ran it and moves between runs; every other number is
deterministic.
"""

import argparse
import math
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from regcite.answer import Answer, Answerer, load_acts
from regcite.dense import DenseIndex, passage_text
from regcite.evaluate import Item, Run, Unit, evaluate, load_golden, recall_at, reciprocal_rank
from regcite.hybrid import HybridIndex
from regcite.model import MODEL_ID, OnnxEmbedder, cache_dir, model_dir
from regcite.parse import Chunk
from regcite.profiles import DEFAULT, PROFILES, Profile
from regcite.rerank import RERANKER_ID, Reranker, load_reranker, rerank
from regcite.search import LexicalIndex
from regcite.verify import ParsedAct

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "ABLATION.md"
BEGIN, END = "<!-- ablation:begin -->", "<!-- ablation:end -->"
# RC-03: the same configurations with the annex tables indexed, in a block of its own.
ANNEX_BEGIN, ANNEX_END = "<!-- ablation-annexes:begin -->", "<!-- ablation-annexes:end -->"
ANNEX_GOLDEN = Path("corpus") / "golden-annex.yaml"
NO_MODEL = "no model"

Ranker = Callable[[str, str, Sequence[str]], list[str]]  # (question, query, scope) -> chunk ids


@dataclass(frozen=True)
class Retrieval:
    name: str
    recall_5: float
    recall_10: float
    required_10: tuple[int, int]  # items with every required unit in the first 10, of answerable
    mrr: float
    milliseconds: tuple[float, ...]


@dataclass(frozen=True)
class FullPath:
    name: str
    run: Run
    milliseconds: tuple[float, ...]


def p95(values: Sequence[float]) -> float:
    """Nearest rank: the smallest value at or above 95 percent of them."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def latency(values: Sequence[float]) -> str:
    return f"{statistics.median(values):.1f} / {p95(values):.1f}"


def queries_of(answer: Answer, question: str) -> list[str]:
    """What the answer path searched for; the question itself if it searched for nothing."""
    return [q for q in answer.search.queries if q.strip()] or [question]


def scope_of(answer: Answer, every: Sequence[str]) -> list[str]:
    named = [name.split(" ", 1)[0] for name in answer.search.acts]
    return named or list(every)


def measure_retrieval(
    name: str,
    ranker: Ranker,
    items: Sequence[Item],
    plans: Mapping[str, tuple[list[str], list[str]]],
    units: Mapping[str, Unit],
) -> Retrieval:
    recalls_5, recalls_10, reciprocal, complete, times = [], [], [], 0, []
    for item in items:
        queries, scope = plans[item.id]
        started = time.perf_counter()
        ranking: list[str] = []
        for query in queries:
            ranking += [n for n in ranker(item.question, query, scope) if n not in ranking]
        times.append((time.perf_counter() - started) * 1000)
        if not item.answerable:
            continue
        found = [units[n] for n in ranking]
        expected = list(item.cites)
        required = [u for u in expected if u.grade == 2]
        recalls_5.append(recall_at(found, expected, 5))
        recalls_10.append(recall_at(found, expected, 10))
        reciprocal.append(reciprocal_rank(found, expected))
        complete += recall_at(found, required, 10) == 1.0
    n = len(recalls_10)
    return Retrieval(
        name,
        math.fsum(recalls_5) / n,
        math.fsum(recalls_10) / n,
        (complete, n),
        math.fsum(reciprocal) / n,
        tuple(times),
    )


class Timed:
    def __init__(self, answerer: Answerer) -> None:
        self.answerer = answerer
        self.milliseconds: list[float] = []

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        answer = self.answerer.ask(question)
        self.milliseconds.append((time.perf_counter() - started) * 1000)
        return answer


def measure_full(
    name: str, answerer: Answerer, golden: Path, acts: dict[str, ParsedAct]
) -> FullPath:
    answerer.ask("What must a monitoring plan contain?")  # opens what it loads lazily; untimed
    timed = Timed(answerer)
    run = evaluate(golden, acts, timed)
    return FullPath(name, run, tuple(timed.milliseconds))


def commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def metric(run: Run, name: str) -> str:
    m = run.metrics[name]
    return "-" if m.value is None else f"{m.value:.3f} ({m.numerator:g}/{m.denominator})"


def block(retrievals: Sequence[Retrieval], full: Sequence[FullPath], items: int) -> str:
    answerable = retrievals[0].required_10[1]
    lines = [
        BEGIN,
        "",
        f"Measured {date.today().isoformat()} at commit `{commit()}` by `uv run python"
        " scripts/ablation.py`, on the committed golden set"
        f" ({items} questions, {answerable} answerable). Embedding model `{MODEL_ID}`, reranker"
        f" `{RERANKER_ID}`. Latency is milliseconds per question, median / p95, on one laptop CPU.",
        "",
        "### The five configurations",
        "",
        "| configuration | recall@5 | recall@10 | all required in top 10 | MRR | answer coverage"
        " | refusal accuracy | latency ms (median / p95) | tokens / question |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in retrievals:
        lines.append(
            f"| {r.name} | {r.recall_5:.3f} | {r.recall_10:.3f}"
            f" | {r.required_10[0]}/{r.required_10[1]} | {r.mrr:.3f}"
            f" | - (ranks only) | - (cannot refuse) | {latency(r.milliseconds)}"
            f" | {NO_MODEL} |"
        )
    last = full[-1]
    run = last.run
    passed = sum(i.passed for i in run.items)
    complete = round(run.metrics["items_with_required_hit@10"].numerator)
    lines.append(
        f"| {last.name} | {run.metrics['recall@5'].value:.3f}"
        f" | {run.metrics['recall@10'].value:.3f} | {complete}/{answerable}"
        f" | {run.metrics['mrr'].value:.3f}"
        f" | {passed}/{len(run.items)} pass; citation coverage {metric(run, 'citation_coverage')}"
        f" | {metric(run, 'refusal_accuracy')} | {latency(last.milliseconds)} | {NO_MODEL} |"
    )
    lines += [
        "",
        "Rows 1-4 rank the passages for the question and stop. Their recall is over every expected"
        ' unit (grade 2 and 1); "all required in top 10" counts answerable questions whose every'
        " grade-2 unit is among the first ten: the most an answer built on that ranking could"
        " cite. Row 5 is the evaluation harness's own judgement of the full answer path: a question"
        " passes when its answer cites every required unit with a quote that verifies, or when an"
        " unanswerable one is refused. Its recall is over the passages the answer path considered"
        " (at most 20), so it is close to, not identical with, row 4.",
        "",
        "### The full answer path on each retrieval",
        "",
        "| answer path on | pass | citation coverage | items citing all required | refusal accuracy"
        " | verification rate | latency ms (median / p95) |",
        "|---|---|---|---|---|---|---|",
    ]
    for f in full:
        run = f.run
        lines.append(
            f"| {f.name} | {sum(i.passed for i in run.items)}/{len(run.items)}"
            f" | {metric(run, 'citation_coverage')} | {metric(run, 'items_citing_all_required')}"
            f" | {metric(run, 'refusal_accuracy')} | {metric(run, 'verification_rate')}"
            f" | {latency(f.milliseconds)} |"
        )
    lines += ["", "Per question (pass or fail, full path):", ""]
    ids = [i.id for i in full[0].run.items]
    lines.append("| question | " + " | ".join(f.name for f in full) + " |")
    lines.append("|---|" + "---|" * len(full))
    for n, item_id in enumerate(ids):
        cells = ["pass" if f.run.items[n].passed else "**fail**" for f in full]
        lines.append(f"| {item_id} | " + " | ".join(cells) + " |")
    lines += ["", END]
    return "\n".join(lines)


def measure(
    acts: dict[str, ParsedAct],
    golden: Path,
    vectors: Path,
    embedder: OnnxEmbedder,
    reranker: Reranker,
    chosen: Profile = PROFILES[DEFAULT],
) -> tuple[list[Retrieval], list[FullPath], int]:
    """The five configurations, and the full path on each retrieval, on one corpus and one set."""
    items = load_golden(golden, acts)
    chunks: list[Chunk] = [c for act in acts.values() for c in act.chunks]
    by_id = {c.chunk_id: c for c in chunks}
    units = {c.chunk_id: Unit(c.celex, c.path) for c in chunks}
    everything = len(chunks)
    lexical = LexicalIndex(chunks)
    dense = DenseIndex(chunks, embedder, vectors)
    hybrid = HybridIndex(chunks, embedder, vectors)

    # The query each question is searched by: the answer path's own, so every row asks the same.
    planner = Answerer(acts.values(), naming=chosen.naming)
    plans = {}
    for item in items:
        answer = planner.ask(item.question)
        plans[item.id] = (queries_of(answer, item.question), scope_of(answer, list(acts)))

    def in_scope(ids: Sequence[str], scope: Sequence[str]) -> list[str]:
        return [n for n in ids if by_id[n].celex in scope]

    def bm25(question: str, query: str, scope: Sequence[str]) -> list[str]:
        return in_scope([h.chunk_id for h in lexical.search(query, everything)], scope)

    def dense_only(question: str, query: str, scope: Sequence[str]) -> list[str]:
        return in_scope([h.chunk_id for h in dense.search(query, everything)], scope)

    def fused(question: str, query: str, scope: Sequence[str]) -> list[str]:
        return [h.chunk_id for h in hybrid.search(query, everything, scope)]

    def reranked(question: str, query: str, scope: Sequence[str]) -> list[str]:
        order, _ = rerank(
            question, fused(question, query, scope), lambda n: passage_text(by_id[n]), reranker
        )
        return order

    for warm in (bm25, dense_only, fused, reranked):  # first calls load and compile; untimed
        warm("What must a monitoring plan contain?", "monitoring plan contain", list(acts))

    retrievals = [
        measure_retrieval("1. dense only", dense_only, items, plans, units),
        measure_retrieval("2. bm25 only", bm25, items, plans, units),
        measure_retrieval("3. hybrid (RRF)", fused, items, plans, units),
        measure_retrieval("4. hybrid + rerank", reranked, items, plans, units),
    ]

    def load(_: list[Chunk]) -> HybridIndex:
        return hybrid

    full = [
        measure_full(
            "bm25 + answer + verifier",
            Answerer(acts.values(), None, None, chosen.naming),
            golden,
            acts,
        ),
        measure_full(
            "hybrid + answer + verifier (shipped)",
            Answerer(acts.values(), load, None, chosen.naming),
            golden,
            acts,
        ),
        measure_full(
            "5. hybrid + rerank + verifier",
            Answerer(acts.values(), load, lambda: reranker, chosen.naming),
            golden,
            acts,
        ),
    ]
    return retrievals, full, len(items)


def unverified(full: Sequence[FullPath]) -> list[str]:
    return [f.name for f in full if any(i.verified != i.displayed for i in f.run.items)]


def coverage(f: FullPath) -> str:
    run = f.run
    return (
        f"{sum(i.passed for i in run.items)}/{len(run.items)} pass;"
        f" citation coverage {metric(run, 'citation_coverage')}"
    )


def mrr4(f: FullPath) -> str:
    """Four places: a change of one rank in one question must show."""
    m = f.run.metrics["mrr"]
    return "-" if m.value is None else f"{m.value:.4f}"


def recall_10(row: Retrieval | FullPath) -> str:
    if isinstance(row, Retrieval):
        return f"{row.recall_10:.3f}"
    value = row.run.metrics["recall@10"].value
    return "-" if value is None else f"{value:.3f}"


def annex_block(
    off: tuple[list[Retrieval], list[FullPath], int],
    on: tuple[list[Retrieval], list[FullPath], int],
    annex: tuple[list[Retrieval], list[FullPath], int],
    rows: int,
) -> str:
    """The same configurations with --include-annexes, beside the same run without it."""
    names = [r.name for r in off[0]] + [off[1][-1].name]
    lines = [
        ANNEX_BEGIN,
        "",
        f"Measured {date.today().isoformat()} at commit `{commit()}` by `uv run python"
        " scripts/ablation.py --include-annexes`. Embedding model"
        f" `{MODEL_ID}`, reranker `{RERANKER_ID}`. Off and on are the same run: the committed"
        f" golden set ({off[2]} questions) without and with the {rows} annex-table rows indexed;"
        f" the annex section is corpus/golden-annex.yaml ({annex[2]} questions, scored with"
        " annexes on only: without them the rows they cite do not exist).",
        "",
        "| configuration | recall@10, 14, off | recall@10, 14, on | answer coverage, 14, off"
        " | answer coverage, 14, on | recall@10, annex 3 | answer coverage, annex 3 |",
        "|---|---|---|---|---|---|---|",
    ]
    for n, name in enumerate(names):
        cells = []
        for measured in (off, on, annex):
            row: Retrieval | FullPath = measured[0][n] if n < len(measured[0]) else measured[1][-1]
            cells.append(recall_10(row))
            cells.append(coverage(row) if isinstance(row, FullPath) else "- (ranks only)")
        ordered = [cells[0], cells[2], cells[1], cells[3], cells[4], cells[5]]
        lines.append(f"| {name} | " + " | ".join(ordered) + " |")
    lines += [
        "",
        "The full answer path on each retrieval:",
        "",
        "| answer path on | 14, off | 14, on | MRR 14, off | MRR 14, on | annex 3, on"
        " | annex citation accuracy | verification rate, all on |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for f_off, f_on, f_annex in zip(off[1], on[1], annex[1], strict=True):
        checked = (
            f_on.run.metrics["verification_rate"].numerator
            + f_annex.run.metrics["verification_rate"].numerator
        )
        shown = (
            f_on.run.metrics["verification_rate"].denominator
            + f_annex.run.metrics["verification_rate"].denominator
        )
        lines.append(
            f"| {f_off.name} | {coverage(f_off)} | {coverage(f_on)}"
            f" | {mrr4(f_off)} | {mrr4(f_on)} | {coverage(f_annex)}"
            f" | {metric(f_annex.run, 'citation_accuracy')} | {checked:g}/{shown} |"
        )
    lines += ["", "Per question, annexes on (pass or fail, full path):", ""]
    lines.append("| question | " + " | ".join(f.name for f in annex[1]) + " |")
    lines.append("|---|" + "---|" * len(annex[1]))
    for n, item in enumerate(annex[1][0].run.items):
        cells = ["pass" if f.run.items[n].passed else "**fail**" for f in annex[1]]
        lines.append(f"| {item.id} | " + " | ".join(cells) + " |")
    changed = [
        f"{a.id} ({f_off.name})"
        for f_off, f_on in zip(off[1], on[1], strict=True)
        for a, b in zip(f_off.run.items, f_on.run.items, strict=True)
        if a.passed != b.passed
    ]
    lines += [
        "",
        "Questions of the 14 whose pass or fail changed with annexes on: "
        + (", ".join(changed) if changed else "none")
        + ".",
        "",
        ANNEX_END,
    ]
    return "\n".join(lines)


def write_block(text: str, begin: str, end: str) -> str | None:
    """Put the block between its markers in docs/ABLATION.md; the problem, if it cannot."""
    if not DOC.is_file():
        DOC.write_text(f"# Retrieval ablation\n\n{begin}\n{end}\n", encoding="utf-8")
    current = DOC.read_text(encoding="utf-8")
    if current.count(begin) == 0 and begin == ANNEX_BEGIN:
        current = current.rstrip("\n") + f"\n\n{begin}\n{end}\n"
    if current.count(begin) != 1 or current.count(end) != 1:
        return f"{DOC} must hold each marker once"
    head, rest = current.split(begin)
    _, tail = rest.split(end)
    DOC.write_bytes((head + text + tail).encode("utf-8"))
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--print", action="store_true", help="print the block, write nothing")
    parser.add_argument(
        "--include-annexes",
        action="store_true",
        help="measure again with the annex tables indexed (RC-03); writes its own block",
    )
    parser.add_argument(
        "--corpus",
        choices=list(PROFILES),
        default=DEFAULT,
        help="the profile; only the default one's block is written to the document",
    )
    args = parser.parse_args(argv)

    chosen = PROFILES[args.corpus]
    if args.corpus != DEFAULT and not args.print:
        print(
            f"ERROR {args.corpus}: use --print; {DOC} holds the {DEFAULT} profile", file=sys.stderr
        )
        return 2
    if chosen.golden is None:
        print(f"ERROR the {chosen.name} profile has no golden set", file=sys.stderr)
        return 1
    golden = ROOT / chosen.golden
    cache = cache_dir()
    embedder = OnnxEmbedder(model_dir(cache))
    vectors = chosen.vectors(cache)
    reranker: Reranker = load_reranker(cache)
    acts = {act.celex: act for act in load_acts(ROOT, chosen)}
    off = measure(acts, golden, vectors, embedder, reranker, chosen)
    if args.include_annexes:
        with_tables = {act.celex: act for act in load_acts(ROOT, chosen, annexes=True)}
        rows = sum(len(a.chunks) for a in with_tables.values()) - sum(
            len(a.chunks) for a in acts.values()
        )
        on = measure(with_tables, golden, vectors, embedder, reranker, chosen)
        annex = measure(with_tables, ROOT / ANNEX_GOLDEN, vectors, embedder, reranker, chosen)
        bad = unverified(off[1]) + unverified(on[1]) + unverified(annex[1])
        text = annex_block(off, on, annex, rows)
        begin, end = ANNEX_BEGIN, ANNEX_END
    else:
        bad = unverified(off[1])
        text = block(off[0], off[1], off[2])
        begin, end = BEGIN, END
    if bad:
        print(f"ERROR {', '.join(bad)}: a displayed quote does not verify", file=sys.stderr)
        return 1
    if args.print:
        print(text)
        return 0
    if problem := write_block(text, begin, end):
        print(f"ERROR {problem}", file=sys.stderr)
        return 1
    print(text)
    print(f"\nWrote {DOC}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
