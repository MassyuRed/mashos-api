"""No live project numbers, secrets, registry access, public invocations or scheduling."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
from unittest.mock import Mock

import pytest

code = runpy.run_path(str(Path(__file__).resolve().parents[1] / "sandbox_plan.py"))
render = code["render"]
ID = "test-isolated-project"
NUMBER = "1234567890"
PROJECT = {"projectId":ID, "projectNumber":NUMBER, "lifecycleState":"ACTIVE"}
IMAGES = {role:"sha256:"+sha256(role.encode()).hexdigest() for role in code["ROLES"]}


@pytest.fixture(autouse=True)
def fixture(monkeypatch):
    monkeypatch.setitem(render.__globals__, "PROJECT_HASH", sha256(ID.encode()).hexdigest())


def test_four_private_checks_only(tmp_path):
    describe = Mock(return_value=PROJECT)
    plans = render(ID, IMAGES, describe)
    describe.assert_called_once_with(ID, "projects", "describe", ID,
                                     "--format=json(projectId,lifecycleState,projectNumber)")
    assert set(plans) == {"api","worker","push","daily"}
    for role, doc in plans.items():
        meta = doc["metadata"]
        assert meta["namespace"] == NUMBER and meta["labels"]["cloud.googleapis.com/location"] == "asia-northeast1"
        template = doc["spec"]["template"]
        if role == "api":
            assert doc["kind"] == "Service"
            assert meta["annotations"] == {"run.googleapis.com/ingress":"internal",
                                           "run.googleapis.com/invoker-iam-disabled":"false"}
            assert template["metadata"]["annotations"]["autoscaling.knative.dev/minScale"] == "0"
            assert template["metadata"]["annotations"]["autoscaling.knative.dev/maxScale"] == "1"
            unit = template["spec"]
            assert unit["containers"][0]["startupProbe"]["httpGet"] == {"path":"/healthz","port":8080}
        else:
            assert doc["kind"] == "Job"
            assert template["spec"]["taskCount"] == template["spec"]["parallelism"] == 1
            unit = template["spec"]["template"]["spec"]
            assert unit["maxRetries"] == 0
        container, = unit["containers"]
        assert unit["serviceAccountName"] == f"emlis-probe-{role}@{ID}.iam.gserviceaccount.com"
        assert container["image"] == f"asia-northeast1-docker.pkg.dev/{ID}/emlis-check/emlis-probe-{role}@{IMAGES[role]}"
        assert not {"args", "env", "command", "envFrom", "volumeMounts"} & container.keys()
    folder = tmp_path / "plan"
    code["save"](plans, folder)
    assert {p.stem:json.loads(p.read_text()) for p in folder.iterdir()} == plans
    with pytest.raises(FileExistsError):
        code["save"](plans, folder)


@pytest.mark.parametrize("project,images", [
    ("production", IMAGES), (ID, {}), (ID, {**IMAGES,"extra":IMAGES["api"]}),
    (ID, {**IMAGES,"api":"latest"}), (ID, {**IMAGES,"api":IMAGES["push"]}),
    (ID, {**IMAGES,"api":"a"*64})])
def test_wrong_target_or_tag_rejected(project, images):
    describe = Mock(side_effect=AssertionError("unexpected project lookup"))
    with pytest.raises(ValueError):
        render(project, images, describe)
    describe.assert_not_called()


@pytest.mark.parametrize("info", [
    {}, {**PROJECT, "projectId":"unrelated"}, {**PROJECT, "projectNumber":"unset"},
    {**PROJECT, "lifecycleState":"DELETE_REQUESTED"}, {**PROJECT, "projectNumber":None}])
def test_missing_or_unrelated_metadata_rejected(info):
    with pytest.raises(ValueError):
        render(ID, IMAGES, Mock(return_value=info))
