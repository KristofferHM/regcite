"""The pinned embedding models: where they live, and the one place that loads them.

The files are named by commit and checked by SHA-256, at download and again at every load.
Loading never downloads: fastembed is given a folder, which is its path without a hub lookup.

``ENGLISH`` (bge-small-en-v1.5) is the default everywhere and is exactly the model that was here
before A2: its constants, its folder and its identity are unchanged, so its vectors are too.
``MULTILINGUAL`` (paraphrase-multilingual-MiniLM-L12-v2) is A2's, for questions asked in another
language than the acts' (docs/SWEDISH.md); it is used only where it is asked for.
"""

import hashlib
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from regcite.corpus import CorpusError, Download, download

Vectors = NDArray[np.float32]

MODEL_ID = "BAAI/bge-small-en-v1.5"
MODEL_REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"  # the ONNX export fastembed uses, MIT
MODEL_REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
DIMENSION = 384
FASTEMBED_VERSION = "0.9.1"
# What the BGE authors put in front of a short query; passages get nothing.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
FILES = {
    "config.json": "13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd",
    "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    "special_tokens_map.json": "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53",
}


# A2: the multilingual model, the quantized ONNX export fastembed 0.9.1 lists for it (Apache-2.0).
# 384 dimensions, as the English one; it reads at most 128 tokens of a passage (English: 512),
# so a long passage is embedded by its opening alone. No prefixes: the model card sets none.
MULTILINGUAL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MULTILINGUAL_REPO = "Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
MULTILINGUAL_REVISION = "faf4aa4225822f3bc6376869cb1164e8e3feedd0"
MULTILINGUAL_FILES = {
    "config.json": "c8ec081fdad2df991bf5abbf18418fec7a5cdaa421f60ffb060a30040b8c376f",
    "model_optimized.onnx": "634d0f66c29dc934c8fa72b8a4fe91dd4d420a22f1d82a241058d4316e659a99",
    "special_tokens_map.json": "8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835",
    "tokenizer.json": "fa685fc160bbdbab64058d4fc91b60e62d207e8dc60b9af5c002c5ab946ded00",
    "tokenizer_config.json": "0666eebf692422757e1dddf3c9fb1ded73ba3dc726c5828671fc89e45bf3609f",
}


@dataclass(frozen=True)
class DenseModel:
    """One pinned embedding model: what fastembed calls it, where it comes from, how it is asked."""

    key: str  # what a flag names it by
    model_id: str
    repo: str
    revision: str
    dimension: int
    files: Mapping[str, str] = field(repr=False)
    query_prefix: str
    max_tokens: int  # of a passage, as fastembed truncates it


ENGLISH = DenseModel(
    "english", MODEL_ID, MODEL_REPO, MODEL_REVISION, DIMENSION, FILES, QUERY_PREFIX, 512
)
MULTILINGUAL = DenseModel(
    "multilingual",
    MULTILINGUAL_ID,
    MULTILINGUAL_REPO,
    MULTILINGUAL_REVISION,
    384,
    MULTILINGUAL_FILES,
    "",
    128,
)
# A2, measured and not shipped: the larger multilingual model fastembed 0.9.1 lists, which reads
# 512 tokens of a passage. 1.1 GB on disk, too large for the 1 GiB container beside the rest; it is
# here so that "would a bigger model close the gap?" has a measured answer (docs/SWEDISH.md).
MULTILINGUAL_LARGE = DenseModel(
    "multilingual-large",
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    "Xenova/paraphrase-multilingual-mpnet-base-v2",  # ONNX export of the Apache-2.0 model
    "e5d116277351513fd260955ece953ecddde7046e",
    768,
    {
        "config.json": "14533f158fb2476510b3a83256386b983daa8cfa799ea35217c89947be63835e",
        "onnx/model.onnx": "92f682c55d39e728187c6bffd488f17462d4e05e3c5fe86ef9ba6f38d66122ed",
        "special_tokens_map.json": (
            "06e405a36dfe4b9604f484f6a1e619af1a7f7d09e34a8555eb0b77b66318067f"
        ),
        "tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
        "tokenizer_config.json": (
            "efb5c0d09722e5fe59a462cd2a9976ee216d55b037597d997cd3fe833216da15"
        ),
    },
    "",
    512,
)
DENSE_MODELS = {m.key: m for m in (ENGLISH, MULTILINGUAL, MULTILINGUAL_LARGE)}


class ModelError(Exception):
    """The model files are missing or not the pinned ones."""


class Embedder(Protocol):
    """Turns text into unit vectors, one row per text."""

    @property
    def identity(self) -> str:
        """Changes whenever the same text could get another vector."""

    def passages(self, texts: Sequence[str]) -> Vectors: ...

    def query(self, text: str) -> Vectors: ...


def cache_dir() -> Path:
    """Outside the repository: $REGCITE_CACHE, or the platform's cache folder."""
    if chosen := os.environ.get("REGCITE_CACHE"):
        return Path(chosen)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "regcite"


def model_dir(cache: Path, model: DenseModel = ENGLISH) -> Path:
    return cache / "models" / model.repo.replace("/", "--") / model.revision


def check_model(folder: Path, files: Mapping[str, str] = FILES) -> list[str]:
    """One problem per file that is missing or altered. Never touches the network."""
    problems = []
    for name, sha256 in files.items():
        path = folder / name
        if not path.is_file():
            problems.append(f"missing {path}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
            problems.append(f"{path} is not the pinned file")
    return problems


def fetch_model(
    folder: Path,
    get: Download = download,
    files: Mapping[str, str] = FILES,
    source: str = f"{MODEL_REPO}/resolve/{MODEL_REVISION}",
) -> list[str]:
    """Download what is missing or altered; write only what matches its digest. ``files`` maps
    a path inside ``source`` (a Hugging Face repository at a commit) to its SHA-256."""
    problems = []
    for name, sha256 in files.items():
        path = folder / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
            continue
        url = f"https://huggingface.co/{source}/{name}"
        try:
            content = get(url)
        except (OSError, CorpusError) as error:
            problems.append(f"{name}: fetch failed: {error}")
            continue
        if hashlib.sha256(content).hexdigest() != sha256:
            problems.append(f"{name}: digest mismatch, nothing written")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(content)
        partial.replace(path)
    return problems


class OnnxEmbedder:
    """A pinned model on CPU, from files that are already there; the English one unless told."""

    def __init__(self, folder: Path, model: DenseModel = ENGLISH) -> None:
        if problems := check_model(folder, model.files):
            raise ModelError("; ".join(problems))
        # Imported here so that lexical search does not pay for loading onnxruntime.
        from fastembed import TextEmbedding

        self.model = model
        self._model = TextEmbedding(
            model.model_id,
            specific_model_path=str(folder),
            local_files_only=True,
            providers=["CPUExecutionProvider"],
        )

    @property
    def identity(self) -> str:
        return (
            f"{self.model.repo}@{self.model.revision} fastembed {version('fastembed')}"
            f" onnxruntime {version('onnxruntime')}"
        )

    def passages(self, texts: Sequence[str]) -> Vectors:
        # One at a time, so that a vector never depends on what else was in its batch.
        rows = list(self._model.embed(list(texts), batch_size=1))
        return np.array(rows, dtype=np.float32).reshape(len(texts), self.model.dimension)

    def query(self, text: str) -> Vectors:
        return self.passages([self.model.query_prefix + text])
