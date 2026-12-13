"""A later personal wish and an unresolved role are distinct grounded subjects."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run

HISTORY = '手話サークルでは、発表の順番を先に知りたいと思っていました。'
SETTLED = ('手話サークルで、発表の順番を先に選べるなら自分のペースで参加したいと気づきました。'
           'みんなの役の決め方を変えたいわけではありません。')
FOCUS = 'どんな場面なら進行役を引き受けたくなるのか'
OPEN = FOCUS + 'はまだ分からない。'
ACTION = '次に集まるとき、自分が参加する順番だけは相談したいです。'
ANSWER = '参加する順番を自分で選べる日なら、進行役を引き受けたいです。みんなの役の決め方を変えたいわけではありません。'
RECEIVED = '発表の順番を先に選べると、自分のペースで参加したいと気づいたんですね。'
ANSWERED = '参加する順番を自分で選べる日なら、進行役を引き受けたいんですね。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'asks'), [
    ('free', SETTLED, ACTION, False),
    ('plus', SETTLED, ACTION, False),
    ('free', SETTLED + OPEN, ACTION, False),
    ('plus', SETTLED + OPEN, ACTION, True),
    ('premium', SETTLED + OPEN, ACTION, True),
    ('plus', SETTLED + OPEN, ANSWER, False),
    ('plus', SETTLED + OPEN, '次に集まるとき、進行役の順番だけは相談したいです。', False),
    ('plus', SETTLED + OPEN, '友人は「次に集まるとき、自分が参加する順番だけは相談したいです」と言いました。', False),
    ('plus', SETTLED + '友人は「' + OPEN + '」と言いました。', ACTION, False),
], ids=['settled-free', 'settled-plus', 'open-free', 'separate-plus', 'separate-premium',
        'answered-in-other-field', 'same-role', 'reported-action', 'reported-question'])
def test_issued_focus_stays_with_the_authors_open_role(natural_questions, qdb, monkeypatch, tier, memo, action, asks):
    owner, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, action, ['生活'], ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    insert_past(qdb, owner, HISTORY)
    messages = []

    def respond(request):
        messages.append(json.loads(request.content)['messages'])
        raw = ANSWERED if asks else RECEIVED
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://example.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(respond))
    service = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(service.start(owner, parent))
    assert run(service.get(owner, parent)) == opened and len(messages) == int(not asks)
    assert opened['original']['memo'] == memo and opened['original']['memo_action'] == action
    if not asks:
        assert opened['current_observation']['text'] == RECEIVED
        assert opened['state'] == 'COMPLETED' and opened['issued_count'] == 0 and opened['pending_question'] is None
        return

    assert opened['current_observation'] is None
    question = opened['pending_question']
    assert question['text'] == f'「{FOCUS}」について、思い当たる場面があれば聞かせてもらえますか？'
    command = dict(question_id=question['question_id'], expected_revision=opened['revision'],
                   idempotency_key='respond-to-role-only', answer_text=ANSWER)
    done = run(service.answer(owner, opened['thread_id'], **command))
    assert done['state'] == 'COMPLETED' and done['issued_count'] == 1 and done['pending_question'] is None
    assert done['current_observation']['text'] == ANSWERED
    assert [(row['question_id'], row['text']) for row in done['timeline'] if row['kind'] == 'ANSWER'] == [
        (question['question_id'], ANSWER)]
    assert run(service.get(owner, parent)) == done
    replay = run(service.answer(owner, done['thread_id'], **command))
    assert replay['timeline'] == done['timeline'] and len(messages) == 1


def test_retry_preserves_a_closed_reply_acquired_before_separate_wish_support(natural_questions, qdb, monkeypatch):
    import emlis_thread_store
    from cocolon_meaning_experience_engine import emlis_question
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    user, parent, _, _ = natural_questions(tier='plus', memo=SETTLED + OPEN)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2,emotions=$3,emotion_details=$4 where id=$1',
        [parent, ACTION, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    calls = []

    async def complete(material):
        calls.append(material)
        return NaturalReply(RECEIVED, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    complete.model = QWEN_9B_NATURAL_ALIAS
    service = _active_application_owner(monkeypatch, complete, 'paid', initial_follow=True)

    async def interrupt_before_observation(name, payload, **kwargs):
        if any(row['kind'] == 'OBSERVATION' for row in payload.get('p_events', ())):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as old:
        old.setattr(emlis_question, '_separate_self_understanding_action', lambda *args: False)
        old.setattr(emlis_thread_store, 'sb_post_rpc', interrupt_before_observation)
        failed = run(service.start(user, parent))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['can_retry']
    done = run(service.action(user, failed['thread_id'], action='retry_response',
        expected_revision=failed['revision'], operation_id=failed['operation_id'], idempotency_key='retry-old-final'))
    assert done['state'] == 'COMPLETED' and done['issued_count'] == 0 and done['pending_question'] is None
    assert done['current_observation']['text'] == RECEIVED
    assert run(service.get(user, parent)) == done and len(calls) == 1
