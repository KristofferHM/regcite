"""What is particular to the Azure AI Search adapter (RC-23): that it only proposes, that its keys
stay secret, that its failures are never papered over, and that its limits hold. No network: the
service is ``fake_search.FakeSearch``."""

import http.client
import json
import re
import threading
import traceback
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from regcite import azure_search, cli
from regcite.answer import Answer, Answerer
from regcite.azure_search import (
    ENDPOINT_VARIABLE,
    MAX_PAYLOAD_BYTES,
    QUERY_KEY_VARIABLE,
    AzureSearchError,
    AzureSearchIndex,
    SearchClient,
    SearchSettings,
    batches,
    document_key,
    documents,
    escape,
    index_definition,
    payload_size,
    search_settings,
)
from regcite.dense import DenseIndex
from regcite.evaluate import evaluate, unverified_quotes
from regcite.library import Library
from regcite.llm_providers import Reply
from regcite.model import OnnxEmbedder, cache_dir, model_dir
from regcite.page import open_service
from regcite.parse import Chunk
from regcite.profiles import PROFILES
from regcite.retriever import RETRIEVER_VARIABLE, RetrieverError, retriever_name
from regcite.serve import web_app
from regcite.verify import Citation, ParsedAct, Rejected, verify
from tests.conftest import MRV, ROOT
from tests.fake_search import ADMIN, ENDPOINT, QUERY, FakeSearch
from tests.test_retriever_contract import _script

# Settled by topic, so that the retriever is asked; "monitoring plan" alone is a definition.
BY_TOPIC = "When must a company submit its emissions report?"
SECRET = "a-value-nobody-may-see"  # noqa: S105 - a marker the tests look for, not a key
script = _script()


@pytest.fixture(scope="module")
def chunks(acts: dict[str, ParsedAct]) -> list[Chunk]:
    return [c for act in acts.values() for c in act.chunks]


@pytest.fixture(scope="module")
def embedder() -> OnnxEmbedder:
    return OnnxEmbedder(model_dir(cache_dir()))


@pytest.fixture(scope="module")
def dense(chunks: list[Chunk], embedder: OnnxEmbedder) -> DenseIndex:
    return DenseIndex(chunks, embedder, PROFILES["maritime"].vectors(cache_dir()))


@pytest.fixture
def service(dense: DenseIndex) -> FakeSearch:
    fake = FakeSearch()
    script.build(client(fake, ADMIN), "maritime", dense)
    fake.requests.clear()
    return fake


def client(fake: FakeSearch, key: str = QUERY) -> SearchClient:
    return SearchClient(SearchSettings(ENDPOINT, key), fake.send, sleep=lambda _: None)


@pytest.fixture
def index(service: FakeSearch, chunks: list[Chunk], embedder: OnnxEmbedder) -> AzureSearchIndex:
    return AzureSearchIndex(chunks, embedder, client(service), "maritime")


# Search proposes; the pinned text is the evidence.


def assert_pinned(answer: Answer, acts: Mapping[str, ParsedAct]) -> None:
    assert answer.claims
    for c in answer.claims:
        assert acts[c.celex].text[c.start : c.end] == c.quote


def test_quotes_are_the_pinned_text_whatever_search_holds(
    acts: dict[str, ParsedAct], service: FakeSearch, index: AzureSearchIndex
) -> None:
    service.rewrite(" shall ", " might ")
    answer = Answerer(acts.values(), lambda _: index).ask(BY_TOPIC)
    assert answer.retrieval == "hybrid"
    assert any(" shall " in c.quote for c in answer.claims)
    assert_pinned(answer, acts)
    # The same check fails, as it must, on an answerer whose verifier reads the text Search holds.
    altered = {
        n: ParsedAct.from_text(a.text.replace(" shall ", " might "), n, a.version)
        for n, a in acts.items()
    }
    misled = Answerer(altered.values(), lambda _: index).ask(BY_TOPIC)
    with pytest.raises(AssertionError):
        assert_pinned(misled, acts)
    quote = misled.claims[0]
    cited = Citation(quote.celex, quote.version, quote.path, quote.quote)
    assert isinstance(verify(cited, acts), Rejected)


