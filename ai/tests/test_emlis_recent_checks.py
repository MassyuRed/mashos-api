"""A check is not a decision. Reopen actual questions across wording changes."""

import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from test_emlis_preparation_voice import (
    consent as consent, natural_questions as natural_questions, qdb as qdb,
    test_limited_check_and_each_answer_survive_reopen as _exercise,
)
from test_emlis_follow_wording import _read, OTHER_CHOICES, PURCHASES


CASES = [
    ('来週の美術館に行くかまだ迷っています。','さっき、開館時間をチェックしました。','趣味','喜び','medium',
     'さっき、開館時間をチェックした','うれしい',('混雑が気になります。','ゆっくり作品を見たいです。','自分のペースです。'),('混雑が気に','ゆっくり作品を見たい','ご自身のペース')),
    ('新しいブーツを買おうか考えてる。','サイズだけでも確認しておきました。','趣味','喜び','weak',
     'サイズだけでも確認しておいた','少しうれしい',('予算が気になります。','通勤で履きたいです。','履き心地です。'),('予算が気に','通勤で履きたい','履き心地')),
    ('今返事をするか明日にするか悩んでいます。','ついさっきメールを読み返しました。','人間関係','不安','medium',
     'ついさっきメールを読み返した','不安',('相手の都合が気になります。','丁寧に返事をしたいです。','丁寧さです。'),('相手の都合','丁寧に返事をしたい','丁寧さ')),
    ('帰りは歩くかバスにするか迷っています。','ひとまずバスの時刻表をチェックした。','生活','不安','strong',
     'ひとまずバスの時刻表をチェックした','とても不安',('疲れが気になります。','早く帰りたいです。','体力です。'),('疲れが気に','早く帰りたい','体力')),
    ('先輩に手伝いを頼みたいのに、まだ言い出せない。','先ほど、進み具合を確認しました。','仕事','不安','weak',
     '先ほど、進み具合を確認した','少し不安',('先輩の都合が心配です。','具体的に頼みたいです。','相手の時間です。'),('先輩の都合が心配','具体的に頼みたい','相手の時間')),
    ('レポートを仕上げたいけど、なかなか始められない。','提出期限だけでもチェックしました。','仕事','悲しみ','medium',
     '提出期限だけでもチェックした','悲しい',('書き出しが気になります。','一行だけ書きたいです。','読みやすさです。'),('書き出しが気に','一行だけ書きたい','読みやすさ')),
]


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
def test_completed_check_preserves_the_decision_and_the_answer_limit(
        natural_questions, qdb, monkeypatch, consent, case, tier, count):
    _exercise(natural_questions, qdb, monkeypatch, consent, case, tier, count)


@pytest.mark.parametrize('group', [CASES, OTHER_CHOICES, PURCHASES])
@pytest.mark.parametrize('count', [0, 1, 2, 3])
def test_read_replies_together_without_forcing_one_ending(group, count):
    replies = [_read(item, count) for item in group]
    # Polite endings can recur. Check what is actually said in the
    # follow-up and whether the reply changes after an answer.
    closes = [text.rstrip('。').split('。')[-1] for text in replies]
    assert len(set(closes)) >= 5
    if count:
        for item, text in zip(group, replies, strict=True):
            assert text != _read(item, count - 1)
            assert item[-1][count - 1] in text
    for t in replies:
        assert '中程度の喜び' not in t and '前向きな準備' not in t
        assert '気持ちも' not in t and 'ご自身のご自身' not in t


@pytest.mark.parametrize('case', CASES + OTHER_CHOICES)
def test_previous_question_reopens_only_for_its_own_answer(case):
    memo, action, *_, answers, markers = case
    s = q.pending_experience(memo, action)
    prefix = answers[:2]
    rows = q.weighing_steps(s, prefix)
    first = q._everyday_followup(s, rows)
    last = q._preparation_followup(s, rows, first)
    current = q.schedule_prompt(s, prefix)
    for historical in (first, last, current):
        assert q.schedule_prompt(s, prefix, issued_prompt=historical[1]) == historical
    assert current[1].count('？') == 1 and markers[1] in current[1]
    assert q.schedule_prompt(s, prefix, issued_prompt='だれか別の人が言いましたか？') == current
    assert q.schedule_prompt(s, answers) is None
    if s.daily_choice in ('travel', 'timing', 'ask_help'):
        assert 'たいとき、' not in current[1]


@pytest.mark.parametrize('action', [
    '先輩がさっき開館時間をチェックした。', 'さっき開館時間をチェックしてもらいました。',
    '先ほど、開館時間をチェックしていません。', 'さっき開館時間をチェックしようと思った。',
    '開館時間だけでも確認してほしい。', '開館時間だけでもチェックしたい。',
    'さっき開館時間をチェックしました。やっぱり行きます。', 'さっき冷蔵庫をチェックしました。',
])
def test_never_invent_a_completed_check(action):
    assert not q.pending_experience(CASES[0][0], action)
