"""Persist and reload reception of an answer with both a conditional wish and a disclaimer."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_self_understanding_choice_boundary import ACTION, ANSWER, FOCUS, HISTORY, SETTLED
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run


ACQUIRED = '手話サークルでの発表の順番について、昨日は「自分のペースで参加したい」という願望を伝えていましたが、今日はさらに具体的な気づきがあったんですね。\n\n「順番を自分で選べる日なら、進行役を引き受けたい」というお言葉、Emlis はとても新鮮に受け止めました。以前は単に「順番を知りたい」という受動的な希望でしたが、今回は「自分が選べる＝進行役を引き受ける」という能動的な役割への興味へと、考えが深まっているように感じます。\n\n「みんなの役の決め方を変えたいわけではない」というお言葉から、Emlis はあなたが「自分のペースを確保したい」という目的のために、リーダーシップを発揮したいのだと理解しました。つまり、進行役を引き受けることで、自分だけが優先されるのではなく、結果として自分もその場をよりコントロールしやすくできる、というバランス感覚が見えてきました。\n\n「どんな場面なら進行役を引き受けたくなるのか」という問いに対して、あなたが思い当たる具体的な場面があれば、それがあなたの「自分のペース」をどう守りたいのか、あるいはどう広げたいのかを教えてくれるかもしれませんね。もしまだ具体的なイメージが湧いていないなら、それもまた大切なプロセスです。\n\nEmlis は、あなたが自分の参加スタイルについて、こうして自分自身で答えを見つけていく姿を、とても楽しみにしています。\n'
SIGN_REPLY = ('参加する順番を自分で選べる日なら、進行役を引き受けたいんですね。'
              'みんなの役の決め方を変えたいわけではないことも、伝わりました。')


@pytest.mark.parametrize('case', ['actual', 'other-activity', 'stated-reason', 'grounded-paraphrase', 'reopens', 'wrong-day', 'right-day', 'old-motive', 'denied-motive'])
def test_conditional_wish_and_disclaimed_intention_in_the_saved_reply(case, natural_questions, qdb, monkeypatch):
    focus, written, action, prior = FOCUS, ANSWER, ACTION, HISTORY
    memo = SETTLED.split('。')[0] + '。' + focus + 'はまだ分からない。'
    candidate, expected = ACQUIRED, SIGN_REPLY
    if case == 'other-activity':
        focus = 'どんな場面なら写真を選びたくなるのか'
        memo = focus + 'はまだ分からない。'
        written = '一人で見返せる日なら、写真を選びたいです。展示の順序を変えたいわけではありません。'
        action, prior = '', '先に作品の枚数を知りたいと思っていました。'
        candidate = '一人で見返せるなら写真を選ぶことで、主導権を握りたいのですね。'
        expected = '一人で見返せる日なら、写真を選びたいんですね。展示の順序を変えたいわけではないことも、伝わりました。'
    if case == 'stated-reason':
        prior = '参加した理由はリーダーシップを試したかったからです。やってみたときは嬉しかったです。'
        candidate = ('選べる日なら進行役を引き受けたいんですね。役の決め方を変えたいわけではないことも伝わりました。'
                     '前の記録には、リーダーシップを試したかったことが参加した理由で、やってみたときは嬉しかったと書いてくれましたね。')
        expected = candidate
    if case in {'wrong-day', 'right-day'}:
        day = '一昨日' if case == 'wrong-day' else '昨日'
        prior = '自分のペースで参加したいと思っていました。'
        candidate = f'{day}は「自分のペースで参加したい」と書いていましたね。' + SIGN_REPLY
        expected = SIGN_REPLY if case == 'wrong-day' else candidate
    if case in {'old-motive', 'denied-motive'}:
        prior = ('以前は主導権を握りたいと思っていました。' if case == 'old-motive' else
                 '以前も主導権を握りたいわけではありませんでした。')
        when = '' if case == 'old-motive' else '前の記録でも、'
        candidate = f'{when}主導権を握りたいんですね。' + SIGN_REPLY
    if case == 'grounded-paraphrase':
        candidate = '参加する順番を選べるなら進行役を引き受けたい。役の決め方そのものを変えたいわけではないんですね。'
        expected = '参加する順番を選べるなら進行役を引き受けたいのですね。役の決め方そのものを変えたいわけではないんですね。'
    if case == 'reopens':
        candidate = '順番を選べる日を挙げてくれたんですね。ほかにも思い当たる場面があれば、その時に考えてみてもよさそうです。'
    user, parent, _, _ = natural_questions(tier='premium', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1',
                                  [parent, action, ['生活'], ['自己理解'], details])
    insert_past(qdb, user, prior)
    if case == 'actual':
        settled_id = insert_past(qdb, user, SETTLED)
        assert 'code' not in qdb.query(
            "update public.emotions h set created_at=c.created_at-interval '1 second',memo_action=c.memo_action,"
            "category=c.category,emotions=c.emotions,emotion_details=c.emotion_details from public.emotions c "
            "where h.id=$1 and c.id=$2", [settled_id, parent])
    calls = []
    def reply(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'message': {'role': 'assistant', 'content': candidate}, 'finish_reason': 'stop'}]})
    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions', model=QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic', transport=httpx.MockTransport(reply))
    def service():
        return _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(service().start(user, parent))
    assert opened['current_observation'] is None and not calls
    question = opened['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    cmd = dict(question_id=question['question_id'], expected_revision=opened['revision'], idempotency_key='scoped-wish', answer_text=written)
    done = run(service().answer(user, opened['thread_id'], **cmd))
    assert done['state'] == 'COMPLETED' and done['answer_assessment'] == 'RESOLVED' and done['meaning_updated']
    assert done['pending_question'] is None and done['issued_count'] == 1
    assert done['current_observation']['text'] == expected
    assert run(service().get(user, parent)) == done
    assert run(service().answer(user, opened['thread_id'], **cmd))['timeline'] == done['timeline']
    assert len(calls) == 1
