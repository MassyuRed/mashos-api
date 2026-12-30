"""A saved diary response can survive a deploy and a change of display name."""
from hashlib import sha256
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import diary_attention, natural_reply as reply
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_natural_reply_application import natural_case as natural_case
from test_emlis_natural_reply_application import qdb as qdb
from test_emlis_q2_application import run


_ACTION = '棚を片付けていたら、引っ越しのときに段ボールに入れたままの小さなラジオが出てきた。電池を入れたらまだ音が出た。'
_MEMO = '昔よく聴いていた番組が今も同じ時間に流れてる。途中でかかる短い曲まで覚えてた。ここで聴くのもけっこう落ち着くなあ。'
_BODY = '昔よく聴いていた番組、途中でかかる短い曲まで覚えていたんですね。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('version', ['legacy', 'named', 'unnamed', 'corrupt', 'unsupported'])
def test_diary_receipt_replays_exact_writer_and_never_resends(
        natural_case, qdb, monkeypatch, tier, version):
    user, entry, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action=$3,category=array['生活'] where id=$1",
        [entry, _MEMO, _ACTION])
    calls = []

    def transport(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': _BODY}}]})

    provider = reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))
    interrupted = False

    async def rpc(name, payload, **kwargs):
        nonlocal interrupted
        events = payload.get('p_events', ())
        if not interrupted and any(e['kind'] == 'OBSERVATION' for e in events):
            interrupted = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as first:
        first.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
        if version == 'legacy':
            # The previous writer saved its own exact digest and no diary flag.
            first.setattr(diary_attention, 'guide', lambda messages, *args, **kwargs: messages)
        service = _active_application_owner(first, provider, 'paid',
                                             display_name=None if version == 'unnamed' else '杏音')
        service.kokoro_comparison_source = None
        pending = run(service.start(user, entry))
        before = run(service.store.read(user, input_id=entry))
    assert interrupted and pending['can_retry']
    messages, = calls
    assert '杏音' not in str(messages)
    assert [m['role'] for m in messages] == ['system', 'user']
    source = json.loads(messages[1]['content'])
    if version == 'legacy':
        assert source['schema_version'] == 'source_grounded_active_meaning.v1'
    else:
        assert source['考えたこと・感じたこと'] == _MEMO
        assert source['出来事・行動'] == _ACTION
    digest = sha256(json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    receipts = [e for e in before['events'] if e['payload'].get('stage') in (
        'NATURAL_REPLY_CALL_STARTED', 'NATURAL_REPLY_RECEIVED')]
    assert len(receipts) == 2
    for event in receipts:
        assert event['payload']['writer_messages_sha256'] == digest
        assert event['payload'].get('diary_attention') == (None if version == 'legacy' else 'v1')
    if version in ('corrupt', 'unsupported'):
        field = 'writer_messages_sha256' if version == 'corrupt' else 'diary_attention'
        assert 'code' not in qdb.query(
            "update public.emlis_thread_events set payload=jsonb_set(payload,array[$2::text],to_jsonb($3::text)) where id=$1",
            [receipts[-1]['id'], field, 'unknown'])
    restarted = _active_application_owner(monkeypatch, provider, 'paid', display_name='別の名前')
    restarted.kokoro_comparison_source = None
    result = run(restarted.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='resume-diary',
        operation_id=pending['operation_id']))
    assert len(calls) == 1
    if version in ('corrupt', 'unsupported'):
        assert result['failure_code'] == 'natural_reply_writer_identity_changed'
        assert result['current_observation'] is None and not result['can_retry']
    else:
        assert result['state'] == 'COMPLETED'
        assert result['current_observation']['text'] == receipts[-1]['payload']['reply']['text']
        assert 'diary_attention' not in str(result)
        assert run(restarted.get(user, entry)) == result
        after = run(restarted.store.read(user, input_id=entry))
        assert after['original'] == before['original']
        observation, = [e['payload'] for e in after['events'] if e['kind'] == 'OBSERVATION']
        assert observation['artifact']['writer_messages_sha256'] == digest
