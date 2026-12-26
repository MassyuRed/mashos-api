"""Owner input deletion reaches the existing current-map refresh over isolated SQL."""
import json
from unittest.mock import AsyncMock
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

import analysis_cumulative_service as cumulative
import analysis_model_source as model_sources
import api_emotion_history_manage as history
import astor_job_queue as queue
import supabase_client
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
import test_analysis_cumulative_model_source as cumulative_cases
import test_analysis_merge_scoped_commitments as choice_cases
from test_analysis_cumulative_model_source import insert_material, run, synthetic_response

# Pytest collects these shared fixtures by name.
sql_source = cumulative_cases.sql_source
choice_sql_source = choice_cases.choice_sql_source


@pytest.mark.parametrize(('tier', 'owns_record', 'has_remaining'), [
    ('plus', True, True), ('plus', True, False), ('free', True, True), ('plus', False, True),
], ids=['paid-owner', 'last-record', 'free-owner', 'another-account'])
def test_history_deletion_refreshes_only_its_paid_owners_current_map(
    sql_source, choice_sql_source, monkeypatch, tier, owns_record, has_remaining,
):
    db, rpc = sql_source
    original = insert_material(db, 'role')
    owner = str(UUID(int=1))
    other = str(UUID(int=22))
    remaining = str(UUID(int=23))
    assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [owner, tier])
    assert 'code' not in db.query('insert into auth.users values ($1)', [other])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [other])
    assert 'code' not in db.query('grant select, delete on public.emotions to service_role')
    if has_remaining:
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [remaining, owner, original['created_at'], '私は費用を記録した。', '', original['category'],
             original['emotions'], json.dumps(original['emotion_details'])])
    calls = []

    async def source(prepared):
        calls.append(prepared)
        return synthetic_response(prepared)

    monkeypatch.setattr(cumulative, '_queue_map_update_notification', AsyncMock())
    if tier == 'plus':
        old = run(cumulative.ensure_map(owner, model_source=source))
        assert old['report_id'] and len(calls) == 1
    before = run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': owner}))
    actor = owner if owns_record else other
    await_enqueue = AsyncMock()

    async def authenticate(authorization):
        assert authorization == 'Bearer synthetic'
        return actor

    async def delete(path, *, params, prefer, timeout):
        assert path == '/rest/v1/emotions' and prefer == 'return=representation'
        assert params['user_id'] == 'eq.' + actor and params['id'] == 'eq.' + original['id']
        result = db.query('delete from public.emotions where id=$1 and user_id=$2 returning id,created_at',
                          [original['id'], actor], 'service_role', error_message=True)
        assert 'code' not in result, result
        return httpx.Response(200, json=result['rows'])

    async def read_job(path, *, params, timeout):
        assert path == '/rest/v1/astor_jobs'
        assert params['user_id'] == 'eq.' + owner and params['job_key'] == 'eq.myprofile_latest_refresh:' + owner
        return httpx.Response(200, json=[])

    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr(history, '_require_user_id', authenticate)
    monkeypatch.setattr(history, 'sb_delete', delete)
    monkeypatch.setattr(history, 'require_consent', AsyncMock(return_value={'version':'test','revision':1,'granted':True}))
    monkeypatch.setattr(supabase_client, 'sb_get', read_job)
    monkeypatch.setattr(queue, 'enqueue_job', await_enqueue)
    app = FastAPI()
    history.register_emotion_history_manage_routes(app)
    with TestClient(app) as client:
        path = '/emotion/history/' + original['id']
        response = client.delete(path, headers={'Authorization': 'Bearer synthetic'})
        assert response.status_code == (200 if owns_record else 404)
        retry = client.delete(path, headers={'Authorization': 'Bearer synthetic'})
        assert retry.status_code == 404
    after = run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': owner}))
    assert (after['guard'] != before['guard']) is owns_record
    assert len(calls) == int(tier == 'plus')  # Request only reserves acquisition.
    if tier != 'plus' or not owns_record:
        await_enqueue.assert_not_awaited()
        return
    await_enqueue.assert_awaited_once()
    job = await_enqueue.await_args.kwargs
    assert job['user_id'] == owner and job['job_key'] == 'myprofile_latest_refresh:' + owner
    assert job['job_type'] == 'myprofile_latest_refresh_v1'
    assert job['payload']['trigger'] == 'emotion_history_delete' and job['payload']['force'] is False
    assert {row['original']['id'] for row in after['members']} == ({remaining} if has_remaining else set())
    if not has_remaining:
        transport = AsyncMock(side_effect=AssertionError('no eligible records to acquire'))
        provider = model_sources.SelfHostedSemanticAnalysisModelSource(
            endpoint='https://synthetic-analysis.invalid/chat/completions',
            model=model_sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-key',
            semantic_prompt_version=SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
            transport=httpx.MockTransport(transport),
        )
        monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
        current = run(cumulative.ensure_map(owner, model_source=provider, paid_only=True))
        assert not current['has_visible_content'] and not current['report_id']
        assert current['map_context']['source_count'] == 0
        reread = run(cumulative.ensure_map(owner, ensure=False, paid_only=True))
        assert not reread['has_visible_content'] and not reread['report_id']
        transport.assert_not_awaited()
        assert len(calls) == 1
        return
    current = run(cumulative.ensure_map(owner, model_source=source))
    assert current['report_id'] and current['report_id'] != old['report_id'] and len(calls) == 2
    model_fields = json.loads(calls[-1].messages()[1]['content'])['fields']
    assert [field['text'] for field in model_fields] == ['私は費用を記録した。']
    reread = run(cumulative.ensure_map(owner, ensure=False, model_source=source))
    assert reread['report_id'] == current['report_id'] and reread['content_text'] == current['content_text']
    assert len(calls) == 2
