import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from regcite import serve
from regcite.answer import Answer, Dropped
from regcite.cli import main
from regcite.hybrid import HybridIndex
from regcite.model import ModelError, Vectors
from regcite.page import (
    PROVIDERS,
    IndexProblem,
    Service,
    agent_figures,
    eval_figures,
    mode_figures,
    open_service,
)
from regcite.parse import Chunk
from regcite.profiles import PROFILES
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT

QUESTION = "What happens when a monitoring plan is found not to conform?"
REFUSED = "How much does an ETS allowance cost?"
TEMPLATE = Path(serve.__file__).with_name("templates") / "page.html"


class Flat:
    """Every text gets the same vector: fused order is then the lexical one."""

    @property
    def identity(self) -> str:
        return "flat"

    def passages(self, texts: Sequence[str]) -> Vectors:
        return np.ones((len(texts), 2), dtype=np.float32)

    def query(self, text: str) -> Vectors:
        return np.ones((1, 2), dtype=np.float32)


def toy(chunks: list[Chunk]) -> HybridIndex:
    return HybridIndex(chunks, Flat())


@pytest.fixture(scope="module")
def service(acts: dict[str, ParsedAct]) -> Service:
    return open_service(ROOT, toy)


@pytest.fixture
def client(service: Service) -> Iterator[TestClient]:
    with TestClient(serve.web_app(service)) as open_client:
        yield open_client


def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    attempts: list[object] = []
    connect = socket.socket.connect

    def blocked(*args: object, **_kwargs: object) -> None:
        attempts.append(args)
        raise OSError("network cut off")

    def local_only(self: socket.socket, address: Any) -> None:
        # On Windows an event loop wakes itself through a pair of loopback sockets.
        if not (isinstance(address, tuple) and address[0] == "127.0.0.1"):
            blocked(address)
        connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    return attempts


class Page(HTMLParser):
    """What a browser without JavaScript has: the visible text, by line and by element, the
    forms, and every tag with its attributes."""

    BLOCKS = frozenset("p h1 h2 h3 li blockquote summary th td legend label".split())

    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.forms: list[dict[str, Any]] = []
        self.blocks: list[tuple[str, str]] = []  # (tag, text)
        self.tables: list[list[list[str]]] = []  # table, row, cell
        self._open: list[tuple[str, list[str]]] = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        self.tags.append((tag, attributes))
        if tag == "form":
            self.forms.append({"attrs": attributes, "fields": []})
        elif tag in ("input", "textarea", "select", "button") and self.forms:
            self.forms[-1]["fields"].append((tag, attributes))
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        if tag in self.BLOCKS:
            self._open.append((tag, []))

    def handle_endtag(self, tag: str) -> None:
        if self._open and self._open[-1][0] == tag:
            name, parts = self._open.pop()
            self.blocks.append((name, "".join(parts).strip()))
            if name in ("th", "td") and self.tables and self.tables[-1]:
                self.tables[-1][-1].append(self.blocks[-1][1])

    def handle_data(self, data: str) -> None:
        for _, parts in self._open:
            parts.append(data)

    def text(self, *tags: str) -> list[str]:
        return [text for tag, text in self.blocks if not tags or tag in tags]

    def words(self) -> str:
        return "\n".join(self.text())


def submitted(page: Page, question: str) -> tuple[str, str, dict[str, str]]:
    """The request a browser with scripts off makes when the first form is filled in and sent:
    its method, its action, and every named control's value, as HTML says (a checked radio, a
    hidden input, the text typed)."""
    form = page.forms[0]
    values: dict[str, str] = {}
    for tag, attributes in form["fields"]:
        name = attributes.get("name")
        kind = attributes.get("type", "text")
        if not name or tag == "button":
            continue
        if kind == "radio" and "checked" not in attributes:
            continue
        values[name] = question if kind == "text" else attributes.get("value") or ""
    return form["attrs"]["method"].upper(), form["attrs"]["action"], values


