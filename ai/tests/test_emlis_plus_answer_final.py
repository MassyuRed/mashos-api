"""Save and reopen a Plus answer without appending another question."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize(('suffix', 'has_follow', 'expected_state'), [
    ('また一緒に選んでみたいですか。', True, 'COMPLETED'),
    ('また一緒に選んでみたいですか？', True, 'COMPLETED'),
    ('', True, 'COMPLETED'),
    ('また一緒に選んでみたいですか。', False, 'RESPONSE_FAILED'),
])
def test_plus_answer_recovers_only_complete_reply_before_extra_question(
        natural_questions, qdb, monkeypatch, suffix, has_follow, expected_state):
    memo = '妹が悲しかったのは、前に一緒に直した同僚が今は別の図書館にいるからです。'
    scene = '古い絵本を直す会に誘われたのに、悲しかった。'
    written = '前は修理を任されたとき二人で布の色を選んでいたので、その時間を思い出して少し悲しくなったんです。'
    follow = ('一緒に布の色を選んだ時間を思い出して、少し悲しくなったんですね。'
              'その時間のことも聞かせてもらえて、Emlisはうれしいです。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, scene])
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        text = ('古い絵本を直す会に誘われたとき、悲しい気持ちがあったんですね。' if len(requests) == 1
                else (follow if has_follow else '') + suffix)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(respond))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    opened = run(owner.start(user, parent))
    question = opened['pending_question']
    assert question is not None

    done = run(answer(owner, user, opened, written))
    assert done['issued_count'] == 1 and done['pending_question'] is None and not done['can_continue']
    assert [(event['question_id'], event['text']) for event in done['timeline'] if event['kind'] == 'ANSWER'] == [
        (question['question_id'], written)]
    assert done['state'] == expected_state
    if has_follow:
        body = done['current_observation']['text']
        assert follow in body and (not suffix or suffix not in body)
        assert '少し悲しく' in body
    else:
        assert done['current_observation'] is None
    assert run(owner.get(user, parent)) == done
    assert len(requests) == 2
