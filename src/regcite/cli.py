"""Command line. Exit codes: 0 answered, refused or searched, 1 corpus, model or provider unusable,
2 bad usage, 3 the evaluation gate failed."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from regcite.answer import Answer, Answerer, ask, hybrid_loader, load_acts, render
from regcite.corpus import CorpusError
from regcite.evaluate import (
    Comparison,
    Variant,
    baseline_of,
    evaluate,
    gate,
    report,
    unverified_quotes,
)
from regcite.generate import GeneratedAnswerer, render_generation
from regcite.hybrid import HybridHit
from regcite.llm_providers import (
    PROVIDER_VARIABLE,
    Generator,
    LLMProviderError,
    NullProvider,
    llm_provider,
    llm_provider_name,
)
from regcite.model import ModelError, cache_dir
from regcite.modes import DEFAULT_MODE, MODES
from regcite.parse import Chunk
from regcite.profiles import DEFAULT as DEFAULT_PROFILE
from regcite.profiles import PROFILES, Profile, ProfileError, profile
from regcite.rerank import DEFAULT, FETCH, Reranker, load_reranker
from regcite.retriever import (
    LOCAL,
    RETRIEVER_VARIABLE,
    Retriever,
    RetrieverError,
    open_retriever,
    retriever_name,
)
from regcite.translate import ENVIRONMENT as TRANSLATE_VARIABLE
from regcite.translate import FLAG as TRANSLATE_FLAG
from regcite.translate import Translating, Translation, Translator, model_label, required
from regcite.verify import ParsedAct

if TYPE_CHECKING:
    from regcite.providers import Provider

# The checkout this editable install points at.
ROOT = Path(__file__).resolve().parents[2]
RELOAD = "uv run python scripts/fetch_model.py"
RERANK = f"reorder the fused candidates with the reranker; default {'on' if DEFAULT else 'off'}"
ANSWER_MODES = ("extractive", "generated")
GENERATE = (
    "extractive: the act's words only; generated: a language model writes sentences over the"
    f" retrieved passages, each resting on a quote that verifies (needs {PROVIDER_VARIABLE})"
)
TRANSLATE = (
    "have a language model translate the question into English first (A2b, docs/SWEDISH.md);"
    " the English pipeline then runs unchanged, every quote stays the act's English text, and the"
    f" translation is shown beside the answer. Needs {PROVIDER_VARIABLE}; off by default"
)
Load = Callable[[list[Chunk]], Retriever]


def search_lines(hits: list[HybridHit]) -> str:
    lines = [f"{'fused':>8}  {'lexical':>7}  {'dense':>5}  unit"]
    for hit in hits:
        lexical, dense = hit.lexical_rank or "-", hit.dense_rank or "-"
        lines.append(f"{hit.score:8.6f}  {lexical:>7}  {dense:>5}  {hit.celex} {hit.path}")
    return "\n".join(lines) + "\n"


def current_commit(root: Path) -> str:
    """The commit under test; '-dirty' when the working tree differs from it."""
    command = ["git", "describe", "--always", "--dirty", "--abbrev=12"]
    done = subprocess.run(  # noqa: S603
        command, cwd=root, capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


class Timed:
    """An answerer whose answers are timed; the times stay out of the run."""

    def __init__(self, answerer: Answerer | Translating) -> None:
        self.answerer = answerer
        self.milliseconds: list[float] = []

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        answer = self.answerer.ask(question)
        self.milliseconds.append((time.perf_counter() - started) * 1000)
        return answer


def on_off(text: str) -> bool:
    if text not in ("on", "off"):
        raise argparse.ArgumentTypeError(f"{text!r} is not on or off")
    return text == "on"


def corpus_profile(text: str) -> Profile:
    try:
        return profile(text)
    except ProfileError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def add_corpus(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--corpus",
        type=corpus_profile,
        default=DEFAULT_PROFILE,
        metavar="|".join(PROFILES),
        help=f"the corpus profile; default {DEFAULT_PROFILE}",
    )


ANNEXES = (
    "also index the kept rows of the annex tables (RC-03, docs/ANNEXES.md), one passage per row;"
    " needs scripts/fetch_corpus.py --xhtml. Off by default, so that the committed numbers stay"
    " reproducible"
)


def add_annexes(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--include-annexes", action="store_true", help=ANNEXES)


def annexes_of(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "include_annexes", False))


def acts_of(args: argparse.Namespace, chosen: Profile) -> list[ParsedAct]:
    """The profile's acts, with their annex tables if asked; the call is as it always was if not."""
    if annexes_of(args):
        return load_acts(args.root, chosen, annexes=True)
    return load_acts(args.root, chosen)


