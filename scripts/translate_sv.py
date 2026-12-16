"""Swedish questions, translated (A2b): golden-sv answered by the shipped extractive path with and
without --translate-question, with every translation recorded verbatim.

    REGCITE_LLM_PROVIDER=azure uv run --env-file .env.local python scripts/translate_sv.py --run
                                               # measures; writes corpus/swedish-translated.json
    uv run python scripts/translate_sv.py      # writes the tables into docs/SWEDISH.md
    uv run python scripts/translate_sv.py --check   # fails if the doc is not the record's

Three configurations on the same 17 items, all on the shipped path (the English embedding model,
hybrid retrieval, no reranker, the extractive answerer, the verifier): English questions, Swedish
questions as typed, and Swedish questions translated into English by the configured model before
anything else. Only the questions are translated; the acts are never sent to the translator and
nothing quoted is translated. The 3 annex items are answered with the annex tables indexed, as in
English. A generated-mode answer to one Swedish question is recorded beside them, with and without
the translation.

Latency is wall clock per question, the translation call included; it moves between runs. The
translations come from a real model and can differ on another run: the record is what one run
said, committed so that a reader can judge each one.
"""

import argparse
import importlib.util
import json
import statistics
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from regcite.answer import Answer, Answerer, hybrid_loader, load_acts
from regcite.cli import current_commit
from regcite.evaluate import ItemResult, aggregate, evaluate
from regcite.generate import GeneratedAnswerer
from regcite.llm_providers import Generator, llm_provider
from regcite.profiles import DEFAULT, PROFILES
from regcite.translate import SYSTEM, Translating, Translation, Translator, model_label, required

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "corpus" / "swedish-translated.json"
DOC = ROOT / "docs" / "SWEDISH.md"
BEGIN, END = "<!-- translate:begin -->", "<!-- translate:end -->"
CONFIGURATIONS = ("en", "sv", "sv-translated")
NAMES = {
    "en": "English questions (shipped)",
    "sv": "Swedish questions, as typed",
    "sv-translated": "Swedish questions, translated first (`--translate-question`)",
}
GENERATED_ITEM = "mrv-06"  # one question in generated mode: "När måste ett företag ändra ..."
WARM = "What must a monitoring plan contain?"


