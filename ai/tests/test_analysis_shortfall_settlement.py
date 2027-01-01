"""A conclusive map shortfall belongs to just one successful owner revision."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
import astor_job_queue as queue
import astor_self_structure_report as report
import astor_worker as worker
import health_consent_guard as consent


OWNER = '00000000-0000-4000-8000-000000000001'
GUARD = 'analysis-db-cumulative-v1:' + 'a' * 64
MARKER = 'analysis_shortfall_v1'


def shortfall(tier='plus'):
    result = service._response(None, tier=tier, coverage={'source_count': 2})
    return dict(result, _shortfall_guard=GUARD)


@pytest.fixture
def claim(monkeypatch):
    stamp = queue._now_iso_z()
    row = dict(job_key='myprofile_latest_refresh:' + OWNER, user_id=OWNER,
               job_type='myprofile_latest_refresh_v1', status='running', worker_id='worker',
               attempts=1, max_attempts=8, updated_at=stamp, started_at=stamp, run_after=stamp,
               health_consent_version='test', health_consent_revision=7, payload=dict(trigger='map_view'))
    monkeypatch.setenv('ASTOR_WORKER_ID', 'worker')
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setattr(queue, 'ensure_supabase_config', lambda: None)

    async def store(path, *, params, json, **kwargs):
        assert path == '/rest/v1/' + queue.JOBS_TABLE
        for key, wanted in params.items():
            if key == 'select':
                continue
            op, _, value = wanted.partition('.')
            assert op in ('eq', 'neq')
            if (value == str(row[key])) != (op == 'eq'):
                return httpx.Response(200, json=[])
        row.update(deepcopy(json))
        return httpx.Response(200, json=[{'job_key': row['job_key']}])

    monkeypatch.setattr(queue, 'sb_patch', store)
    return queue._row_to_job(deepcopy(row)), row


def finish(job, guard=GUARD):
    return asyncio.run(queue.mark_done_if_unchanged(
        job_key=job.job_key, worker_id=job.worker_id, expected_updated_at=job.updated_at,
        claim=job, map_shortfall_guard=guard))


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_canonical_claim_settles_without_a_failure_or_logged_guard(claim, monkeypatch, caplog, tier):
    job, row = claim
    caplog.set_level('INFO')
    engine = AsyncMock(return_value=shortfall(tier))
    monkeypatch.setattr(service, 'ensure_map', engine)
    monkeypatch.setattr(consent, 'read_current_consent', AsyncMock(return_value=dict(
        version='test', revision=7, granted=True)))
    monkeypatch.setattr(worker, '_run_worker_maintenance', AsyncMock())
    monkeypatch.setattr(worker, 'fetch_next_queued_job', AsyncMock(side_effect=[job, asyncio.CancelledError()]))
    monkeypatch.setattr(worker, 'claim_job', AsyncMock(return_value=job))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker._aggregate_loop(asyncio.Event()))
    engine.assert_awaited_once_with(OWNER, force=False, paid_only=True)
    assert row['status'] == 'done' and row['last_error'] is None
    assert row['payload'] == {'trigger': 'map_view', MARKER: GUARD}
    assert job.payload == {'trigger': 'map_view'}
    assert 'job done' in caplog.text and GUARD not in caplog.text
    direct = asyncio.run(report.refresh_myprofile_latest_report(user_id=OWNER))
    assert direct['status'] == 'empty' and GUARD not in str(direct)


@pytest.mark.parametrize('bad', [
    dict(_shortfall_guard=GUARD.upper()), dict(_shortfall_guard=GUARD + '\n'),
    dict(_shortfall_guard=None), dict(_shortfall_guard='a' * 64),
    dict(has_visible_content=True), dict(report_id=OWNER), dict(content_text='not empty'),
    dict(map_subscription_tier='free'), dict(skip_reason='analysis_saved_map_unavailable'),
    dict(reason=service.NO_ACCEPTED_MAP_STRUCTURE), dict(refresh_status='failed'),
])
def test_reject_malformed_or_contradictory_results(claim, monkeypatch, bad):
    receipt = []
    monkeypatch.setattr(service, 'ensure_map', AsyncMock(return_value=dict(shortfall(), **bad)))
    with pytest.raises(report.AnalysisMapContentUnavailable) as failed:
        asyncio.run(report.refresh_myprofile_latest_report(user_id=OWNER, _on_shortfall=receipt.append))
    assert str(failed.value) == service.NO_ACCEPTED_MAP_STRUCTURE and not receipt


@pytest.mark.parametrize('changed', [
    dict(worker_id='replacement'), dict(health_consent_revision=8), dict(health_consent_version='new'),
    dict(updated_at='2027-01-02T03:00:00Z', payload={'trigger': 'emlis_answer'}),
    dict(status='queued', attempts=0, payload={'trigger': 'manual', 'force': True}),
])
def test_old_lease_cannot_mark_replacement(claim, changed):
    job, row = claim
    row.update(changed)
    newer = deepcopy(row)
    assert not finish(job)
    assert row == newer


@pytest.mark.parametrize('retry', [False, True])
def test_other_results_do_not_reuse_marker(claim, retry):
    job, row = claim
    job.payload[MARKER] = row['payload'][MARKER] = GUARD
    if retry:
        asyncio.run(queue.requeue(job_key=job.job_key, worker_id=job.worker_id, claim=job, error='retry'))
        assert row['status'] == 'queued'
    else:
        assert finish(job, guard=None)
    assert row['payload'] == {'trigger': 'map_view'}


def test_transport_failure_and_empty_without_receipt_are_not_shortfall(claim, monkeypatch):
    receipt = []
    empty = service._response(None, tier='plus', coverage={'source_count': 2})
    monkeypatch.setattr(service, 'ensure_map', AsyncMock(side_effect=[empty, TimeoutError()]))
    asyncio.run(report.refresh_myprofile_latest_report(user_id=OWNER, _on_shortfall=receipt.append))
    with pytest.raises(TimeoutError):
        asyncio.run(report.refresh_myprofile_latest_report(user_id=OWNER, _on_shortfall=receipt.append))
    assert receipt == []


def test_bad_guard_or_unknown_receipt_never_writes(claim, monkeypatch, caplog):
    job, row = claim
    with pytest.raises(queue.MapJobClaimUnavailable):
        finish(job, guard=GUARD.upper())
    monkeypatch.setattr(queue, 'sb_patch', AsyncMock(return_value=httpx.Response(400, text=GUARD)))
    assert not finish(job)
    assert GUARD not in caplog.text
    assert row['status'] == 'running' and MARKER not in row['payload']