def test_search_is_never_asked_for_its_text_and_could_not_give_it(
    service: FakeSearch, index: AzureSearchIndex
) -> None:
    index.search(BY_TOPIC)
    index.search("article 11")
    assert [body["select"] for _, _, body in service.requests] == ["chunk_id", "chunk_id"]
    fields = index_definition("x", 384)["fields"]
    assert [f["name"] for f in fields if f["retrievable"]] == ["chunk_id"]


def test_every_quote_of_the_golden_set_verifies_on_search_candidates(
    acts: dict[str, ParsedAct], index: AzureSearchIndex
) -> None:
    """An invariant, not a score: what the fake ranks says nothing of the real service."""
    run = evaluate(
        ROOT / "corpus" / "golden-set.yaml", acts, Answerer(acts.values(), lambda _: index)
    )
    assert sum(r.displayed for r in run.items) > 0
    assert unverified_quotes(run) == []


def test_a_document_that_names_no_pinned_passage_is_an_error_not_a_hit(
    service: FakeSearch, index: AzureSearchIndex
) -> None:
    held = service.indexes[index.index].documents
    key = document_key("32099R0001/original/article 1@0")
    held[key] = {**next(iter(held.values())), "chunk_id": key, "text": "zebra zebra zebra"}
    with pytest.raises(AzureSearchError, match="not in the pinned corpus"):
        index.search("zebra", 1000)


# The request.


def test_one_hybrid_request_with_search_s_own_fusion_and_no_semantic_ranker(
    service: FakeSearch, index: AzureSearchIndex
) -> None:
    index.search("emissions report", 7, [MRV])
    ((method, path, body),) = service.requests
    assert (method, path) == ("POST", f"/indexes/{index.index}/docs/search")
    assert body.pop("vectorQueries")[0].keys() == {"kind", "vector", "fields", "k"}
    assert body == {
        "search": "emissions report",
        "queryType": "simple",
        "searchMode": "any",
        "searchFields": "text",
        "select": "chunk_id",
        "top": 7,
        "filter": f"search.in(celex, '{MRV}', '|')",
    }


def test_the_score_is_search_s_and_no_rank_is_made_up(index: AzureSearchIndex) -> None:
    first = index.search("emissions report", 1)[0]
    assert 0 < first.score <= 2 / 61 + 1e-9
    assert (first.lexical_rank, first.dense_rank) == (None, None)


@pytest.mark.parametrize(
    ("query", "sent"),
    [
        ("plan (MRV)", "plan \\(MRV\\)"),
        ('a "b" + c | d', 'a \\"b\\" \\+ c \\| d'),
        ("ro-ro -cargo - fuel*", "ro-ro \\-cargo \\- fuel\\*"),
        ("the ship's C:\\x", "the ship\\'s C:\\\\x"),
    ],
)
def test_a_question_is_words_never_operators(query: str, sent: str) -> None:
    assert escape(query) == sent


def test_document_keys_hold_only_what_the_service_allows(chunks: list[Chunk]) -> None:
    keys = {document_key(c.chunk_id) for c in chunks}
    assert len(keys) == len(chunks)
    assert all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-=]{0,1023}", k) for k in keys)


# Failures: named, loud, without a secret, and never another retriever in its place.


def failures() -> dict[str, Reply | Exception]:
    said = json.dumps({"error": {"code": "SomeCode", "message": f"the key {SECRET}"}}).encode()
    return {
        "unauthorised": Reply(401, {}, said),
        "forbidden": Reply(403, {}, said),
        "missing": Reply(404, {}, said),
        "broken": Reply(500, {}, f"not json {SECRET}".encode()),
        "busy": Reply(503, {"Retry-After": "0"}, said),
        "redirect": Reply(302, {"Location": f"https://elsewhere.invalid/{SECRET}"}, b""),
        "nonsense": Reply(200, {}, f'"{SECRET}"'.encode()),
        "code": Reply(400, {}, json.dumps({"error": {"code": SECRET}}).encode()),
        "unreachable": OSError(SECRET),
        "cut off": http.client.BadStatusLine(SECRET),
        "unsendable": ValueError(f"Invalid header value {SECRET}"),
    }


