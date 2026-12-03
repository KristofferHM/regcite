from pathlib import Path

import pytest

from regcite.answer import load_acts
from regcite.corpus import load_manifest
from regcite.verify import ParsedAct

ROOT = Path(__file__).resolve().parent.parent
MRV = "32015R0757"


@pytest.fixture(scope="session")
def mrv_bytes() -> bytes:
    """The pinned MRV text. Absence is a failure, not a skip: run scripts/fetch_corpus.py."""
    path = ROOT / "data" / "raw" / f"{MRV}.txt"
    if not path.is_file():
        pytest.fail(f"{path} missing: run 'uv run python scripts/fetch_corpus.py'")
    return path.read_bytes()


@pytest.fixture(scope="session")
def acts() -> dict[str, ParsedAct]:
    """Every act ``regcite ask`` loads, by CELEX."""
    return {act.celex: act for act in load_acts(ROOT)}


@pytest.fixture(scope="session")
def mrv(mrv_bytes: bytes) -> ParsedAct:
    act = {a.celex: a for a in load_manifest(ROOT / "corpus" / "manifest.yaml")}[MRV]
    return ParsedAct.from_text(mrv_bytes.decode("utf-8"), MRV, act.version)
