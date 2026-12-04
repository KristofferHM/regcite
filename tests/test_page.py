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
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from starlette.testclient import TestClient
from streamlit.testing.v1 import AppTest

from regcite import serve
from regcite.answer import Answer, Dropped
from regcite.cli import main
from regcite.hybrid import HybridIndex
from regcite.model import ModelError, Vectors
from regcite.page import IndexProblem, Service, agent_figures, eval_figures, open_service, use
from regcite.parse import Chunk
from regcite.verify import ParsedAct
from tests.conftest import MRV, ROOT

QUESTION = "What happens when a monitoring plan is found not to conform?"
REFUSED = "How much does an ETS allowance cost?"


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
def served(service: Service) -> Iterator[Service]:
    use(service)
    yield service
    use(None)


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


def page() -> AppTest:
    return AppTest.from_file(str(serve.SCRIPT), default_timeout=60).run()


def asked(question: str) -> AppTest:
    test = page()
    test.text_input[0].set_value(question)
    test.button[0].click().run()
    assert not test.exception
    return test


def words(test: AppTest) -> str:
    """Everything the visitor can read."""
    kinds = ("title", "subheader", "markdown", "caption", "text", "code", "error")
    return "\n".join(str(e.value) for kind in kinds for e in getattr(test, kind))


# The page.


def test_builds_its_index_and_answers_without_a_network_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = no_network(monkeypatch)
    service = open_service(ROOT, toy)
    assert len(service.chunks) == sum(len(a.chunks) for a in service.acts.values()) > 0
    use(service)
    try:
        assert "Answered" in words(asked(QUESTION))
    finally:
        use(None)
    assert attempts == []


def test_every_claim_shows_act_path_quote_and_offsets(served: Service) -> None:
    answer = served.ask(QUESTION)
    assert len(answer.claims) > 1
    test = asked(QUESTION)
    lines = [e.value for e in test.text]
    quotes = [e.value for e in test.code]
    for number, claim in enumerate(answer.claims, 1):
        assert f"[{number}] {served.names[claim.celex]}, {claim.path}" in lines
        assert quotes.count(claim.quote) == 2  # as the claim, and in its article
        place = f"CELEX {claim.celex} ({claim.version}), characters {claim.start}-{claim.end}"
        assert any(line.startswith(place) for line in lines)
    assert served.names[MRV] == "MRV Regulation (EU) 2015/757"


def test_the_quote_is_shown_inside_its_article(service: Service) -> None:
    for claim in service.ask(QUESTION).claims:
        before, quote, after = service.context(claim)
        assert quote == claim.quote
        act = service.acts[claim.celex]
        assert before + quote + after in act.text
        assert before.lstrip().startswith(f"Article {claim.article}")


def test_a_refusal_shows_its_reason_and_its_search(served: Service) -> None:
    answer = served.ask(REFUSED)
    assert answer.refusal is not None
    test = asked(REFUSED)
    text = words(test)
    assert "Refused: out of scope" in text
    assert answer.refusal.explanation in text
    assert "Searched for: allowance cost" in text
    assert f"Searched in: {', '.join(answer.search.acts)}" in text
    assert f"{answer.search.hits} hits, {len(answer.search.considered)} considered" in text
    assert "Passages considered" in "".join(e.label for e in test.expander)
    assert not test.error  # a result, not an apology
    assert "Answered" not in text
    assert not test.code


def test_states_the_retrieval_and_that_no_language_model_was_used(served: Service) -> None:
    for question, mode in ((QUESTION, "hybrid"), ("What is a port of call?", "lexical")):
        answer = served.ask(question)
        assert answer.retrieval == mode
        text = words(asked(question))
        assert f"Retrieval: {mode}. {answer.retrieval_reason}" in text
        assert "No language model was used." in text