@pytest.mark.parametrize("name", list(failures()))
def test_no_failure_shows_the_key_or_the_endpoint(
    name: str, chunks: list[Chunk], embedder: OnnxEmbedder
) -> None:
    fake = FakeSearch()
    fake.down = failures()[name]
    reader = SearchClient(
        SearchSettings(f"https://{SECRET}.invalid", SECRET), fake.send, lambda _: None
    )
    index = AzureSearchIndex(chunks, embedder, reader, "maritime")
    with pytest.raises(AzureSearchError) as caught:
        index.search("monitoring plan")
    shown = "".join(traceback.format_exception(caught.value)) + repr(caught.value)
    shown += repr(reader) + repr(SearchSettings(SECRET, SECRET)) + str(vars(caught.value))
    assert SECRET not in shown
    assert str(caught.value).startswith("azure-search: ")


@pytest.mark.parametrize("command", [["ask", BY_TOPIC], ["search", "monitoring"], ["serve"]])
def test_the_command_fails_by_name_and_prints_no_key_from_the_environment(
    command: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for variable in (QUERY_KEY_VARIABLE, script.ADMIN_KEY_VARIABLE):
        monkeypatch.setenv(variable, SECRET)
    monkeypatch.setenv(ENDPOINT_VARIABLE, f"https://{SECRET}.invalid")
    monkeypatch.setenv(RETRIEVER_VARIABLE, "azure-search")

    def refuse(*_args: object) -> Reply:
        return Reply(403, {}, f"bad key {SECRET}".encode())

    monkeypatch.setattr(azure_search, "_send", refuse)
    assert cli.main(command) == 1
    shown = capsys.readouterr()
    assert "ERROR retriever unusable: azure-search: the query failed: HTTP 403" in shown.err
    assert "Status: answered" not in shown.out
    assert SECRET not in shown.out + shown.err


def test_a_key_that_cannot_be_a_header_is_not_quoted_back() -> None:
    """http.client refuses it with the key in its message, before anything is sent."""
    reader = SearchClient(SearchSettings("https://search.invalid", f"{SECRET}\nx"))
    with pytest.raises(AzureSearchError, match="check the variables") as caught:
        reader.count("x")
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_a_redirect_is_not_followed_so_the_key_goes_nowhere_else() -> None:
    seen: list[str] = []

    class Redirecting(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            return

    with HTTPServer(("127.0.0.1", 0), Redirecting) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/first"
        reply = azure_search._send("GET", url, None, {"api-key": "x"}, 5.0)
        server.shutdown()
    assert reply.status == 302
    assert seen == ["/first"]


def test_a_busy_service_is_asked_again_a_refusal_is_not(
    service: FakeSearch, index: AzureSearchIndex
) -> None:
    for status, times in ((503, 3), (429, 3), (403, 1)):
        service.requests.clear()
        service.down = Reply(status, {}, b"")
        with pytest.raises(AzureSearchError, match=f"HTTP {status}") as caught:
            index.search("monitoring plan")
        assert caught.value.status == status
        assert len(service.requests) == times


def test_the_wait_the_service_asks_for_is_capped() -> None:
    fake, slept = FakeSearch(), list[float]()
    fake.down = Reply(503, {"Retry-After": "3600"}, b"")
    with pytest.raises(AzureSearchError):
        SearchClient(SearchSettings(ENDPOINT, QUERY), fake.send, slept.append).count("x")
    assert slept == [5.0, 5.0]


def test_the_answerer_and_the_library_never_fall_back_to_lexical_search(
    acts: dict[str, ParsedAct], service: FakeSearch, index: AzureSearchIndex
) -> None:
    def unusable(_: list[Chunk]) -> AzureSearchIndex:
        raise AzureSearchError("not configured")

    answerer, library = Answerer(acts.values(), unusable), Library(acts.values(), unusable)
    for _ in range(2):  # nor the second time, when opening it has already failed once
        with pytest.raises(RetrieverError):
            answerer.ask(BY_TOPIC)
        with pytest.raises(RetrieverError):
            library.search("monitoring plan")
    service.down = OSError("gone")
    with pytest.raises(RetrieverError):
        Answerer(acts.values(), lambda _: index).ask(BY_TOPIC)
    with pytest.raises(RetrieverError):
        Library(acts.values(), lambda _: index).search("monitoring plan")


def test_a_missing_embedding_model_is_an_error_not_lexical_search(
    chunks: list[Chunk], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REGCITE_CACHE", str(tmp_path))
    environment = {ENDPOINT_VARIABLE: ENDPOINT, QUERY_KEY_VARIABLE: QUERY}
    with pytest.raises(RetrieverError, match="embedding model"):
        azure_search.load_azure_search(chunks, PROFILES["maritime"], environment)


# The server says which retriever served.


@pytest.fixture
def web(index: AzureSearchIndex) -> Iterator[TestClient]:
    with TestClient(web_app(open_service(ROOT, lambda _: index))) as made:
        yield made


def test_healthz_and_the_trace_name_the_retriever(web: TestClient) -> None:
    assert web.get("/healthz").json()["index"]["retriever"] == "azure-search"
    by_topic = web.post("/ask", json={"question": BY_TOPIC}).json()["trace"]
    assert (by_topic["retrieval"], by_topic["retriever"]) == ("hybrid", "azure-search")
    # A lookup never reaches the service, and the trace does not pretend it did.
    looked_up = web.post("/ask", json={"question": "What does MRV Article 1 say?"}).json()["trace"]
    assert (looked_up["retrieval"], looked_up["retriever"]) == ("lexical", "local")


def test_a_request_fails_when_search_does(web: TestClient, service: FakeSearch) -> None:
    service.down = Reply(500, {}, b"")
    reply = web.post("/ask", json={"question": BY_TOPIC})
    assert reply.status_code == 502
    assert reply.json()["detail"] == (
        "The retriever failed: azure-search: the query failed: HTTP 500"
    )
    assert web.post("/", data={"question": BY_TOPIC}).status_code == 502


# Selection and settings.


def test_the_default_is_local_and_another_value_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert [retriever_name(e) for e in ({}, {RETRIEVER_VARIABLE: " "})] == ["local", "local"]
    monkeypatch.setenv(RETRIEVER_VARIABLE, "elastic")
    assert cli.main(["ask", "What is a port of call?"]) == 1
    assert "use one of: local, azure-search" in capsys.readouterr().err


def test_no_baseline_is_written_from_another_retriever(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RETRIEVER_VARIABLE, "azure-search")
    for command in ("eval", "agent-eval"):
        with pytest.raises(SystemExit) as refused:
            cli.main([command, "--write-baseline", "no"])
        assert refused.value.code == 2


def test_the_evaluation_names_the_retriever_and_is_not_gated_on_the_local_baseline(
    index: AzureSearchIndex,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(RETRIEVER_VARIABLE, "azure-search")
    monkeypatch.setattr(cli, "open_retriever", lambda *_: index)
    assert cli.main(["eval", "--out", str(tmp_path)]) == 0
    assert "Retrieval: hybrid by azure-search." in (tmp_path / "report.md").read_text("utf-8")
    assert json.loads((tmp_path / "result.json").read_bytes())["inputs"]["retriever"] == (
        "azure-search"
    )
    assert "Gate: not run on azure-search" in capsys.readouterr().out


def test_unset_variables_are_named_and_the_app_never_reads_the_admin_key() -> None:
    read: list[str] = []

    class Watched(dict[str, str]):
        def get(self, key: str, default: str | None = None) -> str | None:  # type: ignore[override]
            read.append(key)
            return super().get(key, default)

    with pytest.raises(AzureSearchError) as caught:
        azure_search.load_azure_search([], PROFILES["maritime"], Watched())
    assert ENDPOINT_VARIABLE in str(caught.value)
    assert QUERY_KEY_VARIABLE in str(caught.value)
    assert script.ADMIN_KEY_VARIABLE not in read


def test_the_admin_key_is_named_in_no_part_of_the_app_or_its_deployment() -> None:
    shipped = [ROOT / "Dockerfile", *(ROOT / "deploy").rglob("*"), *(ROOT / ".github").rglob("*")]
    shipped += (ROOT / "src").rglob("*.py")
    assert [
        p for p in shipped if p.is_file() and script.ADMIN_KEY_VARIABLE.encode() in p.read_bytes()
    ] == []


@pytest.mark.parametrize(
    "endpoint",
    [
        f"http://{SECRET}.invalid",
        f"https://{SECRET}.invalid/indexes",
        f"https://u:{SECRET}@x.invalid",
        f"https://x.invalid?k={SECRET}",
        SECRET,
        f"https://[{SECRET}",
    ],
)
def test_an_endpoint_that_could_leak_the_key_is_refused_unquoted(endpoint: str) -> None:
    given = {ENDPOINT_VARIABLE: endpoint, QUERY_KEY_VARIABLE: "k"}
    with pytest.raises(AzureSearchError, match="must be an https URL") as caught:
        search_settings(given, QUERY_KEY_VARIABLE)
    assert SECRET not in "".join(traceback.format_exception(caught.value))


# Building the index.


def test_the_build_uploads_every_passage_and_can_be_run_again(
    dense: DenseIndex, chunks: list[Chunk], capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeSearch()
    admin = client(fake, ADMIN)
    name = script.build(admin, "maritime", dense)
    assert script.build(admin, "maritime", dense) == name
    assert admin.count(name) == len(chunks) == 1132
    uploads = [b["value"] for m, p, b in fake.requests if p.endswith("/docs/index")]
    assert all(len(u) <= 1000 for u in uploads)
    assert "payload 6.4" in capsys.readouterr().out
    # The free tier deletes idle indexes: the same command brings it back.
    admin.delete_index(name)
    script.build(admin, "maritime", dense)
    assert admin.count(name) == len(chunks)


def test_only_this_profile_s_older_indexes_are_pruned_and_only_when_asked(
    dense: DenseIndex,
) -> None:
    fake = FakeSearch()
    admin = client(fake, ADMIN)
    others = ["regcite-maritime-old", "regcite-maritimes-x", "someone-elses"]
    for other in others:
        admin.put_index(index_definition(other, 384))
    name = script.build(admin, "maritime", dense)
    assert admin.index_names() == sorted([*others, name])
    script.build(admin, "maritime", dense, prune=True)
    assert admin.index_names() == sorted([*others[1:], name])


def test_above_40_mb_nothing_is_sent(chunks: list[Chunk], monkeypatch: pytest.MonkeyPatch) -> None:
    assert MAX_PAYLOAD_BYTES == 40_000_000

    class Huge:
        digest = "0" * 64

        def rows(self) -> tuple[list[Chunk], np.ndarray[tuple[int, int], np.dtype[np.float32]]]:
            many = chunks * 8
            return many, np.full((len(many), 384), 1 / 3, dtype=np.float32)

    fake = FakeSearch()
    with pytest.raises(AzureSearchError, match=r"above the limit of 40 MB; nothing was uploaded"):
        script.build(client(fake, ADMIN), "maritime", Huge())
    assert fake.requests == []


def test_batches_keep_within_the_service_s_number_and_size() -> None:
    small = [{"n": i} for i in range(2500)]
    assert [len(b) for b in batches(small)] == [1000, 1000, 500]
    large = [{"t": "x" * 6_000_000} for _ in range(5)]
    assert [len(b) for b in batches(large)] == [2, 2, 1]
    assert payload_size(large) > sum(len(json.dumps(d)) for d in large)


def test_a_document_the_service_refuses_fails_the_build(
    chunks: list[Chunk], dense: DenseIndex
) -> None:
    fake = FakeSearch()
    admin = client(fake, ADMIN)
    admin.put_index(index_definition("x", 384))
    rows, vectors = dense.rows()
    made = documents(rows[:3], vectors[:3])
    made[1]["chunk_id"] = "article 1(2)"
    with pytest.raises(AzureSearchError, match="1 of 3 documents were not taken"):
        admin.upload("x", made)


def test_a_count_that_never_matches_fails_the_build(dense: DenseIndex) -> None:
    fake = FakeSearch()
    admin = client(fake, ADMIN)
    admin.put_index(index_definition("x", 384))
    with pytest.raises(AzureSearchError, match="holds 0 documents, not 5"):
        script.wait_for_count(admin, "x", 5, lambda _: None)


def test_the_query_key_cannot_build_and_the_probe_leaves_nothing(dense: DenseIndex) -> None:
    fake = FakeSearch()
    with pytest.raises(AzureSearchError, match=r"HTTP 403 \(Forbidden\)"):
        script.build(client(fake, QUERY), "maritime", dense)
    script.probe(client(fake, ADMIN), client(fake, QUERY))
    assert fake.indexes == {}
    with pytest.raises(AzureSearchError):  # the query fails; the index is deleted all the same
        script.probe(client(fake, ADMIN), client(fake, "wrong"))
    assert fake.indexes == {}


def test_uploaded_vectors_are_the_local_ones_exactly(dense: DenseIndex) -> None:
    rows, vectors = dense.rows()
    sent = json.loads(json.dumps(documents(rows[:20], vectors[:20])))
    back = np.array([d["vector"] for d in sent], dtype=np.float32)
    assert np.array_equal(back, vectors[:20])
