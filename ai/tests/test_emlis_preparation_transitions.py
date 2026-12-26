"""Premium can continue from a previous wording without trusting arbitrary stored questions."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as prompts
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_first_steps import CASES as EARLIER
from test_emlis_preparation_voice import CASES
from test_emlis_two_preparations import consent  # noqa: F401


@pytest.mark.parametrize('case', EARLIER + CASES)
def test_followup_uses_the_last_answer_without_two_consecutive_confirmation_endings(case):
    memo, action, *_, answers, terms = case
    scene = prompts.pending_experience(memo, action)
    questions = [scene.prompt]
    for n in (1, 2):
        prefix = answers[:n]
        current = prompts.schedule_prompt(scene, prefix)
        previous = prompts._everyday_followup(scene, prompts.weighing_steps(scene, prefix))
        assert prompts.schedule_prompt(scene, prefix, issued_prompt=previous[1]) == previous
        assert prompts.schedule_prompt(scene, prefix, issued_prompt=current[1]) == current
        assert terms[n - 1] in current[1] and current[1].count('？') == 1
        assert not (all('ですね。' in q for q in (questions[-1], current[1])))
        unrelated = previous[1].replace(terms[n - 1], '別の言葉')
        assert unrelated != previous[1]
        assert prompts.schedule_prompt(scene, prefix, issued_prompt=unrelated)[1] != unrelated
        questions.append(current[1])
    assert prompts.schedule_prompt(scene, answers) is None


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('last_old_question', [2, 3])
def test_open_premium_entry_keeps_its_answers_across_wording_change(
        natural_questions, qdb, monkeypatch, consent, case, last_old_question):
    memo, action, category, mood, strength, _, _, answers, details = case
    uid, key = _input(natural_questions, qdb, 'premium', memo, action, [category], mood, strength)
    consent(uid)
    calls = []
    owner = _replay(monkeypatch, 'もう決まりました。', calls)
    dto = run(owner.start(uid, key))
    observed = []
    for n, value in enumerate(answers, 1):
        if n > 1:
            with monkeypatch.context() as m:
                if n <= last_old_question:
                    m.setattr(prompts, '_preparation_followup', lambda scene, rows, previous: previous)
                dto = _continue(owner, uid, dto)
        assert dto == run(owner.get(uid, key))
        observed.append(dto['pending_question']['text'])
        assert not dto['current_observation'] and not calls
        dto = run(answer(owner, uid, dto, value, f'answer-{n}'))
    assert dto == run(owner.get(uid, key)) and dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == 3 and not dto['can_continue'] and len(calls) == 1
    assert all(p in str(calls[0]) for p in observed)
    assert all(detail in dto['current_observation']['text'] for detail in details)
