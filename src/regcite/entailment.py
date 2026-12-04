"""E10c: a second, larger cross-encoder, measured as the supervisor's auditor and not shipped.

``BAAI/bge-reranker-base`` (XLM-RoBERTa base, MIT), the ONNX export in the model's own repository,
run by fastembed on CPU (no torch). Pinned like the embedder and the reranker: named by commit,
checked by SHA-256 at download and at every load, fetched once outside the repository with
``uv run python scripts/fetch_model.py --entailment``, never on the answer path.

A calibration-only model. It is loaded only by ``scripts/calibrate_entailment.py``; nothing in the
answer path imports this module, no test loads the model, and CI does not cache it. The measurement
did not separate the labelled pairs, so ``AUDITOR`` stays "coverage" (docs/AGENT-EVAL.md,
"Entailment").
"""

from pathlib import Path

from regcite.rerank import OnnxReranker

ENTAILMENT_ID = "BAAI/bge-reranker-base"
ENTAILMENT_REVISION = "2cfc18c9415c912f9d8155881c133215df768a70"
ENTAILMENT_FILES = {
    "config.json": "289adf7ada1eb6b4afa7589a48a032d45a076cf2e46dcdb3b4cabc33be14f708",
    "onnx/model.onnx": "15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b",
    "special_tokens_map.json": "d5469a60db23249c7f8945013d78df30b44b6bf686c6bb4740f4223f77b1b535",
    "tokenizer.json": "9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e",
    "tokenizer_config.json": "a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b",
}
FETCH = "uv run python scripts/fetch_model.py --entailment"

# What the supervisor's auditor decides with: "coverage" (``Answerer.supports``) until a
# cross-encoder's threshold separates the labelled pairs (docs/AGENT-EVAL.md, "Entailment").
AUDITOR = "coverage"


def entailment_dir(cache: Path) -> Path:
    return cache / "models" / ENTAILMENT_ID.replace("/", "--") / ENTAILMENT_REVISION


def load_entailment(cache: Path) -> OnnxReranker:
    return OnnxReranker(entailment_dir(cache), ENTAILMENT_ID, ENTAILMENT_REVISION, ENTAILMENT_FILES)
