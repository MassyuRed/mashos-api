"""A rescheduled event is still the object of anticipation, not its reason."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = '延期がうれしかったのですね。時間に余裕ができて安心し、自信がついたのですね。'
CASES = [
    ('free', '明日のスピーチが明後日に延期になった。楽しみだけど、人前でうまく話せるか不安。',
     'まだ原稿を読み返せていない。', '仕事', 'strong', 'medium',
     [('明後日のスピーチが楽しみ。でも、人前でうまく話せるか不安。', '台本を読んだ。', 'weak', 'strong')],
     ('明日から明後日', 'スピーチをとても楽しみ', '人前でうまく話せるか、不安', 'まだ原稿を読み返せていない')),
    ('plus', '報告会の日程が今日から明日に変更になった。楽しみですが、うまく伝えられるか心配です。',
     '今日は資料を見直した。', '仕事', 'medium', 'strong',
     [('明日の報告会が楽しみ。でも、うまく伝えられるか心配。', '原稿をまとめた。', 'strong', 'weak'),
      ('明後日の報告会が楽しみだけど、うまく伝えられるか心配。', '台本を読んだ。', 'weak', 'strong')],
     ('今日から明日', '報告会を楽しみ', 'うまく伝えられるか、とても心配', '今日は資料を見直した',
      '原稿をまとめた', '楽しみな気持ちは小さく、心配は大きく')),
    ('premium', '今日の午後3時の演奏会は明日16時に変わりました。楽しみだけど、途中で間違えないか不安。',
     '曲順はまだ確認していません。', '趣味', 'strong', 'weak',
     [('明日15:00の演奏会が楽しみ。でも、途中で間違えないか不安。', '譜面を見直した。', 'medium', 'strong'),
      ('明日午後4時の演奏会が楽しみ。でも、途中で間違えないか不安。', 'ピアノを練習した。', 'strong', 'weak')],
     ('今日の午後3時から明日16時', '演奏会をとても楽しみ', '途中で間違えないか、少し不安', '曲順はまだ確認していない',
      '譜面を見直した', '楽しみな気持ちは大きく、不安は小さく')),
]


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,past,expected', CASES)
def test_moved_day_response(natural_questions, qdb, monkeypatch, tier, memo, action,
                            category, joy, worry, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, worry, '2026-12-19T15:10:00Z')
    for i, (old_memo, old_action, earlier_joy, earlier_worry) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, old_action, category, earlier_joy, earlier_worry, f'2026-12-19T14:5{i}:00Z')
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == (1 if tier == 'free' else len(past) + 1)
    text = dto['current_observation']['text']
    assert all(s in text for s in (*expected, 'Emlis')), text
    assert not any(s in text for s in ('延期がうれし', '台本', 'ピアノ', '自信', '余裕', '安心し'))
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action']) == (memo, action)


def _record(change='今日の発表が明日に延期された', action='原稿を読み直した。'):
    return dict(memo=f'{change}。楽しみだけど、うまく話せるか不安。', memo_action=action, category=['仕事'],
                created_at='2026-12-31T15:01:00Z', emotions=['喜び', '不安'],
                emotion_details=_details('strong', 'weak'))


@pytest.mark.parametrize('change', [
    '今日の発表が明日に延期されたら', '今日の発表が明日に変わったらしい',
    '今日の発表が明日に延期されたわけではない', '今日の発表が明日に変わったと弟が話していた',
    '今日の発表が明日に延期された。やっぱり違った', '今日の発表は明日まで',
    '今日の発表が今日に延期になった', '明日の発表が今日に延期になった',
    '今日の発表は明日に早まった', '今日の発表は明日に前倒しされた',
    '明日25時の発表が明後日11時に変わった', '今日の発表が明日の午前12時に変わった',
    '発表が今日の13時から明日14:65に変わった', '発表が今日から明日に変わった。演奏会が',
])
def test_do_not_assert_dates_for_ambiguous_contradictory_or_reported_changes(change):
    assert receive_action_context(_record(change), DRAFT, []) is None


@pytest.mark.parametrize('change,dates', [
    ('明後日の報告会が明日に早まった', '明後日から明日'),
    ('明後日の発表は今日に前倒しされました', '明後日から今日'),
    ('発表の日時は明日の朝から明後日の午後に変更されました', '明日の朝から明後日の午後'),
    ('スピーチが今日から明後日へ延期になった', '今日から明後日'),
    ('面接が今日から明日へ延びた', '今日から明日'),
])
def test_no_invented_preparation_when_only_the_feelings_are_reported(change, dates):
    text = receive_action_context(_record(change, ''), DRAFT, [])
    assert dates in text and 'とても楽しみ' in text and '少し不安' in text and 'Emlis' in text
    assert not any(s in text for s in ('原稿', '準備', '練習', '前より', '自信', '伺いました'))
    assert receive_action_context(_record(change, ''), text, []) is None


def test_no_new_day_collision_even_without_a_clock():
    current = _record()
    same = dict(current, memo='明日の発表が楽しみ。でも、うまく話せるか不安。', memo_action='台本を見直した。',
                created_at='2026-12-31T14:57:00Z', emotion_details=_details('weak', 'strong'))
    other = dict(same, memo=same['memo'].replace('明日', '明後日'), memo_action='資料を読んだ。',
                 created_at='2026-12-31T14:59:00Z')
    for row in (dict(original=same), dict(original=other)):
        for field in ('answers', 'interpretation_corrections', 'user_frame_feedback'):
            assert receive_action_context(current, DRAFT, [dict(row, **{field: [{}]})]) is None
    for action in ('今日は原稿を読んだ。', ''):
        source = dict(current, memo_action=action)
        alone = receive_action_context(source, DRAFT, [dict(original=other)])
        assert '今日から明日' in alone and '資料' not in alone and '以前' not in alone
        for rows in ([same, other], [other, same]):
            text = receive_action_context(source, DRAFT, [dict(original=r) for r in rows])
            assert '台本を見直した' in text and '資料' not in text
            assert '楽しみな気持ちは大きく、不安は小さく' in text and '余裕' not in text
            assert ('原稿' in text) == bool(action)


@pytest.mark.parametrize('action', [
    '妹が原稿を読んだ。', 'まだ本人が原稿を読めていない。', '原稿を読んだかもしれない。',
    '原稿を読み直すつもり。', '原稿を見直した。でも、妹が台本を読み直せなかった。',
])
def test_a_change_of_date_does_not_change_who_acted(action):
    assert receive_action_context(_record(action=action), DRAFT, []) is None


@pytest.mark.parametrize('change,current,other', [
    ('今日の発表が明日に延期された', '今日の発表が明後日に変わった', '明日の発表が明後日に変わった'),
    ('明日の発表が15時から16時に変わった', '今日午後４時の発表が明後日午後3時に変わった',
     '今日の１５：００の発表が明後日午後3時に変わった'),
])
def test_subsequent_change_uses_the_previously_updated_date_and_time(change, current, other):
    prior = dict(_record(change), created_at='2026-12-31T14:59:00Z', memo_action='資料を確認した。',
                 emotion_details=_details('weak', 'strong'))
    history = [dict(original=prior)]
    linked = receive_action_context(_record(current), DRAFT, history)
    assert '資料を確認した' in linked and '楽しみな気持ちは大きく、不安は小さく' in linked
    alone = receive_action_context(_record(other), DRAFT, history)
    assert '原稿' in alone and '資料' not in alone and '以前' not in alone


@pytest.mark.parametrize('topic', ['別の発表で', '面接で', '報告会で'])
def test_do_not_assign_a_separate_concern_to_the_rescheduled_event(topic):
    current = _record()
    current['memo'] = current['memo'].replace('うまく話せる', topic + 'うまく話せる')
    assert receive_action_context(current, DRAFT, []) is None


@pytest.mark.parametrize('feelings', [
    '発表は楽しみですが、うまく話せるか心配です。',
    'うまく話せるか心配です。でも、発表が楽しみです。',
    'うまく話せるか心配だけど、発表は楽しみ。',
])
def test_same_event_in_either_word_order(feelings):
    record = dict(_record(), memo='明日の発表が明後日になりました。' + feelings)
    text = receive_action_context(record, DRAFT, [])
    assert '明日から明後日' in text and '発表をとても楽しみ' in text and 'うまく話せるか、少し心配' in text
    other = dict(record, memo=record['memo'].replace(feelings, feelings.replace('発表', '面接')))
    assert receive_action_context(other, DRAFT, []) is None
