"""Only synthetic adapters in disposable subprocesses. No app imports."""
import atexit
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "cron_entry.py"
SECRET = "SYNTHETIC_DO_NOT_LOG_573"


def fixture():
    # Exercise all common leak paths, including import/exit-time writes.
    print(SECRET)
    logging.warning(SECRET)
    os.write(1, SECRET.encode())
    os.write(2, SECRET.encode())
    atexit.register(os.write, 2, SECRET.encode())

    async def push(*, body):
        assert body.limit == 300 and body.dry_run is False
        if case == "exception":
            raise RuntimeError(SECRET)
        if case == "interrupted":
            raise SystemExit(SECRET)
        result = dict(status="ok", processed=3, bundles=3, sent=2, skipped=1, errors=0,
                      sent_users=[SECRET], skipped_users=[SECRET], error_samples=[SECRET])
        if case == "partial":
            result.update(errors=1, sent=1)
        if case == "overlap":
            result.update(errors=1)
        if case == "invalid":
            result["sent"] = SECRET
        if case == "inconsistent":
            result["sent"] = 0
        return result

    async def daily():
        due = case != "ordinary"
        missed = 201 if case == "truncated" else 0
        return dict(status="ok", active_users=201,
                    enqueued=dict(daily=201 - missed, weekly=201 if due else 0,
                                  monthly=201 if due else 0),
                    errors=[dict(user_id=SECRET)] * min(missed, 100),
                    rollover=dict(daily_scope=SECRET, weekly_scope=SECRET if due else None,
                                  monthly_scope=SECRET if due else None,
                                  self_structure_monthly_due=due),
                    self_structure_monthly=dict(due=due, reason=SECRET, captured=5,
                        status="failed" if case == "failed" else "ok" if due else "not_due"))

    return SimpleNamespace(ReportDistributionPushBatchRequest=SimpleNamespace,
                           run_report_distribution_push_once=push,
                           _model_to_jsonable=lambda obj: obj, _run_rollover_once=daily)


def invoke(role, scenario, expected):
    args = [str(SCRIPT), role] if scenario == "disabled" else [__file__, role, scenario]
    run = subprocess.run([sys.executable, "-B", *args], capture_output=True, timeout=15,
                         env={"PYTHON_DOTENV_DISABLED": "1"}, text=True)
    assert run.returncode == expected
    assert run.stderr == "" and SECRET not in run.stdout
    assert len(run.stdout.splitlines()) == 1
    return json.loads(run.stdout)


@pytest.mark.parametrize("role", ["push", "daily", SECRET])
def test_no_live_entry(role):
    assert invoke(role, "disabled", 64) == {"outcome": "disabled"}


@pytest.mark.parametrize("scenario", ["exception", "interrupted", "invalid", "inconsistent"])
def test_unknown_never_calls_again(scenario):
    assert invoke("push", scenario, 2) == {"outcome": "unknown_review"}


@pytest.mark.parametrize("scenario,sent,errors", [("ok", 2, 0), ("partial", 1, 1), ("overlap", 2, 1)])
def test_push(scenario, sent, errors):
    assert invoke("push", scenario, errors) == {
        "outcome": "partial_review" if errors else "complete",
        "processed": 3, "sent": sent, "skipped": 1, "errors": errors}


@pytest.mark.parametrize("scenario", ["ordinary", "sunday_first", "failed", "truncated"])
def test_rollover(scenario):
    failed = int(scenario == "failed")
    missed = 201 if scenario == "truncated" else 0
    extra = 0 if scenario == "ordinary" else 201
    code = int(bool(failed or missed))
    expected = dict(outcome="partial_review" if code else "complete", active_users=201,
                    daily=201 - missed, weekly=extra, monthly=extra,
                    enqueue_errors=missed, map_failure=failed)
    if extra and not failed:
        expected["maps_captured"] = 5
    assert invoke("daily", scenario, code) == expected


if __name__ == "__main__":
    sys.path.insert(0, str(SCRIPT.parent))
    from cron_entry import entry

    case = sys.argv[2]
    raise SystemExit(entry([sys.argv[1]], load_fixture=fixture))
