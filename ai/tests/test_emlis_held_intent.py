"""Hesitating to speak is neither changing one's mind nor an earlier refusal."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


CASES = [
    ('同僚に頼まれたシフトの交代を断りたいけど、まだ言い出せない。', '勤務表を確認した。', '仕事', '不安', 'strong',
     ('同僚の反応が心配です。', '早めに伝えたいです。', '正直さです。'),
     ('同僚に頼まれたシフトの交代を断りたい', 'まだ言い出せない', '勤務表を確認した', 'とても不安'),
     ('同僚の反応が心配', '早めに伝えたい', '正直さ')),
    ('週末の飲み会を断りたいけれど、切り出せない。', '返信の下書きを作った。', '人間関係', '不安', 'weak',
     ('断り方です。', '誘ってくれたことにお礼を言いたいです。', '相手の気持ちです。'),
     ('週末の飲み会を断りたい', '切り出せない', '返信の下書きを作った', '少し不安'),
     ('断り方', '誘ってくれたことにお礼を言いたい', '相手の気持ち')),
    ('先輩に手伝いを頼みたいけど、ためらっています。', '作業の残りを確認した。', '仕事', '不安', 'medium',
     ('先輩の負担が少し気になります。', '必要なところだけ頼みたいです。', '相手の時間です。'),
     ('先輩に手伝いを頼みたい', 'ためらっている', '作業の残りを確認した', '不安'),
     ('先輩の負担が少し気に', '必要なところだけ頼みたい', '相手の時間')),
    ('話したいことをメモした。姉に相談したいのに、なかなか言い出せない。', '', '人間関係', '悲しみ', 'medium',
     ('姉の都合です。', 'できれば直接話したいです。', '自分の気持ちです。'),
     ('姉に相談したいのに', 'なかなか言い出せない', '話したいことをメモした', '悲しい'),
     ('姉の都合', 'できれば直接話したい', 'ご自身の気持ち')),
    ('後輩を手伝いたいけど、声をかけられない。', '作業の様子を見た。', '仕事', '不安', 'weak',
     ('おせっかいにならないか心配です。', '必要かどうか聞きたいです。', '本人の意思です。'),
     ('後輩を手伝いたい', '声をかけられない', '作業の様子を見た', '少し不安'),
     ('おせっかいにならないか心配', '必要かどうか聞きたい', '本人の意思')),
    ('友達の力になりたいけど、声をかけるのをためらってる。', 'メッセージを読み返した。', '人間関係', '不安', 'medium',
     ('相手の反応です。', 'まず話を聞きたいです。', '相手のペースです。'),
     ('友達の力になりたい', '声をかけるのをためらっている', 'メッセージを読み返した', '不安'),
     ('相手の反応', 'まず話を聞きたい', '相手のペース')),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,emotion,degree,answers,facts,details', CASES)
def test_what_is_already_wanted_is_not_the_question(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                                     category, emotion, degree, answers, facts, details):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
    calls = []
    owner = _replay(monkeypatch, 'もう断ったのですね。どうしてですか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (facts[0], details[0], details[1])[i] in prompt
        if i == 0:
            assert facts[1] in prompt and '気になっている' in prompt
        if i == 1:
            assert 'もし' in prompt
        if i == 2:
            assert '何を大切に' in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert all(term in text for term in (*facts, *details[:limit])), text
    assert not any(term in text for term in details[limit:])
    assert text.count('と伺いました') <= 1
    assert not any(word in text for word in ('決めた', '断った', '声をかけた', '手伝った', '選ぶ', 'どちら', '？'))
    if limit == 3:
        assert 'もし' in text
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])


@pytest.mark.parametrize('memo,action', [
    ('同僚が先輩に相談したいけど、言い出せない。', ''),
    ('先輩に手伝いを頼みたいけどためらっていた。', '作業の残りを確認した。'),
    ('上司に相談したいと友達が話していた。', ''),
    ('姉に相談したいのに言い出せないらしい。', ''),
    ('友達を手伝いたいけれど声をかけられない。', 'もう声をかけた。'),
    ('後輩を手伝いたいけれど声をかけられない。', '相手の負担が気になります。'),
    ('飲み会を断りたいけど、切り出せない。', '今回は断った。'),
    ('飲み会を断りたいけど、切り出せない。', '今は答えたくありません。'),
    ('残業を断りたいけど、切り出せない。', '姉が予定を見た。'),
    ('来週の当番を断りたいけど、切り出せない。', '断り方が心配です。'),
])
def test_other_speakers_resolved_events_and_known_reasons_are_not_open(memo, action):
    assert not questions.pending_experience(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


@pytest.mark.parametrize('memo,action,category,emotion,degree,answers,facts,details', CASES)
@pytest.mark.parametrize('layout', ['separate', 'intent_first', 'action_first'])
def test_own_wish_is_the_target_even_when_the_source_is_a_relation(
        memo, action, category, emotion, degree, answers, facts, details, layout):
    if not action:
        action, memo = memo.split('。', 1)
        action += '。'
    note, act = {'separate': (memo, action), 'intent_first': (memo + action, ''),
                 'action_first': (action + memo, '')}[layout]
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(note, act, tier=tier, categories=[category], emotion=emotion, strength=degree)
        assert issued and facts[0] in issued.prompt_private
        assert len(issued.decision.supporting_evidence_refs) == 2
        bind(thread, plan, issued)
        target, = [n for n in plan.nuclei if n.nucleus_id in issued.decision.affected_meaning_refs]
        assert thread.resolver().resolve(target.source_span_ids[0]).raw_text == memo[:-1]


@pytest.mark.parametrize('position', [0, 1, 2])
@pytest.mark.parametrize('ending', ['skip', '今は話したくありません。', 'まだ分かりません。', '特にありません。'])
def test_stopping_preserves_the_wish_and_earlier_answers(natural_questions, qdb, monkeypatch, position, ending):
    memo, action, category, emotion, degree, answers, facts, details = CASES[2]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], emotion, degree)
    owner = _replay(monkeypatch, 'もう頼んだのですね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:position]):
        dto = _continue(owner, user, run(answer(owner, user, dto, words, f'answer-{i}')))
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    else:
        dto = run(answer(owner, user, dto, ending, 'last'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == position + 1 and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert facts[0] in text and facts[1] in text
    assert not any(term in text for term in ('頼んだ', '？', '選ぶ', 'どちら'))
    assert all(term in text for term in details[:position])
    assert not any(term in text for term in details[position:])


def test_another_person_and_past_answers_do_not_fill_an_open_question():
    scene = questions.pending_experience(*CASES[2][:2])
    for words in ('後輩の負担です。', '妹の反応です。', '先輩の反応が心配でした。', '先輩は気にならないそうです。'):
        assert not questions.schedule_prompt(scene, [words])
    assert not questions.schedule_prompt(scene, ['先輩の負担です。', '頼んだら断られました。'])
