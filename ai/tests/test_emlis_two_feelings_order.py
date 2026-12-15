"""A change in clause order must not become evidence of a cause, result or different day."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _set_context, _details
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,previous,draft,expected', [
    ('free', '明日の発表でうまく話せるか不安。でも、発表は楽しみ。', '発表の原稿を読み返した。', '仕事',
     'strong', 'weak', None, '原稿を読み返したのは、前向きに準備している証拠ですね。',
     ('明日の発表がとても楽しみ', 'うまく話せるか、少し不安', '原稿を読み返した')),
    ('plus', '質問にうまく答えられるか不安だけど、明日の面接が楽しみ。', '面接の受け答えを練習した。', '仕事',
     'strong', 'weak', ('明後日の面接が楽しみ。でも、質問にうまく答えられるか不安。', '面接の受け答えを練習した。'),
     '練習のおかげで不安を乗り越えたのですね。',
     ('質問にうまく答えられるか、少し不安', '今回も面接の受け答えを練習した', '楽しみな気持ちは大きく、不安は小さく')),
    ('premium', '明日の演奏会が楽しみだけど、途中で間違えないか不安。', '楽譜を見直した。', '趣味',
     'weak', 'strong', ('途中で間違えないか不安だけど、明後日の演奏会が楽しみ。', '課題曲を練習した。'),
     '不安は少し強まったようですが、努力が自信につながります。',
     ('途中で間違えないか、とても不安', '前は「課題曲を練習した」、今回は「楽譜を見直した」',
      '楽しみな気持ちは小さく、不安は大きく')),
    ('free', '妹の就職が決まってうれしかった。でも、来週の自分の面接は不安。', '妹から「就職が決まったよ」と連絡が来た。',
     '人間関係', 'strong', 'weak', None, '妹さんにとても喜んでいただけたのですね。',
     ('妹さんから「就職が決まったよ」', 'とても嬉しかった', '来週はご自身の面接', '少し不安')),
])
def test_reopen_named_feelings_in_both_orders(tier, memo, action, category, joy, worry, previous, draft, expected,
                                               natural_questions, qdb, monkeypatch):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, worry, '2026-12-15T02:00:00Z')
    if previous:
        old = insert_past(qdb, user, previous[0])
        _set_context(qdb, old, previous[1], category, worry, joy, '2026-12-14T02:00:00Z')
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    result = run(owner.start(user, key))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, key)) == result
    text = result['current_observation']['text']
    assert all(part in text for part in (*expected, 'Emlis')), text
    assert not any(part in text for part in ('証拠', '前向き', 'おかげ', '乗り越え', '自信', 'いただけた', '明後日'))
    assert len(calls) == 1 and len(calls[0]['records']) == (2 if previous else 1)


@pytest.mark.parametrize('memo', [
    '明日の説明会でうまく話せるか不安。でも、発表は楽しみ。',
    '先輩がうまく話せるか不安だけど、発表は楽しみ。', '明日の発表でうまく話せるか不安。でも、明後日の発表は楽しみ。',
    '説明会でうまく話せるか不安だけど、発表は楽しみ。', '間に合うか不安。でも、発表は楽しみじゃない。',
    '間に合うか不安だった。でも、発表は楽しみ。', '間に合うか少し不安だけど、発表は楽しみ。',
])
def test_do_not_merge_distinct_or_qualified_clauses(memo):
    current = dict(memo=memo, memo_action='発表の原稿を読み返した。', emotions=['喜び', '不安'],
                   emotion_details=_details('weak', 'strong'))
    assert receive_action_context(current, '不安だったのですね。', []) is None


def test_a_quote_with_a_date_does_not_date_the_concern(natural_questions, qdb, monkeypatch):
    user, key, _, _ = natural_questions(tier='free', memo='このまま任せてもらえるのか心配。')
    action = '上司から「明日話そう」と言われた。'
    qdb.query('update public.emotions set memo_action=$2, emotion_details=$3 where id=$1',
              [key, action, json.dumps([dict(type='不安', strength='strong')])])
    owner = _replay(monkeypatch, '上司に言われたその瞬間、不安が湧いてきたのですね。', [])
    result = run(owner.start(user, key))
    text = result['current_observation']['text']
    assert '上司から「明日話そう」' in text and 'このまま任せてもらえるのか、とても心配' in text
    assert '瞬間' not in text and 'きっかけ' not in text and run(owner.get(user, key)) == result
    source = run(owner.store.read(user, input_id=key))['original']
    for edit in [dict(memo='部下が任せてもらえるか心配。'), dict(memo_action='上司に「明日話そう」と言った。'),
                 dict(memo_action='上司から「任せられない」と言われた。'), dict(emotions=['悲しみ'])]:
        assert receive_action_context(dict(source, **edit), 'その瞬間に心配になったのですね。', []) is None
