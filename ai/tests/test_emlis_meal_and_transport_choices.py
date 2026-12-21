"""An option under consideration, a preparation and a wish are different facts."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run


CASES = [
    ('今夜は自炊するか外食するか迷っている。', '冷蔵庫の中を確認した。', '生活', '不安', 'weak',
     ('帰宅時間が気になります。', '家でゆっくり食べたいです。', '休む時間を大切にしたいです。'),
     ('自炊するか、外食するか', '冷蔵庫の中を確認した', '少し不安'), ('帰宅時間', '家でゆっくり食べたい', '休む時間を大切にしたい')),
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を見た。', '生活', '不安', 'strong',
     ('雨が心配です。', '時間に余裕を持って着きたいです。', '時間に間に合うことです。'),
     ('駅まで歩くか、バスに乗るか', '時刻表を見た', 'とても不安'), ('雨が心配', '時間に余裕を持って着きたい', '時間に間に合うこと')),
    ('お昼はお弁当にするか外で食べるか迷う。', '', '生活', '喜び', 'medium',
     ('予算です。', '温かいものを食べたいです。', 'おいしさです。'),
     ('お弁当にするか、外で食べるか', 'うれしい'), ('予算', '温かいものを食べたい', 'おいしさ')),
    ('帰りは歩くかバスで帰るか迷ってる。', '', '生活', '平穏', 'weak',
     ('疲れが気になります。', '少し体を動かしたいです。', '無理をしないことです。'),
     ('帰りは歩くか、バスで帰るか', '少し穏やか'), ('疲れ', '少し体を動かしたい', '無理をしないこと')),
    ('カメラを買うかどうか悩んでいます。', 'レビューを確認しました。', '趣味', '不安', 'medium',
     ('重さが気になります。', '旅行に持っていきたいです。', '持ち運びやすさです。'),
     ('カメラを買うかどうか', 'レビューを確認した', '不安'), ('重さ', '旅行に持っていきたい', '持ち運びやすさ')),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,label,degree,answers,known,new', CASES)
def test_pending_choice_on_each_plan(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                    category, label, degree, answers, known, new):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], label, degree)
    calls = []
    owner = _replay(monkeypatch, 'もう自炊をやめて、バスで帰ると決めたのですか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (known[0], new[0], new[1])[i] in prompt
        assert not any(part in prompt for part in new[i:])
        if i == 2:
            assert '何を大切に' in prompt
        dto = run(answer(owner, user, dto, words, f'reply-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED' and dto['meaning_updated']
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert all(part in text for part in known + new[:limit]), text
    assert not any(part in text for part in new[limit:])
    assert not any(part in text for part in ('心に留めています', '決めた', '自炊をやめ', 'ましたと', '？'))


@pytest.mark.parametrize('memo,action', [
    ('妹は自炊するか外食するか迷っている。', ''),
    ('今夜は自炊するか外食するか迷った。', ''),
    ('お昼はお弁当にするか外で食べるか迷う。', 'お弁当を買った。'),
    ('歩くかバスに乗るか迷う。', '母が時刻表を見た。'),
    ('歩くかバスに乗るか迷う。', 'バスに乗った。'),
    ('帰りは歩くか電車で行くか迷う。', ''),
    ('歩くか電車に乗るか迷う。', 'バスの時刻表を確認した。'),
])
def test_completed_decision_or_unrelated_preparation_is_not_a_pending_choice(memo, action):
    assert not questions.pending_experience(memo, action)


def test_unknown_or_irrelevant_reply_cannot_supply_an_aim_or_a_correction():
    memo, action, *_, answers, _, _ = CASES[0]
    scene = questions.pending_experience(memo, action)
    assert scene.daily_choice == 'meal'
    assert not questions.weighing_answers(scene, ['母は帰宅時間が心配です。'])
    for unrelated in ('雨です。', 'まだ分かりません。', '歩きたいです。', '家で食べたくないです。',
                      '「帰宅時間」ではなく「予算」です。'):
        assert not questions.schedule_prompt(scene, [answers[0], unrelated])
    material = dict(current=dict(memo=memo, memo_action=action),
                    current_answers=[dict(text=answers[0], ai_question_context=scene.prompt)])
    assert '帰宅時間' in _answered_weighing_response(material)
    material['current_answers'][0]['ai_question_context'] = questions.pending_experience(*CASES[1][:2]).prompt
    assert _answered_weighing_response(material) is None


@pytest.mark.parametrize('ending', ['stop', 'unknown', 'skip'])
def test_previous_answer_survives_without_guessing_the_next_one(ending, natural_questions, qdb, monkeypatch):
    memo, action, category, label, degree, answers, known, new = CASES[0]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], label, degree)
    owner = _replay(monkeypatch, '外食に決めたのですね。', [])
    dto = run(answer(owner, user, run(owner.start(user, key)), answers[0], 'first'))
    dto = _continue(owner, user, dto, 'stop' if ending == 'stop' else 'continue')
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip',
            question_id=dto['pending_question']['question_id'], expected_revision=dto['revision'], idempotency_key='skip'))
    elif ending == 'unknown':
        dto = run(answer(owner, user, dto, 'まだ分かりません。', 'second'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert known[0] in text and new[0] in text and '決めた' not in text
    assert not any(w in text for w in new[1:])