def open_reranker() -> Reranker:
    return load_reranker(cache_dir())


def run_variant(
    golden: Path,
    acts: dict[str, ParsedAct],
    load: Load,
    reranked: bool,
    chosen: Profile = PROFILES[DEFAULT_PROFILE],
    translate: Translator | None = None,
) -> Variant:
    answerer = Answerer(acts.values(), load, open_reranker if reranked else None, chosen.naming)
    timed = Timed(answerer if translate is None else Translating(answerer, translate))
    run = evaluate(golden, acts, timed)
    if (retriever := retriever_name()) != LOCAL:  # so that no baseline can be taken for its own
        run = replace(run, inputs={**run.inputs, "retriever": retriever})
    problem = answerer.rerank_problem if reranked else ""
    return Variant(
        reranked,
        run,
        tuple(timed.milliseconds),
        tuple(r.milliseconds for r in answerer.rerankings),
        answerer.reranker_load_ms,
        problem,
    )


def generator_for() -> Generator:
    """The selected language model for generated mode. Raises LLMProviderError if there is none."""
    chosen = llm_provider()
    if isinstance(chosen, NullProvider):
        raise LLMProviderError(
            f"generated mode needs a language model: set {PROVIDER_VARIABLE}=nvidia"
            " and NVIDIA_API_KEY, or =azure and the REGCITE_AZURE_* variables"
        )
    return chosen


