"""Keep the event, speaker and separately selected feelings on save and reread."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


def _details(joy, worry):
    return [dict(type='不安', strength=worry), dict(type='喜び', strength=joy)]


def _set_context(db, record_id, action, category, joy, worry, day):
    assert 'code' not in db.query(
        "update public.emotions set memo_action=$2,category=$3,emotions=array['不安','喜び'],"
        "emotion_details=$4,created_at=$5 where id=$1",
        [record_id, action, [category], json.dumps(_details(joy, worry)), day])


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,past,draft,expected', [
    ('free', '弟が合格して嬉しい。でも、明日の自分の試験が不安。', '弟から「合格した」と連絡が来た。',
     '人間関係', 'strong', 'weak', None,
     'ご自身が合格して少し嬉しいのですね。弟さんは明日の試験がとても不安なのですね。',
     ('弟さんから「合格した」と連絡', 'とても嬉しい', '明日はご自身の試験', '少し不安')),
    ('plus', '明日の発表が楽しみ。でも、人前でうまく話せるか不安。', '発表の原稿を読み返した。',
     '仕事', 'strong', 'weak',
     ('明後日の発表が楽しみ。でも、人前でうまく話せるか不安。', '発表の原稿を見直した。', 'weak', 'strong'),
     '明日と明後日は発表があるのですね。原稿を読み返して不安が消え、前向きになったのですね。',
     ('明日の発表がとても楽しみ', '人前でうまく話せるか、少し不安',
      '楽しみな気持ちは大きく、不安は小さく', '前は見直して、今回は読み返した')),
    ('premium', '面接を受けるのが楽しみ。でも、質問にうまく答えられるか不安。', '面接の受け答えを練習した。',
     '仕事', 'weak', 'strong',
     ('面接を受けるのが楽しみ。でも、質問にうまく答えられるか不安。', '面接の受け答えを練習した。', 'weak', 'weak'),
     '面接に向けて毎日練習を続けたことで、不安が和らぎ、楽しみが強くなったのですね。',
     ('面接を受けるのが少し楽しみ', '質問にうまく答えられるか、とても不安',
      '楽しみな気持ちは前と同じくらいで、不安は前よりも大きく', '今回も面接の受け答えを練習した')),
])
def test_read_back_distinct_feelings(tier, memo, action, category, joy, worry, past, draft, expected,
                                     natural_questions, qdb, monkeypatch):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, parent, action, category, joy, worry, '2026-12-15T02:00:00Z')
    if past:
        old = insert_past(qdb, user, past[0])
        _set_context(qdb, old, past[1], category, *past[2:], '2026-12-14T02:00:00Z')
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED'
    text = result['current_observation']['text']
    assert all(part in text for part in expected), text
    assert not any(part in text for part in ('毎日', '前向き', '明後日', 'ご自身が合格', '不安が消え')), text
    assert len(calls[0]['records']) == (2 if past else 1)
    assert run(owner.get(user, parent)) == result and len(calls) == 1
    original = run(owner.store.read(user, input_id=parent))['original']
    assert (original['memo'], original['memo_action']) == (memo, action)


def test_require_direct_report_and_matching_feeling_details():
    record = dict(memo='姉が入賞してうれしいけど、来週の私の大会は心配。', memo_action='姉から「入賞したよ」とメールが来た。',
                  emotions=['不安', '喜び'], emotion_details=_details('medium', 'strong'))
    draft = '入賞できて、とても嬉しかったのですね。'
    text = receive_action_context(record, draft, [])
    assert 'お姉さんから「入賞したよ」とメール' in text and '来週はご自身の大会があって、とても心配' in text
    for other in [dict(record, memo_action='母から「入賞したよ」とメールが来た。'),
                  dict(record, memo_action='姉から「入賞しなかった」とメールが来た。'),
                  dict(record, emotion_details=[dict(type='不安', strength='weak')]),
                  dict(record, memo=record['memo'].replace('私の', '姉の'))]:
        assert receive_action_context(other, draft, []) is None


def test_only_compare_preparations_about_the_same_event_and_day():
    record = dict(memo='明日の演奏会に出るのが楽しみだけど、時間内に演奏できるか心配。', memo_action='課題曲を練習した。',
                  category=['趣味'], emotions=['喜び', '不安'], emotion_details=_details('weak', 'medium'),
                  created_at='2026-12-14T15:20:00Z')
    prior = dict(record, created_at='2026-12-14T14:20:00Z')
    draft = '毎日練習を続けて自信がついたのですね。'
    assert receive_action_context(record, draft, [dict(original=prior)]) is None
    same_day = dict(prior, memo=prior['memo'].replace('明日', '明後日'))
    text = receive_action_context(record, draft, [dict(original=same_day)])
    assert '明日の演奏会に出るのが少し楽しみ' in text and '今回も課題曲を練習した' in text
    assert '自信' not in text and '毎日' not in text
    assert receive_action_context(record, draft, [dict(original=same_day, answers=[{}])]) is None
    for other in [dict(record, memo_action='母が課題曲を練習した。'), dict(record, memo_action='課題曲を練習したい。'),
                  dict(record, memo=record['memo'].replace('心配', 'とても心配'))]:
        assert receive_action_context(other, draft, []) is None
