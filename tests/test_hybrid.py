"""Dense search, reciprocal rank fusion, and both together with the network cut off."""

import shutil
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Sequence
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pytest

from regcite.cli import main
from regcite.dense import DenseIndex
from regcite.hybrid import DEPTH, RRF_K, HybridIndex, load_hybrid, rrf
from regcite.model import (
    DIMENSION,
    FASTEMBED_VERSION,
    FILES,
    MODEL_ID,
    MODEL_REVISION,
    ModelError,
    OnnxEmbedder,
    Vectors,
    cache_dir,
    check_model,
    fetch_model,
    model_dir,
)
from regcite.parse import Chunk
from regcite.verify import ParsedAct
from tests.conftest import ROOT


def chunk(text: str, start: int, celex: str = "32015R0757") -> Chunk:
    return Chunk(celex, "v", str(start), f"article {start}", "", start, start + 1, text)


class Toy:
    """Vectors written by hand."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.asked: list[str] = []
        self.embedded = 0

    @property
    def identity(self) -> str:
        return "toy"

    def passages(self, texts: Sequence[str]) -> Vectors:
        self.embedded += len(texts)
        return np.array([self.vectors[t] for t in texts], dtype=np.float32)

    def query(self, text: str) -> Vectors:
        self.asked.append(text)
        return np.array([self.vectors[text]], dtype=np.float32)


# RRF.


def test_rrf_constant_is_the_published_one() -> None:
    assert RRF_K == 60


def test_rrf_matches_hand_computed_scores() -> None:
    """Lexical ranks A B C; dense ranks C A D. k = 60.

    A: lexical 1, dense 2:  1/61 + 1/62 = (62 + 61) / 3782 = 123/3782 = 0.0325225
    C: lexical 3, dense 1:  1/63 + 1/61 = (61 + 63) / 3843 = 124/3843 = 0.0322665
    B: lexical 2 only:      1/62                                      = 0.0161290
    D: dense 3 only:        1/63                                      = 0.0158730
    So A, C, B, D: second and first beats third and first; one list alone is worth half as much.
    """
    scores = rrf([["A", "B", "C"], ["C", "A", "D"]])
    assert sorted(scores, key=lambda name: -scores[name]) == ["A", "C", "B", "D"]
    assert scores["A"] == pytest.approx(float(Fraction(123, 3782)), abs=1e-15)
    assert scores["C"] == pytest.approx(float(Fraction(124, 3843)), abs=1e-15)
    assert scores["B"] == pytest.approx(0.0161290, abs=1e-7)
    assert scores["D"] == pytest.approx(0.0158730, abs=1e-7)


def test_rrf_refuses_a_ranking_that_repeats_an_id() -> None:
    with pytest.raises(ValueError, match="twice"):
        rrf([["A", "A"]])


# Dense.


def test_dense_orders_by_known_cosine() -> None:
    """Query (1, 0). Cosines: same direction 1; (0.8, 0.6) 0.8; (0, 1) 0; (-1, 0) -1."""
    toy = Toy({"q": [1, 0], "far": [0, 1], "near": [0.8, 0.6], "same": [1, 0], "anti": [-1, 0]})
    chunks = [chunk(t, i) for i, t in enumerate(["far", "near", "same", "anti"], 1)]
    hits = DenseIndex(chunks, toy).search("q")
    names = {c.chunk_id: c.text for c in chunks}
    assert [names[h.chunk_id] for h in hits] == ["same", "near", "far", "anti"]
    assert [h.score for h in hits] == pytest.approx([1.0, 0.8, 0.0, -1.0])
    assert len(DenseIndex(chunks, toy).search("q", limit=2)) == 2


def test_dense_ties_break_on_celex_then_position_whatever_the_input_order() -> None:
    toy = Toy({"q": [1, 0], "x": [0.6, 0.8]})
    chunks = [chunk("x", 9), chunk("x", 2), chunk("x", 5, "32003L0087")]
    expected = [chunks[2].chunk_id, chunks[1].chunk_id, chunks[0].chunk_id]
    for order in (chunks, chunks[::-1]):
        assert [h.chunk_id for h in DenseIndex(order, toy).search("q")] == expected


def test_dense_nothing_to_search_for() -> None:
    index = DenseIndex([chunk("x", 1)], Toy({"x": [1, 0]}))
    assert index.search("  ") == []
    with pytest.raises(ValueError, match="limit"):
        index.search("x", limit=0)


def test_damaged_vectors_are_an_error_that_names_the_file(tmp_path: Path) -> None:
    toy = Toy({"x": [1, 0]})
    DenseIndex([chunk("x", 1)], toy, tmp_path)
    (file,) = tmp_path.iterdir()
    for content in (b"", b"not vectors"):
        file.write_bytes(content)
        with pytest.raises(ValueError, match="delete it"):
            DenseIndex([chunk("x", 1)], toy, tmp_path)


@pytest.mark.parametrize("bad", [[[1.0, 0.0]], [[1.0, 0.0], [float("nan"), 0.0]]])
def test_dense_refuses_bad_vectors(bad: list[list[float]]) -> None:
    class Bad(Toy):
        def passages(self, texts: Sequence[str]) -> Vectors:
            return np.array(bad, dtype=np.float32)

    with pytest.raises(ValueError, match="vector"):
        DenseIndex([chunk("x", 1), chunk("y", 2)], Bad({}))


def test_vectors_are_computed_once_and_again_when_a_text_changes(tmp_path: Path) -> None:
    toy = Toy({"q": [1, 0], "x": [1, 0], "y": [0, 1]})
    first = DenseIndex([chunk("x", 1)], toy, tmp_path).search("q")
    assert DenseIndex([chunk("x", 1)], toy, tmp_path).search("q") == first
    assert toy.embedded == 1
    DenseIndex([chunk("y", 1)], toy, tmp_path)
    assert toy.embedded == 2


# Hybrid, with vectors written by hand.


def test_every_fused_hit_records_both_ranks() -> None:
    """Query "ship". Lexical: "ship" (shorter), then "ship port". Dense (DEPTH cut to 3 chunks):
    "vessel" 1.0, "ship port" 0.8, "ship" 0.6, so "vessel" is found by dense search only.

    "ship":      lexical 1, dense 3: 1/61 + 1/63 = 124/3843 = 0.0322665
    "ship port": lexical 2, dense 2: 1/62 + 1/62 = 1/31     = 0.0322581
    "vessel":    dense 1 only:       1/61                   = 0.0163934
    """
    toy = Toy({"ship": [0.6, 0.8], "ship port": [0.8, 0.6], "vessel": [1, 0]})

    class Asked(Toy):
        def query(self, text: str) -> Vectors:
            return np.array([[1, 0]], dtype=np.float32)

    chunks = [chunk("ship", 1), chunk("ship port", 2), chunk("vessel", 3)]
    hits = HybridIndex(chunks, Asked(toy.vectors)).search("ship")
    assert [(h.article, h.lexical_rank, h.dense_rank) for h in hits] == [
        ("1", 1, 3),
        ("2", 2, 2),
        ("3", None, 1),
    ]
    assert [h.score for h in hits] == pytest.approx([124 / 3843, 1 / 31, 1 / 61], abs=1e-15)


def test_fused_ties_are_deterministic() -> None:
    """Ranks (1, 2) against (2, 1) are equal, so the earlier in the act wins."""
    vectors = {"q": [1.0, 0.0], "q q z": [0.8, 0.6], "q z z": [1.0, 0.0]}
    for texts, expected in ((("q q z", "q z z"), "1"), (("q z z", "q q z"), "1")):
        chunks = [chunk(t, i) for i, t in enumerate(texts, 1)]
        for order in (chunks, chunks[::-1]):
            hits = HybridIndex(order, Toy(vectors)).search("q")
            assert hits[0].score == hits[1].score
            assert {(h.lexical_rank, h.dense_rank) for h in hits} == {(1, 2), (2, 1)}
            assert hits[0].article == expected


def test_article_reference_is_looked_up_not_guessed() -> None:
    toy = Toy({"a": [1, 0], "b": [0, 1]})
    index = HybridIndex([chunk("a", 1), chunk("b", 2)], toy)
    hits = index.search("Article 2")
    assert [(h.article, h.lexical_rank, h.dense_rank) for h in hits] == [("2", 1, None)]
    assert index.search("Article 99") == []
    assert toy.asked == []


def test_fewer_hits_are_the_first_of_more(acts: dict[str, ParsedAct], hybrid: HybridIndex) -> None:
    full = hybrid.search("penalty for a ship without enough allowances", limit=50)
    assert hybrid.search("penalty for a ship without enough allowances", limit=3) == full[:3]


# The real model.


@pytest.fixture(scope="session")
def hybrid(acts: dict[str, ParsedAct]) -> HybridIndex:
    if problems := check_model(model_dir(cache_dir())):
        pytest.fail(f"{problems}: run 'uv run python scripts/fetch_model.py'")
    return load_hybrid(c for act in acts.values() for c in act.chunks)


def test_pins_agree_with_each_other() -> None:
    assert version("fastembed") == FASTEMBED_VERSION
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    name = MODEL_ID.split("/")[1]
    assert f"key: model-{name}-{MODEL_REVISION}-fastembed-{FASTEMBED_VERSION}" in workflow


def test_model_gives_unit_vectors_and_knows_a_paraphrase(hybrid: HybridIndex) -> None:
    embedder = OnnxEmbedder(model_dir(cache_dir()))
    texts = ["The vessel was fined.", "Bananas are yellow."]
    vectors = embedder.passages(texts)
    assert vectors.shape == (2, DIMENSION)
    assert np.linalg.norm(vectors, axis=1) == pytest.approx([1, 1], abs=1e-5)
    # No word in common with the first text.
    fined, bananas = vectors @ embedder.query("penalty imposed on a ship")[0]
    assert fined > bananas
    # A vector does not depend on its neighbours.
    assert (embedder.passages(texts[:1])[0] == vectors[0]).all()


def test_real_hits_hold_both_ranks_and_the_fused_score(hybrid: HybridIndex) -> None:
    hits = hybrid.search("What happens if a vessel is not compliant?", limit=100)
    for hit in hits:
        ranks = [r for r in (hit.lexical_rank, hit.dense_rank) if r is not None]
        assert ranks
        assert all(1 <= r <= DEPTH for r in ranks)
        assert hit.score == pytest.approx(sum(1 / (60 + r) for r in ranks), abs=1e-15)
    assert any(h.lexical_rank is None for h in hits)
    assert any(h.dense_rank is None for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert hits == hybrid.search("What happens if a vessel is not compliant?", limit=100)


def test_no_network_hybrid_search_still_works(
    acts: dict[str, ParsedAct], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = []

    def blocked(*args: object, **_kwargs: object) -> None:
        attempts.append(args)
        raise OSError("network cut off")

    # Only the pinned files: no other cache that a hub client could quietly fall back on.
    folder = tmp_path / "model"
    folder.mkdir()
    for name in FILES:
        shutil.copy(model_dir(cache_dir()) / name, folder / name)

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    chunks = [c for c in acts["32023R1805"].chunks if c.article == "23"]
    # Loads the model and embeds, with nothing cached but the model.
    index = HybridIndex(chunks, OnnxEmbedder(folder), tmp_path / "vectors")
    hits = index.search("fine for a vessel that missed its target")
    assert any(h.dense_rank == 1 for h in hits)
    assert attempts == []
    assert {p.name for p in folder.iterdir()} == set(FILES)


def test_fresh_process_searches_with_the_network_cut_off(hybrid: HybridIndex) -> None:
    """Everything, imports included, in a process whose sockets are refused by the interpreter.

    The audit hook sees every connection and name lookup that Python makes, whoever makes it.
    """
    script = (
        "import sys\n"
        "def hook(event, args):\n"
        "    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):\n"
        "        print('NETWORK', event, args, file=sys.stderr)\n"
        "        raise OSError('network cut off')\n"
        "sys.addaudithook(hook)\n"
        "from regcite.cli import main\n"
        "sys.exit(main(['search', 'penalty for a ship', '--limit', '3']))\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, cwd=ROOT, text=True)
    assert done.returncode == 0, done.stderr
    assert "NETWORK" not in done.stderr
    assert len(done.stdout.splitlines()) == 4


# The model files.


def test_missing_model_is_an_error_that_says_what_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REGCITE_CACHE", str(tmp_path))
    assert main(["search", "ship"]) == 1
    assert "fetch_model.py" in capsys.readouterr().err


def test_altered_model_is_refused_at_load(tmp_path: Path) -> None:
    for name in FILES:
        (tmp_path / name).write_bytes(b"not the model")
    with pytest.raises(ModelError, match="not the pinned file"):
        OnnxEmbedder(tmp_path)


def test_fetch_writes_nothing_that_does_not_match(tmp_path: Path) -> None:
    asked = []

    def get(url: str) -> bytes:
        asked.append(url)
        return b"not the model"

    problems = fetch_model(tmp_path / "m", get)
    assert len(problems) == len(FILES)
    assert all("digest mismatch" in p for p in problems)
    assert not (tmp_path / "m").exists()
    assert all(MODEL_REVISION in url and url.startswith("https://") for url in asked)


def test_cache_is_outside_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REGCITE_CACHE", raising=False)
    assert ROOT not in cache_dir().resolve().parents
