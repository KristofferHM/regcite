"""The contract of a ``retriever.Retriever`` (RC-23): the same tests over every implementation.

- ``local``: ``HybridIndex``, the reference;
- ``azure-fake``: ``AzureSearchIndex`` against ``fake_search.FakeSearch``, filled by the script;
- ``azure-live``: ``AzureSearchIndex`` against the real service, marked ``live``; skipped unless the
  endpoint and the query key are set, so never in CI. Its index must have been built first.

Not in the contract: which passages rank first. The two analyzers differ, so the rankings do.
"""

import importlib.util
import os
from types import ModuleType

import pytest

from regcite.azure_search import (
    ENDPOINT_VARIABLE,
    QUERY_KEY_VARIABLE,
    AzureSearchIndex,
    SearchClient,
    SearchSettings,
)
from regcite.dense import DenseIndex
from regcite.hybrid import load_hybrid
from regcite.model import OnnxEmbedder, cache_dir, model_dir
from regcite.parse import Chunk, in_unit, same_label
from regcite.profiles import PROFILES
from regcite.retriever import RETRIEVER_VARIABLE, RETRIEVERS, Retriever, open_retriever
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT
from tests.fake_search import ADMIN, ENDPOINT, QUERY, FakeSearch

ETS = "32003L0087"
# Questions, a term, operators of Search's query syntax, and words the acts never use.
QUERIES = [
    "What must a monitoring plan contain?",
    "document of compliance",
    'ship\'s "monitoring" + (plan) | -voyage fuel* \\ penalty',
    "zebra giraffe",
]


def _script() -> ModuleType:
    path = ROOT / "scripts" / "azure_search_index.py"
    spec = importlib.util.spec_from_file_location("azure_search_index", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def chunks(acts: dict[str, ParsedAct]) -> list[Chunk]:
    return [c for act in acts.values() for c in act.chunks]


@pytest.fixture(
    scope="module",
    params=["local", "azure-fake", pytest.param("azure-live", marks=pytest.mark.live)],
)
def retriever(request: pytest.FixtureRequest, chunks: list[Chunk]) -> Retriever:
    if request.param == "local":
        return load_hybrid(chunks)
    if request.param == "azure-live":
        if not all(os.environ.get(n, "").strip() for n in (ENDPOINT_VARIABLE, QUERY_KEY_VARIABLE)):
            pytest.skip(f"needs {ENDPOINT_VARIABLE} and {QUERY_KEY_VARIABLE}")
        return open_retriever(
            chunks, PROFILES["maritime"], {**os.environ, RETRIEVER_VARIABLE: "azure-search"}
        )
    embedder = OnnxEmbedder(model_dir(cache_dir()))
    service = FakeSearch()
    dense = DenseIndex(chunks, embedder, PROFILES["maritime"].vectors(cache_dir()))
    _script().build(SearchClient(SearchSettings(ENDPOINT, ADMIN), service.send), "maritime", dense)
    reader = SearchClient(SearchSettings(ENDPOINT, QUERY), service.send)
    return AzureSearchIndex(chunks, embedder, reader, "maritime")


def test_it_says_which_retriever_model_and_passages_it_is(
    retriever: Retriever, chunks: list[Chunk]
) -> None:
    assert retriever.name in RETRIEVERS
    local = load_hybrid(chunks)
    assert (retriever.embedder, retriever.digest) == (local.embedder, local.digest)


@pytest.mark.parametrize("query", QUERIES)
def test_hits_are_ranked_and_equal_scores_keep_the_acts_order(
    retriever: Retriever, chunks: list[Chunk], query: str
) -> None:
    start = {c.chunk_id: c.start for c in chunks}
    hits = retriever.search(query, 1000)
    assert hits
    order = [(-h.score, h.celex, start[h.chunk_id]) for h in hits]
    assert order == sorted(order)
    assert len({h.chunk_id for h in hits}) == len(hits)


@pytest.mark.parametrize("query", [*QUERIES, "article 11"])
def test_the_same_question_gets_the_same_hits_in_the_same_order(
    retriever: Retriever, query: str
) -> None:
    first = retriever.search(query, 1000)
    assert all(retriever.search(query, 1000) == first for _ in range(3))


@pytest.mark.parametrize("query", ["What must a monitoring plan contain?", "article 11"])
def test_the_limit_is_honoured(retriever: Retriever, query: str) -> None:
    for limit in (1, 2, 5):
        assert len(retriever.search(query, limit)) == limit


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_one_is_rejected(retriever: Retriever, limit: int) -> None:
    with pytest.raises(ValueError, match="limit must be at least 1"):
        retriever.search("monitoring plan", limit)


@pytest.mark.parametrize("query", ["monitoring plan", "article 11"])
def test_acts_restricts_the_hits_to_those_acts(retriever: Retriever, query: str) -> None:
    assert {h.celex for h in retriever.search(query, 1000)} > {MRV}
    assert {h.celex for h in retriever.search(query, 1000, [MRV])} == {MRV}
    assert {h.celex for h in retriever.search(query, 1000, [MRV, ETS])} == {MRV, ETS}
    assert retriever.search(query, 10, []) == []
    assert retriever.search(query, 10, ["39999R9999"]) == []


@pytest.mark.parametrize(
    ("query", "unit"),
    [("article 11", "article 11"), ("Article 6 (3)", "article 6(3)"), ("art. 3gd", "article 3gd")],
)
def test_an_article_reference_finds_that_article_whole_and_nothing_else(
    retriever: Retriever, chunks: list[Chunk], query: str, unit: str
) -> None:
    inside = [c for c in chunks if in_unit(same_label(c.path), unit)]
    expected = [c.chunk_id for c in sorted(inside, key=lambda c: (c.celex, c.start))]
    assert expected
    assert [h.chunk_id for h in retriever.search(query, 1000)] == expected
    assert [h.chunk_id for h in retriever.search(query, 1)] == expected[:1]


@pytest.mark.parametrize("query", ["article 999", "Article 6(99)", "", "  "])
def test_a_missing_article_or_an_empty_query_finds_nothing(
    retriever: Retriever, query: str
) -> None:
    assert retriever.search(query) == []


@pytest.mark.parametrize("query", [*QUERIES, "article 11"])
def test_every_hit_is_a_passage_of_the_pinned_corpus(
    retriever: Retriever, chunks: list[Chunk], query: str
) -> None:
    pinned = {c.chunk_id: (c.celex, c.version, c.article, c.path) for c in chunks}
    for h in retriever.search(query, 1000):
        assert pinned.get(h.chunk_id) == (h.celex, h.version, h.article, h.path)
