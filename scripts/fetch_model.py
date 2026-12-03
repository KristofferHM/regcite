"""Fetch the pinned embedding model into the cache folder, or verify it offline.

(no flag)   download what is missing, write only what matches its digest
--check     verify the files, no network
"""

import argparse
import sys
from pathlib import Path

from regcite.model import MODEL_ID, MODEL_REVISION, cache_dir, check_model, fetch_model, model_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="verify the files, no network")
    parser.add_argument("--cache", type=Path, default=cache_dir(), help="cache folder")
    args = parser.parse_args(argv)
    folder = model_dir(args.cache)
    try:
        problems = [] if args.check else fetch_model(folder)
        problems = problems or check_model(folder)
    except OSError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"ERROR {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"OK {MODEL_ID} {MODEL_REVISION[:12]} {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
