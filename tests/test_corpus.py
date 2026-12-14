import re
from pathlib import Path

import pytest
import yaml

from regcite.corpus import Act, CorpusError, check, digest, fetch, load_manifest
from regcite.normalise import normalise

ROOT = Path(__file__).resolve().parent.parent
HTML = "<html><head><title>no</title></head><body><p>Article 1</p><p>Text</p></body></html>"
TEXT = "Article 1\nText\n"


def act(celex: str = "32015R0757", sha256: str = digest(TEXT)) -> Act:
    return Act(celex, "original", "https://publications.europa.eu/x", sha256, "2026-12-02")


def get(_url: str) -> bytes:
    return HTML.encode()


def test_fetch_writes_matching_text(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    assert fetch([act()], raw, get) == []
    assert (raw / "32015R0757.txt").read_bytes() == TEXT.encode()
    assert check([act()], raw) == []


def test_fetch_refuses_changed_source_and_names_the_act(tmp_path: Path) -> None:
    existing = tmp_path / "32015R0757.txt"
    existing.write_bytes(b"older pinned text")
    problems = fetch([act(sha256="0" * 64), act("32003L0087")], tmp_path, get)
    assert len(problems) == 1
    assert problems[0].startswith("32015R0757: digest mismatch, nothing written")
    assert existing.read_bytes() == b"older pinned text"
    assert (tmp_path / "32003L0087.txt").is_file()


def test_fetch_reports_network_failure(tmp_path: Path) -> None:
    def broken(_url: str) -> bytes:
        raise OSError("offline")

    assert fetch([act()], tmp_path, broken) == ["32015R0757: fetch failed: offline"]


def test_check_catches_one_changed_byte(tmp_path: Path) -> None:
    fetch([act()], tmp_path, get)
    (tmp_path / "32015R0757.txt").write_bytes(TEXT.replace("Text", "Test").encode())
    assert check([act()], tmp_path)[0].startswith("32015R0757: digest mismatch")


def test_check_reports_missing_and_unexpected(tmp_path: Path) -> None:
    (tmp_path / "stray.txt").write_text("x", encoding="utf-8")
    problems = check([act()], tmp_path)
    assert problems[0].startswith("32015R0757: missing")
    assert problems[1] == "stray.txt: not in the manifest"


# The three acts pinned on 2026-12-02, exactly as pinned: every older run is of these texts.
ORIGINAL = {
    "32003L0087": (
        "02003L0087-20240301",
        "f33f4955f8e0bb403625b7354f27dbf72385743495926ae7338eab788019322a",
    ),
    "32015R0757": (
        "02015R0757-20250101",
        "4f0c5382c92852b4170b1fdf8ea075b716927c8cf500fc19ea0ab771cfde18b0",
    ),
    "32023R1805": (
        "original",
        "e8a0a63297f4e014d094e010c3ccf97207b4684c31866f478d5d3993d80f7b2e",
    ),
}


def test_committed_manifest_holds_the_three_acts() -> None:
    acts = load_manifest(ROOT / "corpus" / "manifest.yaml")
    assert [a.celex for a in acts] == list(ORIGINAL)
    for act in acts:
        assert (act.version, act.sha256, act.fetched_on) == (*ORIGINAL[act.celex], "2026-12-02")


def test_the_wide_manifest_opens_with_the_three_acts_unchanged() -> None:
    """maritime-wide (2026-12-14, docs/CORPUS-EXPANSION.md): additions only."""
    acts = load_manifest(ROOT / "corpus" / "maritime-wide.yaml")
    assert acts[:3] == load_manifest(ROOT / "corpus" / "manifest.yaml")
    assert len(acts) >= 25


@pytest.mark.parametrize("manifest", ["manifest.yaml", "maritime-wide.yaml"])
def test_every_act_in_the_manifest_names_its_source_in_full(manifest: str) -> None:
    """Read without the loader: a CELEX, a version, an https source on the Publications Office,
    a sha256 and the date it was fetched, for every act."""
    document = yaml.safe_load((ROOT / "corpus" / manifest).read_text(encoding="utf-8"))
    for entry in document["acts"]:
        assert re.fullmatch(r"3[0-9]{4}[LR][0-9]{4}", entry["celex"]), entry
        assert entry["version"] == "original" or re.fullmatch(
            rf"0{entry['celex'][1:]}-20[0-9]{{6}}", entry["version"]
        ), entry
        assert entry["source_url"].startswith("https://publications.europa.eu/resource/cellar/")
        assert re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]), entry
        assert re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", entry["fetched_on"]), entry
        assert entry["name"], entry


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("celex: 32015R0757", "celex: ../../evil"),
        ("https://publications.europa.eu/", "http://example.org/"),
        ("normaliser: 1", "normaliser: 999"),
        ('fetched_on: "2026-12-02"', 'fetched_on: ""'),
    ],
)
def test_bad_manifest_is_refused(tmp_path: Path, old: str, new: str) -> None:
    good = (ROOT / "corpus" / "manifest.yaml").read_text(encoding="utf-8")
    assert old in good
    path = tmp_path / "manifest.yaml"
    path.write_text(good.replace(old, new), encoding="utf-8")
    with pytest.raises(CorpusError):
        load_manifest(path)


def test_normalise_collapses_whitespace_and_drops_markers() -> None:
    html = "<p>the ►M2 \xa0greenhouse\n gas\xa0◄  emissions</p><p>▼B</p>"
    assert normalise(html) == "the greenhouse gas emissions\n"


def test_normalise_keeps_labels_with_their_text() -> None:
    table = "<table><tr><td><p>(a)</p></td><td><p>first;</p></td></tr>"
    table += "<tr><td><p>(b)</p></td><td><p>second.</p></td></tr></table>"
    assert normalise(table) == "(a) first;\n(b) second.\n"
    grid = '<div class="list grid-list-column-1"><span>(a)&nbsp;</span></div>\n'
    grid += '<div class="grid-list-column-2"><p>first</p></div>'
    assert normalise(grid) == "(a) first\n"
    paragraph = '<div><span class="no-parag">1.&nbsp;</span><div>Body</div></div>'
    assert normalise(paragraph) == "1. Body\n"


def test_normalise_marks_images_and_composes_unicode() -> None:
    assert normalise('<p>é <img src="data:x"/></p>') == "é [image]\n"
