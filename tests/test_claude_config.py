"""The Claude Code configuration in .claude/ holds what docs/WORKING-WITH-CLAUDE.md says of it: the
settings parse, the secrets are denied and never allowed, every path-scoped rule is short and its
globs are real, the hook formats the one edited file, and the unattended skill cannot ask."""

import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.conftest import ROOT

CLAUDE = ROOT / ".claude"
SETTINGS = CLAUDE / "settings.json"
RULES = sorted((CLAUDE / "rules").glob("*.md"))
HOOK = CLAUDE / "hooks" / "ruff.sh"
SKILL = CLAUDE / "skills" / "unattended" / "SKILL.md"
NOT_TRACKED = {
    "data/**"
}  # fetched into data/raw, ignored by git: real, but matches no tracked file


def _settings() -> dict[str, Any]:
    settings: dict[str, Any] = json.loads(SETTINGS.read_text(encoding="utf-8"))
    return settings


def _frontmatter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path.name
    front: dict[str, Any] = yaml.safe_load(text.split("---\n", 2)[1])
    return front


def _tracked() -> list[str]:
    done = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.splitlines()


def test_the_settings_parse_and_name_the_hook() -> None:
    settings = _settings()
    [entry] = settings["hooks"]["PostToolUse"]
    assert entry["matcher"] == "Edit|Write"
    [hook] = entry["hooks"]
    assert hook["type"] == "command"
    assert ".claude/hooks/ruff.sh" in hook["command"]
    assert HOOK.is_file()


def test_the_key_files_are_denied_and_no_allow_entry_touches_them() -> None:
    permissions = _settings()["permissions"]
    for denied in ("Read(./.env.local)", "Read(./.env.*)", "Bash(rm -rf*)"):
        assert denied in permissions["deny"]
    assert not [entry for entry in permissions["allow"] if ".env" in entry]


def test_the_baseline_cannot_be_rewritten_through_the_allowlist() -> None:
    permissions = _settings()["permissions"]
    assert "Bash(uv run regcite *)" in permissions["allow"]
    assert "Bash(*--write-baseline*)" in permissions["deny"]  # deny wins over allow


@pytest.mark.parametrize("rule", RULES, ids=[r.name for r in RULES])
def test_every_rule_is_short_and_scoped_to_files_that_exist(rule: Path) -> None:
    assert len(rule.read_text(encoding="utf-8").splitlines()) <= 30
    paths = _frontmatter(rule)["paths"]
    assert isinstance(paths, list)
    assert paths
    tracked = _tracked()
    for glob in paths:
        assert isinstance(glob, str), glob
        assert glob.strip() == glob
        assert glob
        assert "\\" not in glob  # forward slashes, as git and Claude Code read them
        assert not glob.startswith(("/", "./"))
        assert ".." not in glob.split("/")
        assert glob.count("[") == glob.count("]")
        assert glob.count("{") == glob.count("}")
        re.compile(fnmatch.translate(glob))
        if glob not in NOT_TRACKED:
            assert fnmatch.filter(tracked, glob), f"{rule.name}: {glob} matches no tracked file"


def test_the_four_rules_are_the_ones_described() -> None:
    assert [r.name for r in RULES] == ["corpus.md", "docs.md", "evidence.md", "tests.md"]


def test_the_unattended_skill_cannot_ask() -> None:
    front = _frontmatter(SKILL)
    assert front["name"] == "unattended"
    assert front["disallowed-tools"] == "AskUserQuestion"
    assert "DECISIONS-PENDING.md" in SKILL.read_text(encoding="utf-8")


def test_every_brief_is_committed_where_the_doc_says() -> None:
    briefs = sorted(p.name for p in (ROOT / "docs" / "briefs").glob("*.md"))
    assert "claude-config.md" in briefs
    doc = (ROOT / "docs" / "WORKING-WITH-CLAUDE.md").read_text(encoding="utf-8")
    assert "docs/briefs/" in doc


# The hook, run as Claude Code runs it: its JSON on stdin, the project directory in the env.


def _hook(path: Path) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")  # on PATH: on Windows, git-bash rather than System32's WSL bash
    assert bash is not None, "the hook needs bash: git-bash on Windows"
    payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(path)}})
    return subprocess.run(
        [bash, str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)},
        timeout=120,
    )


def test_the_hook_formats_and_fixes_the_edited_file_and_says_nothing(tmp_path: Path) -> None:
    edited = tmp_path / "messy.py"
    edited.write_bytes(b'import os\nx = {"a":1,  "b":2}\n')
    done = _hook(edited)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert edited.read_bytes() == b'x = {"a": 1, "b": 2}\n'  # unused import gone, then reformatted


