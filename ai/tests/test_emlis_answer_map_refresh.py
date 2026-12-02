"""The normal Emlis answer route hands off committed Plus material to the existing owner map."""
import json
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest

import analysis_cumulative_service as cumulative
import api_account_visibility
import astor_job_queue
import emlis_thread_store
from api_emlis_thread import register_emlis_thread_routes
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_analysis_cumulative_model_source import sql_source
from test_analysis_merge_scoped_commitments import choice_sql_source
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import run


@pytest.mark.parametrize('operation', ['answer', 'lost_ack', 'skip', 'queue_unavailable'])
def test_paid_answer_route_refreshes_settled_map_once(choice_sql_source, monkeypatch, operation):
    db = choice_sql_source
    user, parent, independent, other = (str(uuid4()) for _ in range(4))
    for uid in (user, other):
        assert 'code' not in db.query('insert into auth.users values ($1)', [uid])
        assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [uid])
    for ref, memo, action, selection in (
        (parent, '頼られることが好きだと思っていました。でも、どんな相手だと引き受けたくなるかはまだ分からない。',
         '水槽のふたを閉じた。', '自己理解'),
        (independent, '私は費用を記録した。', '', '平穏'),
    ):
        assert 'code' not in db.query(
            "insert into public.emotions values ($1,$2,(now()-interval '1 minute') at time zone 'UTC',$3,$4,"
            "array['仕事'],array[$5::text],$6)",
            [ref, user, memo, action, selection, json.dumps([dict(type=selection, strength='medium')])])
    lost = False

    async def rpc(name, payload, **kwargs):
        nonlocal lost
        result = await db.rpc(name, payload, **kwargs)
        if (operation == 'lost_ack' and not lost and name == 'emlis_thread_commit' and result.status_code == 200
                and any(event['kind'] == 'ANSWER' for event in payload['p_events'])):
            lost = True
            return httpx.Response(503, json={'detail': 'synthetic lost acknowledgment'})
        return result

    async def provider(material):
        answered = bool(json.loads(material.material_json)['current_answers'])
        text = ('都合を先に聞いてくれた相手なら、引き受けたいと思えたんですね。'
                if answered else '引き受けたいと思う相手について、今も考えているんですね。')
        return NaturalReply(text, 'synthetic-emlis-model', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    initial = run(owner.start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER'
    settled = run(cumulative.ensure_map(user))
    assert settled['report_id']
    assert [row['id'] for row in run(cumulative.read_maps(user, limit=1, metadata_only=True))['items']] == [settled['report_id']]
    answer_text = '相手がこちらの都合を先に聞いてくれたときは、引き受けたいと思いました。'

    async def auth(token):
        if token == 'synthetic-owner':
            return user
        if token == 'synthetic-other':
            return other
        raise HTTPException(401, 'auth')

    handoffs = []

    async def enqueue(**kwargs):
        # Actual SQL must have committed the answer before the route callback.
        assert not (await cumulative.read_maps(user, limit=1, metadata_only=True))['items']
        snapshot = await cumulative._rpc('analysis_cumulative_source_snapshot', {'p_user_id': user})
        request = cumulative._cumulative_model_request(user, snapshot)
        record = next(member for member in request.members if member.saved_record_ref == parent)
        supplement, = record.supplements
        assert supplement.text == answer_text
        handoffs.append(supplement.text)
        if operation == 'queue_unavailable':
            raise RuntimeError('isolated queue failure')

    queued = AsyncMock(side_effect=enqueue)
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr(cumulative, 'map_refresh_status', AsyncMock(return_value=None))
    monkeypatch.setattr(astor_job_queue, 'enqueue_job', queued)
    monkeypatch.setattr(api_account_visibility, '_resolve_user_id_from_token', auth)
    app = FastAPI()
    register_emlis_thread_routes(app, service=owner)
    with TestClient(app) as client:
        thread = f"/emlis/threads/{initial['thread_id']}"
        params = dict(question_id=initial['pending_question']['question_id'],
                      expected_revision=initial['revision'], idempotency_key='linked-answer')
        body = {**params, 'answer_text': answer_text}
        assert client.post(thread + '/answers', json=body,
            headers={'Authorization': 'Bearer synthetic-other'}).status_code == 404
        queued.assert_not_awaited()
        headers = {'Authorization': 'Bearer synthetic-owner'}
        if operation == 'skip':
            url, body = thread + '/actions', {**params, 'action': 'skip'}
        else:
            url = thread + '/answers'
        saved = client.post(url, json=body, headers=headers)
        assert saved.status_code == 200, saved.json()
        assert saved.json()['answer_saved'] == (operation != 'skip')
        replay = client.post(url, json=body, headers=headers)
        assert replay.status_code == 200 and replay.json()['timeline'] == saved.json()['timeline']
        reread = client.get(f'/emlis/threads/by-input/{parent}', headers=headers)
        assert reread.status_code == 200 and reread.json()['timeline'] == saved.json()['timeline']

    if operation == 'skip':
        queued.assert_not_awaited()
    else:
        assert lost == (operation == 'lost_ack')
        queued.assert_awaited_once()
        assert handoffs == [answer_text]
        job = queued.await_args.kwargs
        assert job['job_key'] == 'myprofile_latest_refresh:' + user
        assert job['job_type'] == 'myprofile_latest_refresh_v1'
        assert job['user_id'] == user and job['payload']['trigger'] == 'emlis_answer'
        assert job['payload']['force'] is False and job['payload']['requested_at']

    if operation == 'queue_unavailable':
        queued.side_effect = None
        assert run(cumulative.request_map_refresh(user)) == 'queued'
        assert queued.await_args.kwargs['payload']['trigger'] == 'map_view'
