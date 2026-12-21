"""A concern about an invitation or a request does not settle the decision."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.natural_reply import _weighing_response
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


INVITE = '友人からライブに誘われた。'
CHOICE = '行くか行かないか迷ってる。'
REQUEST = '同僚に資料の確認を頼まれた。'
TASK = '引き受けるかどうか、まだ迷っている。'


@pytest.mark.parametrize('memo,action', [
    (INVITE, '参加するか参加しないか迷っています。'),
    ('出席するか出席しないかで迷ってる。', '友人から同窓会に誘われた。'),
    (REQUEST, '引き受けるか引き受けないか、まだ迷ってる。'),
    ('兄から手伝いを頼まれたけど、断るか断らないか悩んでる。', ''),
])
def test_explicit_pair_has_one_bound_target(memo, action):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier)
        assert question and 'かどうか' in question.prompt_private
        assert len(question.decision.supporting_evidence_refs) == 1 + bool(action)
        bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    (INVITE, '妹は行くか行かないか迷ってる。'), (INVITE, '行くか参加しないか迷ってる。'),
    (INVITE, 'お金がないので行くか行かないか迷ってる。'), (INVITE, '行くか行かないか迷っていない。'),
    ('友人からライブに誘われたら、行くか行かないか迷ってる。', ''), (REQUEST, CHOICE),
    ('妹が友人からライブに誘われた。', CHOICE), (INVITE, '引き受けるか引き受けないか迷っている。'),
])
def test_other_actors_conditions_and_mismatched_actions_do_not_open(memo, action):
    assert not questions.pending_experience(memo, action)
    assert not choose(memo, action, tier='Q3_PREMIUM')[2]


@pytest.mark.parametrize('answers', [
    ['姉は休みたい。'], ['仕事が終わるか心配だと兄が言いました。'], ['参加費は心配ではない。'],
    ['参加費。', '母は行きたい。'], ['帰りの時間。', '参加しないと決めた。'],
    ['家で休みたい。', '祖母に会いたい。', '予算ではありません。'],
    ['特にない。'], ['答えたくありません。'], ['まだ分かりません。'],
    ['休みたい。自分の体調を優先したい。'], ['行きたいけど休みたいです。'],
])
def test_no_extra_round_for_other_people_refusals_or_answers_with_a_criterion(answers):
    scene = questions.pending_experience(INVITE, CHOICE)
    assert not questions.weighing_steps(scene, answers)
    assert not questions.schedule_prompt(scene, answers)


def test_elliptical_concern_and_priority_are_not_a_decision():
    scene = questions.pending_experience(INVITE, '行くか迷っています。')
    answers = ['交通費。', '祖母に会いたい。', '予算。']
    assert '交通費' in questions.schedule_prompt(scene, answers[:1])[1]
    assert '大切にしたい' in questions.schedule_prompt(scene, answers[:2])[1]
    assert not questions.schedule_prompt(scene, answers)
    text = _weighing_response(scene, answers, {})
    assert all(s in text for s in ('交通費', 'おばあさんに会いたい', '予算'))
    assert not any(s in text for s in ('祖お母さん', '出かけた', '決めた'))


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,degree,answers,focus,words', [
    (INVITE, '予定が変わって行けるようになったけど、まだ行くか迷ってる。', '趣味', 'strong',
     ('交通費。', '友人に会いたい。', '予算。'),
     ('ライブ', '交通費', '大切にしたい'), ('交通費', 'ご友人に会いたい', '予算')),
    (REQUEST, '予定が空いて引き受けられるようになったけど、引き受けるか迷います。', '仕事', 'medium',
     ('自分の仕事が終わるか心配です。', '同僚の力になりたいです。', '締め切りを守ることです。'),
     ('資料の確認', 'ご自身はどうしたい', '何を大事に'), ('仕事が終わるか心配', '同僚の力になりたい', '締め切りを守ること')),
    ('友達に週末のランチに誘われたけど、行こうか迷ってる。', '', '人間関係', 'weak',
     ('その日は家で休みたい。', '久しぶりに友達に会いたいです。', '自分の体調を優先したいです。'),
     ('ランチ', 'どう過ごすか', '大切にしたい'), ('家で休みたい', '久しぶりにお友達に会いたい', '体調を優先したい')),
    (REQUEST, TASK, '仕事', 'medium',
     ('自分の仕事が終わるか心配です。', '同僚の力になりたいです。', '締め切りを守ることです。'),
     ('資料の確認', 'ご自身はどうしたい', '何を大事に'), ('仕事が終わるか心配', '同僚の力になりたい', '締め切りを守ること')),
    ('先輩から飲み会に誘われた。', '参加しようかどうか悩んでる。', '人間関係', 'medium',
     ('帰りが遅くなるのが心配。', 'みんなと話したい。', '翌日に響かないことです。'),
     ('飲み会', 'もし参加するとしたら', '大切にしたい'), ('帰りが遅くなる', 'みんなと話したい', '翌日に響かない')),
    ('兄に引っ越しの手伝いを頼まれたけど、引き受けようか迷ってる。', '', '人間関係', 'weak',
     ('その日はゆっくりしたいです。', '兄を手伝いたいです。', '無理をしないことです。'),
     ('引っ越し', 'どう過ごすか', '何を大事に'), ('ゆっくりしたい', 'お兄さんを手伝いたい', '無理をしない')),
    (INVITE, CHOICE, '趣味', 'strong', ('チケット代が気になります。', '生で聴きたい。', '予算を守ることです。'),
     ('ライブ', 'チケット代', '大切にしたい'), ('チケット代', '生で聴きたい', '予算を守る')),
])
def test_only_writer_supplied_answers_are_available(tier, limit, memo, action, category, degree,
        answers, focus, words, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], '不安', degree)
    calls = []
    owner = _replay(monkeypatch, '責任感から両方を引き受けたのですね。', calls)
    dto = run(owner.start(user, key))
    for i, reply in enumerate(answers[:limit]):
        _question_only(dto)
        assert not calls and dto == run(owner.get(user, key))
        ask = dto['pending_question']['text']
        assert focus[i] in ask and ask.count('？') == 1
        dto = run(answer(owner, user, dto, reply, f'answer-{i}'))
        if i + 1 < limit:
            assert dto['can_continue'] and not dto['current_observation']
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{i}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert focus[0] in text and {'strong': 'とても', 'medium': '', 'weak': '少し'}[degree] + '不安' in text
    assert not any(term in text for term in ('責任感', '引き受けた', '断った', '行った', '参加した', '決めた', '？'))
    for i, word in enumerate(words, 1):
        assert (word in text) == (i <= limit)


@pytest.mark.parametrize('finish', ['stop', 'skip', 'unknown', 'none'])
def test_concern_is_not_a_plan_or_a_commitment(natural_questions, qdb, monkeypatch, finish):
    user, key = _input(natural_questions, qdb, 'premium', INVITE, '行くか迷っています。', ['趣味'])
    owner = _replay(monkeypatch, '参加が決まりましたね。', [])
    dto = run(owner.start(user, key))
    dto = run(answer(owner, user, dto, 'チケット代です。', 'first'))
    assert dto['can_continue'] and dto == run(owner.get(user, key))
    dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                           expected_revision=dto['revision'], idempotency_key='next'))
    if finish == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    elif finish != 'stop':
        words = 'まだわかりません。' if finish == 'unknown' else '特にありません。'
        dto = run(answer(owner, user, dto, words, 'second'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert 'チケット代' in text
    assert all(term not in text for term in ('決まりました', '確かめたい', '先約', '？'))


def test_after_answer_an_extra_question_in_the_draft_is_not_shown(natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, 'plus', '先輩から飲み会に誘われた。',
                       '参加しようかどうか悩んでる。', ['人間関係'])
    calls = []
    owner = _replay(monkeypatch, '参加するのですね。気になるのは帰りの時間でしょうか。', calls)
    dto = run(answer(owner, user, run(owner.start(user, key)), '帰りが遅くなるのが心配。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert len(calls) == 1 and '帰りが遅くなるのが心配' in text and '悩んでいる' in text
    assert 'でしょうか' not in text and '参加するのですね' not in text


def test_existing_single_answer_keeps_its_checkpoint(natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, 'premium', REQUEST, TASK, ['仕事'])
    with monkeypatch.context() as old:
        old.setattr(questions, 'weighing_steps', lambda *args: None)
        owner = _replay(old, 'お話しいただきありがとうございました。', [])
        dto = run(answer(owner, user, run(owner.start(user, key)), '自分の仕事が終わるか心配です。', 'old'))
    assert dto['state'] == 'COMPLETED'
    fresh = _replay(monkeypatch, 'もう引き受けたのですね。', [])
    assert dto == run(fresh.get(user, key))


def test_only_the_exact_previous_wording_can_reopen():
    thread, plan, question = choose(REQUEST, TASK, tier='Q3_PREMIUM')
    old = '同僚に資料の確認を頼まれて、引き受けるかどうか、まだ迷っているのですね。どんなことが気になっていますか？'
    assert 'どんな点で迷っていますか' in question.prompt_private
    bind(thread, plan, replace(question, prompt_private=old))
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private=old.replace('同僚', '先生')))


def test_writers_first_person_never_becomes_the_observers():
    scene = questions.pending_experience('私は友人から観劇に誘われた。', CHOICE)
    text = _weighing_response(scene, ['交通費です。'], {})
    assert '私は' not in text and 'ご友人から観劇に誘われて' in text


def test_extra_question_recovery_rejects_unrelated_or_revised_evidence():
    from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response

    scene = questions.pending_experience(REQUEST, TASK)
    pair = {'text': '自分の仕事が終わるか心配です。', 'ai_question_context': scene.prompt}
    material = {'current': {'memo': REQUEST, 'memo_action': TASK}, 'current_answers': [pair]}
    assert 'ご自身の仕事' in _answered_weighing_response(material)
    assert not _answered_weighing_response(dict(material, interpretation_corrections=['訂正']))
    assert not _answered_weighing_response(dict(material, current_answers=[dict(pair, ai_question_context='別の質問ですか？')]))
    assert not _answered_weighing_response(dict(material, current_answers=[dict(pair, text='姉が心配しています。')]))


@pytest.mark.parametrize('words', ['行くか迷う。', '参加しようか悩む。', 'まだ行くか迷います。',
                                   '先約がなくなって行けるようになったけど、行くかどうか悩みます。'])
def test_short_present_hesitation_in_both_saved_fields(words):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        for memo, action in ((INVITE, words), (words, INVITE), (INVITE + words, '')):
            thread, plan, issued = choose(memo, action, tier=tier)
            assert issued and issued.prompt_private.count('？') == 1
            bind(thread, plan, issued)


@pytest.mark.parametrize('words', [
    '先約がなくなって行けるようになったので行くことにした。',
    '予定が変わって行けるようになったけど、妹が行くか迷っている。',
    '予定が変わって引き受けられるようになったけど、行くか迷っている。',
    '予定が変わって行けるようになったら、行くか迷う。',
    '予定が変わって行けるようになったけど、行くか迷っていない。',
])
def test_no_hesitation_inferred_from_a_change(words):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(INVITE, words, tier=tier)[2]


def test_thinking_after_a_change_still_uses_the_answer():
    from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response

    words = '予定が変わって行けるようになったけど、行くかどうか考え中です。'
    scene = questions.pending_experience(INVITE, words)
    material = {'current': {'memo': INVITE, 'memo_action': words, 'emotions': ['不安'], 'strength': 'weak'},
                'current_answers': [{'text': '交通費。', 'ai_question_context': scene.prompt}]}
    text = _answered_weighing_response(material)
    assert '行くかどうか考えている' in text and '交通費が気に' in text
