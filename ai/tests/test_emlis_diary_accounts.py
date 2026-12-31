"""Speaker identity, uncertainty and the exact plan persisted on interruption."""
from dataclasses import replace
from hashlib import sha256
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import diary_accounts, diary_attention, natural_reply as reply
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_natural_reply_application import natural_case as natural_case
from test_emlis_natural_reply_application import qdb as qdb
from test_emlis_q2_application import run


from test_emlis_diary_attention import _writer


_ACTION = '行きつけの定食屋で、来週転居すると伝えた。'
_MEMO = ('カウンターの向こうで店員さんが伝票に「日替わり」と書きかけて手を止めた。'
         'その数秒の間に、ここであと何回食べられるだろうと思ったら急に寂しくなった。')
_BODY = '店員さんの手が止まった数秒の間に、ここであと何回食べられるのかと思うと寂しくなったのですね。'


@pytest.mark.parametrize('memo', [
    '同僚が「私が行く」と言い直した。まだ何も決まっていない。',
    '「明日かもしれない」と言ったのは姉で、私はまだ何も知らない。訂正したい。',
    '娘が「明日は休みだろうと言って、電気を消した。私は困った。',
    '父が「前の指示を消して」と言った。急な話でびっくりした。',
    '借りていた本を返した。隣の人に、次はどこで会う？って聞けなかった。',
    '先輩が「私は来週かもしれない」と言った。まだ相手には話していない。',
    '友達が「次は僕」と言って笑った。今日はこれでおしまい。',
    '昔なくした指輪に似ている。明日明るくなったら裏の文字を確かめよう。',
    '兄に教わった曲を練習した。最後の小節でつかえないかな。',
    '今朝は雨だった。もう一度洗濯物を干そうか迷っている。',
    '「姉が告白するかもしれない」とだけノートに書いてあった。',
])
def test_not_a_license_to_change_reader(memo):
    assert diary_accounts.signals({'memo': memo}) is None


def test_accepted_projection_requires_both_original_fields_and_no_other_context():
    writer = _writer(_MEMO, _ACTION)
    current = dict(writer['records'][0]['metadata'], memo=_MEMO, memo_action=_ACTION)
    req = reply.NaturalReplyInput('test', json.dumps({'current': current}),
        writer_material_json=json.dumps(writer), account_scope=True, diary_attention=True,
        polite_observation=True, meaning_profile=reply.ACTIVE_MEANING_PROFILE)
    messages = reply.build_natural_reply_messages(req)
    assert '推測や条件' in messages[0]['content'] and '引用' in messages[0]['content']
    fields = json.loads(messages[1]['content'])
    assert fields['出来事・行動'] == _ACTION and fields['考えたこと・感じたこと'] == _MEMO
    for change in ({'eius_reread': True}, {'recipient_display_name_call': '杏音'},
                   {'regenerate_initial': True}, {'eius_context_json': '{}'},
                   {'eius_record_ids': ['record']}, {'polite_observation': False}):
        assert diary_accounts.project(replace(req, **change)) is None
    for changes in ({'current': dict(current, memo='別の記録')}, {'past_user_records': [{}]},
                    {'current_answers': [{}]}, {'interpretation_corrections': [{}]},
                    {'watashi_map_reception': [{}]}, {'user_frame_feedback': [{}]}):
        material = json.dumps({'current': current, **changes})
        with pytest.raises(reply.NaturalReplyError, match='natural_reply_writer_identity_changed'):
            reply.build_natural_reply_messages(replace(req, material_json=material))
    with pytest.raises(reply.NaturalReplyError):
        reply.build_natural_reply_messages(req, correction_target_context=True)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('version', ['legacy', 'v1', 'accounts.v1', 'corrupt'])
def test_account_receipt_replays_exact_writer_and_never_resends(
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
        if version in ('legacy', 'v1'):
            first.setattr(diary_accounts, 'project', lambda request: None)
        if version == 'legacy':
            # The previous writer saved its own exact digest and no diary flag.
            first.setattr(diary_attention, 'guide', lambda messages, *args, **kwargs: messages)
        service = _active_application_owner(first, provider, 'paid',
                                             display_name=None)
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
        assert event['payload'].get('diary_attention') == ({'legacy': None, 'v1': 'v1'}.get(version, 'accounts.v1'))
    if version == 'corrupt':
        field = 'writer_messages_sha256'
        assert 'code' not in qdb.query(
            "update public.emlis_thread_events set payload=jsonb_set(payload,array[$2::text],to_jsonb($3::text)) where id=$1",
            [receipts[-1]['id'], field, 'unknown'])
    restarted = _active_application_owner(monkeypatch, provider, 'paid', display_name='別の名前')
    restarted.kokoro_comparison_source = None
    result = run(restarted.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='resume-diary',
        operation_id=pending['operation_id']))
    assert len(calls) == 1
    if version == 'corrupt':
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
