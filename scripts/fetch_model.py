"""Fetch a pinned model into the cache folder, or verify it offline.

(no flag)    the embedding model: download what is missing, write only what matches its digest
--reranker   the reranker instead (RC-05), the same way
--check      verify the files, no network
"""

import argparse
import sys
from pathlib import Path

from regcite.model import (
    FILES,
    MODEL_ID,
    MODEL_REPO,
    MODEL_REVISION,
    cache_dir,
    check_model,
    fetch_model,
    model_dir,
)
from regcite.rerank import RERANKER_FILES, RERANKER_ID, RERANKER_REVISION, reranker_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="verify the files, no network")
    parser.add_argument("--reranker", action="store_true", help="the reranker, not the embedder")
    parser.add_argument("--cache", type=Path, default=cache_dir(), help="cache folder")
    args = parser.parse_args(argv)
    if args.reranker:
        name, revision, files = RERANKER_ID, RERANKER_REVISION, RERANKER_FILES
        folder, source = reranker_dir(args.cache), f"{RERANKER_ID}/resolve/{RERANKER_REVISION}"
    else:
        name, revision, files = MODEL_ID, MODEL_REVISION, FILES
        folder, source = model_dir(args.cache), f"{MODEL_REPO}/resolve/{MODEL_REVISION}"
    try:
        problems = [] if args.check else fetch_model(folder, files=files, source=source)
        problems = problems or check_model(folder, files)
    except OSError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"ERROR {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"OK {name} {revision[:12]} {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
