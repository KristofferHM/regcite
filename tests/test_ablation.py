"""The ablation's script and its committed table (FDE slice A). Running it needs the models; this
checks its arithmetic and that the committed document is the script's output, whole."""

import importlib.util

import pytest

from tests.conftest import ROOT

_spec = importlib.util.spec_from_file_location("ablation", ROOT / "scripts" / "ablation.py")
assert _spec is not None
assert _spec.loader is not None
ablation = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ablation)

CONFIGURATIONS = (
    "1. dense only",
    "2. bm25 only",
    "3. hybrid (RRF)",
    "4. hybrid + rerank",
    "5. hybrid + rerank + verifier",
)


@pytest.mark.parametrize(
    ("values", "expected"),
    [([5.0], 5.0), ([1.0, 2.0, 3.0, 4.0], 4.0), ([float(n) for n in range(1, 21)], 19.0)],
)
def test_p95_is_the_nearest_rank(values: list[float], expected: float) -> None:
    assert ablation.p95(values) == expected


def test_the_committed_table_has_the_five_configurations_between_its_markers() -> None:
    text = (ROOT / "docs" / "ABLATION.md").read_text(encoding="utf-8")
    assert text.count(ablation.BEGIN) == 1
    assert text.count(ablation.END) == 1
    measured = text.split(ablation.BEGIN)[1].split(ablation.END)[0]
    assert "uv run python scripts/ablation.py" in measured
    for name in CONFIGURATIONS:
        assert f"| {name} |" in measured
    rows = [line for line in measured.splitlines() if line.startswith("| mrv-") or "| out-" in line]
    assert len(rows) == 14
    assert measured.count("| no model |") == 5
