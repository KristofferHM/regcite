"""The README is run by strangers: every file its commands name must be in the checkout."""

import re

from regcite.providers import read_script
from tests.conftest import ROOT

README = ROOT / "README.md"


def test_every_script_and_example_the_readme_runs_is_committed() -> None:
    text = README.read_text(encoding="utf-8")
    named = set(re.findall(r"\b((?:scripts|examples)/[\w./-]+\.\w+)", text))
    assert "examples/agent-replies.json" in named
    assert not [path for path in sorted(named) if not (ROOT / path).is_file()]


def test_the_readme_agent_example_is_a_script_the_agent_can_read() -> None:
    steps = read_script(ROOT / "examples" / "agent-replies.json")
    assert steps
    final = steps[-1]
    assert not callable(final)
    assert final.content  # it ends with the final claims


def test_the_readme_links_the_rehearsed_demo() -> None:
    assert "[Demo](DEMO.md)" in README.read_text(encoding="utf-8")
    assert (ROOT / "DEMO.md").is_file()
