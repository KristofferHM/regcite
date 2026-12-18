"""The retriever seam (RC-23, ADR 0012): what ranks passages, and which one was chosen.

``local``: the default. ``HybridIndex``, in memory, offline: the reference implementation.
``azure-search``: ``azure_search.AzureSearchIndex``, the same passages ranked by Azure AI Search.

Selection is by ``REGCITE_RETRIEVER``, read here and nowhere else. A value that is not supported is
an error, and so is a chosen retriever that cannot be opened or that fails: another one is never
used in its place.

A retriever proposes candidates and nothing more. Whatever it returns, a quote is verified against
the pinned text (``verify.verify``), which no retriever supplies.
"""

import os
from collections.abc import Collection, Iterable, Mapping
from typing import Protocol

from regcite.hybrid import HybridHit, load_hybrid
from regcite.parse import Chunk
from regcite.profiles import DEFAULT, PROFILES, Profile

RETRIEVER_VARIABLE = "REGCITE_RETRIEVER"
LOCAL = "local"
AZURE_SEARCH = "azure-search"
RETRIEVERS = (LOCAL, AZURE_SEARCH)


class RetrieverError(Exception):
    """The chosen retriever cannot be used, or failed. The message names the cause, holds no secret
    and no endpoint. Deliberately neither an OSError nor a ValueError: the answerer falls back to
    lexical search on those, and a chosen retriever must never be replaced silently."""


class Retriever(Protocol):
    """Ranks the passages of the pinned corpus. ``tests/test_retriever_contract.py`` says what every
    implementation must do."""

    name: str  # which retriever this is, for /healthz and the trace
    embedder: str  # which model made the vectors, for /healthz
    digest: str  # what the vectors are of, for /healthz

    def search(
        self, query: str, limit: int = 10, acts: Collection[str] | None = None
    ) -> list[HybridHit]: ...


def retriever_name(environment: Mapping[str, str] = os.environ) -> str:
    """The selected retriever's name, checked. Raises RetrieverError for any other value."""
    name = environment.get(RETRIEVER_VARIABLE, "").strip() or LOCAL
    if name not in RETRIEVERS:
        raise RetrieverError(
            f"{RETRIEVER_VARIABLE}={name!r} is not supported; use one of: {', '.join(RETRIEVERS)}"
        )
    return name


def open_retriever(
    chunks: Iterable[Chunk],
    profile: Profile | None = None,
    environment: Mapping[str, str] = os.environ,
) -> Retriever:
    """The retriever ``REGCITE_RETRIEVER`` selects, over these passages. Never another one."""
    chosen = profile or PROFILES[DEFAULT]
    if retriever_name(environment) == LOCAL:
        return load_hybrid(chunks, profile=chosen)
    # Imported here so that the default path does not load it.
    from regcite.azure_search import load_azure_search

    return load_azure_search(chunks, chosen, environment)