def _swedish() -> Any:
    spec = importlib.util.spec_from_file_location("swedish", ROOT / "scripts" / "swedish.py")
    if spec is None or spec.loader is None:
        raise ImportError("scripts/swedish.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


A2 = _swedish()


class Timed:
    """Times each question whole: the translation, when there is one, and the answer."""

    def __init__(self, answerer: Answerer | Translating) -> None:
        self.answerer = answerer
        self.milliseconds: list[float] = []

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        answer: Answer = self.answerer.ask(question)
        self.milliseconds.append((time.perf_counter() - started) * 1000)
        return answer


def translation_row(made: Translation) -> dict[str, Any]:
    return {
        "english": made.english,
        "milliseconds": round(made.milliseconds, 1),
        "prompt_tokens": made.prompt_tokens,
        "completion_tokens": made.completion_tokens,
    }


def measure(model: Generator) -> dict[str, Any]:
    chosen = PROFILES[DEFAULT]
    translator = Translator(model)
    english_of = {i["id"]: i["question"] for i in A2.items_of("en")}
    parts: dict[str, dict[str, Any]] = {c: {"items": [], "results": []} for c in CONFIGURATIONS}
    with tempfile.TemporaryDirectory() as scratch:
        for annexes in (False, True):
            acts = {a.celex: a for a in load_acts(ROOT, chosen, annexes=annexes)}
            answerer = Answerer(acts.values(), hybrid_loader(chosen), None, chosen.naming)
            answerer.ask(WARM)  # loads the index; untimed
            for configuration in CONFIGURATIONS:
                language = "en" if configuration == "en" else "sv"
                items = [i for i in A2.items_of(language) if i["annexes"] == annexes]
                golden = A2.golden_file(items, Path(scratch), f"{configuration}-{annexes}")
                translating = Translating(answerer, translator)
                timed = Timed(translating if configuration == "sv-translated" else answerer)
                run = evaluate(golden, acts, timed)
                made = {t.asked: t for t in translating.translations}
                for item, result, ms in zip(items, run.items, timed.milliseconds, strict=True):
                    row = A2.item_row(result, ms)
                    row["question"] = item["question"]
                    if configuration == "sv-translated":
                        row["translation"] = translation_row(made[item["question"]])
                        row["english_reference"] = english_of[item["id"]]
                    parts[configuration]["items"].append(row)
                parts[configuration]["results"].extend(run.items)
        generated = generated_one(model, translator, chosen)
    return {
        "configurations": {c: summary(parts[c]) for c in CONFIGURATIONS},
        "generated": generated,
    }


def generated_one(model: Generator, translator: Translator, chosen: Any) -> dict[str, Any]:
    """One Swedish question in generated mode, as typed and translated."""
    item = next(i for i in A2.items_of("sv") if i["id"] == GENERATED_ITEM)
    acts = {a.celex: a for a in load_acts(ROOT, chosen)}
    answerer = Answerer(acts.values(), hybrid_loader(chosen), None, chosen.naming)
    shown: dict[str, Any] = {"id": item["id"], "question": item["question"]}
    for name, question in (
        ("as_typed", item["question"]),
        ("translated", translator(item["question"]).english),
    ):
        made = GeneratedAnswerer(answerer, acts, model).generate(question)
        shown[name] = {
            "searched": question,
            "status": made.answer.status.value,
            "refusal_reason": made.answer.refusal.reason.value if made.answer.refusal else None,
            "model_asked": made.model_asked,
            "sentences": [{"text": s.text, "claims": list(s.claims)} for s in made.sentences],
            "sentences_proposed": made.sentences_proposed,
            "sentences_dropped": made.sentences_dropped,
            "claims": [
                {"celex": c.celex, "path": c.path, "start": c.start, "end": c.end, "quote": c.quote}
                for c in made.answer.claims
            ],
            "prompt_tokens": made.prompt_tokens,
            "completion_tokens": made.completion_tokens,
        }
    return shown


def summary(part: dict[str, Any]) -> dict[str, Any]:
    results: list[ItemResult] = part["results"]
    metrics = aggregate(results)
    rows = part["items"]
    times = [r["milliseconds"] for r in rows]

    def count(name: str) -> list[float | int]:
        m = metrics[name]
        return [m.numerator, m.denominator]

    tokens = [
        r["translation"]["prompt_tokens"] + r["translation"]["completion_tokens"]
        for r in rows
        if "translation" in r
    ]
    return {
        "items_passed": [sum(r["passed"] for r in rows), len(rows)],
        "answerable_answered": [
            sum(r["status"] == "answered" for r in rows if r["answerable"]),
            sum(r["answerable"] for r in rows),
        ],
        "refusal_accuracy": count("refusal_accuracy"),
        "citation_coverage": count("citation_coverage"),
        "citations_verified": [sum(r["verified"] for r in rows), sum(r["displayed"] for r in rows)],
        "milliseconds": [round(statistics.median(times), 1), round(A2.p95(times), 1)],
        "translation_tokens": sum(tokens),
        "items": rows,
    }


def run_all() -> int:
    commit = current_commit(ROOT)
    if commit.endswith("-dirty"):
        print("ERROR commit first: the record names the commit it was made at", file=sys.stderr)
        return 1
    try:
        model = required(llm_provider())
    except Exception as error:  # an LLMProviderError says what to set; never a secret
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    measured = measure(model)
    record = {
        "measured_on": date.today().isoformat(),
        "commit": commit,
        "translator": model_label(model),
        "system_prompt": SYSTEM,
        "path": "the shipped extractive answerer; hybrid retrieval with the English model; no"
        " reranker",
        **measured,
    }
    RECORD.write_bytes((json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"Wrote {RECORD.relative_to(ROOT)}.")
    return 0


def fraction(pair: Sequence[float]) -> str:
    return f"{pair[0]:g}/{pair[1]:g}"


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def lost(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The items English passes and the translated Swedish does not: what translation cost."""
    configurations = record["configurations"]
    english = {r["id"]: r for r in configurations["en"]["items"]}
    return [
        r
        for r in configurations["sv-translated"]["items"]
        if english[r["id"]]["passed"] and not r["passed"]
    ]


def tables(record: Mapping[str, Any]) -> str:
    configurations = record["configurations"]
    lines = [
        f"Measured {record['measured_on']} at commit {record['commit']}; translator"
        f" `{record['translator']}`; {record['path']}. Made by `scripts/translate_sv.py --run`;"
        " the record is [`corpus/swedish-translated.json`](../corpus/swedish-translated.json).",
        "",
        "**Table 5. The answer path, with and without the translation** (17 items; latency is"
        " wall clock per question, the translation call included)",
        "",
        "| configuration | items passed | answerable answered | refusal accuracy |"
        " citation coverage | citations verified | latency median / p95 | translation tokens |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in CONFIGURATIONS:
        c = configurations[name]
        tokens = f"{c['translation_tokens']:,}" if name == "sv-translated" else "none"
        lines.append(
            f"| {NAMES[name]} | {fraction(c['items_passed'])} |"
            f" {fraction(c['answerable_answered'])} | {fraction(c['refusal_accuracy'])} |"
            f" {fraction(c['citation_coverage'])} | {fraction(c['citations_verified'])} |"
            f" {c['milliseconds'][0]:,.0f} / {c['milliseconds'][1]:,.0f} ms | {tokens} |"
        )
    english = {r["id"]: r for r in configurations["en"]["items"]}
    typed = {r["id"]: r for r in configurations["sv"]["items"]}
    lines += [
        "",
        "**Table 6. Every translation, verbatim**, beside the English question of the same item"
        " (the reference, not the translator's input), and whether each configuration passed.",
        "",
        "| item | asked (Swedish) | searched for (the model's translation) | the English item |"
        " English | Swedish | translated |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in configurations["sv-translated"]["items"]:
        lines.append(
            f"| {row['id']} | {_cell(row['question'])} | {_cell(row['translation']['english'])} |"
            f" {_cell(row['english_reference'])} | {_mark(english[row['id']])} |"
            f" {_mark(typed[row['id']])} | {_mark(row)} |"
        )
    cost = lost(record)
    lines += [""]
    if cost:
        lines.append("**Where the translation cost the answer** (English passes, translated not):")
        lines.append("")
        for row in cost:
            lines.append(
                f'- **{row["id"]}**: searched for "{_cell(row["translation"]["english"])}";'
                f" {row['status']}"
                + (f" ({row['refusal_reason']})" if row["refusal_reason"] else "")
                + f", {row['required_cited']}/{row['required']} required units cited."
            )
    else:
        lines.append("**Where the translation cost the answer:** nowhere in this run.")
    g = record["generated"]
    lines += [
        "",
        f'**Generated mode, one question** ({g["id"]}, "{_cell(g["question"])}"):',
        "",
    ]
    for key, title in (("as_typed", "As typed"), ("translated", "Translated first")):
        r = g[key]
        outcome = r["status"] + (f" ({r['refusal_reason']})" if r["refusal_reason"] else "")
        asked = "asked" if r["model_asked"] else "not asked"
        lines.append(
            f'- {title}: searched for "{_cell(r["searched"])}"; {outcome}; the model was {asked};'
            f" {len(r['sentences'])} sentence(s) shown of {r['sentences_proposed']} proposed,"
            f" {len(r['claims'])} verified quote(s)."
        )
        for sentence in r["sentences"]:
            cited = ", ".join(f"[{n}]" for n in sentence["claims"])
            lines.append(f'  - "{_cell(sentence["text"])}" {cited}')
        for number, claim in enumerate(r["claims"], 1):
            lines.append(
                f"  - [{number}] {claim['celex']} {claim['path']},"
                f" characters {claim['start']}-{claim['end']}"
            )
    return "\n".join(lines) + "\n"


def _mark(row: Mapping[str, Any]) -> str:
    return "pass" if row["passed"] else "**fail**"


def current_block() -> tuple[str, str]:
    """(what the doc holds between the markers, what the record says it should)."""
    doc = DOC.read_text(encoding="utf-8")
    found = doc.split(BEGIN, 1)[1].split(END, 1)[0]
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    return found, "\n" + tables(record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="measure (calls the model)")
    parser.add_argument("--check", action="store_true", help="fail if the doc is not the record's")
    args = parser.parse_args(argv)
    if sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if args.run:
        return run_all()
    found, wanted = current_block()
    if args.check:
        if found != wanted:
            print(f"ERROR {DOC.name} is not the record's; run scripts/translate_sv.py")
            return 1
        print("The doc is the record's.")
        return 0
    doc = DOC.read_text(encoding="utf-8")
    head, rest = doc.split(BEGIN, 1)
    DOC.write_bytes((head + BEGIN + wanted + END + rest.split(END, 1)[1]).encode("utf-8"))
    print(f"Wrote the tables into {DOC.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
