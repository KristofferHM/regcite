"""Pinned corpus: manifest loading, verified fetch, offline check."""

import hashlib
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from regcite.normalise import NORMALISER_VERSION, normalise

Download = Callable[[str], bytes]

_CELEX = re.compile(r"[0-9][0-9]{4}[A-Z]{1,2}[0-9]{4}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_URL_PREFIX = "https://publications.europa.eu/"


class CorpusError(Exception):
    """A problem with the manifest, a source or a pinned file."""


@dataclass(frozen=True)
class Act:
    celex: str
    version: str
    source_url: str
    sha256: str
    fetched_on: str


def load_manifest(path: Path) -> list[Act]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("acts"), list):
        raise CorpusError(f"{path}: expected a mapping with a list 'acts'")
    if document.get("normaliser") != NORMALISER_VERSION:
        raise CorpusError(
            f"{path}: normaliser {document.get('normaliser')!r} is pinned,"
            f" the code is {NORMALISER_VERSION}"
        )
    acts = []
    for entry in document["acts"]:
        fields = ("celex", "version", "source_url", "sha256", "fetched_on")
        if not isinstance(entry, dict) or any(not entry.get(f) for f in fields):
            raise CorpusError(f"{path}: each act needs {', '.join(fields)}: {entry!r}")
        act = Act(*(str(entry[f]) for f in fields))
        # celex becomes a file name, so it must not be able to leave data/raw.
        if not _CELEX.fullmatch(act.celex):
            raise CorpusError(f"{path}: bad CELEX {act.celex!r}")
        if not _SHA256.fullmatch(act.sha256):
            raise CorpusError(f"{path}: {act.celex}: sha256 must be 64 lowercase hex characters")
        if not act.source_url.startswith(_URL_PREFIX):
            raise CorpusError(f"{path}: {act.celex}: source_url must start with {_URL_PREFIX}")
        acts.append(act)
    if not acts or len({a.celex for a in acts}) != len(acts):
        raise CorpusError(f"{path}: acts must be present and unique")
    return acts


def download(url: str) -> bytes:
    request = urllib.request.Request(  # noqa: S310 - https enforced by load_manifest
        url, headers={"Accept": "application/xhtml+xml", "User-Agent": "regcite-fetch"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310
        # EUR-Lex answers bots with an empty 202; only a plain 200 is a document.
        if response.status != 200:
            raise CorpusError(f"HTTP {response.status} from {url}")
        if not response.url.startswith("https://"):
            raise CorpusError(f"redirected off https: {response.url}")
        body: bytes = response.read()
    return body


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def raw_path(root: Path, act: Act) -> Path:
    return root / f"{act.celex}.txt"


def xhtml_path(root: Path, act: Act) -> Path:
    return root / f"{act.celex}.xhtml"


def fetch_xhtml(acts: list[Act], root: Path, get: Download = download) -> list[str]:
    """Keep each act's source XHTML, for its annex tables (RC-03), if it normalises to exactly the
    pinned text: the manifest's digest pins it, so no second digest is needed."""
    problems = []
    for act in acts:
        try:
            body = get(act.source_url)
            found = digest(normalise(body.decode("utf-8")))
        except (OSError, UnicodeDecodeError, CorpusError) as error:
            problems.append(f"{act.celex}: fetch failed: {error}")
            continue
        if found != act.sha256:
            problems.append(
                f"{act.celex}: XHTML does not normalise to the pinned text, not written"
            )
            continue
        root.mkdir(parents=True, exist_ok=True)
        partial = xhtml_path(root, act).with_suffix(".part")
        partial.write_bytes(body)
        partial.replace(xhtml_path(root, act))
    return problems


def read_xhtml(root: Path, act: Act) -> str:
    """The act's source XHTML, if it normalises to the pinned text; else CorpusError."""
    path = xhtml_path(root, act)
    if not path.is_file():
        raise CorpusError(f"{act.celex}: missing {path}")
    try:
        xhtml = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise CorpusError(f"{act.celex}: {path} is not UTF-8") from error
    if digest(normalise(xhtml)) != act.sha256:
        raise CorpusError(f"{act.celex}: {path} does not normalise to the pinned text")
    return xhtml


def check_xhtml(acts: list[Act], root: Path) -> list[str]:
    """Whether every act's XHTML is there and normalises to the pinned text. No network."""
    problems = []
    for act in acts:
        try:
            read_xhtml(root, act)
        except CorpusError as error:
            problems.append(str(error))
    return problems


def fetch_text(act: Act, get: Download = download) -> str:
    return normalise(get(act.source_url).decode("utf-8"))


def fetch(acts: list[Act], root: Path, get: Download = download) -> list[str]:
    """Write every act whose digest matches. Return one problem per act that does not."""
    problems = []
    for act in acts:
        try:
            text = fetch_text(act, get)
        except (OSError, UnicodeDecodeError, CorpusError) as error:
            problems.append(f"{act.celex}: fetch failed: {error}")
            continue
        found = digest(text)
        if found != act.sha256:
            problems.append(
                f"{act.celex}: digest mismatch, nothing written:"
                f" manifest {act.sha256}, source {found}"
            )
            continue
        root.mkdir(parents=True, exist_ok=True)
        partial = raw_path(root, act).with_suffix(".part")
        partial.write_bytes(text.encode("utf-8"))
        partial.replace(raw_path(root, act))
    return problems


def check(acts: list[Act], root: Path) -> list[str]:
    """Compare what is on disk with the manifest. Never touches the network."""
    problems = []
    for act in acts:
        path = raw_path(root, act)
        if not path.is_file():
            problems.append(f"{act.celex}: missing {path}")
            continue
        found = hashlib.sha256(path.read_bytes()).hexdigest()
        if found != act.sha256:
            problems.append(f"{act.celex}: digest mismatch: manifest {act.sha256}, disk {found}")
    expected = {raw_path(root, act).name for act in acts}
    if root.is_dir():
        problems += [
            f"{p.name}: not in the manifest"
            for p in sorted(root.iterdir())
            if p.name not in expected
        ]
    return problems