def test_the_statements_follow_the_answer_not_the_page(
    served: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = served.ask(QUESTION)

    def other(_question: str) -> Answer:
        dropped = (Dropped(MRV, "article 1", "not_found"),)
        return replace(real, language_model_used=True, dropped=dropped)

    monkeypatch.setattr(served, "ask", other)
    text = words(asked(QUESTION))
    assert "A language model was used." in text
    assert "No language model was used." not in text
    assert "Withheld because the verifier rejected them: 1" in text


def test_a_question_is_shown_as_text_never_as_markup(served: Service) -> None:
    question = "<b>hello</b> [click](http://example.org) **bold** monitoring"
    test = asked(question)
    assert f"Question: {question}" in [e.value for e in test.text]
    assert all("example.org" not in str(e.value) for e in test.markdown)
    assert "unsafe_allow_html" not in serve.SCRIPT.read_text(encoding="utf-8")


def test_nothing_asked_shows_no_answer(served: Service) -> None:
    for test in (page(), asked("   ")):
        assert not test.exception
        assert "How this was produced" not in words(test)


def test_without_a_loaded_index_the_page_says_so() -> None:
    use(None)
    test = page()
    assert "not loaded" in test.error[0].value
    assert "regcite serve" in test.error[0].value
    assert not test.text_input


# The measured numbers.


def test_numbers_on_the_page_are_those_of_the_committed_files(served: Service) -> None:
    test = page()
    tables = [t.value for t in test.table]
    baseline = json.loads((ROOT / "corpus" / "eval-baseline.json").read_text("utf-8"))
    assert list(tables[0]["Metric"]) == list(baseline["metrics"])
    assert list(tables[0]["Value"]) == [f"{m['value']:.4f}" for m in baseline["metrics"].values()]
    agent = json.loads((ROOT / "corpus" / "agent-eval-baseline.json").read_text("utf-8"))
    passed = [f"{a['passed']}/{a['of']}" for a in agent["axes"].values()]
    assert list(tables[1]["Passed"]) == passed
    items = baseline["items"]
    text = words(test)
    assert f"{sum(items.values())}/{len(items)} golden-set items pass" in text
    for name, ok in items.items():
        assert (name in text) == (not ok)


def test_no_number_is_typed_into_the_page() -> None:
    for source in (serve.SCRIPT, ROOT / "src" / "regcite" / "page.py"):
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


def test_missing_or_stale_numbers_are_said_on_the_page(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers, agent = service.figures
    gone = replace(agent, problem="gone")
    use(replace(service, figures=(replace(answers, stale=True), gone)))
    try:
        text = words(page())
    finally:
        use(None)
    assert "another corpus" in text
    assert "Not available. gone" in text


# The server.


# One for the module: Streamlit allows one runtime in a process.
@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(serve.web_app()) as open_client:
        yield open_client


def test_healthz_fails_until_the_index_is_loaded(client: TestClient, service: Service) -> None:
    use(None)
    assert client.get("/healthz").status_code == 503
    use(service)
    try:
        loaded = client.get("/healthz")
    finally:
        use(None)
    assert loaded.status_code == 200
    assert loaded.json()["passages"] == len(service.chunks)


def test_a_websocket_from_another_site_is_refused_without_a_lookup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[object] = []
    monkeypatch.setattr("streamlit.net_util.get_external_ip", lambda: attempts.append("ip"))
    with (
        pytest.raises(Exception) as refused,  # noqa: PT011 - starlette's WebSocketDisconnect
        client.websocket_connect("/_stcore/stream", headers={"origin": "http://evil.example"}),
    ):
        pass
    assert type(refused.value).__name__ == "WebSocketDisconnect"
    assert attempts == []


def test_streamlit_sends_nothing_home(client: TestClient) -> None:
    from streamlit import config

    for name, value in serve.SETTINGS.items():
        assert config.get_option(name) == value, name
    assert config.get_option("browser.gatherUsageStats") is False
    for path in ("/", "/healthz"):
        assert "connect-src 'self'" in client.get(path).headers["content-security-policy"]


# The command.


def test_port_is_honoured(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[str, int]] = []
    monkeypatch.setattr("regcite.page.open_service", lambda _root: service)
    monkeypatch.setattr(serve, "run", lambda _service, host, port: started.append((host, port)))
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


def test_an_index_that_cannot_be_built_is_an_error() -> None:
    def damaged(_chunks: list[Chunk]) -> HybridIndex:
        raise ValueError("x.npy is damaged; delete it")

    with pytest.raises(IndexProblem, match="damaged; delete it"):
        open_service(ROOT, damaged)

    def absent(_chunks: list[Chunk]) -> HybridIndex:
        raise ModelError("missing")

    with pytest.raises(ModelError):  # never a quiet fall back to lexical search
        open_service(ROOT, absent)


def test_the_page_libraries_are_named_when_absent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import regcite

    monkeypatch.delattr(regcite, "serve")
    monkeypatch.setitem(sys.modules, "regcite.serve", None)
    assert main(["serve"]) == 1
    assert "uv sync --extra serve" in capsys.readouterr().err


def test_the_real_server_starts_on_its_port_and_calls_nobody(hybrid_cache: None) -> None:
    """The real command in its own process, in which any connection out is refused and reported."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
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
        "sys.exit(main(['serve']))\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env={**os.environ, "PORT": str(port)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        health = {}
        for _ in range(240):
            assert process.poll() is None, "the server stopped"
            try:
                url = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(f"{url}/healthz", timeout=5) as response:  # noqa: S310
                    health = json.load(response)
                with urllib.request.urlopen(url, timeout=5) as response:
                    assert response.status == 200
                break
            except urllib.error.URLError:
                time.sleep(0.5)
        assert health.get("status") == "ok"
    finally:
        process.terminate()
        output, _ = process.communicate(timeout=30)
    assert "NETWORK" not in output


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
    assert "uv" not in re.sub(r"uvicorn", "", final).split()
    assert not any(re.match(r"(COPY|ADD) \. ", line) for line in lines)
    for name in re.findall(r"^COPY (?!--from)(.+) \S+$", text, re.MULTILINE):
        assert all((ROOT / source).exists() for source in name.split()), name


def test_the_build_context_leaves_out_data_and_history() -> None:
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {"data", "out", ".venv", ".git", ".env"} <= set(ignored)
    assert not any(line.startswith("!") for line in ignored)


def test_the_image_uses_the_uv_that_ci_uses() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    pinned = re.search(r'UV_VERSION: "([^"]+)"', workflow)
    assert pinned
    assert f"astral-sh/uv:{pinned[1]}@" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
