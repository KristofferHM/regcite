"""An Azure AI Search service in memory, behind the same requests and replies as the REST API.

It does what the adapter and the build script use, as Microsoft documents it, and no more:

- indexes: create or update (PUT), list, delete; documents: upload in batches, count, search;
- keys: no ``api-key`` is 401, a wrong one 403; a query key reaches documents only, to read them;
- a document key may hold letters, digits, "_", "-" and "="; a bad document makes the batch a 207;
- a hybrid query: BM25 (k1 1.2, b 0.75) over one field, any word matching, and cosine similarity
  over the vector field, its ``k`` nearest; both after the filter; fused as the sum of
  1 / (60 + rank); at most 1,000 results a page;
- in the simple syntax "-word" means OR NOT word, as documented, and a backslash escapes;
- filters on filterable fields only, ``select`` of retrievable fields only, else 400.

Left out, and refused loudly where it could matter: phrases, groups, prefixes and the other
operators; every OData function but ``search.in`` and ``eq``; HNSW's approximation (the nearest
are exact here); stemming (Search's default analyzer has none either). Microsoft documents no order
for equal scores, so this service reverses it on every other query. Its scores are not evidence of
what the real service returns: nothing measured on it is a retrieval result.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

import numpy as np

from regcite.llm_providers import Reply

ENDPOINT = "https://search.invalid"
ADMIN, QUERY = "the-admin-key-of-the-fake", "the-query-key-of-the-fake"
_KEY = re.compile(r"[A-Za-z0-9\-=][A-Za-z0-9_\-=]*")
_WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
_IN = re.compile(r"search\.in\((\w+), '((?:[^']|'')*)', '(.)'\)")
_EQ = re.compile(r"(\w+) eq '((?:[^']|'')*)'")


class _Refused(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


class _Index:
    def __init__(self, definition: Mapping[str, Any]) -> None:
        self.fields = {f["name"]: f for f in definition["fields"]}
        self.key = next(n for n, f in self.fields.items() if f.get("key"))
        self.documents: dict[str, dict[str, Any]] = {}


class FakeSearch:
    """``send`` takes the place of ``azure_search._send``."""

    def __init__(self) -> None:
        self.indexes: dict[str, _Index] = {}
        self.requests: list[tuple[str, str, Any]] = []  # method, path, body
        self.down: Reply | Exception | None = None  # what every request gets, when set
        self._queries = 0
        self._statistics: dict[int, tuple[list[Counter[str]], Any]] = {}

    def send(
        self, method: str, url: str, body: bytes | None, headers: Mapping[str, str], timeout: float
    ) -> Reply:
        parts = urlsplit(url)
        asked = None if body is None else json.loads(body)
        self.requests.append((method, parts.path, asked))
        if isinstance(self.down, Exception):
            raise self.down
        if self.down is not None:
            return self.down
        assert url.startswith(ENDPOINT + "/")
        assert timeout > 0
        try:
            if "api-version" not in parse_qs(parts.query):
                raise _Refused(400, "MissingApiVersionParameter")
            status, reply = self._route(method, parts.path, headers.get("api-key"), asked)
        except _Refused as refused:
            echoed = f"refused for key {headers.get('api-key')}"  # as a careless service might
            error = {"error": {"code": refused.code, "message": echoed}}
            return Reply(refused.status, {}, json.dumps(error).encode())
        if isinstance(reply, int):
            return Reply(status, {}, b"\xef\xbb\xbf" + str(reply).encode())
        return Reply(status, {}, b"" if reply is None else json.dumps(reply).encode())

    def _route(self, method: str, path: str, key: str | None, body: Any) -> tuple[int, Any]:
        if not key:
            raise _Refused(401, "Unauthorized")
        steps = path.strip("/").split("/")
        reads = steps[2:] in (["docs", "search"], ["docs", "$count"])
        if key != ADMIN and not (key == QUERY and reads):
            raise _Refused(403, "Forbidden")
        if steps == ["indexes"] and method == "GET":
            return 200, {"value": [{"name": name} for name in self.indexes]}
        name = steps[1]
        if len(steps) == 2 and method == "PUT":
            new = _Index(body)
            if name in self.indexes:
                if self.indexes[name].fields != new.fields:
                    raise _Refused(400, "OperationNotAllowed")
                return 204, None
            self.indexes[name] = new
            return 201, body
        if name not in self.indexes:
            raise _Refused(404, "IndexNotFound")
        index = self.indexes[name]
        if len(steps) == 2 and method == "DELETE":
            del self.indexes[name]
            return 204, None
        if steps[2:] == ["docs", "$count"] and method == "GET":
            return 200, len(index.documents)
        if steps[2:] == ["docs", "index"] and method == "POST":
            return self._upload(index, body["value"])
        if steps[2:] == ["docs", "search"] and method == "POST":
            return 200, {"value": self._search(index, body)}
        raise _Refused(404, "ResourceNotFound")

    def _upload(self, index: _Index, actions: list[dict[str, Any]]) -> tuple[int, Any]:
        if len(actions) > 1000:
            raise _Refused(400, "TooManyActions")
        results = []
        for action in actions:
            assert action.pop("@search.action") == "mergeOrUpload"
            if action.keys() - index.fields.keys():
                raise _Refused(400, "UnknownField")
            for name, field in index.fields.items():
                if "dimensions" in field and len(action.get(name, [])) != field["dimensions"]:
                    raise _Refused(400, "InvalidVector")
            key = action[index.key]
            good = _KEY.fullmatch(key) is not None
            if good:
                index.documents[key] = {**index.documents.get(key, {}), **action}
            results.append({"key": key, "status": good, "statusCode": 201 if good else 400})
        self._statistics.pop(id(index), None)
        return (200 if all(r["status"] for r in results) else 207), {"value": results}

    def _matches(self, index: _Index, expression: str, document: Mapping[str, Any]) -> bool:
        for clause in expression.split(" and "):
            if found := _IN.fullmatch(clause):
                values = found[2].replace("''", "'").split(found[3])
            elif found := _EQ.fullmatch(clause):
                values = [found[2].replace("''", "'")]
            else:
                raise _Refused(400, "InvalidFilter")
            if not index.fields.get(found[1], {}).get("filterable"):
                raise _Refused(400, "FieldNotFilterable")
            if document[found[1]] not in values:
                return False
        return True

    def _search(self, index: _Index, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        assert body.get("queryType", "simple") == "simple"
        assert "semanticConfiguration" not in body
        selected = body["select"].split(",")
        if not all(index.fields.get(n, {}).get("retrievable") for n in selected):
            raise _Refused(400, "FieldNotRetrievable")
        keep = {
            key
            for key, document in index.documents.items()
            if "filter" not in body or self._matches(index, body["filter"], document)
        }
        if body["search"] == "*":
            scores = dict.fromkeys((k for k in index.documents if k in keep), 1.0)
        else:
            rankings = [self._text(index, body["search"], body.get("searchFields", "text"), keep)]
            rankings += [self._nearest(index, q, keep) for q in body.get("vectorQueries", [])]
            scores = {}
            for ranking in rankings:
                for rank, key in enumerate(ranking, 1):
                    scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
        self._queries += 1
        items = list(scores.items())
        if self._queries % 2:
            items.reverse()
        items.sort(key=lambda item: -item[1])
        return [
            {"@search.score": score, **{n: index.documents[key][n] for n in selected}}
            for key, score in items[: min(body.get("top", 50), 1000)]
        ]

    def _counts(self, index: _Index, field: str) -> tuple[list[Counter[str]], Any]:
        if id(index) not in self._statistics:
            documents = index.documents.values()
            self._statistics[id(index)] = (
                [Counter(words(d[field])) for d in documents],
                np.array([d["vector"] for d in documents], dtype=np.float32),
            )
        return self._statistics[id(index)]

    def _text(self, index: _Index, query: str, field: str, keep: set[str]) -> list[str]:
        if not index.fields[field].get("searchable"):
            raise _Refused(400, "FieldNotSearchable")
        wanted, unwanted = [], []
        for part in query.split():
            bare = re.sub(r"\\.", " ", part)
            if bare.startswith("-") and len(bare) > 1:
                unwanted += words(bare)
                continue
            if set(bare) & set("+|\"()'") or bare.endswith("*"):
                raise NotImplementedError(f"the fake does not do the operator in {part!r}")
            wanted += words(re.sub(r"\\(.)", r"\1", part))
        counts = self._counts(index, field)[0]
        average = sum(c.total() for c in counts) / len(counts) if counts else 1.0
        holding = Counter(w for c in counts for w in c)
        scored = []
        for key, count in zip(index.documents, counts, strict=True):
            norm = 1.2 * (0.25 + 0.75 * count.total() / average)
            score = math.fsum(
                math.log(1 + (len(counts) - holding[w] + 0.5) / (holding[w] + 0.5))
                * count[w] * 2.2 / (count[w] + norm)
                for w in wanted
                if count[w]
            )  # fmt: skip
            score += sum(1.0 for w in unwanted if not count[w])
            if score > 0 and key in keep:
                scored.append((key, score))
        return [key for key, _ in sorted(scored, key=lambda item: -item[1])]

    def _nearest(self, index: _Index, query: Mapping[str, Any], keep: set[str]) -> list[str]:
        assert query["kind"] == "vector"
        field = index.fields[query["fields"]]
        if len(query["vector"]) != field["dimensions"]:
            raise _Refused(400, "InvalidVectorQuery")
        similar = self._counts(index, "text")[1] @ np.array(query["vector"], dtype=np.float32)
        keys = list(index.documents)
        order = [keys[i] for i in np.argsort(-similar, kind="stable")]
        return [key for key in order if key in keep][: query["k"]]

    def rewrite(self, old: str, new: str) -> None:
        """Alter the text every index holds, behind the app's back."""
        for index in self.indexes.values():
            for document in index.documents.values():
                document["text"] = document["text"].replace(old, new)
        self._statistics.clear()