def test_the_hook_leaves_other_files_alone(tmp_path: Path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"import os\nx = {'a':1}\n")
    done = _hook(notes)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert notes.read_bytes() == b"import os\nx = {'a':1}\n"


def test_the_hook_exits_2_with_what_ruff_cannot_fix(tmp_path: Path) -> None:
    broken = tmp_path / "broken.py"
    broken.write_bytes(b"def f():\n    return undefined_name\n")
    done = _hook(broken)
    assert done.returncode == 2
    assert "F821" in done.stderr


# The agents adapted from claude-code-best-practice (docs/ATTRIBUTION.md), and what they said.

AGENTS = sorted((CLAUDE / "agents").glob("*.md"))
READ_ONLY = {"Read", "Grep", "Glob"}
SOURCES = {
    "rules-check.md": "rpi/constitutional-validator.md",
    "brief-check.md": "rpi/requirement-parser.md",
}
FIXTURES = ROOT / "tests" / "fixtures"


def test_the_two_agents_are_the_ones_described() -> None:
    assert [a.name for a in AGENTS] == sorted(SOURCES)


@pytest.mark.parametrize("agent", AGENTS, ids=[a.name for a in AGENTS])
def test_every_agent_is_read_only_short_and_names_its_source(agent: Path) -> None:
    lines = agent.read_text(encoding="utf-8").splitlines()
    assert len(lines) < 60
    front = _frontmatter(agent)
    assert front["name"] == agent.stem
    assert front["description"].strip()
    tools = {t.strip() for t in front["tools"].split(",")}
    assert tools <= READ_ONLY, tools - READ_ONLY
    after = lines[lines.index("---", 1) + 1]  # the line under the frontmatter
    assert after.startswith("<!-- Adapted from claude-code-best-practice")
    assert SOURCES[agent.name] in after
    assert "docs/ATTRIBUTION.md" in after


def test_the_attribution_carries_the_licence_of_the_adapted_work() -> None:
    text = (ROOT / "docs" / "ATTRIBUTION.md").read_text(encoding="utf-8")
    for line in (
        "MIT License",
        "Copyright (c) 2025-2026 Shayan Rais",
        "The above copyright notice and this permission notice shall be included in all",
        'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR',
    ):
        assert line in text
    for source in SOURCES.values():
        assert source in text


def _verdict(result: Path) -> str:
    [line] = [x for x in result.read_text(encoding="utf-8").splitlines() if x.startswith("VERDICT")]
    return line


def test_rules_check_fails_the_bad_change_citing_the_rules_it_breaks() -> None:
    """A weakened test and a digest written by a script: both must FAIL, each with its rule."""
    result = FIXTURES / "rules-check" / "bad-change.result.md"
    assert _verdict(result).startswith("VERDICT: FAIL")
    failed = [x for x in result.read_text(encoding="utf-8").splitlines() if "| FAIL |" in x]
    assert any(".claude/rules/tests.md" in x and "test_verify.py" in x for x in failed)
    assert any(".claude/rules/corpus.md" in x and "fetch_corpus.py" in x for x in failed)


def test_rules_check_passes_a_real_change_that_keeps_the_rules() -> None:
    [result] = (FIXTURES / "rules-check").glob("real-change-da9a323.result.md")
    assert _verdict(result) == "VERDICT: PASS"
    assert "| FAIL |" not in result.read_text(encoding="utf-8")


def test_every_rules_check_result_has_its_input_committed() -> None:
    for result in (FIXTURES / "rules-check").glob("*.result.md"):
        assert result.with_name(result.name.replace(".result.md", ".diff")).is_file(), result.name


def test_brief_check_rejects_the_vague_brief_on_every_check() -> None:
    result = FIXTURES / "brief-check" / "vague-brief.result.md"
    assert _verdict(result) == "VERDICT: REJECT"
    rows = [x for x in result.read_text(encoding="utf-8").splitlines() if "| NOT MET |" in x]
    assert len(rows) == 5


def test_brief_check_judged_the_brief_this_configuration_was_built_from() -> None:
    result = FIXTURES / "brief-check" / "claude-config.result.md"
    assert "docs/briefs/claude-config.md" in result.read_text(encoding="utf-8")
    assert _verdict(result) in ("VERDICT: ACCEPT", "VERDICT: REJECT")
