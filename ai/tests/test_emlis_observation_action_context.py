"""Verify the recipient, degree and each record's own action on save and reread."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_impression_is_distinct_from_the_senders_intent(tier, natural_questions, qdb, monkeypatch):
    for memo, action, categories, mood, level, draft, expected in [
        ('先輩の返事が冷たく感じた。', '先輩から「了解」と返事が来た。', ['仕事'], '悲しみ', 'strong',
         '先輩があなたに冷たいのですね。怒っているからこそ短い返事をしたのですね。',
         ('お仕事', '先輩からの「了解」という返事が', 'ご自身には冷たく感じられた', 'とても悲しかった')),
        ('友達の返事がそっけなく感じた。', '友達から「うん」と返信が来た。', ['人間関係'], '悲しみ', 'weak',
         '友達に冷たくされて、とても悲しかったですね。',
         ('お友達からの「うん」という返信が', 'ご自身にはそっけなく感じられた', '少し悲しかった')),
        ('姉の言葉が温かく感じた。', '姉から「おかえり」と返信があった。', ['生活', '人間関係'], '喜び', 'medium',
         'お姉さんはあなたを大切に思っているので、とても嬉しいですよね。',
         ('お姉さんからの「おかえり」', 'ご自身には温かく感じられた', '嬉しかった')),
    ]:
        user, parent = _input(natural_questions, qdb, tier, memo, action, categories, mood, level)
        calls = []
        owner = _replay(monkeypatch, draft, calls)
        result = run(owner.start(user, parent))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        assert all(part in text for part in expected), text
        assert all(part not in text for part in ('怒って', '冷たくされ', '大切に思って'))
        if categories != ['仕事']:
            assert 'お仕事' not in text and 'とても' not in text
        assert run(owner.get(user, parent)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=parent))['original']
        assert original['memo'] == memo and original['memo_action'] == action


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_same_topic_does_not_make_a_practice_session_a_result(tier, natural_questions, qdb, monkeypatch):
    for memo, previous, then, action, strength, draft, common, paid in [
        ('人前でうまく話せるか心配。', '発表の原稿を同僚に見せた。', 'strong', '発表の原稿を声に出して読んだ。', 'weak',
         '前の記録では少し心配でしたが、原稿を同僚に見せたので今回はとても緊張しているんですね。',
         ('人前でうまく話せるか', '少し心配', '発表の原稿', '声に出して読んだ'),
         ('以前はとても心配で、今回は少し心配', '前は同僚に見せて、今回は声に出して読んだ')),
        ('面接でうまく話せるか心配。', '受け答えを練習した。', 'strong', '受け答えを練習した。', 'strong',
         '今回も練習を重ねたことで、前より自信がついて不安が和らいできたんですね。',
         ('面接でうまく話せるか', 'とても心配', '受け答えを練習した'),
         ('前のときと同じようにとても心配', '今回も受け答えを練習した')),
        ('発表で緊張しないか心配。', '原稿を読み直した。', 'weak', '原稿を読み直した。', 'medium',
         '原稿を読み直して、不安を乗り越えたのですね。',
         ('発表で緊張しないか', '原稿を読み直した'), ('以前よりも今回は心配が強い', '今回も原稿を読み直した')),
        ('時間内に発表できるか不安。', '内容を声に出して読んだ。', 'weak', '内容をまとめた。', 'strong',
         '時間内に発表できるか、以前はとても不安で今は少し不安なのですね。',
         ('時間内に発表できるか', 'とても不安', 'まとめた'),
         ('以前は少し不安で、今回はとても不安', '前は声に出して読んで、今回はまとめた')),
    ]:
        user, parent = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', strength)
        old = insert_past(qdb, user, memo)
        assert 'code' not in qdb.query(
            "update public.emotions set memo_action=$2,emotions=array['不安'],emotion_details=$3 where id=$1",
            [old, previous, json.dumps([dict(type='不安', strength=then)])])
        calls = []
        owner = _replay(monkeypatch, draft, calls)
        result = run(owner.start(user, parent))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        assert all(part in text for part in common), text
        if 'うまく話せるか' in memo:
            assert '伝えたいことを話せるよう、Emlisも願っています。' in text
        assert all(part not in text for part in ('自信', '和らい', '乗り越え', '見せたので')), text
        if tier == 'free' or then == strength:
            assert '前より' not in text
        if tier == 'free':
            assert all(part not in text for part in ('同僚', '以前', '今回も', '前の記録'))
        else:
            assert all(part in text for part in paid), text
        assert len(calls[0]['records']) == (1 if tier == 'free' else 2)
        assert run(owner.get(user, parent)) == result and len(calls) == 1


def test_only_direct_records_and_same_prior_topic_are_comparable():
    record = dict(memo='発表できるか不安。', memo_action='原稿を読み直した。', category=['仕事'], emotions=['不安'],
                  emotion_details=[dict(type='不安', strength='weak')], created_at='2026-11-17T11:00:00Z')
    past = dict(record, created_at='2026-11-15T11:00:00Z')
    draft = '練習を重ねて自信がついたのですね。'
    for other in [record, dict(past, memo='説明できるか不安。'), dict(past, memo_action='手紙を読み直した。'),
                  dict(past, category=['趣味']), dict(past, created_at='2026-11-19T11:00:00Z')]:
        assert receive_action_context(record, draft, [dict(original=other)]) is None
    for prior in [dict(original=past, answers=[{}]), dict(original=past, interpretation_corrections=[{}])]:
        assert receive_action_context(record, draft, [prior]) is None
    for action in ('原稿を読み直したい。', '母が原稿を読み直した。', '原稿を読み直さなかった。', '原稿を読み直したら。'):
        assert receive_action_context(dict(record, memo_action=action), draft, []) is None
    faithful = '発表できるか少し不安なのですね。原稿を読み直したと聞かせてくださいました。'
    assert receive_action_context(record, faithful, []) is None
    repeated = '発表できるか、前回も今回も少し不安で、原稿を読み直したのですね。'
    assert receive_action_context(record, repeated, [dict(original=past)]) is None
    for claim in ('誰かに相談して心の支えを得ていたことが分かります。', 'その積み重ねがきっと力になっているはずです。'):
        repaired = receive_action_context(record, repeated + claim, [dict(original=past)])
        assert claim not in repaired and '今回も原稿を読み直した' in repaired
    impression = dict(memo='先輩の返事が冷たく感じた。', memo_action='先輩から「了解」と返事が来た。',
                      emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='weak')])
    faithful = '先輩からの「了解」という返事を冷たく感じ、少し悲しかったのですね。'
    assert receive_action_context(impression, faithful, []) is None
    for action in ('姉から「了解」と返事が来た。', '先輩から「了解」と返事が来たら。', '私から「了解」と返事した。'):
        assert receive_action_context(dict(impression, memo_action=action), draft, []) is None


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_an_answer_about_me_is_not_the_other_persons_motive(tier, natural_questions, qdb, monkeypatch):
    from test_emlis_q2_application import answer

    for draft in ('今は少し怖いのですね。誘ってくれた人はきっと、あなたを元気づけたいと思っていたのでしょう。',
                  '相手がわざと冷たい誘い方をして、今は少し怖いんですね。',
                  '誘われたときは悲しかったのですね。今は少し怖いのですね。'):
        user, parent, _, _ = natural_questions(tier=tier, memo='朗読会に誘われたのに、悲しかった。')
        calls = []
        owner = _replay(monkeypatch, draft, calls)
        opened = run(owner.start(user, parent))
        assert opened['pending_question'] and not calls
        result = run(answer(owner, user, opened, '今は少し怖いです。'))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        assert '今は少し怖い' in text and '悲しかった' in text
        assert '元気づけ' not in text and 'わざと' not in text
        if '悲しかった' in draft:
            assert text == draft
        assert run(owner.get(user, parent)) == result and len(calls) == 1
