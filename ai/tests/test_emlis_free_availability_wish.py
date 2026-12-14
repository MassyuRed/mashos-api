"""A listener's wish after a timed notice is distinct from a change in availability."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import run


@pytest.mark.parametrize(('ending', 'accepted'), [
    ('また練習室を使えるといいですね。', True),
    ('また使える日が来るといいですね。', True),
    ('また利用できますように。', True),
    ('次の機会には、練習室を使えますように。', True),
    ('また使用できますように。', True),
    ('明日は練習室を使えるんですね。', False),
    ('明日は使えると聞いたんですね。いつかまた使えるといいですね。', False),
    ('明日は使えるといいましたね。', False),
    ('今度も使えますようにと聞いたんですね。', False),
    ('明日から利用できますね。また使えますように。', False),
    ('利用制限が解除されてよかったですね。また利用できますように。', False),
    (None, True),
])
def test_free_notice_preserves_a_future_wish_and_rejects_an_opposite_report(
        natural_questions, qdb, monkeypatch, ending, accepted):
    memo = '明日は練習室を使えないと今朝聞かされて、私は寂しかった。' if ending else '寂しかった。'
    user, parent, _, _ = natural_questions(tier='free', memo=memo)
    qdb.query("update public.emotions set emotions=array['悲しみ'],emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    following = ('明日は練習室を使えないと今朝聞いて、寂しかったんですね。' + ending if ending
                 else '寂しさを聞かせてくださって、ありがとうございます。')
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': following}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    result = run(owner.start(user, parent))
    assert result['issued_count'] == 0
    assert result['state'] == ('COMPLETED' if accepted else 'RESPONSE_FAILED')
    observation = result['current_observation']
    expected = following if ending else f'「{memo}」\n\n{following}'
    assert (observation['text'] if observation else None) == (expected if accepted else None)
    assert run(owner.get(user, parent))['current_observation'] == observation
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo
    receipts = [row['payload'] for row in snapshot['events']
                if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert [row['reply']['text'] for row in receipts] == ([expected] if accepted else [])
    assert len(calls) == 1
