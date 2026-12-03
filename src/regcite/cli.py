"""Command line. Exit codes: 0 answered, refused or searched, 1 corpus, model or provider unusable,
2 bad usage, 3 the evaluation gate failed."""

import argparse
import io
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from regcite.answer import Answerer, ask, load_acts, render
from regcite.corpus import CorpusError
from regcite.evaluate import baseline_of, evaluate, gate, report
from regcite.hybrid import HybridHit, load_hybrid
from regcite.model import ModelError

# The checkout this editable install points at.
ROOT = Path(__file__).resolve().parents[2]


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


def run_evaluation(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    acts = {act.celex: act for act in load_acts(args.root)}
    golden = args.golden or args.root / "corpus" / "golden-set.yaml"
    run = evaluate(golden, acts, Answerer(acts.values(), load_hybrid))
    text = report(run)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "result.json").write_bytes(run.to_json().encode("utf-8"))
    (args.out / "report.md").write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    print(f"\nWrote {args.out / 'result.json'} and report.md.", end=" ")
    print(f"Wall clock: {time.perf_counter() - started:.1f} s.")
    path = args.baseline or args.root / "corpus" / "eval-baseline.json"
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
    if args.no_gate:
        print("Gate: not run.")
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
    from regcite.providers import ProviderError, provider

    try:
        chosen = provider(args.provider, args.script)
        acts = load_acts(args.root)
        response = run_agent(args.question, Library(acts, load_hybrid), chosen, Answerer(acts))
    except ProviderError as error:
        print(f"ERROR provider unusable: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(response.to_json() if args.json else response.render())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="regcite", description="Cited answers, or a refusal.")
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("ask", help="answer one question from the pinned corpus, offline")
    asking.add_argument("question")
    asking.add_argument("--json", action="store_true", help="print the full response as JSON")
    asking.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    agent = commands.add_parser("agent", help="let a model choose quotes; each is verified")
    agent.add_argument("question")
    agent.add_argument("--provider", help="scripted (offline, with --script) or openai")
    agent.add_argument("--script", type=Path, help="replies of the scripted provider, as JSON")
    agent.add_argument("--json", action="store_true", help="print the full response as JSON")
    agent.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    searching = commands.add_parser("search", help="list passages by hybrid search, offline")
    searching.add_argument("query")
    searching.add_argument("--limit", type=int, choices=range(1, 101), default=10, metavar="1-100")
    searching.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    evaluating = commands.add_parser("eval", help="run the golden set, report, gate; offline")
    evaluating.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    evaluating.add_argument("--golden", type=Path, help="default: corpus/golden-set.yaml")
    evaluating.add_argument("--baseline", type=Path, help="default: corpus/eval-baseline.json")
    evaluating.add_argument("--out", type=Path, default=ROOT / "out" / "eval")
    gating = evaluating.add_mutually_exclusive_group()
    gating.add_argument("--no-gate", action="store_true", help="report only")
    gating.add_argument("--write-baseline", metavar="REASON", help="record this run instead")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):  # the same bytes on every platform
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        if args.command == "search":
            chunks = [chunk for act in load_acts(args.root) for chunk in act.chunks]
            hits = load_hybrid(chunks).search(args.query, args.limit)
            sys.stdout.write(search_lines(hits))
            return 0
        if args.command == "eval":
            return run_evaluation(args)
        if args.command == "agent":
            return run_agent_command(args)
        answer = ask(args.question, args.root)
    except ModelError as error:
        print(f"ERROR model unusable: {error}", file=sys.stderr)
        print("Run: uv run python scripts/fetch_model.py", file=sys.stderr)
        return 1
    except (OSError, ValueError, CorpusError) as error:
        print(f"ERROR corpus unusable: {error}", file=sys.stderr)
        print("Run: uv run python scripts/fetch_corpus.py", file=sys.stderr)
        return 1
    sys.stdout.write(answer.to_json() if args.json else render(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
