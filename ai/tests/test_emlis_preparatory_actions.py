"""Trying a preparation or doing it in advance leaves the original choice open."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily, verified_reply
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_question_wording import choose, bind
from test_emlis_two_preparations import consent  # noqa: F401


CASES = [
    ('洗濯を今日するか、明日の朝にするかまだ決めきれません。', '天気予報を見てみました。',
     '生活', '不安', 'weak', '少し不安', '天気予報を見てみた',
     ('乾くかどうかが少し心配です。', '外に干したいです。', '乾きやすさです。'),
     ('乾くかどうかが少し心配', '外に干したい', '乾きやすさ')),
    ('自分で進めるか先輩に相談するか、まだ悩んでいます。', '聞きたいことをメモしておきました。',
     '仕事', '平穏', 'medium', '穏やか', '聞きたいことをメモしておいた',
     ('先輩の都合が気になります。', '進め方を確認したいです。', '相手の時間を大事にしたいです。'),
     ('先輩の都合が気に', '進め方を確認したい', '相手の時間を大事にしたい')),
    ('週末の食事会を断りたいけど、まだ言い出せない。', '返事の下書きを作ってみた。',
     '人間関係', '不安', 'strong', 'とても不安', '返事の下書きを作ってみた',
     ('相手の気持ちが心配です。', '誘ってくれたことにお礼を言いたいです。', '正直さです。'),
     ('相手の気持ちが心配', '誘ってくれたことにお礼を言いたい', '正直さ')),
    ('友達の力になりたいのに、声をかけるのをためらっています。', 'メッセージを読み返してみました。',
     '人間関係', '悲しみ', 'medium', '悲しい', 'メッセージを読み返してみた',
     ('少し、迷惑にならないか気になります。', 'まず話を聞きたいです。', '相手のペースを一番大切にしたいです。'),
     ('迷惑にならないか少し気に', 'まず話を聞きたい', '相手のペースを一番大切にしたい')),
]


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('case', CASES)
def test_preparation_is_not_a_result_or_a_reason(natural_questions, qdb, monkeypatch, consent, tier, count, case):
    memo, action, category, mood, degree, feeling, prep, answers, markers = case
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
    consent(user)
    calls, prompts = [], []
    service = _replay(monkeypatch, 'もう決めて、相手にも伝えたのですね。', calls)
    dto = run(service.start(user, key))
    scene = questions.pending_experience(memo, action)
    assert scene.daily_preparation == action[:-1] and not scene.multiple_checks
    for i, words in enumerate(answers[:count]):
        if i:
            assert dto['can_continue']
            dto = _continue(service, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(service.get(user, key))
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and prompt not in prompts
        assert (scene.subject, markers[0], markers[1])[i] in prompt
        prompts.append(prompt)
        dto = run(answer(service, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
    assert dto['issued_count'] == count and dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert len(calls) == 1 and dto == run(service.get(user, key))
    text = dto['current_observation']['text']
    assert all(piece in text for piece in (scene.subject, prep, feeling, *markers[:count]))
    assert not any(piece in text for piece in (*markers[count:], 'もう決めて', '断った', '相談した', '？'))
    assert all(piece in str(calls[0]) for piece in (memo, action, *prompts, *answers[:count]))


@pytest.mark.parametrize('index,action,plain,polite', [
    (0, '天気予報を見ておいた。', '見ておいた', '見ておきました'),
    (1, '聞きたいことをメモしておきました。', 'メモしておいた', 'メモしておきました'),
    (2, '返事の下書きを作ってみた。', '作ってみた', '作ってみました'),
    (3, 'メッセージを読み返しておいた。', '読み返しておいた', '読み返しておきました'),
])
def test_keep_the_original_preparation_and_full_answers_on_reopen(index, action, plain, polite):
    memo, *_, answers, markers = CASES[index]
    scene = questions.pending_experience(memo, action)
    assert plain in scene.observation
    reading = _daily(memo, action, answers)
    assert polite in reading['description'] and markers[2] in reading['detail']
    axis = {key: reading[key] for key in ('title', 'criterion', 'description')}
    node = dict(node_kind='STATE_CONTEXT', perspective='SELF', context=[], unknowns=[],
                evidence_badge_count=1, title=reading['label'], explanation=memo + action + ''.join(answers))
    assert verified_reply(axis, node) == reading


@pytest.mark.parametrize('action', [
    '案内を読んでみました。', '案内を読んでおいた。', '案内を読んでみた。予定を確認しておきました。',
    '日程と参加費を調べてみた。', '日程を調べて、参加費も確認しておいた。',
])
def test_both_fields_remain_evidence_for_one_choice(action):
    memo = '同窓会に参加するかどうか迷っています。'
    scene = questions.pending_experience(memo, action)
    assert scene.daily_preparation == action[:-1] and 'おきた' not in scene.observation
    thread, plan, prompt = choose(memo, action)
    bind(thread, plan, prompt)
    assert len(prompt.decision.supporting_evidence_refs) == action.count('。') + 1
    target, = [item for item in plan.nuclei if item.nucleus_id in prompt.decision.affected_meaning_refs]
    assert target.source_fields == ('memo',)


@pytest.mark.parametrize('index,action', [
    (0, '天気予報を見てみたい。'), (0, '天気予報を見ておこう。'), (0, '天気予報を見てみなかった。'),
    (0, '母が天気予報を見ておいた。'), (0, '天気予報を見てみた。洗濯を済ませた。'),
    (1, '先輩に相談してみた。'), (1, '聞きたいことをメモしてみるつもり。'),
    (2, '返事を送っておいた。'), (2, '予定を確認してみたら行けた。'),
    (3, '友達に声をかけてみた。'), (3, '確認しておいた。'), (3, '「メッセージを読み返してみた」と聞いた。'),
])
def test_do_not_read_an_intention_another_person_or_a_decision_as_preparation(index, action):
    memo = CASES[index][0]
    assert not questions.pending_experience(memo, action)
    assert not choose(memo, action)[2]


@pytest.mark.parametrize('words', [
    '少し。', '少し、先輩の都合です。', 'ちょっと上司の都合が心配です。',
    'とても先輩の都合が少し心配です。', 'かなり先輩の都合が気になりません。',
])
def test_a_leading_degree_cannot_replace_the_answer_or_change_its_owner(words):
    scene = questions.pending_experience(*CASES[1][:2])
    assert questions.weighing_answers(scene, [words]) is None


@pytest.mark.parametrize('tier,answered,skip', [
    ('plus', 0, True), ('premium', 0, True), ('premium', 1, True),
    ('premium', 2, True), ('premium', 1, False), ('premium', 2, False),
])
def test_ending_the_conversation_keeps_only_received_answers(
        natural_questions, qdb, monkeypatch, consent, tier, answered, skip):
    memo, action, category, mood, degree, feeling, prep, answers, markers = CASES[3]
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
    consent(user)
    calls = []
    service = _replay(monkeypatch, '友達に声をかけたのですね。', calls)
    dto = run(service.start(user, key))
    for i, words in enumerate(answers[:answered]):
        if i:
            dto = _continue(service, user, dto)
        dto = run(answer(service, user, dto, words, f'answer-{i}'))
        assert not calls and not dto['current_observation'] and dto['can_continue']
    if skip:
        if answered:
            dto = _continue(service, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(service.get(user, key))
        dto = run(service.action(user, dto['thread_id'], action='skip', idempotency_key='skip',
            expected_revision=dto['revision'], question_id=dto['pending_question']['question_id']))
    else:
        dto = _continue(service, user, dto, 'stop')
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(service.get(user, key))
    assert [entry['text'] for entry in dto['timeline'] if entry['kind'] == 'ANSWER'] == list(answers[:answered])
    text = dto['current_observation']['text']
    assert len(calls) == 1 and prep in text and feeling in text and '声をかけた' not in text
    for i, marker in enumerate(markers):
        assert (marker in text) == (i < answered)
