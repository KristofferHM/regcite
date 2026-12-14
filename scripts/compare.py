"""The lie detector (A1): plain RAG against RegCite's generated mode, over the golden set and the
annex set, with the same retrieval, passages and model. See src/regcite/compare.py.

    uv run python scripts/compare.py --run     # asks the model; writes corpus/lie-detector.json
    uv run python scripts/compare.py           # writes the tables into docs/LIE-DETECTOR.md
    uv run python scripts/compare.py --check   # fails if the doc is not the record's

--run needs REGCITE_LLM_PROVIDER and its variables, as generated mode does, and a clean checkout:
the record names the commit it was made at, so it is never made from uncommitted code. Nothing
here prints a key: provider errors are reported by kind and status.
"""

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import yaml

from regcite.answer import Answerer, hybrid_loader, load_acts
from regcite.cli import current_commit, generator_for
from regcite.compare import (
    PLAIN_DIGEST,
    TABLES_BEGIN,
    TABLES_END,
    Comparer,
    Question,
    run_record,
    summary,
    tables,
)
from regcite.evaluate import corpus_digests
from regcite.generate import PROMPT_DIGEST
from regcite.llm_providers import LLMProviderError
from regcite.profiles import DEFAULT, PROFILES

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "corpus" / "lie-detector.json"
DOC = ROOT / "docs" / "LIE-DETECTOR.md"
SETS = ((ROOT / "corpus" / "golden-set.yaml", False), (ROOT / "corpus" / "golden-annex.yaml", True))


def questions() -> list[Question]:
    found = []
    for path, annexes in SETS:
        for item in yaml.safe_load(path.read_text(encoding="utf-8"))["items"]:
            found.append(Question(item["id"], item["question"], bool(item["answerable"]), annexes))
    return found


def measure(repeats: int) -> int:
    commit = current_commit(ROOT)
    if commit.endswith("-dirty"):
        print("ERROR commit first: the record names the commit it was made at", file=sys.stderr)
        return 2
    try:
        provider = generator_for()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    chosen = PROFILES[DEFAULT]
    comparers = {}
    for annexes in (False, True):
        acts = {a.celex: a for a in load_acts(ROOT, chosen, annexes=annexes)}
        retriever = Answerer(acts.values(), hybrid_loader(chosen), None, chosen.naming)
        comparers[annexes] = Comparer(retriever, acts, provider, chosen.naming)
    sets = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p, _ in SETS}
    header = {
        "measured_on": date.today().isoformat(),
        "commit": commit,
        "provider": provider.name,
        "model": provider.model,
        "temperature": getattr(provider, "temperature", None),
        "plain_prompt": PLAIN_DIGEST,
        "regcite_prompt": PROMPT_DIGEST,
        "retrieval": "hybrid, no reranker: the shipped generated mode's",
        "corpus": corpus_digests(comparers[False].acts),
        "sets": sets,
    }
    record = run_record(questions(), comparers, repeats, header)
    RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = summary(record)
    for path, s in counts.items():
        print(
            f"{path}: {s['runs']} answers, {s['errors']} errors; fabricated citations"
            f" {s['found']['nonexistent']}/{s['citations']}; unsupported sentences"
            f" {s['verdicts']['unsupported']}/{s['sentences']}; unanswerable refused"
            f" {s['unanswerable_refused']}/{s['unanswerable']}; answerable verified"
            f" {s['answerable_survive']}/{s['answerable']}"
        )
    print(f"Wrote {RECORD.relative_to(ROOT)}. Example: {record['example']}")
    return 0


def current_block() -> tuple[str, str]:
    """The doc's block and the block the committed record gives."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    doc = DOC.read_text(encoding="utf-8")
    start, end = doc.find(TABLES_BEGIN), doc.find(TABLES_END)
    if start == -1 or end == -1:
        return "", tables(record)
    return doc[start : end + len(TABLES_END)] + "\n", tables(record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="ask the model and write the record")
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 6), metavar="1-5")
    parser.add_argument("--check", action="store_true", help="fail if the doc is not the record's")
    args = parser.parse_args(argv)
    if args.run:
        return measure(args.repeats)
    found, wanted = current_block()
    if args.check:
        if found != wanted:
            print(f"ERROR {DOC.relative_to(ROOT)} is not the record's; run without --check")
            return 1
        print(f"OK {DOC.relative_to(ROOT)} is the record's")
        return 0
    doc = DOC.read_text(encoding="utf-8")
    if not found:
        print(f"ERROR {DOC.relative_to(ROOT)} has no {TABLES_BEGIN} block", file=sys.stderr)
        return 1
    DOC.write_text(doc.replace(found.rstrip("\n"), wanted.rstrip("\n")), encoding="utf-8")
    print(f"Wrote the tables into {DOC.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
