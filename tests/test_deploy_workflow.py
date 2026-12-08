"""The deploy workflow is configuration; this is its test (RC-19)."""

import importlib.util
import re
from pathlib import Path
from typing import Any

import yaml

from tests.conftest import ROOT

_spec = importlib.util.spec_from_file_location("smoke", ROOT / "scripts" / "smoke_deployed.py")
assert _spec is not None
assert _spec.loader is not None
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)
Case, cases, judge_answer, judge_health = (
    smoke.Case,
    smoke.cases,
    smoke.judge_answer,
    smoke.judge_health,
)

WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"
OIDC = {"AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"}


def workflow() -> dict[Any, Any]:
    loaded = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_it_runs_only_when_started_by_hand() -> None:
    data = workflow()
    trigger = data.get("on", data.get(True))  # YAML 1.1 reads a bare `on` as True
    assert trigger == {"workflow_dispatch": None}


def test_it_may_mint_an_oidc_token_and_only_read_the_repository() -> None:
    assert workflow()["permissions"] == {"contents": "read", "id-token": "write"}


def test_it_deploys_to_the_demo_environment_from_main_only() -> None:
    job = workflow()["jobs"]["deploy"]
    assert job["environment"] == "demo"
    assert "refs/heads/main" in job["steps"][0]["run"]
    assert "exit 1" in job["steps"][0]["run"]


def test_every_action_is_pinned_to_a_commit() -> None:
    uses = [s["uses"] for s in workflow()["jobs"]["deploy"]["steps"] if "uses" in s]
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action), action


def test_no_secret_but_the_three_oidc_identifiers_is_referenced() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert set(re.findall(r"secrets\.(\w+)", text)) == OIDC
    assert "client-secret" not in text
    assert "creds:" not in text


def test_it_deploys_by_digest_never_by_tag() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert '--image "$REF"' in text
    assert "@$digest" in text


def test_the_smoke_cases_come_from_the_golden_set() -> None:
    answerable, refused = cases()
    assert answerable.answerable
    assert answerable.required
    assert not refused.answerable


def test_the_smoke_judge_fails_what_it_should() -> None:
    case = Case("x", "q", True, (("32015R0757", "article 6(3)"),))
    claim = {"celex": "32015R0757", "path": "article 6(3)(a)", "quote": "q", "start": 1, "end": 5}
    assert judge_answer(case, 200, {"answer": {"status": "answered", "claims": [claim]}}) == []
    assert judge_answer(case, 200, {"answer": {"status": "refused", "claims": []}})
    other = dict(claim, path="article 7")
    assert judge_answer(case, 200, {"answer": {"status": "answered", "claims": [other]}})
    no = Case("y", "q", False, ())
    refusal = {"status": "refused", "claims": [], "refusal": {"reason": "out_of_scope"}}
    assert judge_answer(no, 200, {"answer": refusal}) == []
    assert judge_answer(no, 200, {"answer": {"status": "answered", "claims": [claim]}})
    assert judge_health(200, {"status": "ok", "passages": 1132}) == []
    assert judge_health(200, {"status": "ok"})
    assert judge_health(503, {"status": "index not loaded"})


def test_the_workflow_path_exists() -> None:
    assert Path(WORKFLOW).is_file()
