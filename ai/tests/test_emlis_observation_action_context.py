"""Verify the recipient, degree and each record's own action on save and reread."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions as natural_questions, qdb as qdb
from test_emlis_natural_reply_application import _synthetic_provider_consent, insert_past
from test_emlis_q2_application import run


def _start_with_history(owner, user, parent, monkeypatch):
    # natural_questions binds the first account. Each comparison below
    # creates a new owner whose EIUS context requires its own receipt.
    with monkeypatch.context() as scoped, _synthetic_provider_consent(user, scoped):
        return run(owner.start(user, parent))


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
        result = _start_with_history(owner, user, parent, monkeypatch)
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


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_whose_interpretation_was_it_and_when_is_the_appointment(tier, natural_questions, qdb, monkeypatch):
    # First a received message where the writer, not the sender, explains
    # how they took it. Even a strong feeling cannot prove an intention.
    memo = '母が気にかけてくれている気がして、嬉しかった。'
    action = '母から「無理しないでね」と連絡が来た。'
    user, parent = _input(natural_questions, qdb, tier, memo, action, ['人間関係'], '喜び', 'strong')
    calls = []
    owner = _replay(monkeypatch,
        'お母さんはあなたを心から心配して、無理をしてほしくなかったのですね。少し嬉しかったのですね。', calls)
    dto = run(owner.start(user, parent))
    text = dto['current_observation']['text']
    assert 'お母さんから「無理しないでね」と連絡' in text and '気にかけてくれているように感じた' in text
    assert 'とても嬉しかった' in text and '心配して' not in text and 'Emlis' in text
    assert len(calls) == 1 and run(owner.get(user, parent)) == dto

    for memo, action, level, previous, act, strength, draft, grounded, contrast in [
        ('明日の発表でうまく話せるか不安。', '発表の資料を読み返した。', 'weak',
         '明後日の発表でうまく話せるか不安。', '発表の資料を同僚に見せた。', 'strong',
         '明日と明後日に発表があり、とても不安なのですね。資料を同僚に見せたことで、少し自信がついたのですね。',
         ('明日の発表', '少し不安', '読み返した', '伝えたいことを話せるよう'),
         ('以前はとても不安で、今回は少し不安', '前は同僚に見せて、今回は読み返した')),
        ('面接でうまく答えられるか不安。', '面接の受け答えを練習した。', 'strong',
         '面接でうまく答えられるか不安。', '面接の受け答えを練習した。', 'weak',
         '昨日から面接の受け答えを練習し続けたことで、少しずつ自信がついたのですね。',
         ('面接でうまく答えられるか', 'とても不安', '練習した', 'ご自身の言葉で答えられるよう'),
         ('以前は少し不安で、今回はとても不安', '今回も面接の受け答えを練習した')),
    ]:
        user, parent = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', level)
        old = insert_past(qdb, user, previous)
        # Use the previous local date, including when a test runs just after midnight.
        assert 'code' not in qdb.query(
            "update public.emotions set created_at=(select created_at from public.emotions where id=$4) - interval '1 day', "
            "memo_action=$2,emotions=array['不安'],emotion_details=$3 where id=$1",
            [old, act, json.dumps([dict(type='不安', strength=strength)]), parent])
        calls = []
        owner = _replay(monkeypatch, draft, calls)
        dto = _start_with_history(owner, user, parent, monkeypatch)
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
        text = dto['current_observation']['text']
        assert all(part in text for part in grounded) and 'Emlis' in text, text
        assert not any(part in text for part in ('明後日', '自信', '練習し続けた')), text
        if tier == 'free':
            assert not any(part in text for part in ('以前', '前は', '同僚', '今回も')), text
        else:
            assert all(part in text for part in contrast), text
        assert run(owner.get(user, parent)) == dto and len(calls) == 1
        assert run(owner.store.read(user, input_id=parent))['original']['memo_action'] == action


@pytest.mark.parametrize('past_time, day, comparable', [
    ('2026-02-28T14:59:59Z', '明後日', True),   # one second apart, but different days in Japan
    ('2026-02-28T14:59:59Z', '明日', False),   # matching words, different dates
    ('2026-02-28T15:00:00Z', '明日', True),
    ('2026-02-28T15:00:00Z', '明後日', False),
    ('2026-02-27T14:59:59Z', '明後日', False),
    ('invalid', '明後日', False),
])
@pytest.mark.parametrize('event', ['説明', '会議', '報告'])
def test_compare_relative_dates_in_the_writers_calendar(past_time, day, comparable, event):
    current = dict(memo=f'明日の{event}でうまく話せるか心配。', memo_action='資料を読み返した。',
                   category=['仕事'], emotions=['不安'], emotion_details=[dict(type='不安', strength='weak')],
                   created_at='2026-02-28T15:00:01Z')
    prior = dict(current, memo=f'{day}の{event}でうまく話せるか心配。', memo_action='資料を見直した。',
                 created_at=past_time)
    draft = '資料を見直したので安心したのですね。'
    result = receive_action_context(current, draft, [dict(original=prior)])
    assert bool(result and '前は見直して、今回は読み返した' in result) == comparable
    for other in ('明後日の発表でうまく話せるか心配。', f'{event}でうまく話せるか心配。',
                  f'もし明日の{event}でうまく話せるか心配。'):
        assert receive_action_context(current, draft, [dict(original=dict(prior, memo=other))]) is None


def test_message_preserves_qualification_and_does_not_convert_guess_to_reported_fact():
    memo = '友人が私のことを覚えてくれていたような気がして、嬉しかった。'
    current = dict(memo=memo, memo_action='友人から「久しぶり」とメッセージが届いた。',
                   category=['人間関係'], emotions=['喜び'], emotion_details=[dict(type='喜び', strength='weak')])
    draft = 'お友達はきっとあなたに会いたいのですね。とても嬉しかったのですね。'
    corrected = receive_action_context(current, draft, [])
    assert 'ご友人' in corrected and '覚えてくれていたように感じた' in corrected and '少し嬉しかった' in corrected
    assert '会いたい' not in corrected and 'きっと' not in corrected
    assert receive_action_context(current, corrected, []) is None
    for different in (dict(current, memo=memo.replace('嬉しかった', '嬉しくなかった')),
                      dict(current, memo=memo.replace('友人', '妹')),
                      dict(current, memo=memo.replace('私', '姉')),
                      dict(current, memo_action='私から友人に「久しぶり」と返信した。'),
                      dict(current, memo_action='友人から「久しぶり」とメッセージが届いたら。')):
        assert receive_action_context(different, draft, []) is None


@pytest.mark.parametrize('addition', [
    '同僚と不安を共有したのですね。', '一人で資料を読み返したのですね。',
    '内省的な準備をしたのですね。', '頼もしく感じます。',
])
def test_accurate_comparison_does_not_validate_an_extra_judgment(addition):
    current = dict(memo='明日の発表でうまく話せるか不安。', memo_action='資料を読み返した。',
                   category=['仕事'], emotions=['不安'], emotion_details=[dict(type='不安', strength='weak')],
                   created_at='2026-12-15T02:00:00Z')
    earlier = dict(current, memo='明後日の発表でうまく話せるか不安。', memo_action='資料を同僚に見せた。',
                   emotion_details=[dict(type='不安', strength='strong')], created_at='2026-12-14T02:00:00Z')
    draft = ('明日の発表でうまく話せるか、以前はとても不安で、今回は少し不安なのですね。'
             '以前は資料を同僚に見せたのですね。今回は資料を読み返したと伺いました。')
    records = [dict(original=earlier)]
    assert receive_action_context(current, draft, records) is None
    repaired = receive_action_context(current, draft + addition, records)
    assert repaired and addition not in repaired and '前は同僚に見せて、今回は読み返した' in repaired