def asked(client: TestClient, question: str) -> Page:
    """The page as a browser without JavaScript gets it after asking."""
    method, action, values = submitted(Page(client.get("/").text), question)
    response = client.request(
        method,
        action,
        content=urlencode(values),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200, response.text[:500]
    return Page(response.text)


# The page, with JavaScript off. This is the test of it, not an aspiration.


def test_the_page_works_with_javascript_disabled(client: TestClient, service: Service) -> None:
    home = client.get("/")
    page = Page(home.text)
    # Nothing on the page is a script or could start one ...
    assert not [tag for tag, _ in page.tags if tag in ("script", "noscript", "iframe", "object")]
    for _, attributes in page.tags:
        assert not [a for a in attributes if a.lower().startswith("on")], attributes
        assert not any("javascript:" in (v or "").lower() for v in attributes.values())
    # ... the browser is told to run none ...
    policy = home.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "script-src" not in policy  # so it falls back to 'none'
    # ... and the plain HTML form, sent as a browser sends it, gives the answer.
    method, action, values = submitted(page, QUESTION)
    assert (method, action) == ("POST", "/")
    assert set(values) == {"question", "mode"}
    answer = service.ask(QUESTION)
    shown = asked(client, QUESTION)
    lines = shown.text("p")
    quotes = shown.text("blockquote")
    for number, claim in enumerate(answer.claims, 1):
        assert f"[{number}] {service.names[claim.celex]}, {claim.path}" in lines  # act, path
        assert claim.quote in quotes  # the quote
        place = f"CELEX {claim.celex} ({claim.version}), characters {claim.start}-{claim.end}"
        assert any(line.startswith(place) for line in lines)  # its offsets
    # The article around each quote opens without a script: <details>.
    assert [t for t in shown.text("summary") if t.startswith("Read it in article")]


def test_builds_its_index_and_answers_without_a_network_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = no_network(monkeypatch)
    service = open_service(ROOT, toy)
    assert len(service.chunks) == sum(len(a.chunks) for a in service.acts.values()) > 0
    with TestClient(serve.web_app(service)) as client:
        assert any(t.startswith("Answered") for t in asked(client, QUESTION).text("h2"))
    assert attempts == []


def test_every_claim_shows_act_path_quote_and_offsets(client: TestClient, service: Service) -> None:
    answer = service.ask(QUESTION)
    assert len(answer.claims) > 1
    page = asked(client, QUESTION)
    lines = page.text("p")
    quotes = page.text("blockquote")
    for number, claim in enumerate(answer.claims, 1):
        assert f"[{number}] {service.names[claim.celex]}, {claim.path}" in lines
        assert quotes.count(claim.quote) == 2  # as the claim, and in its article
        place = f"CELEX {claim.celex} ({claim.version}), characters {claim.start}-{claim.end}"
        assert any(line.startswith(place) for line in lines)
    assert service.names[MRV] == "MRV Regulation (EU) 2015/757"


def test_the_quote_is_shown_inside_its_article(service: Service) -> None:
    for claim in service.ask(QUESTION).claims:
        before, quote, after = service.context(claim)
        assert quote == claim.quote
        act = service.acts[claim.celex]
        assert before + quote + after in act.text
        assert before.lstrip().startswith(f"Article {claim.article}")


def test_a_refusal_shows_its_reason_and_its_search(client: TestClient, service: Service) -> None:
    answer = service.ask(REFUSED)
    assert answer.refusal is not None
    page = asked(client, REFUSED)
    text = page.words()
    assert "Refused: out of scope" in text
    assert answer.refusal.explanation in text
    assert "Searched for: allowance cost" in text
    assert f"Searched in: {', '.join(answer.search.acts)}" in text
    assert f"{answer.search.hits} hits, {len(answer.search.considered)} considered" in text
    assert any(t.startswith("Passages considered") for t in page.text("summary"))
    assert "Answered" not in text
    assert not page.text("blockquote")
    assert not [a for tag, a in page.tags if a.get("role") == "alert"]  # a result, not an error


def test_states_the_retrieval_and_that_no_language_model_was_used(
    client: TestClient, service: Service
) -> None:
    for question, mode in ((QUESTION, "hybrid"), ("What is a port of call?", "lexical")):
        answer = service.ask(question)
        assert answer.retrieval == mode
        text = asked(client, question).words()
        assert f"Retrieval: {mode}. {answer.retrieval_reason}" in text
        assert "No language model was used." in text


def test_the_statements_follow_the_answer_not_the_page(
    client: TestClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = service.ask(QUESTION)

    def other(_question: str) -> Answer:
        dropped = (Dropped(MRV, "article 1", "not_found"),)
        return replace(real, language_model_used=True, dropped=dropped)

    monkeypatch.setattr(service.answerer, "ask", other)
    text = asked(client, QUESTION).words()
    assert "A language model was used." in text
    assert "No language model was used." not in text
    assert "Withheld because the verifier rejected them: 1" in text


def test_a_question_is_shown_as_text_never_as_markup(client: TestClient) -> None:
    question = "<b>hello</b> [click](http://example.org) **bold** monitoring"
    page = asked(client, question)
    assert f"Question: {question}" in page.text("p")
    assert "b" not in [tag for tag, _ in page.tags]
    assert not [a for tag, a in page.tags if tag == "a" and "example.org" in (a.get("href") or "")]
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "|safe" not in template.replace(" ", "")
    assert "autoescape false" not in template


def test_nothing_asked_shows_no_answer(client: TestClient) -> None:
    for response in (client.get("/"), client.post("/", data={"question": "   "})):
        assert response.status_code == 200
        assert "How this was produced" not in Page(response.text).words()
    assert "Type a question first." in Page(client.post("/", data={"question": " "}).text).words()


def test_a_question_too_long_is_refused_by_the_page(client: TestClient) -> None:
    page = client.post("/", data={"question": "x" * 501})
    assert page.status_code == 422
    assert "At most 500 characters." in Page(page.text).words()


def test_without_a_loaded_index_the_page_says_so() -> None:
    with TestClient(serve.web_app(None)) as client:
        response = client.get("/")
        page = Page(response.text)
        assert response.status_code == 503
        assert "not loaded" in page.words()
        assert "regcite serve" in page.words()
        assert not page.forms
        assert client.post("/", data={"question": QUESTION}).status_code == 503


# The measured numbers.


def tables(page: Page) -> list[list[dict[str, str]]]:
    """Each table on the page, as rows by column header."""
    return [[dict(zip(rows[0], row, strict=True)) for row in rows[1:]] for rows in page.tables]


def test_numbers_on_the_page_are_those_of_the_committed_files(client: TestClient) -> None:
    page = Page(client.get("/").text)
    found = tables(page)
    baseline = json.loads((ROOT / "corpus" / "eval-baseline.json").read_text("utf-8"))
    assert [row["Metric"] for row in found[0]] == list(baseline["metrics"])
    assert [row["Value"] for row in found[0]] == [
        f"{m['value']:.4f}" for m in baseline["metrics"].values()
    ]
    agent = json.loads((ROOT / "corpus" / "agent-eval-baseline.json").read_text("utf-8"))
    assert [row["Passed"] for row in found[1]] == [
        f"{a['passed']}/{a['of']}" for a in agent["axes"].values()
    ]
    items = baseline["items"]
    text = page.words()
    assert f"{sum(items.values())}/{len(items)} golden-set items pass" in text
    for name, ok in items.items():
        assert (name in text) == (not ok)


def test_every_committed_generated_record_is_on_the_page() -> None:
    """A record committed but not listed would leave the page showing an older run (FDE-B)."""
    committed = {p.name for p in (ROOT / "corpus").glob("eval-generated*.json")}
    listed = {p.name for p in PROFILES["maritime"].generated_records}
    assert committed == listed


def test_the_mode_table_shows_each_generated_record_dated_and_labelled(
    client: TestClient,
) -> None:
    """Read each committed record here, independently of the page code: if a report changes and
    the page does not, or the page shows only one of them, this fails."""
    page = Page(client.get("/").text)
    modes = next(t for t in page.tables if t[0][1].startswith("Extractive: "))
    header, rows = modes[0], {row[0]: row for row in modes[1:]}
    records = [
        json.loads((ROOT / path).read_text("utf-8"))
        for path in PROFILES["maritime"].generated_records
    ]
    records.sort(key=lambda r: r["measured_on"], reverse=True)
    assert len(header) == 2 + len(records)
    for column, record in enumerate(records, start=2):
        label = header[column]
        assert PROVIDERS[record["inputs"]["provider"]] in label
        assert f"model {record['model']}" in label
        assert f"measured {record['measured_on']} at commit {record['commit']}" in label
        items = record["items"]
        assert rows["items passed"][column] == f"{sum(items.values())}/{len(items)}"
        for name in ("verification_rate", "refusal_accuracy", "citation_coverage"):
            m = record["metrics"][name]
            assert rows[name][column] == (
                f"{m['value']:.4f} ({m['numerator']:g}/{m['denominator']:g})"
            )
    # The newest record leads: the deployed app's provider, not the older run.
    assert "Azure OpenAI" in header[2]


def test_a_broken_generated_record_does_not_hide_the_others(tmp_path: Path) -> None:
    good = ROOT / "corpus" / "eval-generated-azure.json"
    broken = tmp_path / "eval-generated-baseline.json"
    broken.write_text(json.dumps({"model": "", "measured_on": "2026-12-08"}), "utf-8")
    figures = mode_figures(ROOT / "corpus" / "eval-baseline.json", [broken, good], {})
    assert len(figures.columns) == 3
    assert figures.columns[2].startswith("Generated, Azure OpenAI: model azure:chat;")
    assert "eval-generated-baseline.json does not name its model" in figures.problem


def test_no_number_is_typed_into_the_page() -> None:
    sources = (TEMPLATE, ROOT / "src" / "regcite" / "page.py", Path(serve.__file__))
    for source in sources:
        text = source.read_text(encoding="utf-8")
        assert not re.search(r"\b\d+/\d+\b|\b0\.\d{2,}|\d %", text.replace("2015/757", ""))


def changed(tmp_path: Path, name: str, **values: Any) -> Path:
    baseline = json.loads((ROOT / "corpus" / name).read_text("utf-8"))
    baseline.update(values)
    path = tmp_path / name
    path.write_text(json.dumps(baseline), "utf-8")
    return path


def test_numbers_follow_the_file_and_say_when_the_corpus_is_another(tmp_path: Path) -> None:
    path = changed(tmp_path, "eval-baseline.json", items={"a": True, "b": False, "c": False})
    pinned = json.loads(path.read_text("utf-8"))["inputs"]["corpus"]
    figures = eval_figures(path, pinned)
    assert figures.headline.startswith("1/3 ")
    assert figures.failed == ("b", "c")
    assert not figures.stale
    assert eval_figures(path, {MRV: "other"}).stale


@pytest.mark.parametrize("content", [None, "not json", "[]", "{}", '{"items": 3}'])
def test_an_unreadable_file_gives_no_number(tmp_path: Path, content: str | None) -> None:
    path = tmp_path / "eval-baseline.json"
    if content is not None:
        path.write_text(content, "utf-8")
    for read in (eval_figures, agent_figures):
        figures = read(path, {})
        assert "cannot be read" in figures.problem
        assert not figures.rows
        assert not figures.headline


def test_missing_or_stale_numbers_are_said_on_the_page(service: Service) -> None:
    answers, agent = service.figures
    gone = replace(agent, problem="gone")
    shown = replace(service, figures=(replace(answers, stale=True), gone))
    with TestClient(serve.web_app(shown)) as client:
        text = Page(client.get("/").text).words()
    assert "another corpus" in text
    assert "Not available. gone" in text


# The server.


def test_every_response_carries_the_policy(client: TestClient) -> None:
    responses = [
        client.get("/"),
        client.get("/healthz"),
        client.get("/page.css"),
        client.get("/no-such-page"),
        client.post("/ask", json={"question": ""}),
        client.post("/ask", json={"question": REFUSED}),
    ]
    for response in responses:
        assert response.headers["content-security-policy"] == serve.POLICY
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
    assert client.get("/no-such-page").status_code == 404


def test_no_page_loads_anything_from_elsewhere(client: TestClient) -> None:
    page = Page(client.get("/").text)
    for _, attributes in page.tags:
        for name in ("src", "href", "action"):
            value = attributes.get(name) or ""
            assert not re.match(r"[a-z]+:|//", value), value
    # FastAPI's /docs and /redoc load scripts from a CDN: they are off.
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_there_is_no_websocket(client: TestClient) -> None:
    with (
        pytest.raises(Exception) as refused,  # noqa: PT011 - starlette's WebSocketDisconnect
        client.websocket_connect("/_stcore/stream"),
    ):
        pass
    assert type(refused.value).__name__ == "WebSocketDisconnect"


# The command.


def test_port_is_honoured(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[str, int]] = []
    monkeypatch.setattr("regcite.page.open_service", lambda _root, chosen: service)
    monkeypatch.setattr(
        serve, "run", lambda _service, host, port, _options=None: started.append((host, port))
    )
    monkeypatch.delenv("PORT", raising=False)
    assert main(["serve"]) == 0
    assert main(["serve", "--port", "9123", "--host", "0.0.0.0"]) == 0  # noqa: S104
    monkeypatch.setenv("PORT", "9456")
    assert main(["serve"]) == 0
    assert main(["serve", "--port", "9123"]) == 0  # the option wins
    monkeypatch.setenv("PORT", "")
    assert main(["serve"]) == 0
    assert [port for _, port in started] == [8501, 9123, 9456, 9123, 8501]
    assert [host for host, _ in started][:2] == ["127.0.0.1", "0.0.0.0"]  # noqa: S104


@pytest.mark.parametrize("port", ["abc", "0", "65536", "-1", "80.5"])
def test_a_bad_port_is_bad_usage(
    port: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PORT", port)
    with pytest.raises(SystemExit) as stopped:
        main(["serve"])
    assert stopped.value.code == 2
    assert "is not a port" in capsys.readouterr().err


@pytest.fixture
def never_served(monkeypatch: pytest.MonkeyPatch) -> None:
    def served(*_args: object) -> None:
        raise AssertionError("a port was opened")

    monkeypatch.setattr(serve, "run", served)


def copied_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / "corpus").mkdir(parents=True)
    shutil.copy(ROOT / "corpus" / "manifest.yaml", root / "corpus")
    shutil.copytree(ROOT / "data" / "raw", root / "data" / "raw")
    return root


@pytest.mark.parametrize("damage", ["missing", "altered"])
@pytest.mark.usefixtures("never_served")
def test_a_missing_or_altered_corpus_stops_the_start(
    damage: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = copied_root(tmp_path)
    text = root / "data" / "raw" / f"{MRV}.txt"
    if damage == "missing":
        text.unlink()
    else:
        text.write_bytes(text.read_bytes() + b" ")
    assert main(["serve", "--root", str(root)]) == 1
    printed = capsys.readouterr().err
    assert f"ERROR corpus unusable: {MRV}" in printed
    assert "Run: uv run python scripts/fetch_corpus.py" in printed


@pytest.mark.usefixtures("never_served")
def test_a_missing_model_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REGCITE_CACHE", str(tmp_path / "empty"))
    assert main(["serve"]) == 1
    printed = capsys.readouterr().err
    assert "ERROR model unusable" in printed
    assert "Run: uv run python scripts/fetch_model.py" in printed


@pytest.mark.usefixtures("never_served")
def test_an_unusable_agent_provider_stops_the_start(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve", "--agent-provider", "scripted"]) == 1
    assert "ERROR provider unusable" in capsys.readouterr().err


def test_an_index_that_cannot_be_built_is_an_error() -> None:
    def damaged(_chunks: list[Chunk]) -> HybridIndex:
        raise ValueError("x.npy is damaged; delete it")

    with pytest.raises(IndexProblem, match="damaged; delete it"):
        open_service(ROOT, damaged)

    def absent(_chunks: list[Chunk]) -> HybridIndex:
        raise ModelError("missing")

    with pytest.raises(ModelError):  # never a quiet fall back to lexical search
        open_service(ROOT, absent)


def test_the_server_libraries_are_named_when_absent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import regcite

    monkeypatch.delattr(regcite, "serve")
    monkeypatch.setitem(sys.modules, "regcite.serve", None)
    assert main(["serve"]) == 1
    assert "uv sync --extra serve" in capsys.readouterr().err


def test_the_real_server_answers_on_its_port_and_calls_nobody(
    hybrid_cache: None, tmp_path: Path
) -> None:
    """The real command in its own process, in which any connection out is refused and reported;
    then the API over real HTTP, as curl would ask it."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log = tmp_path / "traces.jsonl"
    script = (
        "import sys\n"
        "def hook(event, args):\n"
        "    if event in ('socket.connect', 'socket.sendto'):\n"
        "        address = args[1]\n"
        "        if not (isinstance(address, tuple) and address[0] in ('127.0.0.1', '::1')):\n"
        "            print('NETWORK', event, address, flush=True)\n"
        "            raise OSError('network cut off')\n"
        "sys.addaudithook(hook)\n"
        "from regcite.cli import main\n"
        f"sys.exit(main(['serve', '--trace-file', {str(log)!r}]))\n"
    )
    # A file, not a pipe: a trace is a line of some kilobytes, and a pipe nobody reads fills up.
    printed = tmp_path / "printed.txt"
    with printed.open("w", encoding="utf-8") as sink:
        process = subprocess.Popen(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env={**os.environ, "PORT": str(port)},
            stdout=sink,
            stderr=subprocess.STDOUT,
            text=True,
        )
    url = f"http://127.0.0.1:{port}"
    try:
        health: dict[str, Any] = {}
        for _ in range(240):
            assert process.poll() is None, "the server stopped"
            try:
                with urllib.request.urlopen(f"{url}/healthz", timeout=5) as response:  # noqa: S310
                    health = json.load(response)
                with urllib.request.urlopen(url, timeout=5) as response:
                    assert response.status == 200
                break
            except urllib.error.URLError:
                time.sleep(0.5)
        assert health.get("status") == "ok"
        asked = httpx.post(
            f"{url}/ask", json={"question": "What must the monitoring plan contain?"}, timeout=60
        )
        assert asked.status_code == 200
        body = asked.json()
        assert body["answer"]["status"] == "answered"
        again = httpx.get(f"{url}/trace/{body['request_id']}", timeout=10)
        assert again.json() == body["trace"]
    finally:
        process.terminate()
        process.wait(timeout=30)
    output = printed.read_text(encoding="utf-8")
    assert "NETWORK" not in output
    assert "monitoring plan contain" not in output
    assert "monitoring plan contain" not in log.read_text(encoding="utf-8")
    assert body["request_id"] in log.read_text(encoding="utf-8")


@pytest.fixture
def hybrid_cache(acts: dict[str, ParsedAct]) -> None:
    """The vectors are in the cache, so that the server's start is short."""
    from regcite.hybrid import load_hybrid

    load_hybrid([c for act in acts.values() for c in act.chunks])


# The image, as far as it can be checked without building it.


def test_the_dockerfile_keeps_its_promises() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    lines = text.splitlines()
    final = text[text.rindex("\nFROM ") :]
    assert all("@sha256:" in line for line in lines if line.startswith("FROM "))
    assert "USER 10001" in final
    assert "/healthz" in final
    assert "--locked" in text
    assert '"--host", "0.0.0.0"' in final
    assert '"serve"' in final
    assert "uv" not in re.sub(r"uvicorn", "", final).split()
    assert not any(re.match(r"(COPY|ADD) \. ", line) for line in lines)
    for name in re.findall(r"^COPY (?!--from)(.+) \S+$", text, re.MULTILINE):
        assert all((ROOT / source).exists() for source in name.split()), name


def test_the_image_holds_every_record_the_page_shows() -> None:
    """A record left out of the image is a column missing from the deployed page."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
    copied = {s for line in text.splitlines() if line.startswith("COPY ") for s in line.split()}
    chosen = PROFILES["maritime"]
    shown = [chosen.eval_baseline, chosen.agent_baseline, *chosen.generated_records]
    assert [p.as_posix() for p in shown if p and p.as_posix() not in copied] == []


def test_the_image_installs_no_streamlit() -> None:
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "streamlit" not in project.lower()
    assert 'name = "streamlit"' not in (ROOT / "uv.lock").read_text(encoding="utf-8")


def test_the_build_context_leaves_out_data_and_history() -> None:
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {"data", "out", ".venv", ".git", ".env"} <= set(ignored)
    assert not any(line.startswith("!") for line in ignored)


def test_the_image_uses_the_uv_that_ci_uses() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    pinned = re.search(r'UV_VERSION: "([^"]+)"', workflow)
    assert pinned
    assert f"astral-sh/uv:{pinned[1]}@" in (ROOT / "Dockerfile").read_text(encoding="utf-8")


# The lie detector (A1): one recorded example, rendered from its record.


def lie_record(acts: dict[str, ParsedAct], path: Path) -> Path:
    """A record made by a fake model that invents MRV Article 99(3), written to ``path``."""
    from regcite.answer import Answerer
    from regcite.compare import Comparer, Question, run_record
    from regcite.llm_providers import ScriptedProvider
    from tests.test_compare import QUESTION as ASKED
    from tests.test_compare import liar

    naming = PROFILES["maritime"].naming
    fake = ScriptedProvider([liar] * 4, name="fake", model="liar-1")
    comparer = Comparer(Answerer(acts.values(), naming=naming), acts, fake, naming)
    header = {
        "measured_on": "2026-12-14",
        "commit": "abc1234",
        "provider": "fake",
        "model": "liar-1",
        "temperature": 0.0,
        "plain_prompt": "p",
        "regcite_prompt": "r",
    }
    record = run_record(
        [Question("mrv-x", ASKED, True, False)], {False: comparer, True: comparer}, 1, header
    )
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_the_page_shows_a_recorded_comparison_without_asking_a_model(
    acts: dict[str, ParsedAct], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = lie_record(acts, tmp_path / "lie-detector.json")
    attempts = no_network(monkeypatch)

    def no_model(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the page asked for a language model")

    monkeypatch.setattr("regcite.llm_providers.llm_provider", no_model)
    chosen = replace(PROFILES["maritime"], comparison=record)
    service = open_service(ROOT, toy, chosen=chosen)
    with TestClient(serve.web_app(service)) as client:
        page = Page(client.get("/").text)
    words = page.words()
    assert "A record, not a live call." in words
    assert "Recorded 2026-12-14 at commit abc1234, provider fake, model liar-1." in words
    assert "cites 32015R0757 article 99(3): fabricated: the pinned act has no such unit" in words
    assert "Refused: no verified claim." in words
    assert "32015R0757 article 99(3) (unknown id)" in words
    assert "Read from lie-detector.json." in words
    assert attempts == []


@pytest.mark.parametrize("content", [None, "{}", '{"runs": [], "example": null}'])
def test_a_missing_or_empty_comparison_record_shows_no_example(
    tmp_path: Path, content: str | None
) -> None:
    from regcite.page import lie_example

    path = tmp_path / "lie-detector.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    shown = lie_example(path)
    assert shown.run is None
    assert shown.problem
