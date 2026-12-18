"""Every ADR says what became of it: a ``proposed`` one must not reach a tag unnoticed."""

import re
from pathlib import Path

import pytest

from tests.conftest import ROOT

ADRS = sorted((ROOT / "docs" / "adr").iterdir())
SETTLED = re.compile(r"(?:accepted|superseded|rejected)\b")


def test_there_are_adrs_to_check() -> None:
    assert len(ADRS) >= 11


@pytest.mark.parametrize("adr", ADRS, ids=lambda p: p.stem)
def test_every_adr_is_settled(adr: Path) -> None:
    found = re.findall(r"^Status: (.*)$", adr.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(found) == 1, "one status line, no more"
    assert SETTLED.match(found[0]), f"unsettled status: {found[0]!r}"
