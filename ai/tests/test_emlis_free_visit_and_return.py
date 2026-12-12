"""A separate return has no stated feeling. 久しぶりに is the timing of the visit."""
import json

import pytest

from cocolon_meaning_experience_engine import natural_reply as reply


DATES = ('昨日、刺しゅう会で隣の席が空いていて寂しかったです。'
         '今朝、仕上げたブックカバーを広げたら、模様がきれいに出てうれしかったです。')
BOOK = '夜に図書館で返却箱へ本を入れました。'
RETURNED = '図書館で本を返却したことも、一日の締めくくりとして穏やかに感じられたことと思います。'
VISIT = '久しぶりに駅前の花屋に寄りました。毎朝の散歩で見かけた店主を思い出して寂しかったです。'
OPENING = '久しぶりに駅前の花屋に寄って、毎朝の散歩で見かけた店主を思い出して寂しく感じたんですね。'
INTERVAL = 'その瞬間の「久しぶり」という感覚と、店主を想う気持ち、Emlis もよく分かります。'


def _receive(memo, action, draft, *, free=True):
    emotions = ['悲しみ', '喜び'] if '今朝' in memo else ['悲しみ']
    current = dict(memo=memo, memo_action=action, emotions=emotions,
                   emotion_details=[dict(type=name, strength='medium') for name in emotions])
    request = reply.NaturalReplyInput('sample', json.dumps(dict(current=current)),
                                      recipient_voice_version=reply.CURRENT_RECEPTION_VOICE_VERSION)
    body = reply.NaturalReply(draft, reply.QWEN_9B_NATURAL_ALIAS, 'sample')
    return reply.preserve_initial_request_and_time(body, request, free_reception=free).text


@pytest.mark.parametrize('action,claim', [
    (BOOK, RETURNED),
    ('夜に図書室で絵本を返却ポストに入れました。', '絵本を返したあと、少し安心したのですね。'),
    ('夜には、雑誌を返しました。', '雑誌を返却したことでほっとしたのでしょう。'),
    ('夜は資料を返却しました。', '資料を返した時、心が落ち着いたようです。'),
])
def test_return_without_the_time_in_the_draft_keeps_the_two_actual_occasions(action, claim):
    draft = '昨日は寂しくて、今朝はうれしかったのですね。\n' + claim
    received = _receive(DATES, action, draft)
    assert '昨日は、刺しゅう会で隣の席が空いていて寂しかった' in received
    assert '今朝、仕上げたブックカバーを広げたら、模様がきれいに出てうれしかった' in received
    assert received.endswith(action.removesuffix('ました。') + 'たのですね。')
    assert claim not in received
    assert _receive(DATES, action, received) == received


@pytest.mark.parametrize('memo,action,draft', [
    (DATES, BOOK, '「' + RETURNED + '」という話もありました。'),
    (DATES, BOOK, RETURNED.replace('本を', '雑誌を')),
    (DATES, BOOK, RETURNED.replace('図書館', '図書室')),
    (DATES, BOOK, '本を返したあと、妹さんがほっとしたのですね。'),
    (DATES, BOOK, '本を返した後、穏やかな気持ちにならなかったのですね。'),
    (DATES, BOOK, '本を返したあと、安心したとは限りませんね。'),
    (DATES, '夜に図書館でかばんへ本を入れました。', RETURNED),
    (DATES.replace('空いていて', '穏やかで'), BOOK, RETURNED),
    (DATES, BOOK, '夜に図書館で返却箱へ本を入れたのですね。'),
])
def test_unrelated_return_qualified_reply_or_authored_calm_is_unchanged(memo, action, draft):
    assert _receive(memo, action, draft) == draft


@pytest.mark.parametrize('place,memory,ending', [
    ('駅前の花屋に寄', '毎朝の散歩で見かけた店主', INTERVAL),
    ('昔の公園に立ち寄', '子どもの頃の友達', '久しぶりという気持ち、Emlisもよくわかります。'),
])
def test_only_the_inferred_feeling_in_the_follow_is_removed(place, memory, ending):
    memo = f'久しぶりに{place}りました。{memory}を思い出して寂しかったです。'
    opening = f'久しぶりに{place}って、{memory}を思い出して寂しく感じたんですね。'
    result = _receive(memo, '', opening + ending)
    assert result == opening + 'そのときのお気持ちも、Emlisに伝わりました。'
    assert _receive(memo, '', result) == result


@pytest.mark.parametrize('memo,draft', [
    (VISIT, OPENING + '「' + INTERVAL + '」という言葉を聞いたのですね。'),
    (VISIT, OPENING.replace('店主', '友達') + INTERVAL),
    (VISIT.replace('久しぶりに', '昨日'), OPENING + INTERVAL),
    (VISIT, OPENING + '久しぶりにお店に寄ったのですね。'),
])
def test_visit_interval_does_not_rewrite_other_sources_or_quoted_words(memo, draft):
    assert _receive(memo, '', draft) == draft
    assert _receive(VISIT, '', OPENING + INTERVAL, free=False) == OPENING + INTERVAL
