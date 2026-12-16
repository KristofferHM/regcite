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
