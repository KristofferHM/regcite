"""Command line. Exit codes: 0 answered, refused or searched, 1 corpus or model unusable,
2 bad usage."""

import argparse
import io
import sys
from pathlib import Path

from regcite.answer import ask, load_acts, render
from regcite.corpus import CorpusError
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="regcite", description="Cited answers, or a refusal.")
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("ask", help="answer one question from the pinned corpus, offline")
    asking.add_argument("question")
    asking.add_argument("--json", action="store_true", help="print the full response as JSON")
    asking.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    searching = commands.add_parser("search", help="list passages by hybrid search, offline")
    searching.add_argument("query")
    searching.add_argument("--limit", type=int, choices=range(1, 101), default=10, metavar="1-100")
    searching.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):  # the same bytes on every platform
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        if args.command == "search":
            chunks = [chunk for act in load_acts(args.root) for chunk in act.chunks]
            hits = load_hybrid(chunks).search(args.query, args.limit)
            sys.stdout.write(search_lines(hits))
            return 0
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
