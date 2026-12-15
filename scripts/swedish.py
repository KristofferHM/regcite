"""Swedish questions (A2): the same 17 items asked in English and in Swedish, ranked with the
English embedding model and with the multilingual one, then answered by the shipped answer path.

    uv run python scripts/swedish.py --run     # measures; writes corpus/swedish.json
    uv run python scripts/swedish.py           # writes the tables into docs/SWEDISH.md
    uv run python scripts/swedish.py --check   # fails if the doc is not the record's
    uv run python scripts/swedish.py --print   # measures and prints the tables; writes nothing

Offline; needs the corpus with its XHTML (scripts/fetch_corpus.py --xhtml) and both embedding
models (scripts/fetch_model.py, scripts/fetch_model.py --multilingual). Changes nothing it
measures: the golden sets, the corpus, the verifier and the answerer are used as committed. --run
refuses a checkout with uncommitted changes, since the record names its commit.

Six configurations, each on all 17 items: the 14 of corpus/golden-set.yaml with the articles
indexed, and the 3 of corpus/golden-annex.yaml with the annex tables indexed too, as everywhere
else. The Swedish phrasings are corpus/golden-sv.yaml, whose cites a test holds equal to these.

    en / english        English questions, English model: what ships, the baseline
    sv / english        Swedish questions, English model: the failing case
    sv / multilingual   Swedish questions, multilingual model: the claim
    en / multilingual   English questions, multilingual model: what the swap costs in English

Retrieval is measured as the ablation measures it (scripts/ablation.py): each question is searched
by the answer path's own query, in the acts it names, and every expected unit is looked for in the
ranking. The full path is ``evaluate`` on the shipped extractive answerer over that ranking. BM25 is
English in every configuration; a Swedish word matches nothing in it.
"""

import argparse
import hashlib
import json
import math
import statistics
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from regcite.answer import Answer, Answerer, load_acts
from regcite.cli import current_commit
from regcite.dense import DenseIndex
from regcite.evaluate import (
    ItemResult,
    Unit,
    aggregate,
    evaluate,
    recall_at,
    reciprocal_rank,
)
from regcite.hybrid import HybridIndex
from regcite.model import (
    ENGLISH,
    MULTILINGUAL,
    MULTILINGUAL_LARGE,
    DenseModel,
    OnnxEmbedder,
    cache_dir,
    model_dir,
)
from regcite.parse import Chunk, in_unit
from regcite.profiles import DEFAULT, PROFILES
from regcite.verify import ParsedAct

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "corpus" / "swedish.json"
DOC = ROOT / "docs" / "SWEDISH.md"
BEGIN, END = "<!-- swedish:begin -->", "<!-- swedish:end -->"
ENGLISH_SETS = (ROOT / "corpus" / "golden-set.yaml", ROOT / "corpus" / "golden-annex.yaml")
SWEDISH_SET = ROOT / "corpus" / "golden-sv.yaml"
CONFIGURATIONS = (
    ("en", "english"),
    ("sv", "english"),
    ("sv", "multilingual"),
    ("en", "multilingual"),
    ("sv", "multilingual-large"),
    ("en", "multilingual-large"),
)
NAMES = {
    ("en", "english"): "English questions, English model (shipped)",
    ("sv", "english"): "Swedish questions, English model",
    ("sv", "multilingual"): "Swedish questions, multilingual model",
    ("en", "multilingual"): "English questions, multilingual model",
    ("sv", "multilingual-large"): "Swedish questions, larger multilingual model (not shippable)",
    ("en", "multilingual-large"): "English questions, larger multilingual model (not shippable)",
}
WARM = "What must a monitoring plan contain?"


