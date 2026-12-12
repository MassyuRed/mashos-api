"""Check that the Premium reply goes no further than the actual issued questions."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import ACK, THREE, natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize(('finish', 'extra'), [
    ('third-answer', 'どんな場面で苦しかったか、もう少し詳しく教えてほしいです。'),
    ('third-answer', 'その後はどうしましたか？'),
    ('third-answer', ''),
    ('skip-third', 'どんな場面で怖かったか、もう少し詳しく教えてほしいです。'),
    ('stop-after-two', 'どんな場面で怖かったか、もう少し詳しく教えてほしいです。'),
])
def test_premium_completion_keeps_answers_without_an_extra_body_question(natural_questions, monkeypatch, finish, extra):
    user, parent, _, _ = natural_questions(tier='premium', memo=THREE)
    written = ['その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。']
    first_reply = '褒められたとき、重さがあったんですね。'
    two_answers_reply = '褒められたときは重く、誘われたときは怖かったんですね。'
    three_answers_reply = two_answers_reply + '頼まれたときの苦しさも聞かせてくださったんですね。'
    complete_count = 3 if finish == 'third-answer' else 2
    expected = three_answers_reply if complete_count == 3 else two_answers_reply
    draft = f'{expected}\n\n{extra}' if extra else expected
    outputs = [ACK, first_reply, draft if finish == 'stop-after-two' else two_answers_reply]
    if finish != 'stop-after-two':
        outputs.append(draft)
    requests = []

    def complete(request):
        requests.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': outputs[len(requests) - 1]}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    dto = run(owner.start(user, parent))
    questions = []
    for index, text in enumerate(written[:complete_count], 1):
        questions.append(dto['pending_question'])
        dto = run(answer(owner, user, dto, text, f'premium-answer-{index}'))
        if index < complete_count or finish == 'skip-third':
            assert dto['can_continue'] and not dto['pending_question']
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'premium-continue-{index}'))

    if finish == 'skip-third':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
            expected_revision=dto['revision'], idempotency_key='premium-skip-third'))
    elif finish == 'stop-after-two':
        dto = run(owner.action(user, dto['thread_id'], action='stop', expected_revision=dto['revision'],
            idempotency_key='premium-stop-after-two'))

    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (2 if finish == 'stop-after-two' else 3)
    assert dto['current_observation']['text'] == expected
    assert [event['question_id'] for event in dto['timeline'] if event['kind'] == 'ANSWER'] == [
        question['question_id'] for question in questions]
    assert run(owner.get(user, parent)) == dto
    assert len(requests) == len(outputs)

    record = json.loads(requests[-1][-1]['content'])['records'][0]
    if record['active_state'] == 'PENDING':
        answers = [(next(iter(source['fields'].values())), source['ai_question_context'])
                   for source in record['unresolved_sources'] if source['source_role'] == 'SUPPLEMENTAL_ANSWER']
    else:
        answers = [(field['text'], field['ai_question_context'])
                   for field in record['active_fields'] if field['source_role'] == 'SUPPLEMENTAL_ANSWER']
    assert answers == [(text, question['text']) for text, question in zip(written, questions)]


def _decision_owner(monkeypatch):
    def complete(request):
        # A fluent but ungrounded completion must not override the chosen act.
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '責任感から引き受けたのですね。'}}]})
    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name=None)
    owner.kokoro_comparison_source = None
    return owner


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,expected,open_reason', [
    ('上司に休日出勤を頼まれた。', '返事を保留しました。', '返事を保留した', True),
    ('先輩が返事を保留した。', '', '先輩が返事を保留した', False),
    ('友達に食事に誘われた。', '', '食事に誘われた', False),
    ('友人に映画に誘われた。', '断りました。', '映画の誘いを断った', True),
    ('後輩が断りづらくなるかもしれないと思った。', '返事を保留した。', 'かもしれないと思った', False),
])
def test_keeps_pending_decision_and_owner(natural_questions, qdb, monkeypatch, tier, memo, action, expected, open_reason):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    text = dto['current_observation']['text']
    assert expected in text and '引き受けた' not in text and '責任感' not in text
    assert bool(dto['pending_question']) == (open_reason and tier != 'free')
    if dto['pending_question']:
        dto = run(answer(owner, user, dto, '後輩が断りづらくなるかもしれないと思ったからです。', 'reason'))
        assert 'かもしれないと思った' in dto['current_observation']['text']
        assert dto['can_continue'] == (tier == 'premium')
        assert not dto['pending_question']
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('finish', ('answer', 'stop', 'skip'))
@pytest.mark.parametrize('memo,answers,second,third,final', [
    ('上司に休日出勤を頼まれた。返事を保留した。',
     ('後輩が断りづらくなるかもしれないと思ったからです。', '自分も先輩に助けてもらったからです。', 'その時はうれしかったです。'),
     'きっかけ', '先輩に助けてもらった', ('かもしれないと思った', '返事を保留した', 'うれしかった')),
    ('友達に食事に誘われて、断った。',
     ('疲れてたから。', '余裕があるときは行く。', '自分の時間を大切にしてる。'),
     'お誘い', '余裕があるとき', ('疲れていた', '余裕があるときは行く', '自分の時間を大切に')),
    ('同僚に追加の作業を頼まれ、引き受けた。',
     ('仕事だから。', '先約があったら断る。', '先にした約束を大切にしてる。'),
     '返事が変わり', '先約があったら', ('仕事だから追加の作業を引き受けた', '先約があったら断る', '先にした約束を大切に')),
    ('同僚に追加の作業を頼まれ、引き受けた。',
     ('仕事だからです。', '先約があるときは断ります。', '先にした約束を大切にしています。'),
     '返事が変わり', '先約があるとき', ('仕事だから追加の作業を引き受けた', '先約があるときは断る', '先にした約束を大切に')),
    ('上司に休日出勤を頼まれて、引き受けました。',
     ('上司に頼まれたからです。', '仕事だからです。', '予定があるときは断ります。'),
     '仕事の依頼', '返事が変わり', ('上司に頼まれた', '仕事の依頼', '予定があるときは断る')),
])
def test_decision_questions_follow_authored_answers(natural_questions, monkeypatch, finish, memo, answers, second, third, final):
    user, parent, _, _ = natural_questions(tier='premium', memo=memo)
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    for n, (expected, written) in enumerate(zip(('決め手', second, third), answers, strict=True), 1):
        assert expected in dto['pending_question']['text'] and dto['issued_count'] == n
        if n == 3 and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                expected_revision=dto['revision'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, written, f'reply-{n}'))
        assert not dto['pending_question'] and dto == run(owner.get(user, parent))
        if n < 3:
            assert dto['can_continue']
            stop = n == 2 and finish == 'stop'
            dto = run(owner.action(user, dto['thread_id'], action='stop' if stop else 'continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
            if stop:
                break
    text = dto['current_observation']['text']
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (2 if finish == 'stop' else 3)
    assert '責任感' not in text and '？' not in text
    if finish == 'answer':
        assert all(part in text for part in final)
    else:
        assert final[-1] not in text
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('words', ['母が自分の時間を大切にしてる', '友人は自分の時間を優先してる', '今思えば自分の時間を守りたい'])
def test_decision_value_is_not_inferred_from_another_actor_or_retrospective(words):
    from cocolon_meaning_experience_engine.emlis_question import _DECISION_VALUE
    assert not _DECISION_VALUE.fullmatch(words)
