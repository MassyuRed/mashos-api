"""A change in preparation is not evidence of a change in feeling."""
from datetime import datetime

import pytest

from cocolon_meaning_experience_engine.observation_action_context import _same_occasion, receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('now,earlier,same', [
    ('明日14:30からの', '明後日の午後2時半の', True),
    ('明日１８：００の', '明後日の午後6時の', True),
    ('明日午後2:15の', '明後日の14時15分の', True),
    ('明日10時の', '明後日１０:００の', True),
    ('明日00:30の', '明後日の0時半の', True),
    ('明日18:00の', '明後日の18時半の', False),
    ('明日の午後の', '明後日の15:00の', False),
    ('明日18:00の', '明日18:00の', False),
    ('明日9:30の', '明後日の午後9時半の', False),
    ('明日9:30の', '明後日の9:31の', False),
    ('明日09:60の', '明後日の9時60分の', False),
    ('明日24:00の', '明後日の24時の', False),
    ('明日午後12:00の', '明後日の午後12時の', False),
])
def test_clock_and_calendar_must_match(now, earlier, same):
    after = datetime.fromisoformat('2026-12-15T15:00:00Z')
    before = datetime.fromisoformat('2026-12-15T14:59:59Z')
    assert _same_occasion(now + '報告会', earlier + '報告会', after, before) is same
    assert not _same_occasion(now + '報告会', earlier + '発表', after, before)


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,past,expected', [
    ('free', '明日14:30からの発表は楽しみだけど、うまく伝えられるか不安。', 'まだスライドを見直せていない。',
     '仕事', 'strong', 'medium', [], ('明日14:30からの発表がとても楽しみ', 'まだスライドを見直せていない', '伝えられるか、不安')),
    ('free', '明日の午前のスピーチが楽しみ。でも、人前でうまく話せるか心配。', '原稿はまだ読み返していません。',
     '仕事', 'medium', 'strong', [], ('明日の午前のスピーチ', 'とても心配', '原稿はまだ読み返していない')),
    ('plus', '明日午前9:15の試合が楽しみ。でも、ルールを間違えないか不安。', 'まだ競技規則を確認していない。',
     '趣味', 'weak', 'strong', [
         ('明後日の9時15分の試合が楽しみ。でも、ルールを間違えないか不安。', '試合の流れを調べた。', 'strong', 'strong')],
     ('試合の流れを調べた', 'と同じくらいで、楽しみな気持ちは前よりも小さく', 'まだ競技規則を確認していない')),
    ('free', '明日の試合が楽しみ。でも、ルールを間違えないか心配。', '今日はルールを確認できませんでした。',
     '趣味', 'weak', 'strong', [], ('明日の試合が少し楽しみ', 'とても心配', '今日はルールを確認できなかった')),
    ('plus', '明日14:30からの報告会が楽しみ。でも、うまく話せるか心配。', '今日は原稿を読み直した。',
     '仕事', 'medium', 'strong', [
         ('明後日の午後2時半の報告会が楽しみ。でも、うまく話せるか心配。', '今日は原稿を読み直せなかった。', 'strong', 'weak'),
         ('明後日の14時の報告会が楽しみ。でも、うまく話せるか心配。', '資料を見直した。', 'weak', 'strong')],
     ('以前「今日は原稿を読み直せなかった」', '楽しみな気持ちは小さく、心配は大きく', '今日は原稿を読み直した')),
    ('premium', '明日１８：００の演奏会が楽しみだけど、演奏中に間違えないか不安。', 'まだ曲順を確認できていない。',
     '趣味', 'strong', 'weak', [
         ('明後日の午後6時の演奏会が楽しみだけど、演奏中に間違えないか不安。', '楽譜を読み返した。', 'medium', 'strong'),
         ('明後日の18時半の演奏会が楽しみ。でも、演奏中に間違えないか不安。', '課題曲を練習した。', 'strong', 'medium')],
     ('以前「楽譜を読み返した」', '楽しみな気持ちは大きく、不安は小さく', 'まだ曲順を確認できていない')),
    ('plus', '明日の午後のプレゼンが楽しみだけど、うまく伝えられるか不安。', '原稿を見直した。',
     '仕事', 'medium', 'medium', [
         ('明後日の15:00のプレゼンが楽しみだけど、うまく伝えられるか不安。', '台本を読んだ。', 'weak', 'strong')],
     ('明日の午後のプレゼン', '原稿を見直した', 'うまく伝えられるか、不安')),
])
def test_saved_observation_does_not_reverse_an_attempt_or_supply_its_effect(
        natural_questions, qdb, monkeypatch, tier, memo, action, category, joy, worry, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, worry, '2026-12-15T02:00:00Z')
    for i, (old_memo, old_action, prior_joy, prior_worry) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, old_action, category, prior_joy, prior_worry, f'2026-12-14T0{i}:00:00Z')
    calls = []
    owner = _replay(monkeypatch, '資料を見直したことで少し安心し、課題曲を練習した積み重ねで自信がつきましたね。', calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == 1 + len(past)
    text = dto['current_observation']['text']
    assert all(word in text for word in (*expected, 'Emlis')), text
    assert not any(word in text for word in ('安心し', '自信', '資料を見直した', '課題曲', '台本', '弱々しい'))
    if not past or '午後のプレゼン' in memo:
        assert 'と比べ' not in text and '以前' not in text
    assert run(owner.store.read(user, input_id=key))['original']['memo_action'] == action


def record(action):
    return dict(memo='明日の発表は楽しみだけど、うまく伝えられるか不安。', memo_action=action,
                category=['仕事'], created_at='2026-12-15T02:00:00Z',
                emotions=['喜び', '不安'], emotion_details=_details('strong', 'medium'))


@pytest.mark.parametrize('action', [
    '母はまだ原稿を読めていない。', '姉がスライドを確認できませんでした。', 'もし台本を読めなかったら。',
    '演奏会の資料を確認できていない。', 'まだ楽譜を見直せていない。', '今日は練習できなかったかも。',
    '今日は姉が台本を見直した。', '友人のスライドを見直せなかった。', '原稿を読めなかったわけではない。',
])
def test_an_incomplete_action_requires_a_matching_subject_and_material(action):
    assert receive_action_context(record(action), '自信がついたのですね。', []) is None


@pytest.mark.parametrize('action,expected', [
    ('今日は原稿をまだ読めていません。', '今日は原稿をまだ読めていない'),
    ('スライドを見直せませんでした。', 'スライドを見直せなかった'),
    ('原稿を読み直せていませんでした。', '原稿を読み直せていなかった'),
    ('昨日は台本を確認できなかった。', '昨日は台本を確認できなかった'),
    ('台本はまだ読んでいません。', '台本はまだ読んでいない'),
    ('まだ原稿を読み直していなかった。', 'まだ原稿を読み直していなかった'),
])
def test_keep_attempt_tense_and_decline_when_there_is_a_prior_correction(action, expected):
    current = record(action)
    draft = '前よりずっと落ち着いたのですね。'
    text = receive_action_context(current, draft, [])
    assert expected in text
    if 'まだ読んで' in expected:
        assert '読めなかった' not in text and '読めていない' not in text
    old = dict(current, memo=current['memo'].replace('明日', '明後日'), created_at='2026-12-14T02:00:00Z')
    for field in ('answers', 'interpretation_corrections', 'user_frame_feedback'):
        assert receive_action_context(current, draft, [dict(original=old, **{field: [{}]})]) is None


@pytest.mark.parametrize('action', ['大会の流れを調べた。', '流れを調べた。', '昨日は先輩が競技規則を確認できなかった。'])
def test_no_generic_or_mismatched_activity_in_a_game(action):
    current = dict(record(action), memo='明日10:00の試合が楽しみ。でも、ルールを間違えないか心配。')
    assert receive_action_context(current, '安心しましたね。', []) is None
