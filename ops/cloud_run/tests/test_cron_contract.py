"""Inspect actual deployed CLI functions. No imports of the application or network jobs."""
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

BLOBS = {"push": "fc55f4f1c7487bd97981ed7a00482e31571ecc67",
         "daily": "c96e3663cf7031d1a6c5f84af3094cf16695c5c9"}


def functions(role, names, **stubs):
    directory = os.environ.get("EMLIS_CRON_SOURCES")
    if not directory:
        pytest.skip("Supply pinned <role>/app.py files under EMLIS_CRON_SOURCES")
    data = (Path(directory) / role / "app.py").read_bytes()
    actual = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if actual != BLOBS[role]:
        raise ValueError("Not the audited app.py for this role")
    tree = ast.parse(data)
    tree.body = [fn for fn in tree.body if isinstance(fn, ast.FunctionDef) and fn.name in names]
    assert {fn.name for fn in tree.body} == set(names)
    for fn in tree.body:
        assert not fn.decorator_list
    namespace = dict(json=json, logger=logging.getLogger(__name__), **stubs)
    import __future__
    exec(compile(tree, role, "exec", flags=__future__.annotations.compiler_flag), namespace)
    return namespace[names[0]]


def test_push_partial_failure_and_identifier_are_visible_in_legacy_cli(capsys):
    async def fake_batch(*, body):
        assert body.limit == 300 and not body.dry_run
        return dict(status="ok", errors=1, error_samples=["synthetic_identifier"])

    run = functions("push", ["_run_report_distribution_push_cli", "_parse_optional_cli_limit",
                             "_model_to_jsonable"], run_report_distribution_push_once=fake_batch,
                    ReportDistributionPushBatchRequest=SimpleNamespace)
    assert run(["300"]) == 0  # characterizes current false success, not a release criterion
    printed = json.loads(capsys.readouterr().out)
    assert printed["errors"] == 1 and printed["error_samples"] == ["synthetic_identifier"]


@pytest.mark.parametrize("status,code", [("failed", 1), ("completed", 0)])
def test_daily_exit_code(status, code, capsys):
    async def fake_rollover():
        return {"self_structure_monthly": {"status": status}}

    run = functions("daily", ["_run_rollover_cli"], _run_rollover_once=fake_rollover)
    assert run() == code
    assert json.loads(capsys.readouterr().out)["self_structure_monthly"]["status"] == status


def test_midnight_in_tokyo_when_sunday_is_first_of_month():
    def periods(kind, now):
        return SimpleNamespace(period_start_utc=now - timedelta(days=1),
                               dist_utc=now, period_end_utc=now-timedelta(seconds=1))

    plan = functions("daily", ["_build_rollover_plan"], JST=ZoneInfo("Asia/Tokyo"),
                     _build_analysis_target_period=periods)
    t = datetime(2026, 10, 31, 15, tzinfo=timezone.utc)
    before = plan(t - timedelta(seconds=1))
    assert before["weekly_scope"] is None and before["monthly_scope"] is None
    now = plan(t)
    assert now["distribution_key"] == "2026-11-01" and now["run_self_structure_monthly"]
    assert now["daily_scope"] == "emotion_daily:2026-10-31"
    assert now["weekly_scope"] == "emotion_weekly:2026-11-01"
    assert now["monthly_scope"] == "emotion_monthly:2026-10"
