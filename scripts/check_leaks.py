"""Fail if corpus data, an index, an env file or a credential could reach git.

Looks at everything git would carry: tracked and staged files (the staged bytes, not
only the working copy) plus untracked files that are not ignored. Ignored local files,
such as a fetched data/raw, are fine on disk and are not scanned. Standard library only.

Findings name the file, line and rule; the matching text is never printed.
"""

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

INDEX_SUFFIXES = {
    ".db", ".faiss", ".hnsw", ".npy", ".npz", ".onnx", ".parquet", ".pickle", ".pkl",
    ".sqlite", ".sqlite3", ".sqlite-shm", ".sqlite-wal", ".db-shm", ".db-wal",
}  # fmt: skip
SQLITE_MAGIC = b"SQLite format 3\x00"

CREDENTIALS = {
    "private key header": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----",
    "sk- API key": rb"(?<![A-Za-z0-9])sk-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}",
    "GitHub token": rb"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})",
    "Azure storage key": rb"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{86}==",
    "Azure AI key": rb"(?<![A-Za-z0-9])[A-Za-z0-9]{40,}JQQJ99[A-Za-z0-9]{10,}",
    "Azure Search key": rb"(?<![A-Za-z0-9])[A-Za-z0-9]{42}AzSe[A-Za-z0-9]{6}(?![A-Za-z0-9])",
    "Azure client secret": rb"(?<![A-Za-z0-9])[A-Za-z0-9_~.-]{3}8Q~[A-Za-z0-9_~.-]{34}",
    "Azure key assignment": (
        rb"(?i)(?:azure|api|ocp-apim-subscription)[a-z0-9_-]{0,40}key[\"']?\s{0,4}[:=]\s{0,4}[\"']?"
        rb"[0-9a-f]{32}(?![0-9a-f])"
    ),
}
PATTERNS = {name: re.compile(pattern) for name, pattern in CREDENTIALS.items()}


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def path_problem(path: str) -> str | None:
    pure = PurePosixPath(path.lower())
    if "data" in pure.parts:
        return "file under data/"
    if pure.name.startswith(".env") and pure.name != ".env.example":
        return "env file"
    if pure.suffix in INDEX_SUFFIXES:
        return "index or database artefact"
    return None


def content_problems(content: bytes) -> list[str]:
    problems = []
    if content.startswith(SQLITE_MAGIC):
        problems.append("index or database artefact (SQLite header)")
    # Windows tools may write UTF-16; dropping NULs makes the ASCII patterns see through it.
    flat = content.replace(b"\x00", b"")
    for name, pattern in PATTERNS.items():
        for match in pattern.finditer(flat):
            line = flat.count(b"\n", 0, match.start()) + 1
            problems.append(f"line {line}: looks like a credential ({name})")
    return problems


def scan(root: Path) -> list[str]:
    findings: set[str] = set()
    contents: list[tuple[str, bytes]] = []
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, blob, _stage = meta.decode().split()
        path = raw_path.decode("utf-8", "surrogateescape")
        if mode != "160000":  # a submodule has no blob here
            contents.append((path, git(root, "cat-file", "blob", blob)))
        else:
            contents.append((path, b""))
    listed = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    for raw_path in listed.split(b"\0"):
        path = raw_path.decode("utf-8", "surrogateescape")
        file = root / path
        if path and file.is_file() and not file.is_symlink():
            contents.append((path, file.read_bytes()))
    for path, content in contents:
        by_path = path_problem(path)
        if by_path:
            findings.add(f"{path}: {by_path}")
        findings.update(f"{path}: {problem}" for problem in content_problems(content))
    return sorted(findings)


def main() -> int:
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
    findings = scan(root)
    for finding in findings:
        print(f"LEAK {finding}".encode("ascii", "backslashreplace").decode())
    if findings:
        print(f"{len(findings)} problem(s)")
        return 1
    print("leak check: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
