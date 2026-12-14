"""One complete current expression governs attention and material reception.

Only synthetic sources already represented by public regression fixtures are
used here. Selection, time, uncertainty and the separate action duty are kept.
"""

from helpers.retained_assertions import continue_assertions, retained_assertion
from functools import lru_cache
from types import SimpleNamespace

import pytest

import emlis_ai_grounded_human_reception as reception
import emlis_ai_grounded_observation_gate as gate
from test_emlis_cmee_body_inverse_protected import _final_stage1_artifacts
from test_cmee_emlis_q3_thread import MeaningExperienceEngine, begin, initial

SOURCES = (
    '準備を忘れた自分が情けない。',
    '私が頼りない。',
    'たぶん疲れている。',
    '昨日は準備を忘れた自分が情けなかった。',
)
ACTION = '何もしなかった。'
# A self-appraisal and its independent non-action keep separate roles.
# Tentative tiredness is a state, not a verdict about the person.
SELF_APPRAISALS = {'準備を忘れた自分が情けない。', '私が頼りない。', '昨日は準備を忘れた自分が情けなかった。'}


@lru_cache(maxsize=None)
def artifacts(memo):
    return _final_stage1_artifacts(memo, memo_action=ACTION)


@pytest.mark.parametrize('memo', SOURCES)
@continue_assertions
def test_complete_expression_has_one_case_and_keeps_both_reception_duties(memo):
    plan, sentence, surface, resolver, selected = artifacts(memo)
    follow = surface.text.split('Emlisから：', 1)[1].strip()
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: (surface.recovery_stage == 'full'), "surface.recovery_stage == 'full'")
    retained_assertion(lambda: (len(moves) == 2 and all(m.required for m in moves)), 'len(moves) == 2 and all((m.required for m in moves))')
    retained_assertion(lambda: ([(m.move_role, m.reception_act) for m in moves] == [
        ('attention', 'stay_with_current_burden'),
        ('felt_response', 'stay_with_current_burden'),
    ]), "[(m.move_role, m.reception_act) for m in moves] == [('attention', 'stay_with_current_burden'), ('felt_response', 'stay_with_current_burden')]")
    if memo in SELF_APPRAISALS:
        expected = (memo.rstrip('。') + '、という言葉が気になりました。'
                    + ACTION.rstrip('。') + '、という記録を理由に、先ほどの言葉を打ち消すことはしません。')
    else:
        expected = (memo.rstrip('。') + 'という言葉を見過ごさず、小さくせずに受け止めています。'
                    + ACTION.rstrip('。') + 'という言葉を小さくせずに受け止めています。')
    retained_assertion(lambda: follow == expected, 'separate attention and non-action reception')
    inverse = gate.evaluate_grounded_surface_body_inverse(
        body=surface.text.encode(), plan=plan, sentence_plan=sentence,
        resolver=resolver, selected_subjective_input=selected,
    )
    retained_assertion(lambda: (inverse.passed), 'inverse.passed', lambda: (inverse.failure_codes))


@pytest.mark.parametrize('memo', SOURCES)
@pytest.mark.parametrize('mutation', [
    'drop_source', 'insert_actor', 'insert_time', 'drop_attention',
    'negate_attention', 'drop_burden_guard', 'negate_reception', 'replace_case',
])
@continue_assertions
def test_independent_inverse_requires_whole_object_and_affirmative_duties(monkeypatch, memo, mutation):
    plan, sentence, surface, resolver, selected = artifacts(memo)
    follow = surface.text.split('Emlisから：', 1)[1].strip()

    def forbidden(*args, **kwargs):
        raise AssertionError('Independent body inverse must not re-run the author')

    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)

    def passes(text):
        # Neutralize author replay equality only; independent duties stay active.
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan',
                            lambda *args, **kwargs: SimpleNamespace(text=text))
        return gate.evaluate_grounded_surface_body_inverse(
            body=surface.text.replace(follow, text).encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=selected,
        ).passed

    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    source = memo.rstrip('。')
    changes = {
        'drop_source': (source + 'という言葉', '今回の気持ち'),
        'insert_actor': (source, '友人の話では、' + source),
        'insert_time': (source, 'これまでは、' + source),
        'drop_attention': ('見過ごさず、', ''),
        'negate_attention': ('見過ごさず、', '見過ごして、'),
        'drop_burden_guard': ('小さくせずに受け止めています', '受け止めています'),
        'negate_reception': ('受け止めています', '受け止めていません'),
        'replace_case': ('という言葉を見過ごさず、', 'という言葉に見過ごさず、'),
    }
    if memo in SELF_APPRAISALS:
        changes.update({
            'drop_source': (source + '、という言葉', '今回の気持ち'),
            'drop_attention': ('が気になりました。', 'です。'),
            'negate_attention': ('気になりました', '気になりませんでした'),
            'drop_burden_guard': ('先ほどの言葉を打ち消すことはしません。', '考えます。'),
            'negate_reception': ('打ち消すことはしません', '打ち消します'),
            'replace_case': ('という言葉が', 'という言葉を'),
        })
        equivalent = follow.replace('が気になりました', 'に目が留まりました').replace('打ち消す', '否定する')
        assert equivalent != follow and passes(equivalent)
        assert not passes(follow.replace('何もしなかった', '何かをした'))
    before, after = changes[mutation]
    changed = follow.replace(before, after, 1)
    retained_assertion(lambda: (changed != follow), 'changed != follow')
    retained_assertion(lambda: (not passes(changed)), 'not passes(changed)')


@pytest.mark.parametrize('premium', [False, True])
@pytest.mark.parametrize('memo', SOURCES)
def test_initial_thread_keeps_existing_availability_and_input_limits(premium, memo):
    request = (begin if premium else initial)(memo, ACTION)
    original = request.current_input_bundle
    result = MeaningExperienceEngine().generate(request)
    assert request.current_input_bundle == original
    assert request.emlis_thread.question_control_context.question_limit == (3 if premium else 1)
    if premium and memo == 'たぶん疲れている。':
        # This public fixture is already unsupported by the unchanged Q3
        # limited-composition route. Do not turn a direct diagnostic body
        # into a claim that it was or is deliverable by Premium.
        assert result.artifact is None
        assert result.reason_codes == ('emlis_q3_initial_body_unavailable',)
    else:
        assert result.artifact, result.reason_codes
        assert result.artifact.reception == artifacts(memo)[2].text.split('Emlisから：', 1)[1].strip()


@continue_assertions
def test_polite_past_feeling_preserves_existing_typed_time_outside_whole_object():
    request = begin('頼まれたのに、寂しかった。', '怖かったです。')
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    retained_assertion(lambda: ('これまで、怖かったですという言葉を見過ごさず、小さくせずに受け止めています。'
            in result.artifact.reception), "'これまで、怖かったですという言葉を見過ごさず、小さくせずに受け止めています。' in result.artifact.reception")
    retained_assertion(lambda: '頼まれたのに、寂しさを感じたのですね。' in result.artifact.reception,
                       'keep the original request and past loneliness together')
