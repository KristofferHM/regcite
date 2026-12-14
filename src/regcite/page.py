"""What the page shows, without the page: the loaded index, one question at a time, and the
measured numbers read from the committed baselines. No web framework here."""

import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from regcite.answer import Answer, Answerer, Claim, coverage_note, load_acts
from regcite.corpus import load_manifest
from regcite.generated_eval import SIDE_BY_SIDE
from regcite.hybrid import HybridIndex, load_hybrid
from regcite.parse import Chunk
from regcite.profiles import DEFAULT, PROFILES, Profile
from regcite.verify import ParsedAct

MAX_QUESTION = 500  # characters


class IndexProblem(Exception):
    """The dense index could not be built or read."""


@dataclass(frozen=True)
class Figures:
    """One committed baseline, as a table. ``problem`` says why there is none."""

    source: str
    headline: str = ""
    rows: tuple[Mapping[str, str], ...] = ()
    failed: tuple[str, ...] = ()
    problem: str = ""
    stale: bool = False  # measured on another corpus than the one being served


@dataclass(frozen=True)
class ModeFigures:
    """Both modes on the golden set, side by side, from their committed records. A generated
    column appears only if its record names the model, the date and the commit."""

    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    problem: str = ""
    stale: bool = False


@dataclass(frozen=True)
class LieExample:
    """One recorded run of the lie detector (A1) for the page, or why there is none. The page
    shows a record, never a live model call."""

    run: Mapping[str, Any] | None
    problem: str = ""
    source: str = ""


def lie_example(path: Path) -> LieExample:
    """The example a committed comparison record names, with its date, commit and provider."""
    from regcite.compare import example_of

    source = path.name
    try:
        run = example_of(_read(path))
    except (OSError, ValueError, KeyError, TypeError):
        return LieExample(None, f"No comparison could be read from {source}.", source)
    if run is None:
        return LieExample(None, f"{source} names no example.", source)
    if not all(run.get(k) for k in ("measured_on", "commit", "provider", "model")):
        return LieExample(None, f"{source} does not name its date, commit and model.", source)
    return LieExample(run, "", source)


@dataclass
class Service:
    """Everything a request needs, held in memory."""

    answerer: Answerer
    acts: Mapping[str, ParsedAct]
    names: Mapping[str, str]
    figures: tuple[Figures, ...]
    lock: threading.Lock = field(default_factory=threading.Lock)
    index: HybridIndex | None = None  # the hybrid index the answerer searches
    index_load_ms: float | None = None  # how long it took to open, at start
    corpus: Mapping[str, str] = field(default_factory=dict)  # CELEX -> sha256 of its text
    profile: Profile = PROFILES[DEFAULT]
    modes: ModeFigures | None = None  # extractive and generated, side by side
    lie: LieExample | None = None  # one recorded run of the lie detector (A1)

    def __post_init__(self) -> None:
        self.chunks = {c.chunk_id: c for act in self.acts.values() for c in act.chunks}
        # What is indexed, said before anything is asked (RC-03).
        self.scope = coverage_note(self.acts.values())

    def ask(self, question: str) -> Answer:
        with self.lock:  # sessions are threads, and the answerer opens its index on first use
            return self.answerer.ask(question)

    def context(self, claim: Claim) -> tuple[str, str, str]:
        """The claim's article: before the quote, the quote, after it."""
        act = self.acts[claim.celex]
        start, end = act.span(f"article {claim.article}") or (claim.start, claim.end)
        start, end = min(start, claim.start), max(end, claim.end)
        return (
            act.text[start : claim.start],
            act.text[claim.start : claim.end],
            act.text[claim.end : end],
        )


def _count(value: float) -> str:
    return f"{value:g}"


def _read(path: Path) -> dict[str, Any]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("not a mapping")
    return loaded


def _when(baseline: Mapping[str, Any]) -> str:
    return f"measured {baseline['measured_on']} at commit {baseline['commit']}"


