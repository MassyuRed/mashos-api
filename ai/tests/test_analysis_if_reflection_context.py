"""Saved DeepInsight evidence stays scoped to the selected Premium IF branch."""
import json
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import HTTPException

import analysis_if_route_service as service
import analysis_if_route_store as store
import analysis_semantic_map as semantic
from test_analysis_cumulative import OWNER
from test_analysis_if_routes import packet, response
from test_analysis_if_service import MemoryRpc, request_body
from test_analysis_semantic_map import candidate, response as map_response, sample


RELEVANT_ID = str(UUID(int=200))
UNRELATED_ID = str(UUID(int=201))
RELEVANT_ANSWER = '途中でさえぎられず最後まで話を聞いてもらえると、本音を話しやすいです。'
UNRELATED_ANSWER = '予定に余裕があるときに散歩をすると、頭が整理されます。'
QUESTION = 'そのとき大切だった条件は何でしたか？'


@pytest.fixture
def saved_map():
    snapshot = sample()
    snapshot['tier'] = 'premium'
    for record, memo in ((RELEVANT_ID, RELEVANT_ANSWER), (UNRELATED_ID, UNRELATED_ANSWER)):
        snapshot['members'].append(dict(original=dict(id=record, created_at='2026-10-10T15:00:00+00:00',
            memo=memo, memo_action='', category=[], emotions=[], emotion_details=[]), thread=None, events=[],
            deep_insight=dict(user_id=OWNER, lane='records', theme=None, question_text=QUESTION, issued_on='2026-10-11')))
    prepared = semantic.prepare_semantic_map(OWNER, snapshot)
    proposal = candidate()
    proposal['nodes'][0]['evidence'].append(dict(field=4, quote='最後まで話を聞いてもらえる'))
    proposal['nodes'][0]['explanation'] = RELEVANT_ANSWER
    proposal['nodes'][1]['evidence'].append(dict(field=5, quote=UNRELATED_ANSWER))
    artifact, _ = semantic.build_semantic_map(prepared, map_response(prepared, proposal))
    assert artifact.private_evidence()['graph']['nodes'][0]['record_refs'][-1] == RELEVANT_ID
    return dict(snapshot=snapshot, projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
        private=artifact.private_evidence())


@pytest.mark.asyncio
async def test_saved_reflection_can_shape_if_condition_and_is_frozen_on_retry(saved_map, monkeypatch):
    rpc = MemoryRpc(saved_map)
    rpc.receive_ack_failure = True
    lookup = AsyncMock(return_value=dict(id=RELEVANT_ID, lane='records', answer_text=RELEVANT_ANSWER,
        answered_at='2026-10-10T15:00:00+00:00', question_text=QUESTION))

    async def dispatch(name, params):
        if name == 'deep_insight_question_by_id':
            return await lookup(params)
        return await rpc(name, params)

    monkeypatch.setattr(store, '_rpc', dispatch)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def propose(prepared):
        material = json.loads(prepared.messages()[1]['content'])
        assert material['reflection_answers'] == [dict(anchors=['n1'], text=RELEVANT_ANSWER)]
        assert QUESTION not in prepared.messages_json and UNRELATED_ANSWER not in prepared.messages_json
        assert set(field['purpose'] for field in material['fields']) == {'BRANCH_INTENT', 'CONSTRAINT'}
        proposal = packet(prepared)
        scenario = proposal['scenarios'][0]
        scenario['required_conditions'].append(dict(condition_id='reflection-time',
            text='相手が話し終えた後に、こちらが最後まで話せる時間を確保できること。', source_refs=[]))
        scenario['edges'][0]['condition_refs'].append('reflection-time')
        return response(prepared, proposal)

    model = AsyncMock(side_effect=propose)
    body = request_body(saved_map, count=1)
    with pytest.raises(HTTPException, match='synthetic_ack_lost'):
        await service.create_scenario_set(OWNER, body, model_source=model)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    lookup.assert_awaited_once_with(dict(p_user_id=OWNER, p_question_id=RELEVANT_ID))
    model.assert_awaited_once()
    assert created['projection']['scenarios'][0]['required_conditions'] == [
        body['constraint_texts'][0], '相手が話し終えた後に、こちらが最後まで話せる時間を確保できること。']
    assert RELEVANT_ANSWER not in json.dumps(rpc.rows['scenario_set'][0]['storage']['session_sources'], ensure_ascii=False)
    assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']


@pytest.mark.asyncio
@pytest.mark.parametrize('lane, answer, status', [
    ('theme', RELEVANT_ANSWER, None),
    ('records', '以前の回答は変更されました。', 409),
])
async def test_theme_or_changed_answer_cannot_supply_record_reflection(saved_map, monkeypatch, lane, answer, status):
    rpc = MemoryRpc(saved_map)

    async def dispatch(name, params):
        if name == 'deep_insight_question_by_id':
            assert params == dict(p_user_id=OWNER, p_question_id=RELEVANT_ID)
            return dict(id=RELEVANT_ID, lane=lane, answer_text=answer, answered_at='2026-10-10T15:00:00+00:00')
        return await rpc(name, params)

    monkeypatch.setattr(store, '_rpc', dispatch)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def propose(prepared):
        assert 'reflection_answers' not in json.loads(prepared.messages()[1]['content'])
        return response(prepared)

    model = AsyncMock(side_effect=propose)
    body = request_body(saved_map, count=1)
    if status is None:
        assert (await service.create_scenario_set(OWNER, body, model_source=model))['status'] == 'GENERATED'
        model.assert_awaited_once()
        return
    with pytest.raises(HTTPException) as exc:
        await service.create_scenario_set(OWNER, body, model_source=model)
    assert exc.value.status_code == status
    model.assert_not_awaited()
