"""Every subprocess is replaced before running the command. No Google credentials."""
import json
from pathlib import Path
import runpy
import subprocess
from unittest.mock import Mock

import pytest


APP = runpy.run_path(str(Path(__file__).resolve().parents[1] / "project_check.py"))
ID = "emlis-validation-example"
ARGS = ["--validation-project", ID]
PRIVATE = "synthetic-private-marker"
PROJECT = dict(projectId=ID, projectNumber="456789123456", lifecycleState="ACTIVE", name=PRIVATE)
BILLING = dict(projectId=ID, billingEnabled=True, billingAccountName=PRIVATE)
ENABLED = "\n".join(sorted(APP["REQUIRED"] | {PRIVATE + ".example.test"})) + "\n"


def result(body, code=0):
    return subprocess.CompletedProcess(["mock"], code, body if isinstance(body, str) else json.dumps(body), PRIVATE)


@pytest.fixture(autouse=True)
def cli(monkeypatch):
    fake = Mock(side_effect=AssertionError("unexpected command"))
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setenv("CLOUDSDK_CORE_PROJECT", "different-default")
    monkeypatch.setenv("CLOUDSDK_CORE_LOG_HTTP", "true")
    return fake


def run(cli, capsys, answers, code):
    cli.side_effect = answers
    assert APP["main"](ARGS) == code
    out, err = capsys.readouterr()
    assert not err and PRIVATE not in out and PROJECT["projectNumber"] not in out
    return json.loads(out)


def test_only_reads_and_reports_selected_fields(cli, capsys):
    report = run(cli, capsys, [result(PROJECT), result(BILLING), result(ENABLED)], 0)
    assert report == dict(project_id=ID, project_match="yes", lifecycle="ACTIVE",
                          project_number_present="yes", billing_enabled="yes",
                          enabled_required_apis=sorted(APP["REQUIRED"]), missing_required_apis=[])
    assert len(APP["REQUIRED"]) == 10 and "run.googleapis.com" in APP["REQUIRED"]
    commands = [
        ["projects", "describe", ID, "--format=json(projectId,lifecycleState,projectNumber)"],
        ["billing", "projects", "describe", ID, "--format=json(projectId,billingEnabled)"],
        ["services", "list", "--enabled", "--format=value(config.name)"]]
    for call, command in zip(cli.call_args_list, commands, strict=True):
        assert call.args == (["gcloud", *command, "--project=" + ID, "--quiet", "--verbosity=none"],)
        kw = call.kwargs
        assert kw["stdin"] == kw["stderr"] == subprocess.DEVNULL and kw["stdout"] == subprocess.PIPE
        assert kw["timeout"] <= 30 and not kw.get("shell")
        assert kw["env"]["CLOUDSDK_CORE_DISABLE_FILE_LOGGING"] == "true"
        assert kw["env"]["CLOUDSDK_CORE_LOG_HTTP"] == "false"
        assert kw["env"]["CLOUDSDK_CORE_DISABLE_USAGE_REPORTING"] == "true"


@pytest.mark.parametrize("args", [[], ["--project", ID], ["--validation-project", "--help"],
                                  ["--validation-project", "1234567890"], [*ARGS, PRIVATE],
                                  ["--validation-project", PRIVATE + "@example.test"], ARGS])
def test_refuse_unselected_invalid_or_excluded_before_any_read(cli, capsys, monkeypatch, args):
    # Test the deny list using a synthetic ID only.
    monkeypatch.setitem(APP["main"].__globals__, "EXCLUDED", {APP["sha256"](ID.encode()).hexdigest()})
    assert APP["main"](args) == 2
    captured = capsys.readouterr()
    assert not captured.out and PRIVATE not in captured.err
    cli.assert_not_called()


@pytest.mark.parametrize("bad", [
    result({**PROJECT, "projectId": PRIVATE}), result({**PROJECT, "lifecycleState": "DELETE_REQUESTED"}),
    result({**PROJECT, "projectNumber": None}), result({**PROJECT, "projectNumber": "bad"}),
    result({**PROJECT, "lifecycleState": PRIVATE}), result(PRIVATE, 1), result("not-json"),
    FileNotFoundError(PRIVATE), subprocess.TimeoutExpired(PRIVATE, 30)])
def test_unconfirmed_target_stops_before_billing_and_services(cli, capsys, bad):
    report = run(cli, capsys, [bad], 1)
    assert cli.call_count == 1 and report["billing_enabled"] == "unknown"
    assert report["missing_required_apis"] is None


@pytest.mark.parametrize("bad,state", [
    (result({**BILLING, "billingEnabled": False}), "no"), (result({**BILLING, "projectId": PRIVATE}), "unknown"),
    (result({**BILLING, "billingEnabled": "true"}), "unknown"), (result(PRIVATE, 1), "unknown"),
    (result([]), "unknown"), (subprocess.TimeoutExpired(PRIVATE, 30), "unknown")])
def test_billing_denied_disabled_and_unknown_are_distinct(cli, capsys, bad, state):
    report = run(cli, capsys, [result(PROJECT), bad, result(ENABLED)], 1)
    assert report["billing_enabled"] == state and report["missing_required_apis"] == []


@pytest.mark.parametrize("bad,missing", [(result(ENABLED.replace("run.googleapis.com\n", "")), ["run.googleapis.com"]),
                                          (result(PRIVATE, 1), None), (result("unexpected output"), None)])
def test_unavailable_listing_does_not_mean_services_are_disabled(cli, capsys, bad, missing):
    report = run(cli, capsys, [result(PROJECT), result(BILLING), bad], 1)
    assert report["billing_enabled"] == "yes" and report["missing_required_apis"] == missing
