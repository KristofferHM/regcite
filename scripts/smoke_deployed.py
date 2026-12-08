"""Smoke-test a deployed RegCite over HTTPS: what is running, not what is checked out (RC-19).

    python scripts/smoke_deployed.py https://<fqdn>

The questions and what they must give are read from the committed golden set and the committed
extractive baseline, so the smoke test cannot drift from what the product claims:
- the first answerable item the baseline records as passing must be answered, with at least one
  citation, every citation with its act, path and offsets, and one of its grade-2 units cited;
- the first unanswerable item the baseline records as passing must be refused, with a reason.
``/healthz`` must say ok and report a passage count. Exit 0 only if all three hold.

Standard library and PyYAML only, so the deploy job needs no install of the project.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "corpus" / "golden-set.yaml"
BASELINE = ROOT / "corpus" / "eval-baseline.json"
TIMEOUT_SECONDS = 90  # a cold start answers the first request late


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    answerable: bool
    required: tuple[tuple[str, str], ...]  # (act, path) of each grade-2 unit


def cases(golden: Path = GOLDEN, baseline: Path = BASELINE) -> tuple[Case, Case]:
    """The answerable and the unanswerable item to ask: the first of each the baseline passes."""
    items = yaml.safe_load(golden.read_text(encoding="utf-8"))["items"]
    passing = json.loads(baseline.read_text(encoding="utf-8"))["items"]
    found: dict[bool, Case] = {}
    for item in items:
        answerable = bool(item["answerable"])
        if answerable in found or passing.get(item["id"]) is not True:
            continue
        required = tuple((c["act"], c["path"]) for c in item["cites"] if c["grade"] == 2)
        found[answerable] = Case(item["id"], item["question"], answerable, required)
    if True not in found or False not in found:
        raise ValueError("the baseline passes no answerable or no unanswerable item to smoke-test")
    return found[True], found[False]


def https(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError(f"not an https URL: {url!r}")
    return url.rstrip("/")


def _call(url: str, body: Mapping[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    # S310 audited: every URL here went through https() first.
    request = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:500]


def in_unit(path: str, unit: str) -> bool:
    return path == unit or path.startswith(unit + "(")


def judge_health(status: int, body: Any) -> list[str]:
    if status != 200 or not isinstance(body, dict):
        return [f"/healthz answered HTTP {status}: {body!r}"]
    problems = []
    if body.get("status") != "ok":
        problems.append(f"/healthz status is {body.get('status')!r}, not 'ok'")
    passages = body.get("passages")
    if not isinstance(passages, int) or passages <= 0:
        problems.append(f"/healthz reports no passage count: {passages!r}")
    return problems


def judge_answer(case: Case, status: int, body: Any) -> list[str]:
    name = f"{case.id} ({case.question!r})"
    if status != 200 or not isinstance(body, dict):
        return [f"{name}: POST /ask answered HTTP {status}: {body!r}"]
    answer = body.get("answer") or {}
    claims = answer.get("claims") or []
    if not case.answerable:
        refusal = answer.get("refusal") or {}
        if answer.get("status") != "refused" or claims:
            return [
                f"{name}: must be refused, got {answer.get('status')} with {len(claims)} quotes"
            ]
        if not refusal.get("reason"):
            return [f"{name}: refused without a reason"]
        return []
    if answer.get("status") != "answered" or not claims:
        return [f"{name}: must be answered with a citation, got {answer.get('status')}"]
    problems = []
    for claim in claims:
        whole = all(claim.get(k) for k in ("celex", "path", "quote"))
        offsets = isinstance(claim.get("start"), int) and isinstance(claim.get("end"), int)
        if not (whole and offsets and claim["start"] < claim["end"]):
            problems.append(f"{name}: a citation lacks its act, path, quote or offsets: {claim!r}")
    cited = [(c.get("celex"), c.get("path", "")) for c in claims]
    if not any(act == a and in_unit(p, unit) for act, unit in case.required for a, p in cited):
        units = ", ".join(f"{a} {u}" for a, u in case.required)
        problems.append(f"{name}: none of the required units ({units}) was cited")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: smoke_deployed.py https://<fqdn>", file=sys.stderr)
        return 2
    base = https(argv[1])
    answerable, refused = cases()
    started = time.perf_counter()
    problems = judge_health(*_call(base + "/healthz"))
    for case in (answerable, refused):
        status, body = _call(base + "/ask", {"question": case.question, "mode": "extractive"})
        found = judge_answer(case, status, body)
        problems += found
        answer = body.get("answer", {}) if isinstance(body, dict) else {}
        outcome = answer.get("status", "?")
        print(f"{case.id}: {outcome}, {len(answer.get('claims') or [])} citation(s)")
    for problem in problems:
        print(f"SMOKE FAILED {problem}", file=sys.stderr)
    print(
        f"Smoke test: {'FAILED' if problems else 'passed'} in {time.perf_counter() - started:.1f} s"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