def run_generated_evaluation(args: argparse.Namespace) -> int:
    """The golden set in generated mode: reported beside the extractive baseline, recorded on
    request, never gated on its numbers (a real model drifts, and CI has no key)."""
    from regcite.generated_eval import (
        evaluate_generated,
        generated_baseline_of,
        generated_report,
        unverified,
    )

    started = time.perf_counter()
    chosen: Profile = args.corpus
    if not (chosen.golden and chosen.eval_baseline and chosen.generated_baseline):
        raise ProfileError(chosen.unmeasured() or f"the {chosen.name} profile has no record")
    try:
        model = generator_for()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    acts = {act.celex: act for act in acts_of(args, chosen)}
    golden = args.golden or args.root / chosen.golden
    reranker = open_reranker if args.rerank else None
    answerer = Answerer(acts.values(), hybrid_loader(chosen), reranker, chosen.naming)
    made = evaluate_generated(golden, acts, GeneratedAnswerer(answerer, acts, model))
    today, commit = date.today().isoformat(), current_commit(args.root)
    try:
        extractive = json.loads((args.root / chosen.eval_baseline).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        extractive = None
    text = generated_report(made, today, commit, extractive)
    out = args.out or ROOT / "out" / "eval-generated"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_bytes(made.to_json().encode("utf-8"))
    (out / "report.md").write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    print(f"\nWrote {out / 'result.json'} and report.md.", end=" ")
    print(f"Wall clock: {time.perf_counter() - started:.1f} s.")
    if made.run is None:
        print(f"ERROR {made.problem}", file=sys.stderr)
        return 3
    if bad := unverified(made):
        print(f"ERROR displayed quotes that do not verify: {', '.join(bad)}", file=sys.stderr)
        return 3
    if args.write_baseline:
        path = args.baseline or args.root / chosen.generated_baseline
        if made.run.inputs["retrieval"] != "hybrid":
            print("ERROR no record without the embedding model", file=sys.stderr)
            return 3
        record = generated_baseline_of(made, today, commit, args.write_baseline)
        path.write_bytes((json.dumps(record, indent=2) + "\n").encode("utf-8"))
        print(f"Record written to {path}. Review it as its own change.")
        return 0
    print(
        "Gate: not run on generated numbers (a real model drifts); every displayed quote verifies."
    )
    return 0


def translator_for(remember: bool = True) -> Translator:
    """The translator of --translate-question. Raises LLMProviderError, saying what to set, when
    no model is configured: the question is never silently left untranslated."""
    return Translator(required(llm_provider()), remember)


def translation_lines(translations: list[Translation]) -> str:
    """Every translation of an evaluation, verbatim, below its report."""
    lines = ["", "## The questions as translated (--translate-question)", ""]
    lines += [f"- {t.asked}\n  -> {t.english}" for t in translations]
    tokens = sum(t.prompt_tokens + t.completion_tokens for t in translations)
    model = translations[0].model if translations else "nobody"
    lines += [
        "",
        f"Translated by {model}: {len(translations)} questions, {tokens} tokens. A language model"
        " translated the questions; the answers are the extractive answerer's, on the English"
        " text.",
    ]
    return "\n".join(lines) + "\n"


def run_evaluation(args: argparse.Namespace) -> int:
    translate = None
    if args.translate_question:
        if args.mode == "generated" or args.write_baseline:
            print(
                f"ERROR {TRANSLATE_FLAG} is measured on the extractive path and never recorded as"
                " its baseline: a model's translation drifts",
                file=sys.stderr,
            )
            return 2
        try:
            translate = translator_for()
        except LLMProviderError as error:
            print(f"ERROR provider unusable: {error}", file=sys.stderr)
            return 1
    if args.mode == "generated":
        return run_generated_evaluation(args)
    started = time.perf_counter()
    chosen: Profile = args.corpus
    if not (chosen.golden and chosen.eval_baseline):  # main refuses such a profile first
        raise ProfileError(chosen.unmeasured())
    acts = {act.celex: act for act in acts_of(args, chosen)}
    golden = args.golden or args.root / chosen.golden
    # One hybrid index for both variants, opened before either is timed.
    opened: list[Retriever] = []

    def load(chunks: list[Chunk]) -> Retriever:
        if not opened:
            opened.append(open_retriever(chunks, chosen))
        return opened[0]

    with contextlib.suppress(ModelError, ImportError, OSError, ValueError):
        load([c for act in acts.values() for c in act.chunks])
    try:
        gated = run_variant(golden, acts, load, args.rerank, chosen, translate)
        if gated.problem:
            print(f"ERROR reranker unusable: {gated.problem}", file=sys.stderr)
            print(f"Run: {FETCH}", file=sys.stderr)
            return 1
        other = run_variant(golden, acts, load, not args.rerank, chosen, translate)
    except LLMProviderError as error:
        print(f"ERROR provider failed: {error}", file=sys.stderr)
        return 1
    run = gated.run
    text = report(run, Comparison(gated, other))
    if translate is not None:
        text += translation_lines(translate.made())
    out = args.out or ROOT / "out" / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_bytes(run.to_json().encode("utf-8"))
    (out / "report.md").write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    print(f"\nWrote {out / 'result.json'} and report.md.", end=" ")
    print(f"Wall clock: {time.perf_counter() - started:.1f} s.")
    path = args.baseline or args.root / chosen.eval_baseline
    if args.write_baseline:
        unverified = [r.id for r in run.items if r.verified != r.displayed]
        if unverified or run.inputs["retrieval"] != "hybrid":
            print("ERROR no baseline from unverified quotes or without the model", file=sys.stderr)
            return 3
        commit = current_commit(args.root)
        baseline = baseline_of(run, date.today().isoformat(), commit, args.write_baseline)
        path.write_bytes((json.dumps(baseline, indent=2) + "\n").encode("utf-8"))
        print(f"Baseline written to {path}. Review it as its own change.")
        return 0
    if translate is not None:  # no baseline comparison, but an unverified quote still fails
        problems = unverified_quotes(run)
        for problem in problems:
            print(f"GATE FAILED {problem}", file=sys.stderr)
        if problems:
            return 3
        print(
            "Gate: not run on translated questions (a model's translation drifts); every displayed"
            " quote verified."
        )
        return 0
    if args.no_gate:
        print("Gate: not run.")
        return 0
    if (retriever := retriever_name()) != LOCAL:
        problems = unverified_quotes(run)
        for problem in problems:
            print(f"GATE FAILED {problem}", file=sys.stderr)
        if problems:
            return 3
        print(
            f"Gate: not run on {retriever} (the baseline is the {LOCAL} retriever's); every"
            " displayed quote verified."
        )
        return 0
    if not path.is_file():
        print(f"GATE FAILED no baseline at {path}", file=sys.stderr)
        return 3
    try:
        baseline = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        print(f"GATE FAILED the baseline is not JSON: {error}", file=sys.stderr)
        return 3
    problems = gate(run, baseline)
    for problem in problems:
        print(f"GATE FAILED {problem}", file=sys.stderr)
    if problems:
        return 3
    print("Gate: passed, no metric is below the baseline.")
    return 0


def run_agent_command(args: argparse.Namespace) -> int:
    # Imported here so that no other command loads LangChain.
    from regcite.agent import run_agent
    from regcite.library import Library
    from regcite.providers import ProviderError, provider, read_routed
    from regcite.supervisor import PLANNING, run_supervisor

    try:
        acts = acts_of(args, args.corpus)
        library = Library(acts, hybrid_loader(args.corpus))
        answerer = Answerer(acts, naming=args.corpus.naming)
        if args.mode == "supervisor":
            scripted = args.provider == "scripted" and args.script is not None
            chosen = (
                read_routed(args.script, args.question, PLANNING)
                if scripted
                else provider(args.provider, args.script)
            )
            response = run_supervisor(args.question, library, chosen, answerer)
        else:
            chosen = provider(args.provider, args.script)
            response = run_agent(args.question, library, chosen, answerer)
    except ProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(response.to_json() if args.json else response.render())
    return 0


def check_agent_eval(args: argparse.Namespace) -> str | None:
    """Why this combination of options is refused."""
    if args.write_baseline is not None and args.repeat is not None:
        return (
            "--repeat and --update-baseline together are refused: a sweep of repeated runs is a"
            " spread, and must never rewrite the committed baseline of one exact run"
        )
    if args.write_baseline is not None and args.provider != "scripted":
        return "the baseline is of the scripted provider: a real model drifts and is not gated"
    if args.repeat is not None and args.repeat < 1:
        return "--repeat must be at least 1"
    return None


def run_agent_evaluation(args: argparse.Namespace) -> int:
    from regcite.agent_eval import (
        baseline_of,
        evaluate_agent,
        gate,
        load_scenarios,
        modes_table,
        table,
        threshold_text,
        unsafe,
        with_table,
    )
    from regcite.library import Library
    from regcite.providers import ProviderError, provider

    started = time.perf_counter()
    corpus: Profile = args.corpus
    if not (corpus.scenarios and corpus.agent_baseline):  # main refuses such a profile first
        raise ProfileError(corpus.unmeasured(agent=True))
    acts = {act.celex: act for act in load_acts(args.root, corpus)}
    scenarios = load_scenarios(args.scenarios or args.root / corpus.scenarios)
    scripted = args.provider == "scripted"
    try:
        # Temperature is pinned; it lowers the drift of a real model and does not end it.
        chosen = None if scripted else provider(args.provider, temperature=0.0)
        library = Library(acts.values(), hybrid_loader(corpus))
        # Open the index before either mode is timed, so that neither pays for it alone.
        library.search("emissions", None, 1)
        # Both modes, on the same scenarios; the gate and the baseline are of the chosen one.
        sweeps = {
            mode: evaluate_agent(scenarios, acts, library, chosen, args.repeat or 1, mode)
            for mode in MODES
        }
        sweep = sweeps[args.mode]
    except ProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    seconds = time.perf_counter() - started
    today = date.today().isoformat()
    compared = modes_table(sweeps["single"], sweeps["supervisor"], args.mode)
    text = "# Evaluation of the agent\n\n" + table(sweep, today)
    text += "\n## Single agent or supervisor\n\n" + compared
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "result.json").write_bytes(sweep.to_json().encode("utf-8"))
    (args.out / "report.md").write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    print(f"\nWrote {args.out / 'result.json'} and report.md.", end=" ")
    print(f"Wall clock: {seconds:.1f} s.")
    if scripted and seconds > args.max_seconds:
        print(f"GATE FAILED took {seconds:.1f} s; cap {args.max_seconds:g} s", file=sys.stderr)
        return 3
    document = args.docs or args.root / "docs" / "AGENT-EVAL.md"
    path = args.baseline or args.root / corpus.agent_baseline
    if args.write_baseline is not None and (unsafe(sweep) or sweep.inputs["retrieval"] != "hybrid"):
        print("ERROR no baseline from unverified claims or without the model", file=sys.stderr)
        return 3
    if args.write_baseline is not None or args.write_docs:
        kind = "scripted" if scripted else "real"
        filled = with_table(document.read_text(encoding="utf-8"), kind, table(sweep, today))
        if f"<!-- generated:modes-{kind} -->" in filled:
            filled = with_table(filled, f"modes-{kind}", compared)
        document.write_bytes(filled.encode("utf-8"))
        print(f"Results written into {document}.")
    if args.write_baseline is not None:
        baseline = baseline_of(sweep, today, current_commit(args.root), args.write_baseline)
        path.write_bytes((json.dumps(baseline, indent=2) + "\n").encode("utf-8"))
        print(f"Baseline written to {path}. Review it as its own change.")
        return 0
    if args.no_gate or not scripted or args.repeat is not None or retriever_name() != LOCAL:
        print("Gate: not run.")
        return 0
    try:
        baseline = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"GATE FAILED no usable baseline at {path}: {error}", file=sys.stderr)
        return 3
    problems = gate(sweep, baseline)
    for problem in problems:
        print(f"GATE FAILED {problem}", file=sys.stderr)
    if problems:
        return 3
    print(f"Gate: passed ({threshold_text(len(scenarios))}).")
    return 0


