"""Delivery is specified as files in the repository; these tests read those files."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def workflow(name: str) -> dict:
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    data["on"] = data.pop(True, data.get("on"))  # YAML reads the key `on` as a boolean
    return data


def steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def step_text(job: dict) -> str:
    return "\n".join(json.dumps(s) for s in steps(job))


# @spec DELIVERY-DEPS-001
def test_every_dependency_is_pinned_exactly():
    p = pyproject()
    deps = p["project"]["dependencies"] + p["dependency-groups"]["dev"]
    assert deps
    for dep in deps:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][A-Za-z0-9_.]*", dep), dep


# @spec DELIVERY-DEPS-002
def test_uv_cooldown_is_seven_days():
    assert pyproject()["tool"]["uv"]["exclude-newer"] == "7 days"


# @spec DELIVERY-DEPS-003
def test_python_315_and_no_requirements_files():
    assert pyproject()["project"]["requires-python"] == ">=3.15"
    assert not list(ROOT.glob("requirements*.txt"))


def renovate() -> dict:
    return json.loads((ROOT / "renovate.json").read_text())


# @spec DELIVERY-RENOVATE-001
def test_renovate_extends_the_shared_preset():
    assert "github>chainringlabs/renovate-config" in renovate()["extends"]


# @spec DELIVERY-RENOVATE-002
def test_duckdb_is_never_automerged():
    rules = [r for r in renovate()["packageRules"] if "duckdb" in r.get("matchPackageNames", [])]
    assert rules and all(r["automerge"] is False for r in rules)


# @spec DELIVERY-RENOVATE-003
def test_chainguard_images_update_together():
    rules = [
        r
        for r in renovate()["packageRules"]
        if "ghcr.io/chainringlabs/base/python" in r.get("matchDepNames", [])
    ]
    assert rules and rules[0]["groupName"]
    assert "ghcr.io/chainringlabs/base/python-dev" in rules[0]["matchDepNames"]


# @spec DELIVERY-RENOVATE-004
def test_renovate_leaves_sluices_own_image_alone():
    rules = [
        r for r in renovate()["packageRules"]
        if "ghcr.io/tgrecojr/sluice" in r.get("matchPackageNames", [])
    ]
    assert rules and all(r["enabled"] is False for r in rules)
    (svc,) = yaml.safe_load((ROOT / "docs/deploy/compose.yaml").read_text())["services"].values()
    assert svc["image"] == "ghcr.io/tgrecojr/sluice:latest"


# @spec DELIVERY-RENOVATE-005
def test_renovate_tracks_the_socket_cli_pinned_in_the_scan():
    (manager,) = renovate()["customManagers"]
    assert manager["customType"] == "regex" and manager["datasourceTemplate"] == "npm"
    path = ".github/workflows/supply-chain.yml"
    assert any(re.search(p.strip("/"), path) for p in manager["managerFilePatterns"])
    # Renovate's named groups are (?<name>...); Python spells them (?P<name>...).
    (pattern,) = (s.replace("(?<", "(?P<") for s in manager["matchStrings"])
    (found,) = re.finditer(pattern, (ROOT / path).read_text())
    assert found["depName"] == "@socketsecurity/cli"
    assert re.fullmatch(r"\d+\.\d+\.\d+", found["currentValue"])


# @spec DELIVERY-CI-001
def test_test_workflow_runs_the_gate_on_every_pull_request():
    wf = workflow("test.yml")
    assert "pull_request" in wf["on"]
    text = step_text(wf["jobs"]["test"])
    for needed in ("uv lock --check", "uv sync --frozen", "ruff check", "pytest"):
        assert needed in text, needed


# @spec DELIVERY-CI-002
def test_every_outside_action_is_pinned_to_a_commit_sha():
    uses = []
    for path in WORKFLOWS.glob("*.yml"):
        uses += re.findall(r"^\s*(?:-\s*)?uses:\s*(\S+)", path.read_text(), flags=re.M)
    outside = [u for u in uses if not u.startswith("./")]
    assert outside
    for u in outside:
        assert re.search(r"@[0-9a-f]{40}$", u), u


# @spec DELIVERY-CI-003
def test_supply_chain_gates_on_osv_and_pip_audit_but_not_socket():
    job = workflow("supply-chain.yml")["jobs"]["scan"]
    by_name = {s.get("name", ""): s for s in steps(job)}
    osv = next(s for n, s in by_name.items() if "OSV" in n)
    audit = next(s for n, s in by_name.items() if "pip-audit" in n)
    socket = next(s for n, s in by_name.items() if "Socket" in n)
    assert "uv.lock" in json.dumps(osv) and not osv.get("continue-on-error")
    assert not audit.get("continue-on-error")
    assert socket["continue-on-error"] is True and "SOCKET_SECURITY_API_KEY" in socket["if"]


# @spec DELIVERY-CI-004
def test_publish_runs_on_main_after_the_supply_chain_scan():
    wf = workflow("docker-publish.yml")
    assert wf["on"]["push"]["branches"] == ["main"]
    jobs = wf["jobs"]
    scan = next(n for n, j in jobs.items() if "supply-chain.yml" in str(j.get("uses", "")))
    build = next(j for j in jobs.values() if "steps" in j)
    assert scan in ([build["needs"]] if isinstance(build["needs"], str) else build["needs"])


# @spec DELIVERY-CI-005, DELIVERY-IMAGE-004
def test_publish_builds_signs_and_attests_the_image():
    wf = workflow("docker-publish.yml")
    build = next(j for j in wf["jobs"].values() if "steps" in j)
    text = step_text(build)
    raw = (WORKFLOWS / "docker-publish.yml").read_text()
    assert (
        "linux/amd64" in text
        and "ghcr.io" in raw
        and "tgrecojr/sluice" in raw.replace("${{ github.repository }}", "tgrecojr/sluice")
    )
    assert "type=raw,value=latest" in text and "type=sha" in text
    assert "cosign sign" in text and "sbom" in text.lower() and "attest-build-provenance" in text
    assert "SLUICE_GIT_SHA=${{ github.sha }}" in text


# @spec DELIVERY-CI-006
def test_retention_keeps_latest_and_five_tagged():
    wf = workflow("ghcr-retention.yml")
    assert "schedule" in wf["on"] and "workflow_dispatch" in wf["on"]
    step = next(s for j in wf["jobs"].values() for s in steps(j) if "with" in s)
    w = step["with"]
    assert w["packages"] == "sluice" and int(w["keep-n-tagged"]) == 5
    assert w["exclude-tags"] == "latest" and str(w["delete-untagged"]).lower() == "true"


# @spec DELIVERY-CI-007
def test_workflows_declare_permissions_and_only_publishers_write():
    may_write = {"docker-publish.yml", "ghcr-retention.yml"}
    for path in WORKFLOWS.glob("*.yml"):
        wf = workflow(path.name)
        declared = [wf.get("permissions")] + [j.get("permissions") for j in wf["jobs"].values()]
        declared = [d for d in declared if d is not None]
        assert declared, f"{path.name} declares no permissions"
        writes = [k for d in declared for k, v in d.items() if v == "write"]
        if path.name not in may_write:
            assert not writes, (path.name, writes)


def dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text()


# @spec DELIVERY-IMAGE-001
def test_dockerfile_has_a_builder_and_a_different_runtime_image():
    froms = re.findall(r"^FROM\s+(\S+)(?:\s+AS\s+(\S+))?", dockerfile(), flags=re.M | re.I)
    assert len(froms) == 2 and froms[0][1].lower() == "builder"
    assert froms[0][0].split("@")[0] != froms[1][0].split("@")[0]
    text = dockerfile()
    assert "uv sync --frozen" in text and "--from=builder" in text


# @spec DELIVERY-IMAGE-002
def test_runtime_is_non_root_and_runs_the_schedule():
    runtime = dockerfile().split("FROM")[-1]
    assert re.search(r"^USER\s+nonroot", runtime, flags=re.M)
    assert re.search(r'^ENTRYPOINT\s+\["sluice"\]', runtime, flags=re.M)
    assert re.search(r'^CMD\s+\["schedule"\]', runtime, flags=re.M)


# @spec DELIVERY-IMAGE-003
def test_health_check_runs_sluice_healthcheck():
    runtime = dockerfile().split("FROM")[-1]
    assert re.search(r'HEALTHCHECK[^\n]*(\\\n[^\n]*)*CMD\s+\["sluice",\s*"healthcheck"\]', runtime)


# @spec DELIVERY-IMAGE-004
def test_the_git_sha_is_a_build_argument_set_in_the_runtime():
    runtime = dockerfile().split("FROM")[-1]
    assert re.search(r"^ARG\s+SLUICE_GIT_SHA", runtime, flags=re.M)
    assert re.search(r"SLUICE_GIT_SHA=\"?\$\{?SLUICE_GIT_SHA", runtime)


# @spec DELIVERY-IMAGE-005
def test_dockerignore_excludes_what_the_image_never_needs():
    lines = set((ROOT / ".dockerignore").read_text().split())
    for needed in (".git/", "tests/", "docs/", ".venv/", ".env"):
        assert needed in lines, needed


# @spec DELIVERY-DEPLOY-001
def test_reference_compose():
    (svc,) = yaml.safe_load((ROOT / "docs/deploy/compose.yaml").read_text())["services"].values()
    assert svc["restart"] == "unless-stopped" and "ports" not in svc and "command" not in svc
    vols = {v.split(":")[1]: v for v in svc["volumes"]}
    env = svc["environment"]
    assert vols[env["BRONZE_ROOT"]].endswith(":ro")
    assert env["ENVIRONMENT"] == "production"
    for name in ("SILVER_ROOT", "GOLD_ROOT"):
        assert not vols[env[name]].endswith(":ro")


def rules() -> dict:
    doc = yaml.safe_load((ROOT / "docs/deploy/grafana-alerts.yaml").read_text())
    return {r["title"]: r for g in doc["groups"] for r in g["rules"]}


def exprs(rule: dict) -> str:
    return " ".join(str(d.get("model", {}).get("expr", "")) for d in rule["data"])


# @spec DELIVERY-DEPLOY-002
def test_check_failing_rule():
    r = rules()["Sluice check failing"]
    assert "asset_check_failed" in exprs(r) and "sluice" in exprs(r) and r["for"] == "10m"


# @spec DELIVERY-DEPLOY-003
def test_run_failing_rule():
    r = rules()["Sluice run failing"]
    assert "sluice_run_failed" in exprs(r) and r["for"] == "0s"


# @spec DELIVERY-DEPLOY-004
def test_did_not_run_rule_treats_silence_and_errors_as_alerting():
    r = rules()["Sluice did not run"]
    e = exprs(r)
    assert "sluice_run_finished" in e and "26h" in e and "schedule" in e and "catch_up" in e
    assert r["noDataState"] == "Alerting" and r["execErrState"] == "Alerting"
    assert r["for"] == "15m"
