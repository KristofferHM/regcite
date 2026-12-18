"""Build the Azure AI Search index of a profile (RC-23, ADR 0012): create or update it, upload every
passage with its local vector, and check that the service counts as many documents as there are
passages. Run it again whenever: the Free tier may delete an idle index.

    uv run python scripts/azure_search_index.py             # the maritime profile
    uv run python scripts/azure_search_index.py --dry-run   # the payload's size; asks nothing
    uv run python scripts/azure_search_index.py --probe     # do vector fields work on this tier?
    uv run python scripts/azure_search_index.py --prune     # and delete the profile's older indexes

Needs REGCITE_SEARCH_ENDPOINT and REGCITE_SEARCH_ADMIN_KEY in the environment. The admin key is read
here and nowhere else; it never belongs in the image or the Container App. Neither is ever printed.

The index is named by the digest of its passages and model, so a changed corpus makes a new index
beside the old one; --prune deletes the old ones once the new one is complete.
"""

import argparse
import os
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from regcite.answer import load_acts
from regcite.azure_search import (
    BUILD_TIMEOUT_SECONDS,
    QUERY_KEY_VARIABLE,
    AzureSearchError,
    SearchClient,
    batches,
    document_key,
    documents,
    index_definition,
    index_name,
    index_prefix,
    payload_size,
    search_settings,
)
from regcite.corpus import CorpusError
from regcite.dense import DenseIndex
from regcite.model import DIMENSION, ModelError, OnnxEmbedder, cache_dir, model_dir
from regcite.profiles import DEFAULT, PROFILES

ROOT = Path(__file__).resolve().parents[1]
ADMIN_KEY_VARIABLE = "REGCITE_SEARCH_ADMIN_KEY"
COUNT_ATTEMPTS = 30  # an upload is not counted at once
COUNT_WAIT_SECONDS = 2.0


def wait_for_count(
    client: SearchClient, index: str, expected: int, sleep: Callable[[float], None] = time.sleep
) -> None:
    """Returns once the service counts exactly ``expected`` documents; raises if it never does."""
    found = -1
    for attempt in range(COUNT_ATTEMPTS):
        if attempt:
            sleep(COUNT_WAIT_SECONDS)
        found = client.count(index)
        if found == expected:
            return
    raise AzureSearchError(f"the index holds {found} documents, not {expected}")


def build(
    client: SearchClient,
    profile: str,
    dense: DenseIndex,
    prune: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Create or update the profile's index and fill it. Returns its name. Safe to run again."""
    chunks, vectors = dense.rows()
    uploaded = documents(chunks, vectors)
    size = payload_size(uploaded)  # before any request: too much is never begun
    name = index_name(profile, dense.digest)
    print(f"{len(uploaded)} passages, payload {size / 1e6:.2f} MB, index {name}")
    client.put_index(index_definition(name, DIMENSION))
    for batch in batches(uploaded):
        client.upload(name, batch)
    wait_for_count(client, name, len(uploaded), sleep)
    print(f"Verified: the index counts {len(uploaded)} documents, one per passage.")
    for older in client.index_names():
        if older.startswith(index_prefix(profile)) and older != name:
            if prune:
                client.delete_index(older)
            print(f"Older index {older}: {'deleted' if prune else 'kept; --prune deletes it'}.")
    return name


def probe(
    client: SearchClient, reader: SearchClient, sleep: Callable[[float], None] = time.sleep
) -> None:
    """One document with a vector, and hybrid queries for it through ``reader``, in an index of
    its own that is deleted again whatever happens. Raises AzureSearchError if any step fails."""
    name = f"regcite-probe-{secrets.token_hex(4)}"
    vector = [1.0] + [0.0] * (DIMENSION - 1)
    key = document_key("probe")
    document = {"chunk_id": key, "celex": "probe", "version": "probe", "article": "1"}
    document |= {"path": "article 1", "text": "a monitoring plan"}
    client.put_index(index_definition(name, DIMENSION))
    try:
        client.upload(name, [{**document, "vector": vector}])
        wait_for_count(client, name, 1, sleep)
        # Words the text does not hold, so that only the vector can find it; then words it does.
        for words in ("zebra", "monitoring"):
            query = {"kind": "vector", "vector": vector, "fields": "vector", "k": 1}
            body = {"search": words, "vectorQueries": [query], "select": "chunk_id", "top": 1}
            found = reader.query(name, {**body, "filter": "celex eq 'probe'"})
            if [d.get("chunk_id") for d in found] != [key]:
                raise AzureSearchError(f"the query for {words!r} did not find the document")
            print(f"Hybrid query {words!r}: found, score {found[0].get('@search.score')}")
    finally:
        client.delete_index(name)
    print("Vector fields and hybrid queries work on this service. The probe index is deleted.")


def main(argv: list[str] | None = None, environment: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", choices=list(PROFILES), default=DEFAULT)
    parser.add_argument("--root", type=Path, default=ROOT, help="folder with corpus/ and data/")
    parser.add_argument("--prune", action="store_true", help="delete this profile's older indexes")
    one = parser.add_mutually_exclusive_group()
    one.add_argument("--dry-run", action="store_true", help="print the payload's size and stop")
    one.add_argument("--probe", action="store_true", help="test vector fields with one document")
    args = parser.parse_args(argv)
    try:
        client = None
        if not args.dry_run:  # first, so that a missing variable is named before any work
            settings = search_settings(environment, ADMIN_KEY_VARIABLE)
            client = SearchClient(settings, timeout=BUILD_TIMEOUT_SECONDS)
        if args.probe and client is not None:
            query_key = bool(environment.get(QUERY_KEY_VARIABLE, "").strip())
            reader = client
            if query_key:
                reader = SearchClient(search_settings(environment, QUERY_KEY_VARIABLE))
            print(f"Querying with the {'query' if query_key else 'admin'} key.")
            probe(client, reader)
            return 0
        chosen = PROFILES[args.corpus]
        chunks = [c for act in load_acts(args.root, chosen) for c in act.chunks]
        cache = cache_dir()
        dense = DenseIndex(chunks, OnnxEmbedder(model_dir(cache)), chosen.vectors(cache))
        if client is None:
            size = payload_size(documents(*dense.rows()))
            print(f"{len(chunks)} passages, payload {size / 1e6:.2f} MB; nothing was sent.")
            return 0
        build(client, chosen.name, dense, args.prune)
    except (AzureSearchError, CorpusError, ModelError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
