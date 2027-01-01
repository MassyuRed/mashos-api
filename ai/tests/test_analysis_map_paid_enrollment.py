"""Automatic refresh on a paid view, with synthetic owners and local SQL only."""
import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

from fastapi import FastAPI
import httpx

import analysis_cumulative_service as service
import api_self_structure as routes
import astor_job_queue as queue
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source, _map_owner_consent  # noqa: F401


def test_first_paid_view_then_rejoin_and_new_input(choice_sql_source, monkeypatch):
    """Use profile-only plan transitions. Keep the queue transport in memory."""
    db = choice_sql_source
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'free')", [OWNER])

    def tier(value):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [OWNER, value])

    def save(index):
        assert 'code' not in db.query(
            "insert into public.emotions values ($1,$2,$3,$4,'',array['仕事'],array['平穏'],'[]')",
            [str(UUID(int=index)), OWNER, f'2026-11-{index:02d}T01:00:00', '私は考えをノートに書いた。'])

    job = {}
    reservations = []

    async def read(path, *, params, **kwargs):
        assert path == '/rest/v1/astor_jobs'
        assert params['user_id'] == 'eq.' + OWNER
        assert params['job_key'] == 'eq.myprofile_latest_refresh:' + OWNER
        return httpx.Response(200, json=[job] if job else [])

    async def write(path, *, params, json, **kwargs):
        assert path == '/rest/v1/astor_jobs'
        if job:
            assert params['updated_at'] == 'eq.' + job['updated_at']
            assert params['status'] == 'eq.' + job['status']
        assert json['user_id'] == OWNER and json['health_consent_revision'] == 1
        assert json['payload']['force'] is False
        reservations.append(json['payload']['trigger'])
        job.update({'status': 'queued', **json})
        return httpx.Response(200, json=[job])

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr('supabase_client.sb_get', read)
    monkeypatch.setattr(queue, 'ensure_supabase_config', lambda: None)
    monkeypatch.setattr(queue, 'sb_get', read)
    monkeypatch.setattr(queue, 'sb_post', write)
    monkeypatch.setattr(queue, 'sb_patch', write)
    monkeypatch.setattr(routes, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    # Use the in-process observed compiler only to seed the retained map.
    monkeypatch.setattr('analysis_model_source.application_analysis_model_source', lambda: None)
    monkeypatch.setattr(service, '_model_response', AsyncMock(side_effect=AssertionError('unexpected inference')))
    app = FastAPI()
    routes.register_self_structure_routes(app)

    async def check():
        path = '/self-structure/latest?background=true'
        headers = {'Authorization': 'Bearer synthetic', 'X-Watashi-Map-Retained-Read': 'v1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://synthetic',
                                     headers=headers) as client:
            save(11)
            save(12)
            assert (await client.get(path)).status_code == 403
            assert await service.request_map_refresh(OWNER, trigger='emotion_submit') is None
            assert not reservations
            tier('plus')
            assert (await client.get(path + '&ensure=false')).json()['has_visible_content'] is False
            assert not reservations
            first = (await client.get(path)).json()
            assert first['refresh_status'] == 'queued' and not first['has_visible_content']
            assert (await client.get(path)).json()['refresh_status'] == 'queued'
            assert reservations == ['map_view']

            saved = await service.ensure_map(OWNER, paid_only=True)
            assert saved['refreshed'] and saved['map_context']['source_count'] == 2
            job.update(status='done')
            assert (await client.get(path)).json()['report_id'] == saved['report_id']
            tier('free')
            assert (await client.get(path)).status_code == 403
            save(13)
            assert await service.request_map_refresh(OWNER, trigger='emotion_submit') is None
            assert reservations == ['map_view']

            tier('plus')
            renewed = (await client.get(path)).json()
            assert renewed['report_id'] == saved['report_id']
            assert renewed['reason'] == service.PREVIOUS_MAP_RETAINED
            assert renewed['refresh_status'] == 'queued'
            assert reservations == ['map_view', 'map_view']
            current = await service.ensure_map(OWNER, paid_only=True)
            assert current['report_id'] != saved['report_id'] and current['map_context']['source_count'] == 3
            job.update(status='done')
            assert (await client.get(path)).json()['report_id'] == current['report_id']
            save(14)
            assert await service.request_map_refresh(OWNER, trigger='emotion_submit') == 'queued'
            assert (await client.get(path)).json()['refresh_status'] == 'queued'
            assert reservations == ['map_view', 'map_view', 'emotion_submit']
            service._model_response.assert_not_awaited()

    asyncio.run(check())
