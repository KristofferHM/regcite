"""Command line. Exit codes: 0 answered or refused, 1 corpus unusable, 2 bad usage."""

import argparse
import io
import sys
from pathlib import Path

from regcite.answer import ask, render
from regcite.corpus import CorpusError

# The checkout this editable install points at.
ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="regcite", description="Cited answers, or a refusal.")
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("ask", help="answer one question from the pinned corpus, offline")
    asking.add_argument("question")
    asking.add_argument("--json", action="store_true", help="print the full response as JSON")
    asking.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):  # the same bytes on every platform
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        answer = ask(args.question, args.root)
    except (OSError, ValueError, CorpusError) as error:
        print(f"ERROR corpus unusable: {error}", file=sys.stderr)
        print("Run: uv run python scripts/fetch_corpus.py", file=sys.stderr)
        return 1
    sys.stdout.write(answer.to_json() if args.json else render(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
