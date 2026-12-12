"""Initial writer order, the persisted transport identity and retries over local PostgreSQL."""
from dataclasses import replace
from hashlib import sha256
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import natural_reply as reply
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb
from test_emlis_q2_application import run


MEMO = '一人で演奏できるか不安です。でも、舞台に立てるのは嬉しいです。'
BODY = '舞台に立てるのは少しうれしくて、一人で演奏できるか、とても不安なのですね。'


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('version', ['legacy', 'projected', 'unnamed', 'corrupt', 'unsupported'])
def test_ordered_pair_restarts_without_resending_and_checks_exact_message_bytes(
        natural_case, qdb, monkeypatch, tier, version):
    user, entry, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    for key in [entry] + ([insert_past(qdb, user, MEMO, days=3)] if tier == 'plus' else []):
        details = [dict(type='不安', strength='strong' if key == entry else 'weak'),
                   dict(type='喜び', strength='weak' if key == entry else 'strong')]
        assert 'code' not in qdb.query(
            'update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
            [key, MEMO, '楽譜を印刷しました。' if key == entry else '', ['不安', '喜び'], json.dumps(details)])
    calls, inputs = [], []
    project = reply.project_distinct_feeling_fields

    def capture(request):
        inputs.append(request)
        return None if version == 'legacy' else project(request)

    def transport(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': BODY}}]})

    provider = reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))
    saved = False

    async def rpc(name, payload, **kwargs):
        nonlocal saved
        if not saved and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            saved = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as old:
        old.setattr(reply, 'project_distinct_feeling_fields', capture)
        service = _active_application_owner(old, provider, 'paid', display_name=None if version == 'unnamed' else '律花')
        service.kokoro_comparison_source = None
        pending = run(service.start(user, entry))
        before = run(service.store.read(user, input_id=entry))
    assert pending['can_retry']
    call, = calls
    original, = inputs
    ordinary = reply.build_natural_reply_messages(original)
    messages = call['messages']
    assert messages[0] == ordinary[0]
    received = json.loads(messages[1]['content'])
    assert received == json.loads(ordinary[1]['content'])
    assert ('律花' not in str(call) and 'writer_projection_version' not in str(call))
    assert call['emlis_batch_eligible' if tier == 'free' else 'emlis_plus_initial_pair']
    projected = version not in ('legacy', 'unnamed')
    assert (messages != ordinary) == projected
    assert all((list(record)[-1] == 'active_fields') == projected for record in received['records'])
    digest = sha256(json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    receipts = [event for event in before['events'] if event['payload'].get('stage') in (
        'NATURAL_REPLY_CALL_STARTED', 'NATURAL_REPLY_RECEIVED')]
    assert len(receipts) == 2
    for event in receipts:
        assert event['payload']['writer_messages_sha256'] == digest
        assert event['payload'].get('writer_projection_version') == (reply.DISTINCT_FIELDS_PROJECTION if projected else None)
    if version in ('corrupt', 'unsupported'):
        field = 'writer_messages_sha256' if version == 'corrupt' else 'writer_projection_version'
        assert 'code' not in qdb.query(
            "update public.emlis_thread_events set payload=jsonb_set(payload,array[$2::text],to_jsonb($3::text)) where id=$1",
            [receipts[-1]['id'], field, 'unknown'])
    restarted = _active_application_owner(monkeypatch, provider, 'paid', display_name='別の名前')
    restarted.kokoro_comparison_source = None
    result = run(restarted.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='resume-initial-order',
        operation_id=pending['operation_id']))
    assert len(calls) == 1
    if version in ('corrupt', 'unsupported'):
        assert result['failure_code'] == 'natural_reply_writer_identity_changed'
        assert result['current_observation'] is None and not result['can_retry']
    else:
        assert result['state'] == 'COMPLETED'
        assert result['current_observation']['text'] == receipts[-1]['payload']['reply']['text']
        assert run(restarted.get(user, entry)) == result
        assert 'writer_projection_version' not in str(result)
        after = run(restarted.store.read(user, input_id=entry))
        observation, = [event['payload'] for event in after['events'] if event['kind'] == 'OBSERVATION']
        assert observation['artifact']['writer_messages_sha256'] == digest
        assert before['original'] == after['original']
    if version == 'projected':
        _check_projection_scope(original, tier)


def _check_projection_scope(original, tier):
    project = reply.project_distinct_feeling_fields
    assert project(replace(original, recipient_display_name_call='')) is None
    for field in ('source_updates', 'correction_targets', 'conflicts', 'unknowns', 'annotations', 'unresolved_sources'):
        writer = json.loads(original.writer_material_json)
        writer['records'][-1][field] = ['unresolved']
        assert project(replace(original, writer_material_json=json.dumps(writer))) is None
    for extra in (dict(user_frame_feedback=['prior']), dict(response_purpose=dict(stage='PRE_QUESTION'))):
        writer = json.loads(original.writer_material_json)
        writer.update(extra)
        assert project(replace(original, writer_material_json=json.dumps(writer))) is None
    source = json.loads(original.material_json)
    if tier == 'free':
        source['current']['memo'] = '舞台に立てるのは嬉しいです。でも、一人で演奏できるか不安です。'
        assert project(replace(original, material_json=json.dumps(source))) is None
    else:
        for change in (dict(memo=MEMO.replace('舞台', '壇上')), dict(category=['生活']),
                       dict(created_at=source['current']['created_at']),
                       dict(emotion_details=source['current']['emotion_details'])):
            source = json.loads(original.material_json)
            source['past_user_records'][0]['original'].update(change)
            assert project(replace(original, material_json=json.dumps(source))) is None
        writer = json.loads(original.writer_material_json)
        writer['records'].pop()
        source['past_user_records'] = []
        assert project(replace(original, material_json=json.dumps(source), writer_material_json=json.dumps(writer))) is None
