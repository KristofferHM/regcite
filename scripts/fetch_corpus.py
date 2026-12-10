"""Fetch a profile's pinned corpus into its folder under data/, or verify it offline.

(no flag)   download, normalise, write only what matches the manifest
--check     verify data/raw against the manifest, no network
--digest    download and print digests; writes nothing (for a reviewed re-pin by hand)
--xhtml     the source XHTML instead, into the profile's xhtml folder, for annex tables (RC-03);
            kept only if it normalises to the pinned text (with --check: verify it, no network)
--corpus    the profile: maritime (corpus/manifest.yaml -> data/raw, the default) or
            reach (corpus/reach.yaml -> data/reach/raw)
"""

import argparse
import sys
from pathlib import Path

from regcite.corpus import (
    CorpusError,
    check,
    check_xhtml,
    digest,
    fetch,
    fetch_text,
    fetch_xhtml,
    load_manifest,
)
from regcite.profiles import DEFAULT, PROFILES

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify data/raw, no network")
    mode.add_argument("--digest", action="store_true", help="print source digests, write nothing")
    parser.add_argument("--xhtml", action="store_true", help="the source XHTML, for annex tables")
    parser.add_argument("--corpus", choices=list(PROFILES), default=DEFAULT)
    parser.add_argument("--manifest", type=Path, help="default: the profile's manifest")
    parser.add_argument("--raw", type=Path, help="default: the profile's folder under data/")
    args = parser.parse_args(argv)
    chosen = PROFILES[args.corpus]
    args.manifest = args.manifest or ROOT / chosen.manifest
    args.raw = args.raw or ROOT / chosen.raw
    try:
        acts = load_manifest(args.manifest)
        if args.digest:
            for act in acts:
                print(f"{act.celex} {digest(fetch_text(act))}")
            return 0
        if args.xhtml:
            folder = ROOT / chosen.xhtml
            problems = [] if args.check else fetch_xhtml(acts, folder)
            problems = problems or check_xhtml(acts, folder)
        else:
            problems = [] if args.check else fetch(acts, args.raw)
            # A fetch is believed only once every pinned act is really on disk.
            problems = problems or check(acts, args.raw)
    except (OSError, CorpusError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"ERROR {problem}", file=sys.stderr)
    if problems:
        return 1
    for act in acts:
        print(f"OK {act.celex} {act.version} {act.sha256[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
