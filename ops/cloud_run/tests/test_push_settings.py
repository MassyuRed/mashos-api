"""Exercise the proposed 72f867ef patch against disposable copies and fake I/O."""
import __future__
import ast
import asyncio
from datetime import datetime, timezone
from hashlib import sha1
import os
from pathlib import Path
import re
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import pytest

FILES = {"api_cron_distribution.py": "5ef510007337c3a281e8b86e5ee894e6d36f4938",
         "report_distribution_settings_store.py": "ecc16aa161f04a6a748fbddec70c7d7bc5950ada"}
PATCH = Path(__file__).resolve().parents[1] / "push_settings.patch"
NOW = datetime(2026, 12, 16, 3, tzinfo=timezone.utc)  # noon in Tokyo


@pytest.fixture(scope="module")
def candidate(tmp_path_factory):
    directory = os.getenv("EMLIS_CRON_SOURCES")
    if not directory:
        pytest.skip("Supply both pinned 72f867ef source files under EMLIS_CRON_SOURCES/push")
    work = tmp_path_factory.mktemp("push-candidate")
    target = work / "ai/services/ai_inference"
    target.mkdir(parents=True)
    for name, oid in FILES.items():
        data = (Path(directory) / "push" / name).read_bytes()
        if sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != oid:
            raise ValueError("Unexpected push source revision")
        (target / name).write_bytes(data)
    staging = runpy.run_path(str(PATCH.with_name("stage.py")))
    staging["apply_candidate"](work, list(FILES), PATCH.name)
    return target


def load_functions(path, names, scope):
    # Select only the audited functions. No module imports or startup side effects.
    tree = ast.parse(path.read_bytes())
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                        ast.ClassDef)) and n.name in names]
    assert {n.name for n in tree.body} == names
    exec(compile(tree, path.name, "exec", flags=__future__.annotations.compiler_flag), scope)


def response(rows, content_range, status=200):
    return SimpleNamespace(status_code=status, json=lambda: rows, headers={"content-range": content_range})


def row(uid, enabled, delivery="00:00"):
    return dict(user_id=uid, notification_enabled=enabled, delivery_time_local=delivery,
                timezone_name="Asia/Tokyo")


def batch(candidate, replies, *, users=("a",), defaults=True, missing_store=False):
    candidates = [dict(user_id=u, distribution_key="day", report_family="eligible") for u in users]
    calls = SimpleNamespace(fetch=AsyncMock(side_effect=replies), mark=AsyncMock(),
                            send=AsyncMock(return_value={"send_status": "sent"}))
    store = SimpleNamespace(list_pending_candidates=AsyncMock(return_value=candidates),
                            mark_bundle_delivered=calls.mark)
    ns = dict(HTTPException=HTTPException, ensure_supabase_config=lambda: None, sb_get=calls.fetch,
              REPORT_DISTRIBUTION_SETTINGS_TABLE="synthetic",
              REPORT_DISTRIBUTION_DEFAULT_NOTIFICATION_ENABLED=defaults,
              REPORT_DISTRIBUTION_DEFAULT_DELIVERY_TIME="00:00",
              REPORT_DISTRIBUTION_DEFAULT_TIMEZONE="Asia/Tokyo",
              ReportDistributionPushStore=lambda: store, ReportDistributionPushBatchResponse=SimpleNamespace,
              _parse_now_utc=lambda value: NOW, _iso_utc=lambda now: now.isoformat(),
              _is_push_enabled_report_family=lambda name: True, _send_report_distribution_bundle_push=calls.send,
              _build_report_distribution_push_payload=lambda *a, **kw: {}, ZoneInfo=ZoneInfo,
              _HHMM_RE=re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$"))
    load_functions(candidate / "report_distribution_settings_store.py",
                   {"_in_filter", "_normalize_delivery_time_local", "_normalize_timezone_name",
                    "_parse_iso_utcish", "_settings_public", "report_distribution_default_settings_public",
                    "is_bundle_due_for_settings", "ReportDistributionSettingsStore"}, ns)
    if missing_store:
        ns["ReportDistributionSettingsStore"] = None
    load_functions(candidate / "api_cron_distribution.py", {"run_report_distribution_push_once"}, ns)
    body = SimpleNamespace(limit=300, dry_run=False, now_iso=None)
    return calls, ns["run_report_distribution_push_once"](body=body)


@pytest.mark.parametrize("bad", [
    TimeoutError("synthetic_user_private"), response([], "*/0", 502),
    response([row("a", True)], "0-0/2", 206), response([row("a", True)], "0-0/2"),
    response([], "*/1"), response([], None), response({}, "*/0"),
    response([row("a", "false")], "0-0/1"), response([row("other", True)], "0-0/1"),
    response([row("a", False), row("a", True)], "0-1/2"),
])
def test_settings_failure_holds_entire_batch(candidate, bad):
    calls, operation = batch(candidate, [bad], users=("a", "b"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(operation)
    assert exc.value.status_code == 503 and exc.value.detail == "distribution_settings_unavailable"
    calls.send.assert_not_awaited()
    calls.mark.assert_not_awaited()


def test_unavailable_store_or_failure_in_second_chunk_stops_before_any_send(candidate):
    for replies, missing in (([], True), ([response([], "*/0"), TimeoutError()], False)):
        calls, operation = batch(candidate, replies, users=[str(i) for i in range(65)], missing_store=missing)
        with pytest.raises(HTTPException) as exc:
            asyncio.run(operation)
        assert exc.value.status_code == 503 and calls.fetch.await_count == (0 if missing else 2)
        calls.send.assert_not_awaited()
        calls.mark.assert_not_awaited()


def test_disabled_due_and_not_yet_due(candidate):
    rows = [row("a", False), row("b", True), row("c", True, "13:00")]
    calls, operation = batch(candidate, [response(rows, "0-2/3")], users=("a", "b", "c"))
    result = asyncio.run(operation)
    assert calls.fetch.await_args.kwargs["prefer"] == "count=exact"
    assert (result.processed, result.sent, result.skipped, result.errors) == (3, 1, 2, 0)
    calls.send.assert_awaited_once()
    assert calls.send.await_args.kwargs["user_id"] == "b"
    marks = {c.kwargs["user_id"]: c.kwargs["payload"]["send_status"] for c in calls.mark.await_args_list}
    assert marks == {"a": "suppressed_disabled", "b": "sent"}


@pytest.mark.parametrize("default", [False, True])
def test_confirmed_no_row_preserves_configured_defaults(candidate, default):
    calls, operation = batch(candidate, [response([], "*/0")], defaults=default)
    result = asyncio.run(operation)
    assert result.errors == 0 and result.sent == calls.send.await_count == int(default)
    assert calls.mark.await_count == 1


def test_empty_candidates_do_not_need_settings(candidate):
    calls, operation = batch(candidate, [], users=(), missing_store=True)
    assert asyncio.run(operation).processed == 0
    calls.fetch.assert_not_awaited()
    calls.mark.assert_not_awaited()
    calls.send.assert_not_awaited()
