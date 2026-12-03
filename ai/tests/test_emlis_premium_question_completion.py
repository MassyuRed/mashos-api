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
