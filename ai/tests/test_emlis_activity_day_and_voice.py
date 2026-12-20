"""A repeated activity is not necessarily the occasion anticipated earlier."""

import json

import pytest

from cocolon_meaning_experience_engine.observation_voice import polite_text, receive_joy, recover_speculative_joy
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('raw,expected', [
    ('職場を休んだね。', '職場を休んだのですね。'),
    ('みんなで喜んだ。', 'みんなで喜んだのですね。'),
    ('二人で並んだよね。', '二人で並んだのですね。'),
    ('荷物を運んだろうな。', '荷物を運んだのでしょうね。'),
    ('「よく休んだね」と言ってくれたんだね。', '「よく休んだね」と言ってくれたんですね。'),
    ('今日はお休みなんだね。', '今日はお休みなんですね。'),
    ('引っ越しの手続きが済んだね。', '引っ越しの手続きが済んだのですね。'),
])
def test_past_tense_survives_polite_endings(raw, expected):
    assert polite_text(raw) == expected
    assert polite_text(expected) == expected


LIBRARY = '今日は自分で図書館の利用登録ができてうれしい。'
BREAKFAST = '今朝は一人で朝食の準備ができて嬉しかった。'
BUS = '昨日は始発のバスに間に合って嬉しかった。'
PRIOR = '明日は一人で朝食の準備ができるか心配。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,previous,strength,draft,expected', [
    (LIBRARY, '帰りに封筒を買った。', '', 'strong',
     '自分で図書館の利用登録ができたのですね。封筒を買ったのもその嬉しい気持ちの延長線上にあるのでしょう。',
     '自分で図書館の利用登録ができて、とてもうれしい'),
    (BREAKFAST, '帰りに鉛筆を買った。', PRIOR, 'medium',
     '昨日の心配が良い形に変わって、中程度の喜びを感じているのですね。', '一人で朝食の準備ができ'),
    (BUS, '駅で切手を買った。', '明日は始発のバスに間に合うか不安。', 'strong',
     '昨日の心配を乗り越えて自信がついたのですね。', '昨日は始発のバスに間に合ったことが、とてもうれしかった'),
    ('いつもより一駅先まで走れて嬉しかった。', '帰りにパンを買った。', '', 'weak',
     '一駅先まで走れたのが自信になったのですね。', 'いつもより一駅先まで走れたことが、少しうれしかった'),
    ('家族で喜んだ。', '久々に全員で食卓を囲んだ。', '', 'medium',
     'みんなで喜んだね。Emlisも嬉しいです。', 'みんなで喜んだのですね。'),
])
def test_activity_and_day_survive_first_reply_and_reread(
        natural_questions, qdb, monkeypatch, tier, memo, action, previous, strength, draft, expected):
    user, key = _input(natural_questions, qdb, tier, memo, action, ['生活'], '喜び', strength)
    if previous:
        prior = insert_past(qdb, user, previous)
        assert 'code' not in qdb.query(
            "update public.emotions set category=array['生活'], emotions=array['不安'], emotion_details=$2, created_at=(select created_at - interval '1 day' from public.emotions where id=$3) where id=$1",
            [prior, json.dumps([dict(type='不安', strength='weak')]), key])
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto and len(calls) == 1
    text = dto['current_observation']['text']
    assert expected in text and 'Emlis' in text
    assert not any(word in text for word in ('延長線', '中程度', '自信', '切手', '封筒', '鉛筆', '不安', '喜んですね'))
    related = tier != 'free' and memo == BREAKFAST
    assert ('前の記録' in text) == ('少し心配' in text) == related
    if related:
        assert '今朝は一人で準備ができたのですね。うれしかったと聞いて' in text
    original = run(owner.store.read(user, input_id=key))['original']
    assert (original['memo'], original['memo_action']) == (memo, action)


def _record(memo=BREAKFAST):
    return dict(memo=memo, memo_action='', created_at='2026-12-19T23:00:00Z', category=['生活'],
                emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])


