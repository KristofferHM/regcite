"""The guard must be seen to fire. Fakes are assembled at run time so this file stays clean."""

import subprocess
import sys
from pathlib import Path

import pytest

from regcite.profiles import PROFILES

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_leaks.py"

FAKES = {
    "private key header": "-----BEGIN RSA " + "PRIVATE KEY-----",
    "sk- API key": "sk" + "-proj-" + "a1B2" * 8,
    "GitHub token": "gh" + "p_" + "a1B2" * 9,
    "Azure storage key": "A1b2" * 21 + "Cd" + "==",
    "Azure AI key": "a1B2" * 12 + "JQQ" + "J99" + "a1B2" * 5,
    "Azure Search key": "a1B2" * 10 + "cD" + "Az" + "Se" + "a1B2cD",
    "Azure client secret": "abc" + "8Q" + "~" + "a1B2" * 8 + "cD",
    "Azure key assignment": "AZURE_OPENAI_API_" + "KEY=" + "0123456789abcdef" * 2,
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def run(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=repo, capture_output=True, text=True, check=False
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / ".gitignore").write_text("data/\n.env\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("AZURE_OPENAI_API_KEY=\n", encoding="utf-8")
    (tmp_path / "corpus").mkdir()
    (tmp_path / "corpus" / "manifest.yaml").write_text("sha256: " + "ab" * 32, encoding="utf-8")
    git(tmp_path, "add", ".")
    return tmp_path


def test_clean_repo_passes(repo: Path) -> None:
    result = run(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "clean" in result.stdout


@pytest.mark.parametrize("rule", FAKES)
def test_staged_credential_fires_and_is_not_echoed(repo: Path, rule: str) -> None:
    (repo / "notes.txt").write_text("first line\n" + FAKES[rule] + "\n", encoding="utf-8")
    git(repo, "add", "notes.txt")
    result = run(repo)
    assert result.returncode == 1
    assert f"notes.txt: line 2: looks like a credential ({rule})" in result.stdout
    assert FAKES[rule] not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("data/raw/32015R0757.txt", "file under data/"),
        ("data/corpus/manifest.yaml", "file under data/"),
        (".env", "env file"),
        ("app/.env.local", "env file"),
        ("vectors.sqlite3", "index or database artefact"),
        ("out/VECTORS.NPY", "index or database artefact"),
    ],
)
def test_forbidden_path_fires_even_when_force_added(repo: Path, path: str, reason: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("x", encoding="utf-8")
    git(repo, "add", "-f", path)
    result = run(repo)
    assert result.returncode == 1
    assert f"{path}: {reason}" in result.stdout


@pytest.mark.parametrize("name", list(PROFILES))
def test_a_staged_text_of_every_profile_fires(repo: Path, name: str) -> None:
    """Each profile keeps its pinned text under data/, so the one rule covers both."""
    path = (PROFILES[name].raw / "32006R1907.txt").as_posix()
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("x", encoding="utf-8")
    git(repo, "add", "-f", path)
    result = run(repo)
    assert result.returncode == 1
    assert f"{path}: file under data/" in result.stdout


def test_ignored_local_files_are_allowed(repo: Path) -> None:
    (repo / "data").mkdir()
    (repo / "data" / "act.txt").write_text("x", encoding="utf-8")
    (repo / ".env").write_text("x", encoding="utf-8")
    assert run(repo).returncode == 0


def test_staged_secret_fires_after_working_copy_is_cleaned(repo: Path) -> None:
    file = repo / "notes.txt"
    file.write_text(FAKES["GitHub token"], encoding="utf-8")
    git(repo, "add", "notes.txt")
    file.write_text("clean", encoding="utf-8")
    assert run(repo).returncode == 1


def test_untracked_secret_fires(repo: Path) -> None:
    (repo / "notes.txt").write_text(FAKES["sk- API key"], encoding="utf-8")
    assert run(repo).returncode == 1


def test_utf16_secret_fires(repo: Path) -> None:
    (repo / "notes.txt").write_text(FAKES["GitHub token"], encoding="utf-16")
    assert run(repo).returncode == 1


def test_renamed_sqlite_fires(repo: Path) -> None:
    (repo / "harmless.txt").write_bytes(b"SQLite format 3\x00rest")
    assert "SQLite header" in run(repo).stdout