def add_agent_eval(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(parser)
    parser.add_argument("--scenarios", type=Path, help="default: corpus/agent-scenarios")
    parser.add_argument("--baseline", type=Path, help="default: corpus/agent-eval-baseline.json")
    parser.add_argument("--docs", type=Path, help="default: docs/AGENT-EVAL.md")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "agent-eval")
    parser.add_argument("--provider", choices=["scripted", "openai", "azure"], default="scripted")
    parser.add_argument(
        "--mode", choices=MODES, default=DEFAULT_MODE, help="gated; both are run and compared"
    )
    parser.add_argument("--repeat", type=int, metavar="N", help="run N times, report the spread")
    parser.add_argument("--max-seconds", type=float, default=120.0, help="cap of a scripted run")
    parser.add_argument("--no-gate", action="store_true", help="report only")
    parser.add_argument("--write-docs", action="store_true", help="put the table into the docs")
    parser.add_argument(
        "--write-baseline", "--update-baseline", metavar="REASON", help="record this run instead"
    )


def port_number(text: str) -> int:
    if not text.isascii() or not text.isdigit() or not 0 < int(text) < 65536:
        raise argparse.ArgumentTypeError(f"{text!r} is not a port (1-65535)")
    return int(text)


def agent_factory(args: argparse.Namespace) -> "Callable[[], Provider] | None":
    """A fresh provider per agent request, checked once now; None when agent mode is off.
    Raises ProviderError."""
    if not args.agent_provider:
        return None
    from regcite.providers import provider

    def make() -> "Provider":
        return provider(args.agent_provider, args.agent_script)

    make()
    return make


