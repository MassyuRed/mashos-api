"""A check is not a choice, whichever option is written first."""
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
    ('週末は家で休むか、外に出るか迷う。', 'カレンダーを見た。', '生活', 'weak',
     '週末は家で休むか、外に出るか', ('体調が心配です。', '気分転換したいです。', '無理をしないことです。'),
     ('体調が心配', '気分転換したい', '無理をしないこと')),
    ('夕飯は外で食べるか、自分で作るか悩んでる。', '冷蔵庫を確認した。', '生活', 'medium',
     '夕飯は外で食べるか、自分で作るか', ('食費です。', '家でゆっくり食べたいです。', '栄養です。'),
     ('食費', '家でゆっくり食べたい', '栄養')),
    ('会社まで電車に乗るか歩くか迷います。', '電車の時間を調べた。', '生活', 'strong',
     '会社まで電車に乗るか、歩くか', ('混雑が気になります。', '早く着きたいです。', '安全です。'),
     ('混雑', '早く着きたい', '安全')),
    ('帰りはバスで帰るか歩くか迷ってる。', '天気を見た。', '生活', 'medium',
     '帰りはバスで帰るか、歩くか', ('雨が心配です。', '濡れずに帰りたいです。', '体調です。'),
     ('雨が心配', '濡れずに帰りたい', '体調')),
    ('新しい自転車を買おうか迷っている。', '口コミを読んだ。', '生活', 'strong',
     '新しい自転車を買うかどうか', ('予算です。', '通勤に使いたいです。', '品質です。'),
     ('予算', '通勤に使いたい', '品質')),
    ('今日中に返信するか、明日の朝にするか迷ってる。', '文面を確認した。', '人間関係', 'weak',
     '今日中に返信をするか、明日の朝にするか', ('相手の都合が気になります。', '落ち着いて考えたいです。', '丁寧に伝えることです。'),
     ('相手の都合', '落ち着いて考えたい', '丁寧に伝えること')),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,degree,choice,answers,facts', CASES)
def test_saved_questions_keep_the_written_order_and_the_actual_action(
        natural_questions, qdb, monkeypatch, tier, limit, memo, action, category, degree, choice, answers, facts):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], '不安', degree)
    calls = []
    owner = _replay(monkeypatch, 'もう決めたので、ひと安心ですね。', calls)
    dto = run(owner.start(user, key))
    for i, reply in enumerate(answers[:limit]):
        _question_only(dto)
        assert not calls and dto == run(owner.get(user, key))
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1
        assert (choice, facts[0].split('が')[0], facts[1])[i] in prompt
        if i == 1 and choice.startswith('会社まで'):
            assert '会社までの移動' in prompt
        if i == 2:
            assert '何を大切に' in prompt
        dto = run(answer(owner, user, dto, reply, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    text = dto['current_observation']['text']
    assert choice in text and action[:-1] in text
    assert text.count('と伺いました') <= 1 and '大切にしている' not in text
    assert {'weak': '少し', 'medium': '', 'strong': 'とても'}[degree] + '不安' in text
    assert all(word in text for word in facts[:limit])
    assert not any(word in text for word in facts[limit:])
    assert not any(word in text for word in ('決めた', 'ひと安心', '帰った', '食べた。', '買った', '返信した', '？'))


@pytest.mark.parametrize('memo,action', [
    ('妹は家で休むか、外出するか迷ってる。', ''),
    ('週末は家で休むか出かけるか迷っていた。', 'カレンダーを見た。'),
    ('家で休むか自宅で休むか迷う。', ''),
    ('夕飯は外食するか自炊するか迷う。', '夕食を作った。'),
    ('会社まで電車に乗るか歩くか迷う。', 'バスの時間を調べた。'),
    ('帰りはバスで行くか歩くか迷う。', ''),
    ('新しい自転車を買おうか迷う。', '父が口コミを読んだ。'),
    ('今日中に返信するか、明日にするか迷う。', 'もう返信した。'),
])
def test_no_pair_from_another_person_a_completed_choice_or_mismatched_preparation(memo, action):
    assert not questions.pending_experience(memo, action)


def test_a_previous_purchase_prompt_remains_bound_to_the_same_choice(monkeypatch):
    memo = '新しい自転車を買おうか迷っている。'
    with monkeypatch.context() as old:
        old.setattr(questions, '_everyday_choice', lambda *_: None)
        thread, plan, previous = choose(memo, categories=['生活'])
    assert previous and '買おうかどうか' in previous.prompt_private
    bind(thread, plan, previous)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(previous, prompt_private=previous.prompt_private.replace('自転車', '服')))


@pytest.mark.parametrize('memo,action,choice,first,second', [
    ('夕食は自炊か外食かで迷っています。', '食材を確認しました。', '自炊か、外食か', '準備の時間です。', '手間を省きたいです。'),
    ('お昼は外食かお弁当か悩んでる。', '予算を見た。', '外食か、お弁当か', '食費です。', '早く食べたいです。'),
    ('学校まで徒歩かバスか迷っている。', 'バスの運賃を確認した。', '徒歩か、バスか', '運賃です。', '交通費を抑えたいです。'),
    ('駅までタクシーか徒歩かで迷う。', '地図を見た。', 'タクシーか、徒歩か', '時間です。', '早く着きたいです。'),
])
def test_short_options_still_name_both_alternatives(memo, action, choice, first, second):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, prompt = choose(memo, action, tier=tier, categories=['生活'])
        assert choice in prompt.prompt_private
        assert len(prompt.decision.supporting_evidence_refs) == 2
        bind(thread, plan, prompt)
    scene = questions.pending_experience(memo, action)
    assert questions.schedule_prompt(scene, [first])[0] == 'pending_wish'
    assert questions.schedule_prompt(scene, [first, second])[0] == 'pending_priority'
