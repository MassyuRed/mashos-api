"""Thinking, having difficulty deciding, and making a choice are distinct."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


CASES = [
    ('次の休みは家で休むか散歩に行くか、まだ決めかねている。', '天気予報を確認した。', '生活', '不安', 'medium',
     '家で休むか、散歩に行くか', 'まだ決めかねてい', '不安',
     ('暑さが気になります。', '外の空気を吸いたいです。', '体調を優先したいです。'),
     ('暑さ', '外の空気を吸いたい', '体調を優先したい')),
    ('お昼はお弁当か外食か考え中です。', 'メニューを見た。', '生活', '平穏', 'weak',
     'お弁当か、外食か', '考えてい', '少し穏やか',
     ('栄養バランスが気になります。', '温かいものを食べたいです。', '食事の時間です。'),
     ('栄養バランス', '温かいものを食べたい', '食事の時間')),
    ('駅まで徒歩か電車か考えています。', '電車の運賃を調べた。', '生活', '不安', 'weak',
     '駅まで徒歩か、電車か', '考えてい', '少し不安',
     ('交通費です。', '少し歩きたいです。', '時間に間に合うことです。'),
     ('交通費', '少し歩きたい', '時間に間に合うこと')),
    ('帰りはタクシーに乗るか歩くか決めかねています。', '地図を見た。', '生活', '不安', 'strong',
     'タクシーに乗るか、歩くか', '決めかねてい', 'とても不安',
     ('疲れが気になります。', '早く帰りたいです。', '無理をしないことです。'),
     ('疲れ', '早く帰りたい', '無理をしないこと')),
    ('コートを買うかどうか、まだ考え中。', 'サイズを確認した。', '生活', '喜び', 'medium',
     'コートを買うかどうか', 'まだ考えてい', 'うれしい',
     ('サイズが気になります。', '長く着たいです。', '着心地です。'),
     ('サイズが気に', '長く着たい', '着心地')),
    ('今すぐ返事をするか明日にするか、決められない。', 'メッセージを読み返した。', '人間関係', '不安', 'medium',
     '今すぐ返事をするか、明日にするか', '決められない', '不安',
     ('伝え方です。', '丁寧に返事をしたいです。', '正確さです。'),
     ('伝え方', '丁寧に返事をしたい', '正確さ')),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,emotion,degree,choice,state,feeling,replies,facts', CASES)
def test_status_survives_answers_and_reload(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                            category, emotion, degree, choice, state, feeling, replies, facts):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
    calls = []
    owner = _replay(monkeypatch, 'もう決めたから安心したのですね。', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(replies[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        question = dto['pending_question']['text']
        assert question.count('？') == 1 and (choice, facts[0], facts[1])[i] in question
        if i == 0:
            assert state in question and '気になって' in question
        if i == 2:
            assert '何を大切にしたいですか' in question
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    text = dto['current_observation']['text']
    assert all(fragment in text for fragment in (choice, action[:-1], feeling, *facts[:limit]))
    assert state in text and text.count('と伺いました') <= 1
    assert not any(fragment in text for fragment in facts[limit:])
    assert not any(word in text for word in ('決めた', '安心した', '決められないいて', '迷って', '悩んで', '？'))
    assert [row['text'] for row in dto['timeline'] if row['kind'] == 'ANSWER'] == list(replies[:limit])


@pytest.mark.parametrize('memo,action', [
    ('妹がコートを買うか考え中です。', ''),
    ('コートを買うか考え中だった。', 'サイズを確認した。'),
    ('夕ご飯は自炊か外食か、母が考え中。', ''),
    ('お昼ご飯は自炊か外食か考え中。今は答えたくないです。', ''),
    ('コートを買うかどうかは考えていない。', ''),
    ('コートを買うかどうか考えています。', 'サイズが心配です。'),
    ('コートを買うか考え中。', 'もう買った。'),
    ('お昼は自炊か外食か考え中。', '夕食のメニューを見た。'),
    ('お昼は自炊か外食か考え中。', '食費を抑えたいからです。'),
    ('もし駅まで徒歩か電車か決められないなら相談する。', ''),
    ('駅まで徒歩か電車か決められません。', 'バスの時間を見た。'),
    ('家で休むか外に出るかまだ決めていない。', '先ほど出かけることにした。'),
    ('今返信するか明日にするか決めかねていた。', '返信した。'),
    ('駅まで徒歩か電車か考え中。地図を見た。', '地図を見た。'),
    ('地図を見た。駅まで徒歩か電車か考え中。', '駅まで徒歩か電車か考え中。'),
    ('駅まで徒歩か電車か考え中。昼は自炊か外食か決めかねている。', ''),
    ('駅まで徒歩か電車か考え中。バスの運賃を調べた。', ''),
    ('駅まで徒歩か電車か考え中。地図を見た。徒歩に決めた。', ''),
    ('地図を見た。私はもう電車に乗った。', ''),
    ('家族が地図を見た。駅まで徒歩か電車か考え中。', ''),
])
def test_later_decisions_known_concerns_and_other_voices_are_not_open_questions(memo, action):
    assert not questions.pending_experience(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=['生活'])[2]


@pytest.mark.parametrize('memo,phrase', [
    ('新しい靴を買うかどうかはまだ決めていません。', '新しい靴を買うかどうか、まだ決めていない'),
    ('夕ご飯は自炊か外食か考え中だ。', '夕ご飯は自炊か、外食かを考えている'),
    ('お昼ご飯は外食かお弁当か決めかねてます。', 'お昼ご飯は外食か、お弁当か、決めかねている'),
    ('帰りは歩くかタクシーに乗るかを考えてる。', '帰りは歩くか、タクシーに乗るかを考えている'),
    ('昼は自炊か外食か、まだ決めてないです。', '昼は自炊か、外食か、まだ決めていない'),
])
def test_everyday_phrasing_keeps_negation_and_option_order(memo, phrase):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, tier=tier, categories=['生活'])
        assert question and question.prompt_private.startswith(phrase)
        bind(thread, plan, question)


@pytest.mark.parametrize('choice,preparation', [
    ('駅まで徒歩か電車か考え中。', '地図を見た。'),
    ('お昼ご飯は外食かお弁当か決めかねてます。', 'メニューを見ました。'),
    ('新しい靴を買うかどうかはまだ決めていません。', '口コミを読みました。'),
])
@pytest.mark.parametrize('first', [False, True])
def test_same_field_preparation_is_evidence_but_never_the_target(choice, preparation, first):
    memo = preparation + choice if first else choice + preparation
    scene = questions.pending_experience(memo, '')
    assert scene == questions.pending_experience(choice, preparation)
    assert scene.daily_preparation == preparation[:-1]
    thread, plan, question = choose(memo, tier='Q3_PREMIUM', categories=['生活'])
    bind(thread, plan, question)
    resolver = thread.resolver()
    target, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
    assert resolver.resolve(target.source_span_ids[0]).raw_text == choice[:-1]
    assert len(question.decision.supporting_evidence_refs) == 2


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('first', [False, True])
def test_two_sentences_keep_their_meaning_after_reload(natural_questions, qdb, monkeypatch, tier, limit, first):
    memo, action, category, emotion, degree, choice, _, _, replies, facts = CASES[2]
    user, key = _input(natural_questions, qdb, tier, action + memo if first else memo + action, '',
                       [category], emotion, degree)
    owner = _replay(monkeypatch, '電車に決めたのですね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(replies[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key))
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert all(term in text for term in (action[:-1], choice, '考えてい', *facts[:limit]))
    assert '決めた' not in text and '？' not in text


@pytest.mark.parametrize('position', [0, 1, 2])
@pytest.mark.parametrize('ending', ['skip', '今は答えたくありません。', 'まだわかりません。', '特にありません。'])
def test_do_not_press_for_a_missing_answer(natural_questions, qdb, monkeypatch, position, ending):
    memo, action, category, emotion, degree, choice, _, _, replies, facts = CASES[2]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], emotion, degree)
    owner = _replay(monkeypatch, '電車に決めたのですね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(replies[:position]):
        dto = _continue(owner, user, run(answer(owner, user, dto, words, f'answer-{i}')))
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    else:
        dto = run(answer(owner, user, dto, ending, 'last'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == position + 1 and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert choice in text and '決めた' not in text and '？' not in text
    assert text.count('と伺いました') <= 1
    if position == 2 and ending == '特にありません。':
        assert '特に優先したいことはない' in text
    assert all(term in text for term in facts[:position])
    assert not any(term in text for term in facts[position:])


def test_previously_issued_question_for_a_purchase_remains_readable(monkeypatch):
    memo = 'カメラを買うかどうか決められません。'
    with monkeypatch.context() as old:
        old.setattr(questions, '_everyday_choice', lambda *_: None)
        thread, plan, previous = choose(memo)
    assert previous and 'カメラを買う' in previous.prompt_private
    bind(thread, plan, previous)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(previous, prompt_private=previous.prompt_private.replace('カメラ', 'バッグ')))