@pytest.mark.parametrize('current,earlier,stamp,match', [
    ('今朝', '明日', '2026-12-19T14:59:00Z', True),
    ('今朝', '明日', '2026-12-19T15:00:00Z', False),
    ('今朝', '今日', '2026-12-19T15:00:00Z', True),
    ('きょう', 'あした', '2026-12-19T14:59:00Z', True),
    ('昨日', '明日', '2026-12-19T14:59:00Z', False),
    ('昨日', '明日', '2026-12-18T14:59:00Z', True),
    ('今日', '明後日', '2026-12-18T14:59:00Z', True),
    ('一昨日', '明日', '2026-12-17T14:59:00Z', True),
])
def test_relative_days_are_compared_in_japan(current, earlier, stamp, match):
    now = _record(BREAKFAST.replace('今朝', current))
    then = dict(_record(PRIOR.replace('明日', earlier)), emotions=['不安'], created_at=stamp,
                emotion_details=[dict(type='不安', strength='weak')])
    row = dict(original=then)
    draft = '努力が報われたのですね。'
    text = receive_joy(now, draft, [row])
    assert ('少し心配' in text) == match and current in text
    assert '少し心配' not in receive_joy(now, draft, [dict(row, answers=[dict(text='別の話です。')])])


@pytest.mark.parametrize('memo', [
    '近所にお店ができてうれしい。', '友達ができてうれしい。', '妹が自分で登録できてうれしい。',
    '同僚の手続きができてうれしい。', '「' + LIBRARY + '」と聞いた。', '朝食の準備ができたら嬉しい。',
    '予約ができなくて残念。', '今日は自分で図書館の利用登録ができてもうれしくない。',
])
def test_task_completion_does_not_assume_an_actor_or_erode_a_condition(memo):
    assert receive_joy(_record(memo), '努力が報われたのですね。', []) is None


def test_explicit_reason_for_a_purchase_and_a_faithful_response_survive():
    record = _record(LIBRARY)
    faithful = '今日は自分で図書館の利用登録ができて、とてもうれしいのですね。Emlisも嬉しいです。'
    assert receive_joy(record, faithful, []) is None
    assert receive_joy(dict(record, memo_action='自分へのご褒美に封筒を買ったので嬉しかった。'),
                       faithful + 'ご褒美だったのですね。', []) is None


OPENING = '昨日、始発のバスに間に合ったという喜びが伝わりました。'
GUESS = '昨日の強い喜びは、その不安を乗り越えた実感が大きかったからではないでしょうか。'
CLOSING = '昨日の朝、Emlisもその不安が晴れたことを喜んでおります。'


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_speculation_inside_a_reply_is_never_shown_as_a_follow_up(natural_questions, qdb, monkeypatch, tier):
    user, key = _input(natural_questions, qdb, tier, BUS, '駅で切手を買った。', ['生活'], '喜び')
    prior = insert_past(qdb, user, '明日は始発のバスに間に合うか不安。')
    assert 'code' not in qdb.query(
        "update public.emotions set category=array['生活'], emotions=array['不安'], emotion_details=$2, created_at=(select created_at - interval '1 day' from public.emotions where id=$3) where id=$1",
        [prior, json.dumps([dict(type='不安', strength='weak')]), key])
    calls = []
    owner = _replay(monkeypatch, OPENING + GUESS + CLOSING, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto and len(calls) == 1
    assert not dto['pending_question'] and dto['issued_count'] == 0
    assert dto['current_observation']['text'] == (
        '昨日は始発のバスに間に合ったことが、とてもうれしかったのですね。Emlisも一緒に喜んでいます。')


@pytest.mark.parametrize('opening,trailing', [
    ('昨日、最終のバスに間に合ったという喜びが伝わりました。', GUESS),
    ('「昨日は始発のバスに間に合ったという喜び」と書かれていますね。', GUESS),
    (OPENING, 'その喜びと不安について、もう少し聞いてもいいですか。'),
    (OPENING, GUESS + '次はどうしますか。'),
    (OPENING, GUESS + '友人も喜んだのですね。'),
    (OPENING, GUESS + 'Emlisにもう少し教えてください？'),
])
def test_another_activity_quote_or_question_cannot_trigger_recovery(opening, trailing):
    assert recover_speculative_joy(_record(BUS), opening, trailing, [dict(original=_record())]) is None
