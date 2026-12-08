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


SETUP = ROOT / "scripts" / "setup-oidc.sh"


def test_the_setup_trusts_exactly_the_demo_environment_of_this_repository() -> None:
    text = SETUP.read_text(encoding="utf-8")
    assert 'REPO="KristofferHM/regcite"' in text
    assert 'SUBJECT="repo:${REPO}:environment:demo"' in text
    assert 'ISSUER="https://token.actions.githubusercontent.com"' in text
    assert 'AUDIENCE="api://AzureADTokenExchange"' in text


def test_the_setup_makes_no_secret_and_grants_on_the_group_only() -> None:
    text = SETUP.read_text(encoding="utf-8")
    assert "create-for-rbac" not in text
    assert "credential reset" not in text
    assert "client-secret" not in text
    grants = [line for line in text.splitlines() if "--role Contributor" in line]
    assert grants
    assert all('--scope "$RG_ID"' in line for line in grants)
    assert "/subscriptions/" not in text


def test_the_setup_refuses_an_untagged_group_and_ends_with_the_deploy_command() -> None:
    text = SETUP.read_text(encoding="utf-8")
    assert '[ "$TAG" = "regcite" ] || fail' in text
    assert "gh workflow run deploy.yml" in text
    for name in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"):
        assert f"gh secret set {name}" in text
    for name in ("ACR_NAME", "CONTAINER_APP", "RESOURCE_GROUP"):
        assert f"gh variable set {name}" in text


def test_the_registry_password_is_masked_before_use_and_never_printed() -> None:
    steps = workflow()["jobs"]["deploy"]["steps"]
    names = [s.get("name", "") for s in steps]
    credentials = names.index("Give the app the registry's credentials")
    assert credentials < names.index("Deploy by digest")
    script = steps[credentials]["run"]
    assert script.index("::add-mask::$pass") < script.index('--password "$pass"')
    assert script.index('pass="$(az acr credential show') < script.index("::add-mask::")
    echoed = [line.split("echo", 1)[1] for line in script.splitlines() if "echo" in line]
    assert [text for text in echoed if "$pass" in text] == [' "::add-mask::$pass"']
    assert "set_user" in script  # the app's registry entry is checked, not assumed
