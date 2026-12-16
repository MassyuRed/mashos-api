"""No Google CLI, accounts, HTTP, real project names or numbers needed."""
import hashlib
import importlib.util
from pathlib import Path
from subprocess import CompletedProcess

import pytest

SPEC = importlib.util.spec_from_file_location("reader", Path(__file__).resolve().parents[1] / "github_read.py")
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)
PROJECT, NUMBER = "example-test", "1234567890"


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setattr(reader, "TARGET", hashlib.sha256(PROJECT.encode()).hexdigest())
    name = f"projects/{NUMBER}/locations/global/workloadIdentityPools/{reader.POOL}"
    state = {
        "project":dict(name="Emlis Validation", projectId=PROJECT, projectNumber=NUMBER, lifecycleState="ACTIVE"),
        "pool-verify":dict(name=name, state="ACTIVE", mode="MODE_UNSPECIFIED"),
        "providers":[],
        "provider-read":dict(name=name + "/providers/" + reader.PROVIDER, state="ACTIVE",
                             oidc={"issuerUri":reader.ISSUER}, attributeMapping=reader.MAPPING,
                             attributeCondition=reader.CONDITION),
        "role-verify":dict(name=f"projects/{PROJECT}/roles/{reader.ROLE}", stage="GA",
                           includedPermissions=["resourcemanager.projects.get"]),
        "policy-read":{"bindings":[]},
    }
    calls = []

    def invoke(project, step, *args, **kwargs):
        assert project == PROJECT
        calls.append(step)
        if step == "apis":
            assert set(args[2:]) == {"iam.googleapis.com", "iamcredentials.googleapis.com",
                                    "sts.googleapis.com", "cloudresourcemanager.googleapis.com"}
        if step == "pool-create":
            state["pool-read"] = state["pool-verify"]
        if step == "provider-create":
            state["providers"].append(state["provider-read"])
            for k in ("repository_id", "repository_owner_id", "event_name", "workflow_ref", "ref",
                      "actor_id", "workflow_sha", "sha", "environment", "runner_environment"):
                assert f"assertion.{k} == '" in args[-1]
            assert args[-1].count(reader.PIN) == 2
        if step == "role-create":
            assert "--permissions=resourcemanager.projects.get" in args
            state["role-read"] = state["role-verify"]
        if step == "grant":
            role, member, condition = (x.split("=", 1)[1] for x in args[-3:])
            assert member == f"principal://iam.googleapis.com/{name}/subject/1110966051"
            state["policy-read"]["bindings"].append({"role":role, "members":[member],
                "condition":dict(pair.split("=", 1) for pair in condition.split(","))})
        return state.get(step)

    monkeypatch.setattr(reader, "run", invoke)
    return state, calls


def test_initial_read_only_then_repeat_does_not_extend(cloud, capsys):
    state, calls = cloud
    reader.setup(PROJECT)
    first = capsys.readouterr().out
    assert "Emlis-READY " + NUMBER in first and calls.count("grant") == 1
    reader.setup(PROJECT)
    assert capsys.readouterr().out == first and calls.count("grant") == 1


@pytest.mark.parametrize("case", ["wrong-project","inactive","other-pool","new-provider","untrusted",
                                  "issuer","audience","mapping","broad","shared","expired"])
def test_no_unintended_grant(cloud, case, capsys):
    state, calls = cloud
    if case == "inactive":
        state["project"]["lifecycleState"] = "DELETE_REQUESTED"
    elif case == "other-pool":
        state["pool-verify"]["mode"] = "TRUST_DOMAIN"
    elif case == "new-provider":
        state["providers"].append({"name":"other"})
    elif case == "untrusted":
        state["provider-read"]["attributeCondition"] = "true"
    elif case == "issuer":
        state["provider-read"]["oidc"]["issuerUri"] = "https://example.invalid"
    elif case == "audience":
        state["provider-read"]["oidc"]["allowedAudiences"] = ["other"]
    elif case == "mapping":
        state["provider-read"]["attributeMapping"] = {}
    elif case == "broad":
        state["role-verify"]["includedPermissions"].append("run.jobs.run")
    elif case in ("shared", "expired"):
        reader.setup(PROJECT)
        calls.clear()
        capsys.readouterr()
        item = state["policy-read"]["bindings"][0]
        if case == "shared":
            item["members"].append("allUsers")
        else:
            item["condition"]["expression"] = "request.time < timestamp('2000-01-01T00:00:00Z')"
    with pytest.raises(SystemExit, match="Emlis-STOP"):
        reader.setup("other" if case == "wrong-project" else PROJECT)
    assert "grant" not in calls and "Emlis-READY" not in capsys.readouterr().out
    if case in ("wrong-project", "inactive"):
        assert "apis" not in calls


def test_cli_pinned_and_error_body_omitted(monkeypatch):
    def fail(cmd, **kwargs):
        assert "--project=" + PROJECT in cmd and "--quiet" in cmd
        return CompletedProcess(cmd, 1, "", "PERMISSION_DENIED private info")
    monkeypatch.setattr(reader.subprocess, "run", fail)
    with pytest.raises(SystemExit) as e:
        reader.run(PROJECT, "role-read", "iam", "roles", "describe", reader.ROLE, missing=True)
    assert str(e.value) == "Emlis-STOP role-read PERMISSION_DENIED"
