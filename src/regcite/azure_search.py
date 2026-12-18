"""Passages ranked by Azure AI Search, over its REST API (RC-23, ADR 0012).

Search is a candidate generator. It is asked for document keys and scores only: the index marks its
copy of the text as not retrievable, the query selects the key alone, and every field of a hit comes
from the pinned passage the key names. A key that names none is an error, not a hit.

One request per query: full text and vector, fused by Search's own RRF. The vectors are the local
ones (bge-small, made here, for passages and for queries); no Azure embedding and no semantic
ranker. An article reference ("article 11") is an address, as it is locally: it is looked up by a
filter on the path, and a missing article gives nothing.

Fixed before anything was measured, and not tuned to the local numbers: Search's default analyzer
and BM25, ``searchMode`` any, the HNSW defaults, and ``NEIGHBOURS`` vector candidates.

Two keys. The query path here reads ``REGCITE_SEARCH_ENDPOINT`` and ``REGCITE_SEARCH_QUERY_KEY``.
The admin key is read only by ``scripts/azure_search_index.py``, which builds the index; the app
never needs it. A failure is reported by its kind, HTTP status and error code, never by the
service's message, the endpoint or an exception's text, any of which could hold a key or the host.

The index is named by what it holds (``index_name``): the digest of the model and of every passage.
An app whose corpus or model has changed asks for an index that is not there, and fails, instead of
searching a stale one.
"""

import base64
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import Any
from urllib.parse import urlsplit

from regcite.dense import index_digest, passage_text
from regcite.hybrid import DEPTH, HybridHit
from regcite.llm_providers import Reply, retry_after
from regcite.model import Embedder, ModelError, OnnxEmbedder, Vectors, cache_dir, model_dir
from regcite.parse import Chunk, in_unit, same_label
from regcite.profiles import Profile
from regcite.retriever import AZURE_SEARCH, RetrieverError
from regcite.search import reference_unit

ENDPOINT_VARIABLE = "REGCITE_SEARCH_ENDPOINT"
QUERY_KEY_VARIABLE = "REGCITE_SEARCH_QUERY_KEY"
API_VERSION = "2025-09-01"
# How many nearest passages the vector side gives to the fusion: as deep as the local ranking is
# read. The same for every ``limit``.
NEIGHBOURS = DEPTH
MAX_TOP = 1000  # the most documents one page of results holds
MAX_BATCH = 1000  # the most documents one upload may hold
MAX_BATCH_BYTES = 15_000_000  # the service's limit is 16 MB a request
MAX_PAYLOAD_BYTES = 40_000_000  # the Free tier holds 50 MB; stop well short of it
ATTEMPTS = 3
BACKOFF_SECONDS = 0.5  # doubled per attempt
MAX_WAIT_SECONDS = 5.0
QUERY_TIMEOUT_SECONDS = 10.0
BUILD_TIMEOUT_SECONDS = 120.0
VECTOR_PROFILE, ALGORITHM = "hnsw-cosine", "hnsw"

# In the simple query syntax these are operators wherever they stand; "-" only at the start of a
# word and "*" only at its end. Escaped, so that a question is words and never a query language.
_OPERATOR = re.compile(r"""[+|"()'\\]|(?<!\S)-|\*(?!\S)""")
# An error code of the service, such as "InvalidRequestParameter"; too short to be a key.
_CODE = re.compile(r"[A-Za-z]{1,40}")

Send = Callable[[str, str, bytes | None, Mapping[str, str], float], Reply]


class AzureSearchError(RetrieverError):
    """Azure AI Search cannot be used, or a request failed. ``status``: the HTTP status, if any."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(f"azure-search: {message}")
        self.status = status


@dataclass(frozen=True)
class SearchSettings:
    """Where the service is and one key to it. ``repr`` shows neither."""

    endpoint: str = field(repr=False)
    key: str = field(repr=False)


def search_settings(environment: Mapping[str, str], key_variable: str) -> SearchSettings:
    """Raises AzureSearchError naming every variable that is not set, and never a value."""
    unset = [n for n in (ENDPOINT_VARIABLE, key_variable) if not environment.get(n, "").strip()]
    if unset:
        raise AzureSearchError(f"these variables must be set: {', '.join(unset)}")
    endpoint = environment[ENDPOINT_VARIABLE].strip().rstrip("/")
    problem = AzureSearchError(
        f"{ENDPOINT_VARIABLE} must be an https URL with nothing after the host,"
        " such as https://<service>.search.windows.net"
    )
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname
    except ValueError:
        raise problem from None
    if endpoint != f"https://{parts.netloc}" or not host or "@" in parts.netloc:
        raise problem
    return SearchSettings(endpoint, environment[key_variable].strip())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib repeats every header, the key among them, to wherever a redirect points."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _send(
    method: str, url: str, body: bytes | None, headers: Mapping[str, str], timeout: float
) -> Reply:
    # S310 audited: search_settings admits only an https URL, and redirects are not followed.
    request = urllib.request.Request(  # noqa: S310
        url, data=body, headers=dict(headers), method=method
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return Reply(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as error:
        return Reply(error.code, dict(error.headers or {}), error.read())


def _code(body: bytes) -> str:
    """The service's own short error code, if it gave one; never its message."""
    try:
        code = json.loads(body)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f" ({code})" if isinstance(code, str) and _CODE.fullmatch(code) else ""


