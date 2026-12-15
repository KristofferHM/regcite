"""Fetch a pinned model into the cache folder, or verify it offline.

(no flag)    the embedding model: download what is missing, write only what matches its digest
--reranker   the reranker instead (RC-05), the same way
--entailment the larger cross-encoder E10c measured as the auditor, the same way
--multilingual the multilingual embedding model of A2 (docs/SWEDISH.md), the same way
--multilingual-large  the larger one A2 measured and does not ship (1.1 GB), the same way
--check      verify the files, no network
"""

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path

from regcite.entailment import (
    ENTAILMENT_FILES,
    ENTAILMENT_ID,
    ENTAILMENT_REVISION,
    entailment_dir,
)
from regcite.model import (
    FILES,
    MODEL_ID,
    MODEL_REPO,
    MODEL_REVISION,
    MULTILINGUAL,
    MULTILINGUAL_LARGE,
    cache_dir,
    check_model,
    fetch_model,
    model_dir,
)
from regcite.rerank import RERANKER_FILES, RERANKER_ID, RERANKER_REVISION, reranker_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="verify the files, no network")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--reranker", action="store_true", help="the reranker, not the embedder")
    which.add_argument("--entailment", action="store_true", help="the E10c cross-encoder")
    which.add_argument("--multilingual", action="store_true", help="the A2 multilingual embedder")
    which.add_argument("--multilingual-large", action="store_true", help="A2's measured-only one")
    parser.add_argument("--cache", type=Path, default=cache_dir(), help="cache folder")
    args = parser.parse_args(argv)
    files: Mapping[str, str]
    if args.entailment:
        name, revision, files = ENTAILMENT_ID, ENTAILMENT_REVISION, ENTAILMENT_FILES
        folder = entailment_dir(args.cache)
        source = f"{ENTAILMENT_ID}/resolve/{ENTAILMENT_REVISION}"
    elif args.multilingual or args.multilingual_large:
        model = MULTILINGUAL if args.multilingual else MULTILINGUAL_LARGE
        name, revision, files = model.model_id, model.revision, model.files
        folder = model_dir(args.cache, model)
        source = f"{model.repo}/resolve/{model.revision}"
    elif args.reranker:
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
