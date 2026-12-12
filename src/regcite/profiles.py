"""Corpus profiles: which manifest is loaded, where its pinned text and vectors live, and how a
question names its acts.

A profile is a manifest plus the files it pins. Nothing else in the pipeline knows a subject: the
parser, the index, the verifier and the refusal read whatever the profile's manifest pins. Each
profile has its own text folder under ``data/`` and its own vectors under the cache folder, so two
profiles cannot share a file by accident. The embedding model is shared: it is not corpus data.

``maritime`` is the default and is exactly the corpus that was there before profiles: its manifest,
its golden set and its baselines are the committed ones, unchanged. ``reach`` has no golden set
and no baseline, so it has no quality numbers at all until its owner writes one.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT = "maritime"


class ProfileError(ValueError):
    """No such corpus profile."""


@dataclass(frozen=True)
class Naming:
    """How a question names an act: a pattern per CELEX, and the words that may stand before
    "Directive" or "Regulation" without naming another act ("the MRV Regulation")."""

    acts: Mapping[str, re.Pattern[str]]
    plain: frozenset[str]


@dataclass(frozen=True)
class Profile:
    name: str
    description: str  # what the acts are, for the page
    manifest: Path  # these paths are relative to the checkout
    raw: Path
    naming: Naming
    golden: Path | None = None
    eval_baseline: Path | None = None
    scenarios: Path | None = None
    agent_baseline: Path | None = None
    template: Path | None = None  # a golden set's fields, to be written by its owner
    generated_baseline: Path | None = None  # the golden set in generated mode: a record (E13)
    # Every committed generated-mode record the page shows, one column each (E13, FDE-B).
    generated_records: tuple[Path, ...] = ()

    @property
    def xhtml(self) -> Path:
        """The source XHTML of the acts, beside their text: read only for annex tables (RC-03)."""
        return self.raw.parent / "xhtml"

    def vectors(self, cache: Path) -> Path:
        """This profile's vectors; never another profile's."""
        return cache / self.name / "vectors"

    def unmeasured(self, agent: bool = False) -> str:
        """Why the evaluation (of the agent, if ``agent``) cannot run on this profile, or ""."""
        if agent and not (self.scenarios and self.agent_baseline):
            return f"the {self.name} profile has no agent scenarios and no agent baseline"
        if self.golden and self.eval_baseline:
            return ""
        written = f"; {self.template.as_posix()} holds its fields" if self.template else ""
        return (
            f"the {self.name} profile has no golden set and no baseline, so it has no quality"
            f" numbers at all until its owner writes one{written}"
        )


# "Directive" alone means the one Directive in the maritime corpus.
MARITIME_NAMES = Naming(
    {
        "32003L0087": re.compile(
            r"\b(?:eu\s+)?ets(?:\s+directive)?\b|\bemissions?\s+trading\s+directive\b"
            r"|\bdirective\b",
            re.IGNORECASE,
        ),
        "32015R0757": re.compile(r"\bmrv(?:\s+maritime)?(?:\s+regulation)?\b", re.IGNORECASE),
        "32023R1805": re.compile(r"\bfueleu(?:\s+maritime)?(?:\s+regulation)?\b", re.IGNORECASE),
    },
    frozenset("ets eu fueleu maritime mrv trading".split()),
)
# "REACH" only in capitals: "when does a substance reach 1 tonne" names no act.
REACH_NAMES = Naming(
    {
        "32006R1907": re.compile(r"(?-i:\bREACH\b)(?:\s+regulation)?", re.IGNORECASE),
        "32008R1272": re.compile(r"\bclp(?:\s+regulation)?\b", re.IGNORECASE),
    },
    frozenset("clp eu reach".split()),
)

PROFILES = {
    "maritime": Profile(
        "maritime",
        "the EU ETS Directive, the MRV Regulation and FuelEU Maritime",
        Path("corpus/manifest.yaml"),
        Path("data/raw"),
        MARITIME_NAMES,
        golden=Path("corpus/golden-set.yaml"),
        eval_baseline=Path("corpus/eval-baseline.json"),
        scenarios=Path("corpus/agent-scenarios"),
        agent_baseline=Path("corpus/agent-eval-baseline.json"),
        generated_baseline=Path("corpus/eval-generated-baseline.json"),
        generated_records=(
            Path("corpus/eval-generated-baseline.json"),
            Path("corpus/eval-generated-azure.json"),
        ),
    ),
    "reach": Profile(
        "reach",
        "REACH and CLP, the EU chemicals Regulations",
        Path("corpus/reach.yaml"),
        Path("data/reach/raw"),
        REACH_NAMES,
        template=Path("corpus/reach-set.template.yaml"),
    ),
}


def profile(name: str) -> Profile:
    if name not in PROFILES:
        raise ProfileError(f"unknown corpus profile {name!r}; profiles: {', '.join(PROFILES)}")
    return PROFILES[name]
