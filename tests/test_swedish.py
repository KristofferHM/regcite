"""Swedish questions (A2): the Swedish set is the English one translated, the English path is
what it was, and what the measurement found is held: the multilingual model ranks a Swedish
question's article where the English model cannot, and the answer path still refuses every
Swedish question. Needs the English and the multilingual model: scripts/fetch_model.py, and again
with --multilingual."""

import importlib.util
import json
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
import yaml

from regcite.answer import Answerer, RefusalReason, Status
from regcite.hybrid import HybridIndex, load_hybrid
from regcite.model import (
    DENSE_MODELS,
    DIMENSION,
    ENGLISH,
    FILES,
    MODEL_ID,
    MODEL_REPO,
    MODEL_REVISION,
    MULTILINGUAL,
    MULTILINGUAL_LARGE,
    QUERY_PREFIX,
    OnnxEmbedder,
    cache_dir,
    check_model,
    model_dir,
)
from regcite.parse import in_unit
from regcite.profiles import PROFILES
from regcite.verify import ParsedAct
from tests.conftest import ROOT

SWEDISH = ROOT / "corpus" / "golden-sv.yaml"
ENGLISH_SETS = (ROOT / "corpus" / "golden-set.yaml", ROOT / "corpus" / "golden-annex.yaml")
RECORD = ROOT / "corpus" / "swedish.json"
MRV = "32015R0757"
# mrv-06 in Swedish. Its required unit is MRV Article 7(2).
WHEN_TO_MODIFY = "När måste ett företag ändra sin övervakningsplan?"


