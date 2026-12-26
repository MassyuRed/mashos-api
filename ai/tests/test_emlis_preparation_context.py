"""The same word in two answers is not evidence of a shared obstacle."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import pending_experience
from cocolon_meaning_experience_engine.natural_reply import (
    SOURCE_CONTEXT_VERSION, _answered_weighing_response, _prior_preparation,
)
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_reply_application import insert_past
from test_emlis_preparation_voice import CASES
from test_emlis_two_preparations import consent  # noqa: F401


@pytest.mark.parametrize('tier,count', [('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('extra', ['', 'もう一度考えませんか？'])
def test_current_answers_are_not_the_cause_of_a_previous_choice(
        natural_questions, monkeypatch, qdb, consent, tier, count, extra):
    memo, action, category, mood, strength, prep, feeling, answers, words = CASES[5]
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    consent(user)
    insert_past(qdb, user, '企画書の会議では週末の当番を断れなかった。')
    calls = []
    owner = _replay(monkeypatch, '当番の断り方が気になって企画書が書けないのですね。' + extra, calls)
    dto = run(owner.start(user, key))
    for i in range(count):
        if i:
            dto = _continue(owner, user, dto)
        assert dto['pending_question'] and not dto.get('current_observation')
        dto = run(answer(owner, user, dto, answers[i], f'answer-{i}'))
    assert len(calls) == 1 and len(calls[0]['records']) == 2
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert '当番' not in text and '？' not in text
    assert all(term in text for term in (prep, feeling, *words[:count]))


def test_compare_only_matching_resolved_preparations():
    memo, action = CASES[4][:2]
    scene = pending_experience(memo, action)
    current = dict(scope='CURRENT_INPUT', metadata=dict(category=['趣味']))
    def field(k, v):
        return dict(field_path=k, text=v, source_role='ORIGINAL_INPUT')
    def older(t, a):
        return dict(scope='PAST_RECORD', metadata=current['metadata'], active_state='RESOLVED',
                    active_fields=[field('memo', t), field('memo_action', a)])
    def previous(*rows):
        return _prior_preparation(dict(source_context_version=SOURCE_CONTEXT_VERSION,
                                       records=[current, *rows]), scene)
    same = older(memo, 'レビューだけ読んでみました。')
    other = older('新しいイヤホンを買うかどうか考えています。', 'レビューだけ読んでみました。')
    assert 'レビューだけ読んでみました' in previous(other, same)
    assert not previous(other)
    assert not previous(same, same)
    assert not previous(older(memo, action))
    for change in (dict(active_state='PENDING'), dict(correction_targets=['memo']),
                   dict(conflicts=['memo']), dict(source_updates=['memo_action'])):
        assert not previous(dict(same, **change))


def test_do_not_use_a_past_answer_when_the_question_changed():
    memo, action, _, mood, strength, _, _, answers, _ = CASES[5]
    scene = pending_experience(memo, action)
    current = dict(memo=memo, memo_action=action, emotions=[mood], emotion_details=[dict(type=mood, strength=strength)])
    row = dict(ai_question_context=scene.prompt, text=answers[0])
    material = dict(current=current, current_answers=[row], past_user_records=[{}])
    assert '構成' in _answered_weighing_response(material)
    assert not _answered_weighing_response(dict(material, current_answers=[dict(row, ai_question_context='別の問い？')]))
    assert not _answered_weighing_response(dict(material, user_frame_feedback=['撤回']))
