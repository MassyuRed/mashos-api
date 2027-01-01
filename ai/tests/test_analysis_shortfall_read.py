"""Only the current paid owner may reuse a successful empty analysis."""
import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

import analysis_cumulative_service as service
import api_self_structure as routes
import astor_job_queue as queue
from test_analysis_cumulative import OWNER


def test_latest_poll_retry_and_changed_input(monkeypatch):
    job = dict(status='done', job_type='myprofile_latest_refresh_v1', shortfall='analysis-db-cumulative-v1:' + 'a'*64)
    source = dict(items=[], subscription_tier='plus')
    guard = AsyncMock(return_value=True)
    enqueue = AsyncMock()

    async def read(path, *, params, **kwargs):
        assert path == '/rest/v1/astor_jobs' and params['user_id'] == 'eq.' + OWNER
        assert params['job_key'] == 'eq.myprofile_latest_refresh:' + OWNER
        return httpx.Response(200, json=[job])

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','development')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED','true')
    monkeypatch.setattr(routes, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr('supabase_client.sb_get',read)
    monkeypatch.setattr(service,'read_maps',AsyncMock(return_value=source))
    monkeypatch.setattr(service,'_rpc',guard)
    monkeypatch.setattr(queue,'enqueue_job',enqueue)
    app = FastAPI()
    routes.register_self_structure_routes(app)

    async def run():
        path = '/self-structure/latest'
        headers = {'Authorization':'Bearer synthetic','X-Watashi-Map-Retained-Read':'v1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://synthetic',headers=headers) as client:
            for suffix in ('?background=true','?background=true&ensure=false','/status'):
                response = await client.get(path+suffix)
                assert response.status_code == 200
                row = response.json()
                assert not row['has_visible_content'] and not row.get('refresh_status')
                assert row['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
                assert 'guard' not in response.text and 'analysis_shortfall_v1' not in response.text
                if suffix != '/status':
                    assert row['reason'] == 'insufficient_input'
                guard.assert_awaited_with('analysis_map_shortfall_current',{'p_user_id':OWNER})
            enqueue.assert_not_awaited()
            assert (await client.get(path+'?background=true&force=true')).json()['refresh_status'] == 'queued'
            assert enqueue.await_args.kwargs['payload']['force'] is True
            enqueue.reset_mock()
            guard.return_value = False
            updated = (await client.get(path+'?background=true')).json()
            assert updated['refresh_status'] == 'queued' and updated['skip_reason'] != service.INSUFFICIENT_MAP_INPUT
            enqueue.assert_awaited_once()
            enqueue.reset_mock()
            guard.return_value = 'true'
            broken = (await client.get(path+'?background=true')).json()
            assert broken['refresh_status'] == 'failed' and broken['skip_reason'] != service.INSUFFICIENT_MAP_INPUT
            guard.reset_mock()
            job['shortfall'] = None
            assert (await client.get(path+'?background=true')).json()['refresh_status'] == 'queued'
            guard.assert_not_awaited()
            job.update(status='failed', last_error='analysis_model_source_unavailable')
            assert (await client.get(path+'?background=true')).json()['refresh_status'] == 'queued'
            guard.assert_not_awaited()
            job.update(status='done', last_error=None)
            source['subscription_tier']='free'
            assert (await client.get(path+'?background=true')).status_code == 403
            guard.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_completed_withdrawal_is_empty_and_changed_material_can_reopen(monkeypatch, tier):
    job = dict(status='done', job_type='myprofile_latest_refresh_v1', shortfall='analysis-db-cumulative-v1:' + 'a'*64)
    guard = AsyncMock(return_value=True)
    enqueue = AsyncMock()

    async def read_maps(owner, **kw):
        assert owner == OWNER
        if kw.get('retained'):
            return dict(subscription_tier=tier, prior_disproven=True, items=[dict(content_text='old body')])
        return dict(subscription_tier=tier, items=[])

    async def read(path, *, params, **kw):
        assert params['user_id'] == 'eq.' + OWNER
        return httpx.Response(200, json=[job])

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr(routes, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr('supabase_client.sb_get', read)
    monkeypatch.setattr(service, 'read_maps', read_maps)
    monkeypatch.setattr(service, '_rpc', guard)
    monkeypatch.setattr(queue, 'enqueue_job', enqueue)
    app = FastAPI()
    routes.register_self_structure_routes(app)

    async def check():
        path = '/self-structure/latest'
        headers = {'Authorization': 'Bearer synthetic', 'X-Watashi-Map-Retained-Read': 'v1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://synthetic', headers=headers) as client:
            for suffix in ('?background=true', '?background=true&ensure=false', '/status'):
                response = await client.get(path + suffix)
                assert response.status_code == 200
                row = response.json()
                assert not row['has_visible_content'] and not row.get('refresh_status')
                assert row['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
                assert 'old body' not in response.text and 'guard' not in response.text
            enqueue.assert_not_awaited()
            guard.return_value = False
            stale = await client.get(path + '?background=true&ensure=false')
            assert not stale.json()['has_visible_content']
            enqueue.assert_not_awaited()
            fresh = await client.get(path + '?background=true')
            assert fresh.json()['refresh_status'] == 'queued' and 'old body' not in fresh.text
            enqueue.assert_awaited_once()
            enqueue.reset_mock()
            job.update(status='failed', last_error=service.NO_ACCEPTED_MAP_STRUCTURE)
            assert (await client.get(path + '?background=true')).json()['refresh_status'] == 'failed'
            enqueue.assert_not_awaited()
    asyncio.run(check())
