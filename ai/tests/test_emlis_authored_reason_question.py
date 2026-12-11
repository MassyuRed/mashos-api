"""The first Emlis question respects the author's reason across the two memo fields."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine import emlis_question
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
)
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


SCENE = '紙漉きの体験に誘われたのに、寂しかった。'
TIMED_SCENE = '紙漉きの体験に誘われたとき、寂しかった。'
REASON = '寂しかったのは、前に一緒に紙を漉いた姉が今月は来られないからです。'
FINISHED = ('紙漉きに誘われたとき、前に一緒に紙を漉いたお姉さんが今月は来られなくて寂しかったんですね。'
            'また一緒に紙を漉ける日があるといいなと、Emlisも思っています。')
SHORT_FINISHED = ('お姉さんが今月は来られないから、紙漉きに誘われたときも寂しかったんですね。'
                  'その理由まで話してくださって、お誘いがどう届いたかEmlisにも伝わってきました。')
OPENED = '紙漉きに誘われたとき、寂しさがあったんですね。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'issued'), [
    ('plus', REASON, SCENE, 0),
    ('plus', '私が寂しかった理由は、姉が今月は来られないためです。', SCENE, 0),
    ('plus', SCENE, REASON, 0),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。', '', 0),
    ('plus', '妹が寂しかったのは、姉が今月は来られないからです。', SCENE, 1),
    ('plus', '昨日寂しかったのは、姉が紙を漉けなかったからです。', SCENE, 1),
    ('plus', '嬉しかったのは、姉に会えたからです。', SCENE, 1),
    ('plus', f'妹は「{REASON}」と話しました。', SCENE, 1),
    ('plus', REASON + 'ただ、その理由は私には当てはまりません。', SCENE, 1),
    ('plus', 'その理由は、姉が今月は来られないからです。' + SCENE, '', 1),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。ただ、その理由は私には当てはまりません。', '', 1),
    ('plus', SCENE + '妹は「その理由は、姉が今月は来られないからです」と話しました。', '', 1),
    ('plus', SCENE + REASON, '', 0),
    ('plus', SCENE + REASON + 'ただ、その理由は私には当てはまりません。', '', 1),
    ('plus', SCENE + REASON + 'これは私ではなく妹の理由です。', '', 1),
    ('plus', SCENE + '妹が寂しかったのは、姉が今月は来られないからです。', '', 1),
    ('plus', SCENE + '昨日寂しかった理由は、姉が紙を漉けなかったからです。', '', 1),
    ('plus', TIMED_SCENE, '', 1),
    ('plus', TIMED_SCENE, REASON, 0),
    ('plus', TIMED_SCENE + REASON, '', 0),
    ('plus', TIMED_SCENE + '妹が寂しかったのは、姉が今月は来られないからです。', '', 1),
    ('free', TIMED_SCENE, '', 0),
    ('free', REASON, SCENE, 0),
    ('free', SCENE + REASON + 'ただ、その理由は私には当てはまりません。', '', 0),
], ids=['thought-reason', 'thought-first-person', 'action-reason', 'same-field-reason',
        'other-actor', 'different-time', 'different-feeling', 'quote', 'withdrawn', 'before-scene',
        'same-field-withdrawn', 'same-field-quote', 'same-field-named', 'same-field-named-withdrawn',
        'same-field-named-attributed', 'same-field-named-other-actor', 'same-field-named-other-time',
        'temporal-link', 'temporal-link-action-reason', 'temporal-link-thought-reason',
        'temporal-link-foreign-reason', 'temporal-link-free', 'free', 'free-withdrawn'])
def test_first_question_uses_authored_reason(natural_questions, qdb, monkeypatch, tier, memo, action, issued):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []
    final_text = FINISHED if REASON in memo or REASON == action else SHORT_FINISHED
    if tier == 'free' and not action:
        final_text = OPENED

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = OPENED if data.get('response_purpose', {}).get('stage') == 'PRE_QUESTION' else final_text
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == issued
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert started['current_observation']['text'] == (OPENED if issued else final_text)
    if issued:
        assert started['pending_question']['text'] == '「紙漉きの体験に誘われた」は、あなたにはどんな意味として届きましたか。'
    else:
        assert started['pending_question'] is None
    assert calls[0]['current']['memo'] == memo and calls[0]['current']['memo_action'] == action
    original = run(owner.store.read(user, input_id=parent))['original']
    assert original['memo'] == memo and original['memo_action'] == action
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


def test_question_issued_before_reason_fix_can_still_be_answered(natural_questions, qdb, monkeypatch):
    user, parent, service, _ = natural_questions(tier='plus', memo=REASON)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, SCENE])
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    with monkeypatch.context() as before_fix:
        before_fix.setattr(emlis_question, '_states_received_reaction_reason', lambda *args, **kwargs: False)
        started = run(owner.start(user, parent))
    question = started['pending_question']
    assert started['issued_count'] == 1 and question is not None
    assert run(owner.get(user, parent)) == started

    authored = 'その時は重かった。'
    completed = run(answer(owner, user, started, authored))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['pending_question'] is None
    assert any(event['kind'] == 'ANSWER' and event['text'] == authored for event in completed['timeline'])
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('action', ['answer', 'skip'])
def test_question_after_withdrawn_reason_can_be_completed_and_reopened(natural_questions, qdb, monkeypatch, action):
    memo = SCENE + REASON + 'ただ、その理由は私には当てはまりません。'
    user, parent, _, calls = natural_questions(tier='plus', memo=memo)
    authored = 'その時は重かった。'
    answer_reply = '紙漉きの体験に誘われたときは、重かったんですね。'

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        return NaturalReply(answer_reply if data.get('current_answers') else OPENED,
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    question_id = started['pending_question']['question_id']
    if action == 'answer':
        completed = run(answer(owner, user, started, authored))
        answered, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
        assert (answered['question_id'], answered['text']) == (question_id, authored)
        assert '重かった' in completed['current_observation']['text']
    else:
        completed = run(owner.action(user, started['thread_id'], action='skip',
            expected_revision=started['revision'], idempotency_key='skip-withdrawn-reason',
            question_id=question_id))
        assert not any(event['kind'] == 'ANSWER' for event in completed['timeline'])
        assert completed['current_observation']['text'] == OPENED
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['pending_question'] is None
    assert run(owner.get(user, parent)) == completed
    assert len(calls) == 2


def test_normal_9b_answer_receives_the_current_passage_after_a_withdrawal(natural_questions, qdb, monkeypatch):
    memo = SCENE + REASON + 'ただ、その理由は私には当てはまりません。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    authored = 'その時は重かった。'
    follow = 'その重さを、Emlisはあなたに寄り添って受け止めたいです。'
    material = []

    def transport(request):
        messages = json.loads(request.content)['messages']
        material.append(json.loads(messages[-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
             'content': OPENED if len(material) == 1 else follow}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    first = run(owner.start(user, parent))
    completed = run(answer(owner, user, first, authored))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert material[1:] == [{'問いが指す場面': '紙漉きの体験に誘われた', '今回の本人の言葉': authored}]
    assert authored in completed['current_observation']['text']
    assert follow in completed['current_observation']['text']
    assert completed['original']['memo'] == memo
    assert run(owner.get(user, parent)) == completed


_EMBROIDERY_SCENE = '刺繍の見学に誘われたのに、寂しかった。'
_EMBROIDERY_REASON = '寂しかったのは、姉が来られないからです。'
_READING_SCENE = '紙芝居の読み手を頼まれたのに、悲しかった。'


@pytest.mark.parametrize(('tier', 'memo', 'target'), [
    ('free', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', None),
    ('plus', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', '刺繍の見学に誘われた'),
    ('premium', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', '刺繍の見学に誘われた'),
    ('plus', '見本帳を開きました。' + _EMBROIDERY_SCENE + 'その理由は、姉が来られないからです。', None),
    ('premium', '見本帳を開きました。' + _EMBROIDERY_SCENE + _EMBROIDERY_REASON, None),
    ('plus', _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE, '紙芝居の読み手を頼まれた'),
    ('premium', _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE, '紙芝居の読み手を頼まれた'),
])
def test_received_question_keeps_the_explanation_and_answer_with_their_scenes(
        natural_questions, qdb, monkeypatch, tier, memo, target):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    written = 'その時は重かった。'
    opening = '刺繍の見学に誘われたときに、寂しかったんですね。'
    follow = f'{target}ときは重かったんですね。そのときのことを聞かせてくれてありがとうございます。'

    async def provider(material):
        body = json.loads(material.material_json)
        return NaturalReply(follow if body.get('current_answers') else opening,
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    first = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == first
    if target is None:
        assert first['state'] == 'COMPLETED' and first['issued_count'] == 0
        return
    question = first['pending_question']
    assert question['text'] == f'「{target}」は、あなたにはどんな意味として届きましたか。'
    completed = run(answer(owner, user, first, written))
    assert completed['state'] == 'COMPLETED' and not completed['can_continue']
    assert completed['issued_count'] == 1 and completed['pending_question'] is None
    entry, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
    assert (entry['question_id'], entry['text']) == (question['question_id'], written)
    assert completed['current_observation']['text'] == follow
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_retry_uses_the_stored_answer_after_legacy_scene_binding_failure(natural_questions, qdb, monkeypatch, tier):
    memo = _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE
    user, parent, service, calls = natural_questions(tier=tier, memo=memo)
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    first = run(owner.start(user, parent))
    question_id = first['pending_question']['question_id']
    assert '紙芝居' in first['pending_question']['text']
    select = emlis_question.question_candidate

    # The old answer validator reconstructed the first event in source order.
    def replay_in_source_order(*args, **kwargs):
        kwargs.pop('replay_received_target', None)
        return select(*args, **kwargs)

    with monkeypatch.context() as legacy:
        legacy.setattr(emlis_question, 'question_candidate', replay_in_source_order)
        failed = run(answer(owner, user, first, 'その時は重かった。'))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['answer_saved']
    assert run(owner.get(user, parent))['can_retry'] and len(calls) == 1
    stored = run(owner.store.read(user, input_id=parent))
    from emlis_thread_service import _retryable_received_scene_answer
    assert _retryable_received_scene_answer(stored)
    for excluded in (
            {**stored, 'tier': 'free'},
            {**stored, 'events': stored['events'] + [stored['events'][-1]]},
            {**stored, 'thread': {**stored['thread'], 'current_meaning_event_id': 'existing'}}):
        assert not _retryable_received_scene_answer(excluded)

    def retry():
        return run(owner.action(user, failed['thread_id'], action='retry_response',
            expected_revision=failed['revision'], idempotency_key='retry-saved-scene-answer',
            operation_id=failed['operation_id']))

    done = retry()
    assert done['state'] == 'COMPLETED' and '重かった' in done['current_observation']['text']
    assert run(owner.get(user, parent)) == done
    assert retry()['revision'] == done['revision']
    assert [(r['question_id'], r['text']) for r in done['timeline'] if r['kind'] == 'ANSWER'] == [
        (question_id, 'その時は重かった。')]
    assert done['issued_count'] == 1 and len(calls) == 2


@pytest.mark.parametrize('raw', [
    ('温室の水やりを頼まれた時、少し不安だったんですね。その不安の背景には、'
     '「温室を一人で開けたことがなかったから」という理由があったようです。\n\n'
     '頼まれたからといって、すぐに「重かった」と感じたり、一人で開けることに怯えたりするのは'
     '自然な反応だと思います。初めてのことだから、その重みを実感したのでしょう。'
     'Emlis は、その時のあなたの慎重な気持ちと、初めてのことへの少しの戸惑いを理解しました。'),
    ('温室の水やりを頼まれた時、少し怖かったんですね。鉢の数を先に数えて、その時は重かったそうです。'
     '温室を一人で開けたことがなかったからです。\n\n'
     'Emlis は、初めて一人で開けた温室の重さが、あなたの不安を形にしたのだと受け止めました。'),
], ids=['reassigned-to-opening-feeling', 'physical-weight'])
def test_plus_answer_keeps_the_authored_reason_on_the_issued_occasion(natural_questions, qdb, monkeypatch, raw):
    memo = '温室の水やりを頼まれたとき、少し怖かったです。'
    action = '鉢の数を先に数えました。'
    authored = 'その時は重かった。温室を一人で開けたことがなかったからです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    def provider(request):
        wire = json.loads(request.content)
        calls.append(wire)
        text = raw if authored in wire['messages'][-1]['content'] else '温室の水やりを頼まれたとき、少し怖かったんですね。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    question = started['pending_question']
    assert question['text'] == '「温室の水やりを頼まれた」は、あなたにはどんな意味として届きましたか。'
    final = run(answer(owner, user, started, authored))
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1 and final['pending_question'] is None
    entry, = [event for event in final['timeline'] if event['kind'] == 'ANSWER']
    assert (entry['question_id'], entry['text']) == (question['question_id'], authored)
    assert final['current_observation']['text'] == (
        '温室の水やりを頼まれたときは、重かったんですね。'
        '「温室を一人で開けたことがなかったから」と、そこまで聞かせてくださってありがとうございます。')
    assert final['original']['memo'] == memo and final['original']['memo_action'] == action
    assert run(owner.get(user, parent)) == final
    assert len(calls) == 2