def eval_figures(path: Path, corpus: Mapping[str, str]) -> Figures:
    source = f"corpus/{path.name}"
    try:
        baseline = _read(path)
        items = baseline["items"]
        rows = tuple(
            {
                "Metric": name,
                "Value": f"{m['value']:.4f}",
                "Count": f"{_count(m['numerator'])}/{_count(m['denominator'])}",
                "95% bootstrap interval": f"{m['low']:.4f} to {m['high']:.4f}",
            }
            for name, m in baseline["metrics"].items()
        )
        return Figures(
            source,
            f"{sum(items.values())}/{len(items)} golden-set items pass ({_when(baseline)})",
            rows,
            tuple(name for name, passed in items.items() if not passed),
            stale=baseline["inputs"]["corpus"] != dict(corpus),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return Figures(source, problem=f"{source} cannot be read: {error!r}")


def agent_figures(path: Path, corpus: Mapping[str, str]) -> Figures:
    source = f"corpus/{path.name}"
    try:
        baseline = _read(path)
        scenarios = baseline["scenarios"]
        rows = tuple(
            {"Axis": name, "Passed": f"{axis['passed']}/{axis['of']}"}
            for name, axis in baseline["axes"].items()
        )
        failed = tuple(n for n, axes in scenarios.items() if False in axes.values())
        return Figures(
            source,
            f"{len(scenarios)} scenarios, provider {baseline['inputs']['provider']}"
            f" ({_when(baseline)})",
            rows,
            failed,
            stale=baseline["inputs"]["corpus"] != dict(corpus),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return Figures(source, problem=f"{source} cannot be read: {error!r}")


def _metric(baseline: Mapping[str, Any], name: str) -> str:
    m = baseline["metrics"][name]
    return f"{m['value']:.4f} ({_count(m['numerator'])}/{_count(m['denominator'])})"


def _passed(baseline: Mapping[str, Any]) -> str:
    items = baseline["items"]
    return f"{sum(items.values())}/{len(items)}"


# Who served the model, as the page names it. An unknown provider is shown as recorded.
PROVIDERS = {"nvidia": "NVIDIA (build.nvidia.com)", "azure": "Azure OpenAI"}


def _provider(made: Mapping[str, Any]) -> str:
    inputs = made.get("inputs")
    named = inputs.get("provider") if isinstance(inputs, Mapping) else None
    if not (isinstance(named, str) and named):
        named = str(made["model"]).partition(":")[0]
    return PROVIDERS.get(named, named)


def _generated(made: Mapping[str, Any]) -> tuple[str, list[str]]:
    """One generated record's column: its header and its values, row by row."""
    cost = made["generation"]
    header = f"Generated, {_provider(made)}: model {made['model']}; {_when(made)}"
    values = [_passed(made)] + [_metric(made, name) for name in SIDE_BY_SIDE]
    values += [
        f"{cost['sentences_dropped']}/{cost['sentences_proposed']}",
        str(cost["refusals"]),
        f"{cost['prompt_tokens_per_question']}/{cost['completion_tokens_per_question']}",
        str(cost["seconds_per_question_median"]),
    ]
    return header, values


def mode_figures(
    extractive: Path, generated: Path | Sequence[Path], corpus: Mapping[str, str]
) -> ModeFigures:
    """The records as one table: extractive, then every generated record, newest first. No
    generated number without its model, date and commit; a record that cannot be shown is named
    and the others still are."""
    try:
        was = _read(extractive)
        first = f"Extractive: no language model; {_when(was)}"
        rows = [("items passed", _passed(was))]
        rows += [(name, _metric(was, name)) for name in SIDE_BY_SIDE]
        stale = was["inputs"]["corpus"] != dict(corpus)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return ModeFigures(problem=f"corpus/{extractive.name} cannot be read: {error!r}")
    paths = [generated] if isinstance(generated, Path) else list(generated)
    problems: list[str] = []
    shown: list[tuple[str, str, list[str]]] = []  # date, header, values
    for path in paths:
        source = f"corpus/{path.name}"
        try:
            made = _read(path)
        except FileNotFoundError:
            problems.append(f"No generated run is recorded in {source}.")
            continue
        except (OSError, ValueError) as error:
            problems.append(f"{source} cannot be read: {error!r}")
            continue
        named = [made.get(key) for key in ("model", "measured_on", "commit")]
        if not all(isinstance(value, str) and value.strip() for value in named):
            problems.append(
                f"Generated numbers are not shown: {source} does not name its model, date and"
                " commit."
            )
            continue
        try:
            header, values = _generated(made)
            stale = stale or made["inputs"]["corpus"] != dict(corpus)
        except (KeyError, TypeError, AttributeError) as error:
            problems.append(f"{source} cannot be read: {error!r}")
            continue
        shown.append((str(made["measured_on"]), header, values))
    shown.sort(key=lambda column: column[0], reverse=True)
    columns = ("Metric", first, *(header for _, header, _ in shown))
    if shown:
        names = [name for name, _ in rows] + [
            "sentences dropped",
            "refusals",
            "tokens per question, in/out",
            "seconds per question, median",
        ]
        mine = [value for _, value in rows] + ["-", "-", "no model", "-"]
        table = tuple(
            (name, own, *(values[i] for _, _, values in shown))
            for i, (name, own) in enumerate(zip(names, mine, strict=True))
        )
    else:
        table = tuple(rows)
    return ModeFigures(columns, table, " ".join(problems), stale)


def open_service(
    root: Path,
    load: Callable[[list[Chunk]], HybridIndex] | None = None,
    chosen: Profile | None = None,
    annexes: bool = False,
) -> Service:
    """Load the profile's corpus and build its index now, or raise; nothing is left for the first
    visitor. Unlike ``ask``, which falls back to lexical search, the page does not start without
    the model.
    """
    chosen = chosen or PROFILES[DEFAULT]
    if load is None:

        def load(chunks: list[Chunk]) -> HybridIndex:
            return load_hybrid(chunks, profile=chosen)

    manifest = root / chosen.manifest
    pinned = load_manifest(manifest)
    acts = {act.celex: act for act in load_acts(root, chosen, annexes)}
    entries = yaml.safe_load(manifest.read_text(encoding="utf-8"))["acts"]
    names = {str(e["celex"]): str(e.get("name") or e["celex"]) for e in entries}
    chunks = [c for act in acts.values() for c in act.chunks]
    try:
        started = time.perf_counter()
        hybrid = load(chunks)
        load_ms = round((time.perf_counter() - started) * 1000, 1)
        if not hybrid.search("monitoring plan", 1):
            raise IndexProblem("the index finds nothing")
    except (ImportError, OSError, ValueError) as error:
        raise IndexProblem(str(error)) from error
    corpus = {act.celex: act.sha256 for act in pinned}
    # A profile without baselines shows no numbers, and says so.
    figures = []
    if chosen.eval_baseline:
        figures.append(eval_figures(root / chosen.eval_baseline, corpus))
    if chosen.agent_baseline:
        figures.append(agent_figures(root / chosen.agent_baseline, corpus))
    modes = None
    records = chosen.generated_records or (
        (chosen.generated_baseline,) if chosen.generated_baseline else ()
    )
    if chosen.eval_baseline and records:
        modes = mode_figures(root / chosen.eval_baseline, [root / r for r in records], corpus)
    lie = lie_example(root / chosen.comparison) if chosen.comparison else None
    return Service(
        Answerer(acts.values(), lambda _: hybrid, naming=chosen.naming),
        acts,
        names,
        tuple(figures),
        index=hybrid,
        index_load_ms=load_ms,
        corpus=corpus,
        profile=chosen,
        modes=modes,
        lie=lie,
    )


def claim_lines(claim: Claim, names: Mapping[str, str]) -> tuple[str, str]:
    """Where a quote stands: act and article path; then edition and offsets."""
    return (
        f"{names.get(claim.celex, claim.celex)}, {claim.path}",
        f"CELEX {claim.celex} ({claim.version}), characters {claim.start}-{claim.end}"
        " of the normalised text",
    )


def search_lines(answer: Answer) -> list[str]:
    queries = "; ".join(answer.search.queries) or "none"
    return [
        f"Searched for: {queries}",
        f"Searched in: {', '.join(answer.search.acts)}",
        f"{answer.search.hits} hits, {len(answer.search.considered)} considered",
    ]


def retrieval_line(answer: Answer) -> str:
    return f"Retrieval: {answer.retrieval}. {answer.retrieval_reason}"


def model_line(answer: Answer) -> str:
    if answer.language_model_used:
        return f"Produced by {answer.provider}. A language model was used."
    return f"Produced by {answer.provider}. No language model was used."


def considered_lines(service: Service, ids: Sequence[str]) -> list[str]:
    found = [service.chunks[i] for i in ids if i in service.chunks]
    return [f"{service.names.get(c.celex, c.celex)}, {c.path}" for c in found]