def _items(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))["items"]
    return items


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("swedish", ROOT / "scripts" / "swedish.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The set.


def test_the_swedish_set_is_the_english_set_with_its_questions_translated() -> None:
    english = [
        {**item, "annexes": path.name == "golden-annex.yaml"}
        for path in ENGLISH_SETS
        for item in _items(path)
    ]
    swedish = _items(SWEDISH)
    assert [i["id"] for i in swedish] == [i["id"] for i in english]
    assert len(swedish) == 17
    for sv, en in zip(swedish, english, strict=True):
        assert sv["answerable"] == en["answerable"], sv["id"]
        assert sv["cites"] == en["cites"], sv["id"]  # the same required units, unchanged
        assert bool(sv.get("annexes")) == en["annexes"], sv["id"]
        assert sv["question"] != en["question"], sv["id"]
    head = SWEDISH.read_text(encoding="utf-8").split("version:", 1)[0]
    assert "machine-drafted" in head
    assert "NOT YET REVIEWED" in head
    assert "not authority" in head


# The English path is what it was.


def test_the_english_model_is_the_one_pinned_before() -> None:
    assert ENGLISH.model_id == MODEL_ID == "BAAI/bge-small-en-v1.5"
    assert (ENGLISH.repo, ENGLISH.revision) == (MODEL_REPO, MODEL_REVISION)
    assert ENGLISH.files is FILES
    assert (ENGLISH.dimension, ENGLISH.query_prefix) == (DIMENSION, QUERY_PREFIX)
    cache = cache_dir()
    assert model_dir(cache) == model_dir(cache, ENGLISH)
    assert (
        model_dir(cache) == cache / "models" / "Qdrant--bge-small-en-v1.5-onnx-Q" / MODEL_REVISION
    )
    assert set(DENSE_MODELS) == {"english", "multilingual", "multilingual-large"}


def test_the_english_identity_and_so_its_vectors_are_unchanged(acts: dict[str, ParsedAct]) -> None:
    """The identity names the vectors' cache file: the same string, the same vectors."""
    before = (
        f"{MODEL_REPO}@{MODEL_REVISION} fastembed {version('fastembed')}"
        f" onnxruntime {version('onnxruntime')}"
    )
    assert OnnxEmbedder(model_dir(cache_dir())).identity == before
    index = load_hybrid(c for act in acts.values() for c in act.chunks)
    assert index.embedder == before


# What was measured.


@pytest.fixture(scope="module")
def multilingual(acts: dict[str, ParsedAct]) -> HybridIndex:
    folder = model_dir(cache_dir(), MULTILINGUAL)
    if problems := check_model(folder, MULTILINGUAL.files):
        pytest.fail(f"{problems}: run 'uv run python scripts/fetch_model.py --multilingual'")
    embedder = OnnxEmbedder(folder, MULTILINGUAL)
    chunks = [c for act in acts.values() for c in act.chunks]
    return HybridIndex(chunks, embedder, PROFILES["maritime"].vectors(cache_dir()))


def _rank(index: HybridIndex, question: str, unit: str) -> int | None:
    hits = index.search(question, 100)
    return next(
        (n for n, h in enumerate(hits, 1) if h.celex == MRV and in_unit(h.path, unit)), None
    )


def test_a_swedish_question_finds_its_article_with_the_multilingual_model(
    multilingual: HybridIndex,
) -> None:
    rank = _rank(multilingual, WHEN_TO_MODIFY, "article 7(2)")
    assert rank is not None
    assert rank <= 3


def test_with_the_english_model_the_same_swedish_question_misses_it(
    acts: dict[str, ParsedAct],
) -> None:
    """Why a multilingual model was measured at all: BM25 matches no Swedish word, and the English
    model does not place the article in the first ten."""
    english = load_hybrid(c for act in acts.values() for c in act.chunks)
    rank = _rank(english, WHEN_TO_MODIFY, "article 7(2)")
    assert rank is None or rank > 10
    assert _rank(english, "When must a company modify its monitoring plan?", "article 7(2)") == 1


def test_the_answer_path_refuses_a_swedish_question_whatever_ranks_it(
    acts: dict[str, ParsedAct], multilingual: HybridIndex
) -> None:
    """The finding that keeps the flag from shipping: the scope check is on English words, so a
    Swedish question is refused before any ranking is read, with either model."""
    for loader in (None, lambda _: multilingual):
        answer = Answerer(acts.values(), loader, None, PROFILES["maritime"].naming).ask(
            WHEN_TO_MODIFY
        )
        assert answer.status is Status.REFUSED
        assert answer.refusal is not None
        assert answer.refusal.reason is RefusalReason.OUT_OF_SCOPE
        assert "övervakningsplan" in answer.refusal.explanation


def test_the_larger_model_is_measured_and_not_fetched_for_the_image() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--multilingual-large" not in workflow
    assert "--multilingual" not in dockerfile  # no multilingual path ships
    assert MULTILINGUAL_LARGE.max_tokens == 512
    assert MULTILINGUAL.max_tokens == 128


# The record and the doc.


def test_the_record_holds_the_finding() -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    configurations = record["configurations"]
    shipped = configurations["en/english"]
    assert shipped["answer"]["items_passed"] == [16, 17]
    baseline = json.loads((ROOT / "corpus" / "eval-baseline.json").read_text(encoding="utf-8"))
    for item in shipped["items"]:
        if item["id"] in baseline["items"]:  # the 14; the annex 3 are scored with annexes on
            assert item["passed"] == baseline["items"][item["id"]], item["id"]
    for key in ("sv/english", "sv/multilingual", "sv/multilingual-large"):
        answered = [i for i in configurations[key]["items"] if i["answerable"] and i["passed"]]
        assert answered == [], key
    gain = configurations["sv/multilingual"]["retrieval"]["hybrid"]
    failing = configurations["sv/english"]["retrieval"]["hybrid"]
    assert gain["mrr"] > failing["mrr"]
    assert gain["recall@10"] < shipped["retrieval"]["hybrid"]["recall@10"]  # the gap is not closed


def test_the_doc_is_the_record() -> None:
    found, wanted = _script().current_block()
    assert found == wanted