class SearchClient:
    """The few requests RegCite makes of one Search service, with one key."""

    def __init__(
        self,
        settings: SearchSettings,
        send: Send | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = QUERY_TIMEOUT_SECONDS,
    ) -> None:
        self._settings = settings
        self._send = send or _send
        self._sleep = sleep
        self._timeout = timeout

    def __repr__(self) -> str:
        return "SearchClient()"

    def _request(
        self, what: str, method: str, path: str, body: Mapping[str, Any] | None = None
    ) -> Reply:
        """The service's reply. 429, 503 and no reply at all are tried ``ATTEMPTS`` times; any other
        failure, and the last of those, raises AzureSearchError."""
        url = f"{self._settings.endpoint}{path}?api-version={API_VERSION}"
        headers = {"api-key": self._settings.key, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        status: int | None = None
        why = ""
        for attempt in range(1, ATTEMPTS + 1):
            told = None
            try:
                reply = self._send(method, url, data, headers, self._timeout)
            except (OSError, HTTPException) as error:  # URLError and timeouts are OSErrors
                status, why = None, f"no reply ({type(error).__name__})"
            except ValueError as error:  # a key or URL that cannot be sent; its text quotes it
                raise AzureSearchError(
                    f"{what} could not be sent ({type(error).__name__}): check the variables"
                ) from None
            else:
                if 200 <= reply.status < 300:
                    return reply
                status, why = reply.status, f"HTTP {reply.status}{_code(reply.body)}"
                if status not in (429, 503):
                    break
                told = retry_after(reply.headers)
            if attempt < ATTEMPTS:
                wait = BACKOFF_SECONDS * 2 ** (attempt - 1) if told is None else told
                self._sleep(min(wait, MAX_WAIT_SECONDS))
        raise AzureSearchError(f"{what} failed: {why}", status) from None

    def _json(self, what: str, reply: Reply) -> dict[str, Any]:
        try:
            found = json.loads(reply.body)
        except ValueError:
            found = None
        if not isinstance(found, dict) or not isinstance(found.get("value"), list):
            raise AzureSearchError(f"{what}: the reply could not be read", reply.status)
        return found

    def query(self, index: str, body: Mapping[str, Any]) -> list[Any]:
        """The ranked documents of one query: the first page, which holds up to ``MAX_TOP``."""
        what = "the query"
        reply = self._request(what, "POST", f"/indexes/{index}/docs/search", body)
        documents: list[Any] = self._json(what, reply)["value"]
        return documents

    def count(self, index: str) -> int:
        reply = self._request("the document count", "GET", f"/indexes/{index}/docs/$count")
        try:
            return int(reply.body.decode("utf-8-sig"))  # a bare number, behind a byte order mark
        except ValueError:
            raise AzureSearchError("the document count could not be read", reply.status) from None

    # The rest needs the admin key: only scripts/azure_search_index.py calls it.

    def put_index(self, definition: Mapping[str, Any]) -> None:
        path = f"/indexes/{definition['name']}"
        self._request("creating or updating the index", "PUT", path, definition)

    def delete_index(self, index: str) -> None:
        self._request("deleting the index", "DELETE", f"/indexes/{index}")

    def index_names(self) -> list[str]:
        what = "listing the indexes"
        listed = self._json(what, self._request(what, "GET", "/indexes"))["value"]
        return sorted(str(entry["name"]) for entry in listed)

    def upload(self, index: str, documents: Sequence[Mapping[str, Any]]) -> None:
        """One batch. A document the service refused is an error, even if the others were taken."""
        what = "an upload"
        actions = [{"@search.action": "mergeOrUpload", **d} for d in documents]
        reply = self._request(what, "POST", f"/indexes/{index}/docs/index", {"value": actions})
        results = self._json(what, reply)["value"]
        refused = [r for r in results if not (isinstance(r, dict) and r.get("status") is True)]
        if refused or len(results) != len(documents):
            raise AzureSearchError(
                f"{what}: {len(documents) - len(results) + len(refused)} of {len(documents)}"
                " documents were not taken",
                reply.status,
            )


def document_key(chunk_id: str) -> str:
    """The passage's id as a document key, which may hold only letters, digits, "_", "-", "="."""
    return base64.urlsafe_b64encode(chunk_id.encode("utf-8")).decode("ascii")


def index_name(profile: str, digest: str) -> str:
    return f"{index_prefix(profile)}{digest[:16]}"


def index_prefix(profile: str) -> str:
    return f"regcite-{profile}-"


def index_definition(name: str, dimension: int) -> dict[str, Any]:
    """The index. Only the key can be read back; text and vectors are there to be searched."""

    def text(field_name: str, **attributes: bool) -> dict[str, Any]:
        off = dict.fromkeys(
            ("key", "searchable", "filterable", "retrievable", "sortable", "facetable"), False
        )
        return {"name": field_name, "type": "Edm.String", **off, **attributes}

    return {
        "name": name,
        "fields": [
            text("chunk_id", key=True, retrievable=True),
            *(text(n, filterable=True) for n in ("celex", "version", "article", "path")),
            text("text", searchable=True),
            {
                "name": "vector",
                "type": "Collection(Edm.Single)",
                "searchable": True,
                "retrievable": False,
                "stored": False,
                "dimensions": dimension,
                "vectorSearchProfile": VECTOR_PROFILE,
            },
        ],
        "vectorSearch": {
            "algorithms": [
                {"name": ALGORITHM, "kind": "hnsw", "hnswParameters": {"metric": "cosine"}}
            ],
            "profiles": [{"name": VECTOR_PROFILE, "algorithm": ALGORITHM}],
        },
    }


def _floats(row: Vectors) -> list[float]:
    """The shortest decimals that read back as the same 32-bit numbers."""
    return [float(str(value)) for value in row]


def documents(chunks: Sequence[Chunk], vectors: Vectors) -> list[dict[str, Any]]:
    """What is uploaded, one document per passage; ``vectors`` has a row for each, in order."""
    if len(vectors) != len(chunks):
        raise ValueError("there must be one vector for each passage")
    return [
        {
            "chunk_id": document_key(c.chunk_id),
            "celex": c.celex,
            "version": c.version,
            "article": c.article,
            "path": c.path,
            "text": passage_text(c),
            "vector": _floats(row),
        }
        for c, row in zip(chunks, vectors, strict=True)
    ]


def _size(document: Mapping[str, Any]) -> int:
    # 40 bytes for the upload action that is put beside it.
    return len(json.dumps(document, ensure_ascii=False).encode("utf-8")) + 40


def payload_size(uploaded: Iterable[Mapping[str, Any]]) -> int:
    """The bytes that would be uploaded. Raises AzureSearchError above ``MAX_PAYLOAD_BYTES``."""
    size = sum(_size(d) for d in uploaded)
    if size > MAX_PAYLOAD_BYTES:
        raise AzureSearchError(
            f"the payload is {size / 1e6:.1f} MB, above the limit of"
            f" {MAX_PAYLOAD_BYTES / 1e6:.0f} MB; nothing was uploaded"
        )
    return size


def batches(uploaded: Iterable[Mapping[str, Any]]) -> Iterator[list[Mapping[str, Any]]]:
    """The documents in uploads the service accepts, by number and by size."""
    batch: list[Mapping[str, Any]] = []
    size = 0
    for document in uploaded:
        added = _size(document)
        if batch and (len(batch) == MAX_BATCH or size + added > MAX_BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(document)
        size += added
    if batch:
        yield batch


def escape(query: str) -> str:
    """The query as words for the simple syntax: every operator in it is taken literally."""
    return _OPERATOR.sub(lambda m: "\\" + m[0], query)


def _one_of(name: str, values: Iterable[str]) -> str:
    """An OData filter: the field is one of the values, none of which may hold "|"."""
    listed = "|".join(values).replace("'", "''")
    return f"search.in({name}, '{listed}', '|')"


class AzureSearchIndex:
    """The pinned passages, ranked by Azure AI Search. Opening it makes no request."""

    name = AZURE_SEARCH

    def __init__(
        self, chunks: Iterable[Chunk], embedder: Embedder, client: SearchClient, profile: str
    ) -> None:
        self._chunks = sorted(chunks, key=lambda c: (c.celex, c.start))
        self._by_key = {document_key(c.chunk_id): c for c in self._chunks}
        self._acts = {c.celex for c in self._chunks}
        self._embedder = embedder
        self._client = client
        self.embedder = embedder.identity
        self.digest = index_digest([passage_text(c) for c in self._chunks], embedder)
        self.index = index_name(profile, self.digest)

    def search(
        self, query: str, limit: int = 10, acts: Collection[str] | None = None
    ) -> list[HybridHit]:
        """Ranked hits, from ``acts`` (CELEX numbers) only if given. ``score`` is Search's; it does
        not say how either ranking placed a passage, so both ranks are None. Equal scores are put
        in the acts' order; which of them make the cut at ``limit`` is Search's choice, as it
        documents none. Raises AzureSearchError; nothing is searched in its place."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        query = query.strip()
        scope = None if acts is None else sorted(self._acts.intersection(acts))
        if not query or not self._chunks or scope == []:
            return []
        filters = [] if scope is None else [_one_of("celex", scope)]
        address = reference_unit(query)
        if address is not None:
            unit, explicit = address
            named = [c for c in self._chunks if in_unit(same_label(c.path), unit)]
            if named or explicit:
                return self._look_up(named, filters, scope)[:limit]
        body = {
            "search": escape(query),
            "queryType": "simple",
            "searchMode": "any",
            "searchFields": "text",
            "vectorQueries": [
                {
                    "kind": "vector",
                    "vector": _floats(self._embedder.query(query)[0]),
                    "fields": "vector",
                    "k": NEIGHBOURS,
                }
            ],
            "select": "chunk_id",
            "top": min(limit, MAX_TOP),
        }
        return self._hits(body, filters)[:limit]

    def _look_up(
        self, named: Sequence[Chunk], filters: Sequence[str], scope: Collection[str] | None
    ) -> list[HybridHit]:
        """The units an article reference names, in the acts' order. All of them are asked for,
        whatever the limit: they score alike, so Search's first few would be any few."""
        wanted = [c for c in named if scope is None or c.celex in scope]
        if not wanted:
            return []
        paths = _one_of("path", sorted({c.path for c in wanted}))
        body = {"search": "*", "select": "chunk_id", "top": min(len(wanted), MAX_TOP)}
        return self._hits(body, [*filters, paths])

    def _hits(self, body: Mapping[str, Any], filters: Sequence[str]) -> list[HybridHit]:
        """The query's documents as hits of the pinned passages, equal scores in the acts' order."""
        if filters:
            body = {**body, "filter": " and ".join(filters)}
        found: list[tuple[float, Chunk]] = []
        for document in self._client.query(self.index, body):
            try:
                key, score = document["chunk_id"], float(document["@search.score"])
            except (KeyError, TypeError, ValueError):
                raise AzureSearchError("the query: a result has no key or no score") from None
            chunk = self._by_key.get(key) if isinstance(key, str) else None
            if chunk is None:
                raise AzureSearchError(
                    "the index holds a passage that is not in the pinned corpus; rebuild it:"
                    " uv run python scripts/azure_search_index.py"
                )
            found.append((score, chunk))
        found.sort(key=lambda hit: (-hit[0], hit[1].celex, hit[1].start))
        return [
            HybridHit(c.chunk_id, c.celex, c.version, c.article, c.path, score, None, None)
            for score, c in found
        ]


def load_azure_search(
    chunks: Iterable[Chunk], profile: Profile, environment: Mapping[str, str]
) -> AzureSearchIndex:
    """The index of this profile's passages, searched with the query key. Offline until it is asked.
    A missing embedding model is an error here too: it must not turn into lexical search."""
    client = SearchClient(search_settings(environment, QUERY_KEY_VARIABLE))
    try:
        embedder = OnnxEmbedder(model_dir(cache_dir()))
    except (ModelError, ImportError, OSError, ValueError) as error:
        raise AzureSearchError(
            f"the embedding model that queries need could not be opened ({type(error).__name__});"
            " run scripts/fetch_model.py"
        ) from None
    return AzureSearchIndex(chunks, embedder, client, profile.name)
