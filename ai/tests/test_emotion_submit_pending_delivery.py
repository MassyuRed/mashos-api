"""Exercise the final HTTP response, including the saved async pending marker."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import httpx
import pytest
from fastapi import FastAPI
import api_emotion_submit as submit
import emotion_submit_service as persistence
import emlis_thread_factory
from emlis_ai_public_feedback_meta import should_include_public_input_feedback
from home_gateway import command_gateway


@pytest.mark.parametrize('status,reason,saved,comment,pending', [
    ('unavailable','thread_reply_pending',True,'',True),
    ('unavailable','thread_reply_pending',False,'',False),
    ('unavailable','thread_body_unavailable',True,'',False),
    ('unavailable','thread_reply_paused',True,'',False),
    ('rejected','thread_reply_pending',True,'',False),
    ('unavailable','thread_reply_pending',True,'must not display',False),
])
def test_submit_delivers_only_minimal_saved_pending_meta(monkeypatch,status,reason,saved,comment,pending):
    public_meta={'observation_status':status,'rejection_reasons':[reason], 'internal_raw':'private-must-not-leak'}
    assert not should_include_public_input_feedback('', public_meta)
    persisted={'inserted':{'id':'saved-synthetic'} if saved else {}, 'input_feedback_comment':comment,
               'input_feedback_meta':public_meta,'created_at':'2026-11-08T00:00:00Z'}
    monkeypatch.setattr(submit,'_resolve_user_id_from_token',AsyncMock(return_value='synthetic-owner'))
    monkeypatch.setattr(submit,'execute_home_command',AsyncMock(return_value=SimpleNamespace(result=SimpleNamespace(data=persisted))))
    app=FastAPI();submit.register_emotion_submit_routes(app)
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            return await client.post('/emotion/submit',headers={'Authorization':'Bearer synthetic'},json={
                'emotions':[{'type':'平穏','strength':'medium'}], 'memo':'合成の入力', 'category':['生活']})
    response=asyncio.run(request());assert response.status_code == 200
    feedback=response.json()['input_feedback']
    if pending:
        assert feedback == {'comment_text':'','emlis_ai':{'schema_version':'emlis.public_input_feedback_meta.v1',
            'observation_status':'unavailable','rejection_reasons':['thread_reply_pending']}}
    else:
        assert feedback is None
    assert 'private-must-not-leak' not in response.text


@pytest.mark.parametrize(('memo', 'action', 'pending'), [
    (None, None, False),
    (' 　', '\n', False),
    ('ノートを見直してほっとしました。', None, True),
    (None, 'ノートを見直した。', True),
])
def test_normal_submit_schedules_thread_only_for_text_the_writer_can_read(monkeypatch, memo, action, pending):
    inserted = {'id': 'saved-synthetic', 'created_at': '2026-12-02T00:00:00Z'}
    owner = SimpleNamespace(response_profile='configured', natural_reply_source=AsyncMock())
    schedule = Mock()
    monkeypatch.setenv('COCOLON_EMLIS_THREAD_MODE', 'active')
    monkeypatch.setenv('COCOLON_EMLIS_THREAD_RELEASE_APPROVED', 'true')
    monkeypatch.setattr(emlis_thread_factory, 'application_thread_service', lambda: owner)
    monkeypatch.setattr(emlis_thread_factory, 'schedule_initial_reply', schedule)
    monkeypatch.setattr(submit, '_resolve_user_id_from_token', AsyncMock(return_value='synthetic-owner'))
    monkeypatch.setattr(command_gateway, 'execute_cache_invalidation', AsyncMock())
    insert = AsyncMock(return_value=inserted)
    monkeypatch.setattr(persistence, '_insert_emotion_row', insert)
    monkeypatch.setattr(persistence, '_start_post_submit_background_tasks', Mock())
    monkeypatch.setattr(persistence, 'invalidate_prefix', AsyncMock())
    monkeypatch.setattr(persistence, 'get_subscription_tier_for_user', AsyncMock(return_value='plus'))
    app = FastAPI()
    submit.register_emotion_submit_routes(app)

    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            return await client.post('/emotion/submit', headers={'Authorization': 'Bearer synthetic'}, json={
                'emotions': [{'type': '平穏', 'strength': 'medium'}], 'memo': memo, 'memo_action': action,
            })

    response = asyncio.run(request())
    assert response.status_code == 200
    body = response.json()
    assert body['id'] == inserted['id']
    insert.assert_awaited_once()
    if pending:
        schedule.assert_called_once_with(owner, 'synthetic-owner', inserted['id'])
        assert body['input_feedback']['emlis_ai']['rejection_reasons'] == ['thread_reply_pending']
    else:
        schedule.assert_not_called()
        assert body['input_feedback'] is None
