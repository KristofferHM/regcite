"""Validate the owner's golden set against the pinned corpus.

The golden set is the oracle for every retrieval number this project quotes, so two
things must hold before it is used: the file has the shape the evaluator expects,
and every citation points at a unit that actually exists in the act it names.
Both are checked on the pinned text, so a typo in an article number fails the
build instead of quietly lowering a score.

Run:
    uv run python scripts/check_golden_set.py            # uses corpus/golden-set.yaml
    uv run python scripts/check_golden_set.py PATH       # any other set
    uv run python scripts/check_golden_set.py corpus/golden-annex.yaml   # the annex section

A set that cites an annex row ("annex I table 1 row 19", RC-03) is resolved against the rows that
--include-annexes indexes, so it needs the source XHTML (scripts/fetch_corpus.py --xhtml).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

from regcite.annex import parse_annexes
from regcite.corpus import CorpusError, load_manifest, read_xhtml
from regcite.parse import parse_act

ROOT = Path(__file__).resolve().parents[1]
SET_PATH = ROOT / "corpus" / "golden-set.yaml"

REQUIRED = ("id", "question", "answerable", "cites", "expected")
GRADES = (1, 2)


def load_set(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: the file must be a mapping at the top level")
    return data


def paths_by_act(root: Path, annexes: bool = False) -> dict[str, set[str]]:
    """Every parser path in every pinned act, keyed by CELEX; with ``annexes``, every indexed
    annex row too, and the tables and annexes that hold them."""
    known: dict[str, set[str]] = {}
    for act in load_manifest(root / "corpus" / "manifest.yaml"):
        text = (root / "data" / "raw" / f"{act.celex}.txt").read_text(encoding="utf-8")
        known[act.celex] = {chunk.path for chunk in parse_act(text, act.celex, act.version)}
        if annexes:
            xhtml = read_xhtml(root / "data" / "xhtml", act)
            for chunk in parse_annexes(xhtml, text, act.celex, act.version).chunks:
                table = chunk.path.rsplit(" row ", 1)[0]
                known[act.celex] |= {chunk.path, table, table.split(" table ", 1)[0]}
    return known


def cites_annexes(data: dict[str, Any]) -> bool:
    return any(
        isinstance(cite, dict) and str(cite.get("path", "")).startswith("annex ")
        for item in items_of(data)
        for cite in item.get("cites") or []
    )


def items_of(data: dict[str, Any]) -> list[dict[str, Any]]:
    raw = data.get("items")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def check_set(data: dict[str, Any], known: dict[str, set[str]]) -> list[str]:
    problems: list[str] = []
    items = items_of(data)
    if not items:
        return ["items: missing or empty"]

    seen: set[str] = set()
    for index, item in enumerate(items):
        item_id = str(item.get("id", f"items[{index}]"))
        for key in REQUIRED:
            if key not in item:
                problems.append(f"{item_id}: missing {key!r}")
        if item_id in seen:
            problems.append(f"{item_id}: duplicate id")
        seen.add(item_id)

        question = item.get("question")
        if not isinstance(question, str) or len(question.strip()) < 10:
            problems.append(f"{item_id}: question is missing or too short")

        expected = item.get("expected")
        if not isinstance(expected, str) or not expected.strip():
            problems.append(f"{item_id}: expected is empty")

        answerable = item.get("answerable")
        if not isinstance(answerable, bool):
            problems.append(f"{item_id}: answerable must be true or false")

        cites = item.get("cites")
        if not isinstance(cites, list):
            problems.append(f"{item_id}: cites must be a list")
            continue
        if answerable is False and cites:
            problems.append(f"{item_id}: an unanswerable item must not cite anything")
        if answerable is True and not cites:
            problems.append(f"{item_id}: an answerable item must cite at least one unit")

        for cite in cites:
            if not isinstance(cite, dict):
                problems.append(f"{item_id}: each cite must be a mapping with act, path, grade")
                continue
            act = cite.get("act")
            path = cite.get("path")
            grade = cite.get("grade")
            if not isinstance(act, str) or act not in known:
                problems.append(f"{item_id}: act {act!r} is not in the manifest")
                continue
            if grade not in GRADES:
                problems.append(f"{item_id}: grade {grade!r} is not 1 or 2")
            if not isinstance(path, str) or path not in known[act]:
                examples = ", ".join(sorted(known[act])[:3])
                problems.append(
                    f"{item_id}: {path!r} does not exist in {act} (examples: {examples}, ...)"
                )
    return problems


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else SET_PATH
    try:
        data = load_set(path)
        known = paths_by_act(ROOT, cites_annexes(data))
    except (OSError, ValueError, yaml.YAMLError, CorpusError) as exc:
        print(f"golden set: {exc}")
        return 2

    problems = check_set(data, known)
    items = items_of(data)
    answerable = sum(1 for item in items if item.get("answerable") is True)
    cites = sum(len(item.get("cites") or []) for item in items)

    if problems:
        print(f"golden set: {len(problems)} problem(s) in {path.name}")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(
        f"golden set: {len(items)} items ({answerable} answerable, "
        f"{len(items) - answerable} must refuse), {cites} citations resolved against "
        f"{len(known)} acts"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
