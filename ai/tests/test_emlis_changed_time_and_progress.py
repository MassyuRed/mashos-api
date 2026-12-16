"""An earlier appointment time and yesterday's preparation are not feelings."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


_DRAFT = '変更が嬉しかったからこそ、不安なのでしょう。準備が進んだことで自信がつき、不安は和らぎましたね。'


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,past,expected', [
    ('free', '明日の発表が14時から16時に変更になった。楽しみだけど、うまく伝えられるか不安。',
     'まだ原稿を読み直せていない。', '仕事', 'strong', 'medium', [],
     ('14時から16時', '発表をとても楽しみ', 'うまく伝えられるか、不安', 'まだ原稿を読み直せていない')),
    ('plus', '明日の報告会が午後2時半から午後4時に変わった。楽しみだけど、うまく話せるか心配。',
     '今日はスライドを見直した。', '仕事', 'medium', 'strong',
     [('明後日14:30の報告会が楽しみ。でも、うまく話せるか心配。', '原稿を読み直した。', 'strong', 'weak'),
      ('明後日の14時の報告会が楽しみ。でも、うまく話せるか心配。', '台本を読んだ。', 'weak', 'strong')],
     ('午後2時半から午後4時', 'とても心配', '原稿を読み直した', '楽しみな気持ちは小さく、心配は大きく', '今日はスライドを見直した')),
    ('premium', '明日の演奏会は18時から19時半に変更になりました。楽しみですが、演奏中に間違えないか不安です。',
     '曲順はまだ確認していません。', '趣味', 'strong', 'weak',
     [('明後日の午後6時の演奏会が楽しみだけど、演奏中に間違えないか不安。', '楽譜を読み返した。', 'medium', 'strong'),
      ('明後日の18時半の演奏会が楽しみ。でも、演奏中に間違えないか不安。', '課題曲を練習した。', 'strong', 'medium')],
     ('18時から19時半', '演奏会をとても楽しみ', '楽譜を読み返した', '楽しみな気持ちは大きく、不安は小さく',
      '曲順はまだ確認していない')),
    ('free', '明日のスピーチが楽しみ。でも、人前でうまく話せるか心配。',
     '原稿を読んだ。でも、まだ声に出して練習できていない。', '仕事', 'medium', 'strong', [],
     ('原稿を読んだ', 'まだ声に出して練習できていない', 'とても心配')),
    ('plus', '明日のプレゼンが楽しみ。でも、うまく伝えられるか不安。',
     '昨日は原稿を読み直せなかったけど、今日は読み直せた。', '仕事', 'medium', 'strong',
     [('明後日のプレゼンが楽しみ。でも、うまく伝えられるか不安。', '原稿をまとめた。', 'weak', 'medium')],
     ('どちらの気持ちも大きく', '原稿をまとめた', '昨日は原稿を読み直せなかった', '今日は読み直せた')),
    ('premium', '明日午前9:15の試合が楽しみ。でも、ルールを間違えないか不安。',
     '昨日は競技規則を確認できなかった。今日は確認できた。', '趣味', 'weak', 'strong',
     [('明後日の9時15分の試合が楽しみ。でも、ルールを間違えないか不安。', '試合の流れを調べた。', 'strong', 'strong')],
     ('以前「試合の流れを調べた」と書かれたときと同じくらい', '楽しみな気持ちは前よりも小さく',
      '昨日は競技規則を確認できなかった', '今日は確認できた')),
])
def test_changed_details_on_save_and_reread(natural_questions, qdb, monkeypatch, tier, memo,
                                            action, category, joy, worry, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, worry, '2026-12-15T02:00:00Z')
    for i, (old_memo, old_action, earlier_joy, earlier_worry) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, old_action, category, earlier_joy, earlier_worry, f'2026-12-14T0{i}:00:00Z')
    calls = []
    owner = _replay(monkeypatch, _DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == len(past) + 1
    text = dto['current_observation']['text']
    assert all(s in text for s in (*expected, 'Emlis')), text
    assert not any(s in text for s in ('変更が嬉し', '台本', '課題曲', '自信', '和らぎ', '時間が増えた'))
    original = run(owner.store.read(user, input_id=key))['original']
    assert (original['memo'], original['memo_action']) == (memo, action)


def _record(change='14時から16時に変わった', action='原稿を読んだ。'):
    return dict(memo=f'明日の発表が{change}。楽しみだけど、うまく話せるか心配。', memo_action=action,
                category=['仕事'], created_at='2026-12-15T02:00:00Z', emotions=['喜び', '不安'],
                emotion_details=_details('strong', 'medium'))


@pytest.mark.parametrize('change', [
    '14時から16時まで', '14時から16時に変わったら', '14時から16時に変更になるかもしれない',
    '14時から16時に変わったと母が言った', '14時から16時に変わったわけではない',
    '14時から午後2時に変更になった', '14時から25時に変わった', '午後12時から15時に変わった',
    '9:60から11:00に変わった', '午後から16時に変更になった', '14時から明後日の16時に変わった',
])
def test_no_schedule_rewrite_for_uncertain_times(change):
    assert receive_action_context(_record(change), _DRAFT, []) is None


@pytest.mark.parametrize('action', [
    '昨日は原稿を読めなかった。今日は母が読んだ。', '昨日は原稿を読めなかった。今日は台本を読んだ。',
    '昨日は原稿を読めなかった。今日は確認した。', '昨日は原稿を読めなかった。今日は読めたかもしれない。',
    '昨日は原稿を読めなかった。今日は読めたと聞いた。', '昨日は原稿を読めなかった。今日は読むつもり。',
    '昨日は原稿を読めなかった。今日は読めた。と書いたが勘違いだった。',
    '昨日は原稿を読み直せなかったけど、今日は姉が読み直した。', '原稿を読んだ。でも、まだ弟は声に出して練習できていない。',
    '昨日は課題曲を練習できなかった。今日は練習できた。',
])
def test_no_transfers_to_another_person_material_or_intent(action):
    assert receive_action_context(_record(action=action), _DRAFT, []) is None


@pytest.mark.parametrize('clock', ['14時', '午後２時', '１４：００', '14時00分'])
def test_only_explicit_original_slot_supports_comparison(clock):
    today = _record()
    old = dict(today, memo=f'明後日の{clock}の発表が楽しみだけど、うまく話せるか心配。',
               memo_action='スライドを見直した。', created_at='2026-12-14T05:00:00Z')
    other = dict(old, memo=old['memo'].replace(clock, '16時'), memo_action='台本を読んだ。')
    selected = receive_action_context(today, _DRAFT, [dict(original=old), dict(original=other)])
    assert 'スライド' in selected and '台本' not in selected
    alone = receive_action_context(today, _DRAFT, [dict(original=other)])
    assert '台本' not in alone and '以前' not in alone
    for field in ('interpretation_corrections', 'answers', 'user_frame_feedback'):
        assert receive_action_context(today, _DRAFT, [dict(original=old, **{field: [{}]})]) is None
