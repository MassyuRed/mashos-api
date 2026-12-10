"""Only candidate GETs retry transient transport failures; no send replay."""
import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
import supabase_client as sb
from today_question_store import TodayQuestionStore
from report_distribution_push_store import ReportDistributionPushStore


@pytest.mark.parametrize('kind', ['today', 'report'])
@pytest.mark.parametrize('failure', ['recover', 'timeout', 'forbidden', 'json'])
def test_candidate_read_retry_boundary(monkeypatch, kind, failure):
    calls = []
    async def transport(request):
        calls.append(request.method)
        if failure == 'timeout' or (failure == 'recover' and len(calls) < 3):
            raise httpx.ReadTimeout('synthetic timeout', request=request)
        if failure == 'forbidden':
            return httpx.Response(403, json={'message': 'forbidden'})
        if failure == 'json':
            return httpx.Response(200, text='invalid-json')
        return httpx.Response(200, json=[])
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            monkeypatch.setattr(sb, 'get_async_client', AsyncMock(return_value=client))
            monkeypatch.setattr(sb, 'SUPABASE_URL', 'https://synthetic.supabase.test')
            monkeypatch.setattr(sb, 'ensure_supabase_config', lambda: None)
            monkeypatch.setattr(sb, 'sb_service_role_headers_json', lambda: {})
            monkeypatch.setattr(sb.asyncio, 'sleep', AsyncMock())
            import today_question_store as today
            import report_distribution_push_store as report
            monkeypatch.setattr(today, 'ensure_supabase_config', lambda: None)
            monkeypatch.setattr(report, 'ensure_supabase_config', lambda: None)
            fetch = TodayQuestionStore()._fetch_profiles_for_push_scan(10) if kind == 'today' else ReportDistributionPushStore().list_pending_candidates(limit=10)
            if failure == 'recover':
                assert await fetch == []
            else:
                with pytest.raises(Exception):
                    await fetch
    asyncio.run(run())
    assert calls == ['GET'] * (3 if failure in ('recover', 'timeout') else 1)


@pytest.mark.parametrize('method', ['POST', 'PATCH'])
def test_write_transport_failure_never_retries_even_with_read_override(monkeypatch, method):
    calls = []
    async def transport(request):
        calls.append(request.method)
        raise httpx.ReadTimeout('synthetic timeout', request=request)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            monkeypatch.setattr(sb, 'get_async_client', AsyncMock(return_value=client))
            monkeypatch.setattr(sb, 'SUPABASE_URL', 'https://synthetic.supabase.test')
            monkeypatch.setattr(sb, 'ensure_supabase_config', lambda: None)
            monkeypatch.setattr(sb, 'sb_service_role_headers_json', lambda: {})
            with pytest.raises(httpx.ReadTimeout):
                await sb.sb_request(method, '/rest/v1/synthetic', read_retry_count=2)
    asyncio.run(run())
    assert calls == [method]


@pytest.mark.parametrize("failure", ("done_ack_lost", "done_not_written", "replacement_claim", "provider_failed"))
@pytest.mark.parametrize("job_type", ("send_fcm_push_v1", "send_web_push_v1"))
def test_push_settlement_never_reopens_delivery_or_overwrites_replacement(monkeypatch, failure, job_type):
    import astor_job_queue as queue
    import astor_worker as worker

    row = {
        "job_key": "synthetic-notification", "job_type": job_type,
        "user_id": "00000000-0000-4000-8000-000000000001", "payload": {}, "status": "queued",
        "attempts": 0, "max_attempts": 5, "priority": 5, "run_after": "2026-11-30T09:00:00Z",
        "updated_at": "2026-11-30T09:00:00Z", "started_at": None, "worker_id": None,
    }
    delivery_count = 0
    provider_calls = 0
    commit_failed = False

    async def get_next(**kwargs):
        if row["status"] != "queued" or row["attempts"] >= 2:
            raise asyncio.CancelledError
        return queue._row_to_job(dict(row))

    async def patch_row(path, *, json, params, prefer, timeout):
        nonlocal commit_failed
        for field, condition in params.items():
            if field == "select":
                continue
            operator, _, value = condition.partition(".")
            actual = row.get(field)
            if ((operator == "eq" and str(actual) != value)
                    or (operator == "neq" and str(actual) == value)
                    or (operator == "is" and actual is not None)):
                return httpx.Response(200, json=[])
        fail_now = json["status"] == "done" and not commit_failed and failure in ("done_ack_lost", "done_not_written")
        if not (fail_now and failure == "done_not_written"):
            row.update(json)
        if fail_now:
            commit_failed = True
            raise httpx.ReadTimeout("synthetic lost completion response")
        return httpx.Response(200, json=[dict(row)] if prefer == "return=representation" else [])

    async def send(user_id, payload):
        nonlocal provider_calls, delivery_count
        provider_calls += 1
        if failure == "provider_failed" and provider_calls == 1:
            raise RuntimeError("synthetic provider unavailable")
        delivery_count += 1
        if failure == "replacement_claim":
            row.update(worker_id="replacement", started_at="2026-11-30T09:01:00Z",
                       updated_at="2026-11-30T09:01:00Z", attempts=2)
        return {"status": "sent"}

    monkeypatch.setenv("ASTOR_WORKER_ID", "fixture-worker")
    monkeypatch.setattr(queue, "ensure_supabase_config", lambda: None)
    monkeypatch.setattr(queue, "sb_patch", patch_row)
    monkeypatch.setattr(queue.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(worker, "fetch_next_queued_job", get_next)
    monkeypatch.setattr(worker, "_run_worker_maintenance", AsyncMock())
    send_handler = "deliver_web_push_job" if job_type == "send_web_push_v1" else "_handle_send_fcm_push_v1"
    monkeypatch.setattr(worker, send_handler, send)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker._worker_loop())
    assert delivery_count == 1
    assert provider_calls == (2 if failure == "provider_failed" else 1)
    assert row["status"] == ("running" if failure == "replacement_claim" else "done")
    if failure == "replacement_claim":
        assert row["worker_id"] == "replacement"
