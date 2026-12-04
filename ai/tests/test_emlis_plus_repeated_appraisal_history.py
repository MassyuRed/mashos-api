"""Exercise the captured single-writer input, save and reread for a repeated appraisal."""
from hashlib import sha256
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run
import emlis_thread_store


@pytest.mark.parametrize('case', ['same', 'different', 'free', 'saved-v4'])
def test_nearest_record_with_the_same_event_supplies_its_own_reception(
        natural_questions, qdb, monkeypatch, case):
    event = '展示用の鉱石標本の説明を係長に褒められた'
    memo = f'{event}のに、嬉しくなかった。'
    reason = 'その理由は、見た人に重さの違いが伝わったか確かめたかったからです。'
    earlier_reason = 'その理由は、札の名前がまだ直っていなかったからです。'
    older_feeling, recent_feeling = ('嬉しくなかった', '悲しかった') if case == 'different' else ('悲しかった', '嬉しくなかった')
    user, parent, _, _ = natural_questions(tier='free' if case == 'free' else 'plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, reason])
    older = insert_past(qdb, user, f'{event}のに、{older_feeling}。', days=4)
    recent = insert_past(qdb, user, f'{event}のに、{recent_feeling}。', days=2)
    unrelated = '工作教室で段ボール箱の細工を先生に褒められたのに、嬉しくなかった。'
    insert_past(qdb, user, unrelated, days=1)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [recent, earlier_reason])
    calls = []
    current_reply = '今回は褒められても嬉しくなかったのですね。重さの違いが伝わったか、確かめる機会があるといいですね。'
    prior_reply = '前の記録では、札の名前がまだ直っていなかったことを話してくれましたね。'
    older_reply = '前の記録では、褒められて悲しかったと書いていましたね。'

    def provider(request):
        messages = json.loads(request.content)['messages']
        calls.append(messages)
        writer = json.loads(messages[-1]['content'])
        prefix = ''
        if writer.get('history_followup'):
            prefix = prior_reply if earlier_reason in messages[-1]['content'] else older_reply
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': prefix + current_reply}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    blocked = False

    async def rpc(name, payload, **kwargs):
        nonlocal blocked
        if not blocked and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            blocked = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as previous_version:
        if case == 'saved-v4':
            from cocolon_meaning_experience_engine import emlis_thread_history
            choose_history = emlis_thread_history.original_contrast_history_focus
            previous_version.setattr(emlis_thread_history, 'original_contrast_history_focus',
                lambda thread, eligible_ids, **_: choose_history(thread, eligible_ids))
        pending = run(owner.start(user, parent))
    assert blocked and pending['can_retry']
    messages, = calls
    writer = json.loads(messages[-1]['content'])
    paid = case != 'free'
    assert reason in messages[-1]['content'] and unrelated not in messages[-1]['content']
    assert (earlier_reason in messages[-1]['content']) is (paid and case != 'saved-v4')
    assert len(writer['records']) == (2 if paid else 1)
    if paid:
        focus = writer['history_followup']
        assert focus['双方に書かれた出来事'] == event
        assert focus['今回書かれた気持ち'] == '嬉しくなかった'
        assert focus['以前に別の記録に書かれた気持ち'] == (older_feeling if case == 'saved-v4' else recent_feeling)
        assert ('以前の気持ちとの違い' in messages[0]['content']) is (case != 'same')
        assert ('今回の言葉を中心に' in messages[0]['content']) is (case == 'same')
    else:
        assert 'history_followup' not in writer
    snapshot = run(owner.store.read(user, input_id=parent))
    guards = {guard[0] for guard in snapshot['thread']['data']['context_guards']}
    assert ({older, recent} <= guards) is paid
    receipt, = [row['payload'] for row in snapshot['events']
                if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if paid:
        assert receipt['writer_context_version'] == (
            'scoped_initial_history_repeat.v1' if case == 'same' else 'scoped_initial_history.v4')
    assert receipt['writer_messages_sha256'] == sha256(
        json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    expected = (older_reply if case == 'saved-v4' else prior_reply if paid else '') + current_reply
    assert receipt['reply']['text'] == expected
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-most-recent-appraisal',
        operation_id=pending['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    assert len(calls) == 1