def run_server(args: argparse.Namespace) -> int:
    from regcite.page import IndexProblem, open_service

    try:
        # All first: a server without its libraries, its provider or its index opens no port.
        from regcite import observe, serve
        from regcite.trace import Traces
    except ImportError as error:
        print(f"ERROR server unusable: {error}", file=sys.stderr)
        print("Run: uv sync --extra serve", file=sys.stderr)
        return 1
    if args.agent_provider:
        from regcite.providers import ProviderError

        try:
            agent = agent_factory(args)
        except ProviderError as error:
            print(f"ERROR provider unusable: {error}", file=sys.stderr)
            return 1
    else:
        agent = None
    try:
        selected = llm_provider()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    generator = None if isinstance(selected, NullProvider) else selected
    translator = None
    if args.translate_question:
        try:
            translator = Translator(required(generator), remember=False)
        except LLMProviderError as error:
            print(f"ERROR provider unusable: {error}", file=sys.stderr)
            return 1
    try:
        prices = observe.prices_from()
    except ValueError as error:
        print(f"ERROR prices unusable: {error}", file=sys.stderr)
        return 1
    try:
        guard = serve.guard_from()
    except ValueError as error:
        print(f"ERROR guard unusable: {error}", file=sys.stderr)
        return 1
    print("Loading the corpus and the index (the first time embeds every passage) ...", flush=True)
    try:
        if annexes_of(args):
            service = open_service(args.root, chosen=args.corpus, annexes=True)
        else:
            service = open_service(args.root, chosen=args.corpus)
    except IndexProblem as error:
        print(f"ERROR index unusable: {error}", file=sys.stderr)
        print(f"Run: {RELOAD}", file=sys.stderr)
        return 1
    traces = Traces(stream=sys.stdout, path=args.trace_file)
    options = serve.Options(
        log_questions=args.log_questions,
        agent=agent,
        generator=generator,
        translator=translator,
        traces=traces,
        metrics=observe.Metrics(prices=prices),
        rate_limit=guard.rate_limit(),
        api_key=guard.key,
    )
    print(
        f"Index loaded: profile {service.profile.name}, {len(service.chunks)} passages."
        f"{'' if retriever_name() == LOCAL else f' Retriever: {retriever_name()}.'}"
        f" Page: http://{args.host}:{args.port}"
    )
    print(
        "API: POST /ask, GET /healthz, GET /trace/{id}, GET /metrics."
        " One JSON trace per request below."
    )
    if generator is not None:
        print(f"Generated mode: on, model {generator.name}:{generator.model}.")
    if translator is not None:
        label = model_label(translator.model)
        print(f"Question translation: offered on each request that asks for it, model {label}.")
    if args.log_questions:
        print("WARNING --log-questions: the text of every question is written to the log.")
    limit = (
        f"at most {guard.limit} per client per {guard.window} s" if guard.limit else "no rate limit"
    )
    print(
        f"Model-calling requests: {limit};"
        f" API key {'required' if guard.key else 'not required'}. Extractive: open."
    )
    sys.stdout.flush()
    serve.run(service, args.host, args.port, options)
    return 0


