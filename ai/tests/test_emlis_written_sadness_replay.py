"""Replay real initial replies against the same fictional reason and invitation."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import run


SCENE = '古い絵本を直す会に誘われたのに、悲しかった。'
REASON = '私が悲しかったのは、前に一緒に直した同僚が今は別の図書館にいるからです。'
OTHER_REASON = REASON.replace('私が', '妹が', 1)
FREE_REPLAY = ('一緒に直した同僚が、今は別の図書館にいること。それが悲しかったんですね。\n'
               '古い絵本を直す会に誘われたのに、その気持ちに蓋をしてしまったのは、とても辛かったことだと思います。\n'
               'Emlis は、あなたがその同僚を想い、一緒に作業した思い出を大切にしていたことが伝わってきます。')
PLUS_REPLAY = ('妹が古い絵本を直す会の誘いにも関わらず、悲しい気持ちを抱えていたのは、'
               '前に一緒に直した同僚が今は別の図書館にいるからだと記録されていますね。\n'
               'その「一緒に直した」という過去とのつながりが、今はもうそこにいない同僚の存在を強く感じさせ、'
               '新しい機会への誘いさえも悲しみへと変えてしまったこと、Emlis は確かに受け取りました。')
PLUS_KNOWN = ('一緒に直した同僚が別の図書館にいること、そして古い絵本を直す会の誘いを受けながら'
              'それでも悲しく感じたこと、その重なりを Emlis は確かに受け止めました。')
GROUNDED = ('古い絵本を直す会に誘われたとき、悲しかったのは、前に一緒に直した同僚が今は別の図書館にいるからなんですね。'
            'お誘いを受けたときの気持ちを、理由まで聞かせてくださってありがとうございます。')
SEPARATE = ('妹さんが悲しかったのは、前に一緒に直した同僚が今は別の図書館にいるからだったんですね。'
            '古い絵本を直す会に誘われたとき、ご自身も悲しかったんですね。')


@pytest.mark.parametrize(('tier', 'memo', 'action', 'raw', 'expected', 'issued'), [
    ('free', REASON, SCENE, FREE_REPLAY, GROUNDED, 0),
    ('plus', OTHER_REASON, SCENE, PLUS_REPLAY, SEPARATE, 1),
    ('plus', REASON, SCENE, PLUS_KNOWN, PLUS_KNOWN, 0),
    ('free', REASON, SCENE, GROUNDED, GROUNDED, 0),
    ('plus', OTHER_REASON, SCENE, SEPARATE, SEPARATE, 1),
], ids=['free-9b', 'plus-9b', 'plus-known-9b', 'grounded-free', 'separate-plus'])
def test_initial_reception_preserves_written_sadness(natural_questions, qdb, monkeypatch,
                                              tier, memo, action, raw, expected, issued):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, action, ['生活'], ['悲しみ'], json.dumps([dict(type='悲しみ', strength='medium')])])
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    started = run(owner.start(user, parent))
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert started['issued_count'] == issued
    if issued:
        assert started['pending_question']['text'] == '「古い絵本を直す会に誘われた」は、あなたにはどんな意味として届きましたか。'
    assert started['current_observation']['text'] == expected
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo and snapshot['original']['memo_action'] == action
    receipt = next(event['payload'] for event in snapshot['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert run(owner.get(user, parent)) == started and len(calls) == 1