def p95(values: Sequence[float]) -> float:
    """Nearest rank, as in the ablation."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def items_of(language: str) -> list[dict[str, Any]]:
    """The 17 items in the order of the English sets, with whether they need the annex tables."""
    english = []
    for path in ENGLISH_SETS:
        for item in yaml.safe_load(path.read_text(encoding="utf-8"))["items"]:
            english.append({**item, "annexes": path.name == "golden-annex.yaml"})
    if language == "en":
        return english
    swedish = {i["id"]: i for i in yaml.safe_load(SWEDISH_SET.read_text(encoding="utf-8"))["items"]}
    return [{**item, "question": swedish[item["id"]]["question"]} for item in english]


def golden_file(items: Sequence[Mapping[str, Any]], folder: Path, name: str) -> Path:
    """The items as a golden set ``evaluate`` reads: only the fields it reads."""
    keys = ("id", "question", "answerable", "cites")
    path = folder / f"{name}.yaml"
    entries = [{k: item[k] for k in keys} for item in items]
    path.write_text(yaml.safe_dump({"version": 1, "items": entries}, allow_unicode=True), "utf-8")
    return path


def plan(answer: Answer, question: str, every: Sequence[str]) -> tuple[list[str], list[str]]:
    """The query and the acts the answer path searched, as the ablation takes them."""
    queries = [q for q in answer.search.queries if q.strip()] or [question]
    named = [name.split(" ", 1)[0] for name in answer.search.acts]
    return queries, named or list(every)


def retrieval(
    items: Sequence[Mapping[str, Any]],
    acts: Mapping[str, ParsedAct],
    hybrid: HybridIndex,
    dense: DenseIndex,
    naming: Any,
) -> dict[str, list[dict[str, Any]]]:
    """Per item and per ranking (hybrid, dense only): recall@5, recall@10, reciprocal rank and the
    rank of the first expected unit, with the milliseconds the ranking took."""
    chunks = {c.chunk_id: c for act in acts.values() for c in act.chunks}
    units = {n: Unit(c.celex, c.path) for n, c in chunks.items()}
    everything = len(chunks)
    planner = Answerer(acts.values(), naming=naming)
    found: dict[str, list[dict[str, Any]]] = {"hybrid": [], "dense": []}
    for item in items:
        queries, scope = plan(planner.ask(item["question"]), item["question"], list(acts))
        for name in found:
            started = time.perf_counter()
            ranking: list[str] = []
            for query in queries:
                if name == "hybrid":
                    hits = [h.chunk_id for h in hybrid.search(query, everything, scope)]
                else:
                    hits = [
                        h.chunk_id
                        for h in dense.search(query, everything)
                        if chunks[h.chunk_id].celex in scope
                    ]
                ranking += [n for n in hits if n not in ranking]
            milliseconds = (time.perf_counter() - started) * 1000
            expected = [Unit(c["act"], c["path"], c["grade"]) for c in item["cites"]]
            ranked = [units[n] for n in ranking]
            required = [e for e in expected if e.grade == 2]
            first = next(
                (
                    rank
                    for rank, u in enumerate(ranked, 1)
                    if any(u.act == e.act and in_unit(u.path, e.path) for e in required)
                ),
                None,
            )
            found[name].append(
                {
                    "id": item["id"],
                    "answerable": item["answerable"],
                    "query": queries,
                    "recall_5": recall_at(ranked, expected, 5) if expected else None,
                    "recall_10": recall_at(ranked, expected, 10) if expected else None,
                    "reciprocal_rank": reciprocal_rank(ranked, expected) if expected else None,
                    "first_required_rank": first,
                    "milliseconds": round(milliseconds, 2),
                }
            )
    return found


class Timed:
    def __init__(self, answerer: Answerer) -> None:
        self.answerer = answerer
        self.milliseconds: list[float] = []

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        answer = self.answerer.ask(question)
        self.milliseconds.append((time.perf_counter() - started) * 1000)
        return answer


def item_row(result: ItemResult, milliseconds: float) -> dict[str, Any]:
    return {
        "id": result.id,
        "answerable": result.answerable,
        "passed": result.passed,
        "status": result.status,
        "refusal_reason": result.refusal_reason,
        "required": len(result.required),
        "required_cited": len(result.required_cited),
        "displayed": result.displayed,
        "verified": result.verified,
        "milliseconds": round(milliseconds, 2),
    }


def measure(model: DenseModel, cache: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Both languages on one model; and the model's load and embedding times."""
    chosen = PROFILES[DEFAULT]
    started = time.perf_counter()
    embedder = OnnxEmbedder(model_dir(cache, model), model)
    loaded = time.perf_counter() - started
    measured: dict[str, Any] = {}
    embedded = 0.0
    with tempfile.TemporaryDirectory() as scratch:
        for annexes in (False, True):
            acts = {a.celex: a for a in load_acts(ROOT, chosen, annexes=annexes)}
            chunks: list[Chunk] = [c for a in acts.values() for c in a.chunks]
            started = time.perf_counter()
            # Vectors in an empty folder of the run's own, so the first embedding is timed whole
            # and no vector computed before this run is reused.
            vectors = Path(scratch) / "vectors"
            hybrid = HybridIndex(chunks, embedder, vectors)
            dense = DenseIndex(chunks, embedder, vectors)
            if not annexes:  # the articles alone, as live serves them
                embedded = time.perf_counter() - started
            hybrid.search(WARM, 5)
            dense.search(WARM, 5)

            def load(_: list[Chunk], index: HybridIndex = hybrid) -> HybridIndex:
                return index

            for language in ("en", "sv"):
                items = [i for i in items_of(language) if i["annexes"] == annexes]
                golden = golden_file(items, Path(scratch), f"{language}-{annexes}")
                answerer = Answerer(acts.values(), load, None, chosen.naming)
                answerer.ask(WARM)  # opens what it loads lazily; untimed
                timed = Timed(answerer)
                run = evaluate(golden, acts, timed)
                part = measured.setdefault(language, {"items": [], "retrieval": {}})
                part["items"] += [
                    item_row(r, ms) for r, ms in zip(run.items, timed.milliseconds, strict=True)
                ]
                part.setdefault("results", []).extend(run.items)
                for name, rows in retrieval(items, acts, hybrid, dense, chosen.naming).items():
                    part["retrieval"].setdefault(name, []).extend(rows)
    cost = {
        "load_seconds": round(loaded, 2),
        "first_embedding_seconds": round(embedded, 1),
        "identity": embedder.identity,
    }
    return measured, cost


