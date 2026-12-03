"""The golden-set check must be seen to fire, and the owner's set must pass it.

The harmless cases — a typo in an article number, a missing field, a duplicated
id — are the ones that would otherwise sit in the file looking authoritative and
quietly lower every score the project quotes.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_golden_set.py"


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_golden_set", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def checker() -> ModuleType:
    return _load_module()


@pytest.fixture(scope="module")
def known(checker: ModuleType) -> dict[str, set[str]]:
    found: dict[str, set[str]] = checker.paths_by_act(ROOT)
    return found


@pytest.fixture(scope="module")
def committed(checker: ModuleType) -> dict[str, Any]:
    loaded: dict[str, Any] = checker.load_set(ROOT / "corpus" / "golden-set.yaml")
    return loaded


def test_committed_golden_set_is_valid(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    assert checker.check_set(committed, known) == []


def test_committed_set_keeps_its_refusals(committed: dict[str, Any]) -> None:
    """A set that cannot refuse cannot measure refusing."""
    refusals = [item for item in committed["items"] if item["answerable"] is False]
    assert len(refusals) >= 2


def test_unknown_article_is_rejected(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    broken["items"][0]["cites"] = [{"act": "32015R0757", "path": "article 999(9)", "grade": 2}]
    problems = checker.check_set(broken, known)
    assert any("article 999(9)" in problem for problem in problems)
    assert any(broken["items"][0]["id"] in problem for problem in problems)


def test_missing_field_is_rejected(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    del broken["items"][1]["expected"]
    assert any("expected" in problem for problem in checker.check_set(broken, known))


def test_duplicate_id_is_rejected(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    broken["items"][1]["id"] = broken["items"][0]["id"]
    assert any("duplicate id" in problem for problem in checker.check_set(broken, known))


def test_unanswerable_item_must_not_cite(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    refusal = next(item for item in broken["items"] if item["answerable"] is False)
    refusal["cites"] = [{"act": "32015R0757", "path": "article 6(3)", "grade": 2}]
    assert any("must not cite" in problem for problem in checker.check_set(broken, known))


def test_answerable_item_must_cite(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    broken["items"][0]["cites"] = []
    assert any("must cite" in problem for problem in checker.check_set(broken, known))


def test_unknown_act_is_rejected(
    checker: ModuleType, committed: dict[str, Any], known: dict[str, set[str]]
) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    broken["items"][0]["cites"] = [{"act": "99999X9999", "path": "article 1", "grade": 2}]
    assert any("not in the manifest" in problem for problem in checker.check_set(broken, known))


def test_script_exits_non_zero_on_a_broken_set(tmp_path: Path, committed: dict[str, Any]) -> None:
    broken = yaml.safe_load(yaml.safe_dump(committed))
    broken["items"][0]["cites"] = [{"act": "32015R0757", "path": "article 999(9)", "grade": 2}]
    path = tmp_path / "broken-golden-set.yaml"
    path.write_text(yaml.safe_dump(broken, sort_keys=False), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout
    assert "article 999(9)" in result.stdout


def test_script_exits_zero_on_the_owner_set() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout
    assert "citations resolved" in result.stdout
