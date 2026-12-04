"""The pinned embedding model: where it lives, and the one place that loads it.

The files are named by commit and checked by SHA-256, at download and again at every load.
Loading never downloads: fastembed is given a folder, which is its path without a hub lookup.
"""

import hashlib
import os
import sys
from collections.abc import Mapping, Sequence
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


def model_dir(cache: Path) -> Path:
    return cache / "models" / MODEL_REPO.replace("/", "--") / MODEL_REVISION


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
    """The pinned model on CPU, from files that are already there."""

    def __init__(self, folder: Path) -> None:
        if problems := check_model(folder):
            raise ModelError("; ".join(problems))
        # Imported here so that lexical search does not pay for loading onnxruntime.
        from fastembed import TextEmbedding

        self._model = TextEmbedding(
            MODEL_ID,
            specific_model_path=str(folder),
            local_files_only=True,
            providers=["CPUExecutionProvider"],
        )

    @property
    def identity(self) -> str:
        return (
            f"{MODEL_REPO}@{MODEL_REVISION} fastembed {version('fastembed')}"
            f" onnxruntime {version('onnxruntime')}"
        )

    def passages(self, texts: Sequence[str]) -> Vectors:
        # One at a time, so that a vector never depends on what else was in its batch.
        rows = list(self._model.embed(list(texts), batch_size=1))
        return np.array(rows, dtype=np.float32).reshape(len(texts), DIMENSION)

    def query(self, text: str) -> Vectors:
        return self.passages([QUERY_PREFIX + text])
