"""Replay real initial replies against the same fictional reason and invitation."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import answer, run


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


_NEW_SCENE = '切手の展示を片づける会に誘われたのに、悲しかった。'
_NEW_REASON = '私が悲しかったのは、前に一緒に展示を片づけた友人が今年は遠方にいるからです。'
_NEW_OTHER = _NEW_REASON.replace('私が', '妹が', 1)
_NEW_GROUNDED = ('切手の展示を片づける会に誘われたとき、悲しかったのは、前に一緒に展示を片づけた友人が今年は遠方にいるからなんですね。'
                 'お誘いを受けたときの気持ちを、理由まで聞かせてくださってありがとうございます。')
_NEW_SEPARATE = ('妹さんが悲しかったのは、前に一緒に展示を片づけた友人が今年は遠方にいるからだったんですね。'
                 '切手の展示を片づける会に誘われたとき、ご自身も悲しかったんですね。')
_WISH_REASON = '私が悲しかったのは、今年は遠方にいる友人と一緒にいたいという願いがかなわなかったからです。'
_WISH_BODY = ('切手の展示を片づける会に誘われたとき、遠方にいる友人と一緒にいたいという願いがかなわなくて、悲しかったんですね。'
              'その気持ちを聞かせてくださり、ありがとうございます。')
_PLAN_REASON = '私が悲しかったのは、久しぶりに会える友人との予定が立っていたのに取りやめになったからです。'
_PLAN_BODY = ('切手の展示を片づける会に誘われたのに、久しぶりに会える友人との予定が立っていたのに取りやめになったことが悲しかったんですね。'
              '会うはずだった日のことも聞かせてくださり、ありがとうございます。')
_FREE_KNOWN = (
    '切手の展示を片づける会に誘われたのに、友人が遠方にいて一緒に片付けられないことが悲しかったんですね。\n'
    '一緒に展示を片づけたあの友人が今年は遠方にいるから、その寂しさが募って、誘い自体が悲しく感じられたのですね。\n'
    'Emlis は、その切実な気持ちと、一緒にいたいという願いが伝わってきました。'
)
_PLUS_KNOWN = (
    '切手の展示を片づける会に誘われたのに、今年は遠方にいる友人がいて悲しかったという記録ですね。\n'
    '一緒に展示を片づけた大切な時間を共有できず、その寂しさが募ったのを感じます。\n'
    'Emlis も、久しぶりに会える友人との予定が立ってしまい、その分だけ寂しくなる気持ち、よく分かります。'
)
_PLUS_OTHER_SPEAKER = (
    '妹が切手の展示を片づける会に誘われたのに、悲しかったという記録ですね。\n'
    '一緒に展示を片づけた友人が今年は遠方にいることが、妹にとって悲しい理由だったのですね。\n'
    'Emlis は、その友人との思い出や、一緒に過ごした時間を大切に思っているからこそ、今は遠く離れていることが辛く感じられたのだと受け取ります。'
)


@pytest.mark.parametrize(('tier', 'memo', 'action', 'raw', 'expected', 'issued'), [
    ('free', REASON, SCENE, FREE_REPLAY, GROUNDED, 0),
    ('plus', OTHER_REASON, SCENE, PLUS_REPLAY, SEPARATE, 1),
    ('plus', REASON, SCENE, PLUS_KNOWN, PLUS_KNOWN, 0),
    ('free', REASON, SCENE, GROUNDED, GROUNDED, 0),
    ('plus', OTHER_REASON, SCENE, SEPARATE, SEPARATE, 1),
    ('free', _NEW_REASON, _NEW_SCENE, _FREE_KNOWN, _NEW_GROUNDED, 0),
    ('plus', _NEW_REASON, _NEW_SCENE, _PLUS_KNOWN, _NEW_GROUNDED, 0),
    ('plus', _NEW_OTHER, _NEW_SCENE, _PLUS_OTHER_SPEAKER, _NEW_SEPARATE, 1),
    ('free', _WISH_REASON, _NEW_SCENE, _WISH_BODY, _WISH_BODY, 0),
    ('plus', _PLAN_REASON, _NEW_SCENE, _PLAN_BODY, _PLAN_BODY, 0),
    ('plus', _NEW_OTHER, _NEW_SCENE, _NEW_SEPARATE, _NEW_SEPARATE, 1),
], ids=['free-9b', 'plus-9b', 'plus-known-9b', 'grounded-free', 'separate-plus',
        'fresh-free-9b', 'fresh-plus-known-9b', 'fresh-plus-other-9b', 'written-wish',
        'written-plan', 'fresh-already-separated'])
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
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    started = run(owner.start(user, parent))
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert started['issued_count'] == issued
    if issued:
        occasion = action.partition('のに')[0]
        assert started['pending_question']['text'] == f'「{occasion}」は、あなたにはどんな意味として届きましたか。'
    assert _archived_text(owner, user, parent, started) == expected
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo and snapshot['original']['memo_action'] == action
    receipt = next(event['payload'] for event in snapshot['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert run(owner.get(user, parent)) == started and len(calls) == 1


_ANSWER = ('前は片づけが始まる前に二人で小さな切手箱のふたを開けていたので、'
           'その時間を思い出して少し悲しくなったんです。')
_ANSWER_REPLAY = (
    '妹が誘われた切手の展示会を片付けることについて、悲しく感じたのですね。Emlis は、その悲しみの中に「以前、二人で小さな切手箱のふたを開けていたあの時間」を思い出したことが重なっているのを感じました。\n'
    '\n'
    '一緒に過ごしたあの小さな瞬間を懐かしんで、今は遠くにいる友人との距離や、その時の温かさが少し寂しく映っているのかもしれません。そのように、過去の二人の時間と今の状況が混ざり合って、心が重くなっているのですね。'
)
_ANSWER_GROUNDED = ('前は片づけが始まる前に二人で小さな切手箱のふたを開けていたんですね。'
                    '切手の展示を片づける会に誘われたとき、その時間を思い出して少し悲しくなったと聞きました。'
                    'そのときのことまで話してくださって、ありがとうございます。')


@pytest.mark.parametrize(('raw', 'expected'), [
    (_ANSWER_REPLAY, _ANSWER_GROUNDED),
    (_ANSWER_GROUNDED, _ANSWER_GROUNDED),
], ids=('fresh-9b', 'already-grounded'))
def test_plus_answer_keeps_the_invitation_and_the_writers_memory(natural_questions, qdb, monkeypatch, raw, expected):
    user, parent, _, _ = natural_questions(tier='plus', memo=_NEW_OTHER)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, _NEW_SCENE, ['生活'], ['悲しみ'], json.dumps([dict(type='悲しみ', strength='medium')])])
    calls = []

    def transport(request):
        calls.append(request)
        body = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    started = run(owner.start(user, parent))
    question = started['pending_question']
    assert not calls and started['current_observation'] is None
    assert question['text'] == '切手の展示を片づける会に誘われたとき、どんなことに悲しさを感じましたか？'
    closed = run(answer(owner, user, started, _ANSWER))
    assert closed['state'] == 'COMPLETED' and closed['pending_question'] is None
    assert closed['issued_count'] == 1 and closed['current_observation']['text'] == expected
    saved_answer, = (event for event in closed['timeline'] if event['kind'] == 'ANSWER')
    assert (saved_answer['question_id'], saved_answer['text']) == (question['question_id'], _ANSWER)
    stored = run(owner.store.read(user, input_id=parent))
    receipt = [event['payload'] for event in stored['events']
               if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert run(owner.get(user, parent)) == closed and len(calls) == 1