def mean(rows: Sequence[Mapping[str, Any]], key: str) -> float:
    values = [r[key] for r in rows if r["answerable"]]
    return round(math.fsum(values) / len(values), 4)


def summary(part: dict[str, Any]) -> dict[str, Any]:
    results: list[ItemResult] = part.pop("results")
    metrics = aggregate(results)
    times = [r["milliseconds"] for r in part["items"]]

    def count(name: str) -> list[float | int]:
        m = metrics[name]
        return [m.numerator, m.denominator]

    ranked = {}
    for name, rows in part["retrieval"].items():
        ms = [r["milliseconds"] for r in rows]
        ranked[name] = {
            "recall@5": mean(rows, "recall_5"),
            "recall@10": mean(rows, "recall_10"),
            "mrr": mean(rows, "reciprocal_rank"),
            "milliseconds": [round(statistics.median(ms), 1), round(p95(ms), 1)],
        }
    return {
        "retrieval": ranked,
        "answer": {
            "items_passed": [sum(r["passed"] for r in part["items"]), len(part["items"])],
            "citation_coverage": count("citation_coverage"),
            "refusal_accuracy": count("refusal_accuracy"),
            "verification_rate": count("verification_rate"),
            "recall@10": metrics["recall@10"].value,
            "milliseconds": [round(statistics.median(times), 1), round(p95(times), 1)],
        },
        "items": part["items"],
        "ranked_items": part["retrieval"],
    }


def run_all(write: bool = True) -> int:
    commit = current_commit(ROOT)
    if write and commit.endswith("-dirty"):
        print("ERROR commit first: the record names the commit it was made at", file=sys.stderr)
        return 2
    cache = cache_dir()
    configurations: dict[str, Any] = {}
    models: dict[str, Any] = {}
    for model in (ENGLISH, MULTILINGUAL, MULTILINGUAL_LARGE):
        measured, cost = measure(model, cache)
        folder = model_dir(cache, model)
        size = sum((folder / name).stat().st_size for name in model.files)
        models[model.key] = {
            "model": model.model_id,
            "repo": model.repo,
            "revision": model.revision,
            "dimension": model.dimension,
            "max_tokens": model.max_tokens,
            "bytes_on_disk": size,
            **cost,
        }
        for language, part in measured.items():
            configurations[f"{language}/{model.key}"] = summary(part)
    sets = [*ENGLISH_SETS, SWEDISH_SET]
    record = {
        "measured_on": date.today().isoformat(),
        "commit": commit,
        "sets": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sets},
        "models": models,
        "configurations": configurations,
    }
    if not write:
        print(tables(record))
        return 0
    RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for key, c in configurations.items():
        a, h = c["answer"], c["retrieval"]["hybrid"]
        print(
            f"{key}: hybrid recall@10 {h['recall@10']}, MRR {h['mrr']}; passed"
            f" {a['items_passed'][0]}/{a['items_passed'][1]}"
        )
    print(f"Wrote {RECORD.relative_to(ROOT)}.")
    return 0


def fraction(pair: Sequence[float]) -> str:
    numerator, denominator = pair
    return f"{numerator:g}/{denominator}" + (
        f" ({numerator / denominator:.3f})" if denominator else ""
    )