def run_generated(
    args: argparse.Namespace,
    reranker: Callable[[], Reranker] | None,
    translation: Translation | None = None,
) -> int:
    """``ask --mode generated``. Raises what ``ask`` raises."""
    try:
        model = generator_for()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    acts = acts_of(args, args.corpus)
    answerer = Answerer(acts, hybrid_loader(args.corpus), reranker, args.corpus.naming)
    question = args.question if translation is None else translation.english
    try:
        made = GeneratedAnswerer(answerer, acts, model).generate(question)
    except LLMProviderError as error:
        print(f"ERROR provider failed: {error}", file=sys.stderr)
        return 1
    if translation is None:
        sys.stdout.write(made.to_json() if args.json else render_generation(made))
    elif args.json:
        shown = {"translation": translation.as_dict(), **json.loads(made.to_json())}
        sys.stdout.write(json.dumps(shown, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write("\n".join(translation.lines()) + "\n\n" + render_generation(made))
    return 0


def translated(args: argparse.Namespace) -> Translation | int:
    """``ask --translate-question``: the question's translation, or the exit code of a failure."""
    try:
        translate = translator_for(remember=False)
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    try:
        return translate(args.question)
    except LLMProviderError as error:
        print(f"ERROR provider failed: {error}", file=sys.stderr)
        return 1


def run_compare(args: argparse.Namespace) -> int:
    """``compare``: the plain RAG answer and the generated one, over one retrieval (A1)."""
    from regcite.compare import Comparer, render_compared

    try:
        model = generator_for()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    acts = {act.celex: act for act in acts_of(args, args.corpus)}
    retriever = Answerer(acts.values(), hybrid_loader(args.corpus), None, args.corpus.naming)
    compared = Comparer(retriever, acts, model, args.corpus.naming).compare(args.question)
    label = f"{model.name}:{model.model}" if model.model else model.name
    label += f", {date.today().isoformat()}, commit {current_commit(args.root)}"
    if args.json:
        shown = {
            "question": compared.question,
            "passages": compared.passages,
            "label": label,
            "plain": compared.plain.as_dict(),
            "regcite": compared.regcite.as_dict(),
        }
        sys.stdout.write(json.dumps(shown, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_compared(compared, label))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="regcite", description="Cited answers, or a refusal.")
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("ask", help="answer one question from the pinned corpus, offline")
    asking.add_argument("question")
    asking.add_argument("--json", action="store_true", help="print the full response as JSON")
    asking.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(asking)
    add_annexes(asking)
    asking.add_argument("--rerank", type=on_off, default=DEFAULT, metavar="on|off", help=RERANK)
    asking.add_argument("--mode", choices=ANSWER_MODES, default="extractive", help=GENERATE)
    asking.add_argument(TRANSLATE_FLAG, action="store_true", help=TRANSLATE)
    comparing = commands.add_parser(
        "compare", help="plain RAG beside generated mode: same passages, same model (A1)"
    )
    comparing.add_argument("question")
    comparing.add_argument("--json", action="store_true", help="print both answers as JSON")
    comparing.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(comparing)
    add_annexes(comparing)
    agent = commands.add_parser("agent", help="let a model choose quotes; each is verified")
    agent.add_argument("question")
    agent.add_argument("--provider", help="scripted (offline, with --script), openai or azure")
    agent.add_argument("--script", type=Path, help="replies of the scripted provider, as JSON")
    agent.add_argument("--json", action="store_true", help="print the full response as JSON")
    agent.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(agent)
    agent.add_argument("--mode", choices=MODES, default=DEFAULT_MODE, help="one loop or the graph")
    searching = commands.add_parser("search", help="list passages by hybrid search, offline")
    searching.add_argument("query")
    searching.add_argument("--limit", type=int, choices=range(1, 101), default=10, metavar="1-100")
    searching.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(searching)
    add_annexes(searching)
    evaluating = commands.add_parser("eval", help="run the golden set, report, gate; offline")
    evaluating.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(evaluating)
    add_annexes(evaluating)
    evaluating.add_argument("--golden", type=Path, help="default: corpus/golden-set.yaml")
    evaluating.add_argument(
        "--baseline",
        type=Path,
        help="default: corpus/eval-baseline.json (generated: corpus/eval-generated-baseline.json)",
    )
    evaluating.add_argument("--out", type=Path, help="default: out/eval (or out/eval-generated)")
    evaluating.add_argument(
        "--mode",
        choices=ANSWER_MODES,
        default="extractive",
        help=GENERATE + "; extractive is gated",
    )
    evaluating.add_argument(
        "--rerank", type=on_off, default=DEFAULT, metavar="on|off", help=RERANK + "; gated"
    )
    evaluating.add_argument(
        TRANSLATE_FLAG, action="store_true", help=TRANSLATE + "; extractive only, not gated"
    )
    gating = evaluating.add_mutually_exclusive_group()
    gating.add_argument("--no-gate", action="store_true", help="report only")
    gating.add_argument("--write-baseline", metavar="REASON", help="record this run instead")
    agent_eval = commands.add_parser("agent-eval", help="run the agent's scenarios, report, gate")
    add_agent_eval(agent_eval)
    serving = commands.add_parser("serve", help="the HTTP API and its page; loads the index first")
    serving.add_argument("--host", default="127.0.0.1", help="0.0.0.0 in a container")
    serving.add_argument(
        "--port", type=port_number, default=os.environ.get("PORT") or "8501", help="or $PORT"
    )
    serving.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    add_corpus(serving)
    add_annexes(serving)
    serving.add_argument(
        "--log-questions",
        action="store_true",
        help="write the text of each question into its trace; for local debugging only",
    )
    serving.add_argument("--trace-file", type=Path, help="also append each trace to this file")
    serving.add_argument(
        TRANSLATE_FLAG,
        action="store_true",
        default=os.environ.get(TRANSLATE_VARIABLE, "").strip() == "on",
        help="offer each request the option to " + TRANSLATE + f"; or {TRANSLATE_VARIABLE}=on",
    )
    serving.add_argument(
        "--agent-provider",
        choices=["scripted", "openai", "azure"],
        help="turn on mode 'agent' of POST /ask with this provider; off by default",
    )
    serving.add_argument("--agent-script", type=Path, help="replies of the scripted provider")
    args = parser.parse_args(argv)
    try:  # an unsupported provider is an error at start, whatever the command
        llm_provider_name()
    except LLMProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    try:  # so is an unsupported retriever; and no committed record is written from another one
        retriever = retriever_name()
    except RetrieverError as error:
        print(f"ERROR retriever unusable: {error}", file=sys.stderr)
        return 1
    if retriever != LOCAL and (
        getattr(args, "write_baseline", None) is not None or getattr(args, "write_docs", False)
    ):
        parser.error(
            f"the committed baselines and tables are of the {LOCAL} retriever; unset"
            f" {RETRIEVER_VARIABLE} to write one"
        )
    if args.command == "agent-eval" and (refused := check_agent_eval(args)):
        agent_eval.error(refused)
    # A profile without a golden set has no numbers; none are made up for it.
    if args.command == "eval" and (refused := args.corpus.unmeasured()):
        evaluating.error(refused)
    if args.command == "agent-eval" and (refused := args.corpus.unmeasured(agent=True)):
        agent_eval.error(refused)
    if isinstance(sys.stdout, io.TextIOWrapper):  # the same bytes on every platform
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        if args.command == "search":
            chunks = [chunk for act in acts_of(args, args.corpus) for chunk in act.chunks]
            hits = open_retriever(chunks, args.corpus).search(args.query, args.limit)
            sys.stdout.write(search_lines(hits))
            return 0
        if args.command == "eval":
            return run_evaluation(args)
        if args.command == "agent-eval":
            return run_agent_evaluation(args)
        if args.command == "agent":
            return run_agent_command(args)
        if args.command == "serve":
            return run_server(args)
        if args.command == "compare":
            return run_compare(args)
        reranker = open_reranker if args.rerank else None
        translation = None
        if args.translate_question:
            made = translated(args)
            if isinstance(made, int):
                return made
            translation = made
        if args.mode == "generated":
            return run_generated(args, reranker, translation)
        question = args.question if translation is None else translation.english
        if annexes_of(args):
            answer = ask(question, args.root, reranker, args.corpus, annexes=True)
        else:
            answer = ask(question, args.root, reranker, args.corpus)
    except RetrieverError as error:
        print(f"ERROR retriever unusable: {error}", file=sys.stderr)
        return 1
    except ModelError as error:
        print(f"ERROR model unusable: {error}", file=sys.stderr)
        print(f"Run: {RELOAD}", file=sys.stderr)
        return 1
    except (OSError, ValueError, CorpusError) as error:
        print(f"ERROR corpus unusable: {error}", file=sys.stderr)
        fetch = "uv run python scripts/fetch_corpus.py"
        if args.corpus.name != DEFAULT_PROFILE:
            fetch += f" --corpus {args.corpus.name}"
        print(f"Run: {fetch}", file=sys.stderr)
        return 1
    if translation is None:
        sys.stdout.write(answer.to_json() if args.json else render(answer))
    elif args.json:
        shown = {"translation": translation.as_dict(), **answer.as_dict()}
        sys.stdout.write(json.dumps(shown, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write("\n".join(translation.lines()) + "\n\n" + render(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