def tables(record: Mapping[str, Any]) -> str:
    """The doc's block, from the record alone."""
    configurations = record["configurations"]
    models = record["models"]
    lines = [
        BEGIN,
        "",
        f"Measured {record['measured_on']} at commit `{record['commit']}`, offline, on one laptop"
        " CPU (latency moves between runs; every other number is deterministic). Record:"
        " `corpus/swedish.json`. 17 items: 15 answerable, 2 unanswerable.",
        "",
        "**1. The models.**",
        "",
        "| model | revision | dimension | reads at most | on disk | load | first embedding of"
        " the corpus |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in ("english", "multilingual", "multilingual-large"):
        m = models[key]
        lines.append(
            f"| `{m['model']}` (ONNX: `{m['repo']}`) | `{m['revision'][:12]}` | {m['dimension']}"
            f" | {m['max_tokens']} tokens | {m['bytes_on_disk'] / 1e6:.0f} MB"
            f" | {m['load_seconds']:.2f} s | {m['first_embedding_seconds']:.0f} s |"
        )
    for title, name in (
        ("**2. Retrieval: hybrid (BM25 + dense, RRF), the shipped ranking.**", "hybrid"),
        ("**3. Retrieval: the dense model alone.**", "dense"),
    ):
        lines += [
            "",
            title,
            "",
            "| configuration | recall@5 | recall@10 | MRR | ms per question, median / p95 |",
            "|---|---|---|---|---|",
        ]
        for config in CONFIGURATIONS:
            r = configurations["/".join(config)]["retrieval"][name]
            lines.append(
                f"| {NAMES[config]} | {r['recall@5']:.3f} | {r['recall@10']:.3f} | {r['mrr']:.3f}"
                f" | {r['milliseconds'][0]:.1f} / {r['milliseconds'][1]:.1f} |"
            )
    lines += [
        "",
        "**4. The full extractive answer path on that ranking.**",
        "",
        "| configuration | items passed | citation coverage | refusal accuracy | quotes verified"
        " | ms per question, median / p95 |",
        "|---|---|---|---|---|---|",
    ]
    for config in CONFIGURATIONS:
        a = configurations["/".join(config)]["answer"]
        lines.append(
            f"| {NAMES[config]} | {a['items_passed'][0]}/{a['items_passed'][1]}"
            f" | {fraction(a['citation_coverage'])} | {fraction(a['refusal_accuracy'])}"
            f" | {fraction(a['verification_rate'])}"
            f" | {a['milliseconds'][0]:.1f} / {a['milliseconds'][1]:.1f} |"
        )
    lines += [
        "",
        "**Per item:** the rank of the first required unit in the hybrid ranking, and what the"
        " answer path did (P passed, F failed; refusals by reason).",
        "",
        "| item | " + " | ".join(NAMES[c] for c in CONFIGURATIONS) + " |",
        "|---|" + "---|" * len(CONFIGURATIONS),
    ]
    ids = [i["id"] for i in configurations["en/english"]["items"]]
    for position, item in enumerate(ids):
        cells = []
        for config in CONFIGURATIONS:
            c = configurations["/".join(config)]
            rank = c["ranked_items"]["hybrid"][position]["first_required_rank"]
            done = c["items"][position]
            outcome = "P" if done["passed"] else "F"
            if done["status"] == "refused":
                outcome += f", refused ({done['refusal_reason']})"
            where = "-" if not done["answerable"] else (str(rank) if rank else "not ranked")
            cells.append(f"{where}; {outcome}")
        lines.append(f"| {item} | " + " | ".join(cells) + " |")
    lines += ["", END]
    return "\n".join(lines) + "\n"


def current_block() -> tuple[str, str]:
    """The doc's block and the block the committed record gives."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    doc = DOC.read_text(encoding="utf-8")
    start, end = doc.find(BEGIN), doc.find(END)
    if start == -1 or end == -1:
        return "", tables(record)
    return doc[start : end + len(END)] + "\n", tables(record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="measure and write the record")
    parser.add_argument("--check", action="store_true", help="fail if the doc is not the record's")
    parser.add_argument("--print", action="store_true", help="measure and print; write nothing")
    args = parser.parse_args(argv)
    if args.run or args.print:
        return run_all(write=args.run)
    found, wanted = current_block()
    if args.check:
        if found != wanted:
            print(f"ERROR {DOC.relative_to(ROOT)} is not the record's; run without --check")
            return 1
        print(f"OK {DOC.relative_to(ROOT)} is the record's")
        return 0
    if not found:
        print(f"ERROR {DOC.relative_to(ROOT)} has no {BEGIN} block", file=sys.stderr)
        return 1
    doc = DOC.read_text(encoding="utf-8")
    DOC.write_text(doc.replace(found.rstrip("\n"), wanted.rstrip("\n")), encoding="utf-8")
    print(f"Wrote the tables into {DOC.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
