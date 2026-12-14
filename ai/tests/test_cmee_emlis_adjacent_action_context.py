"""Ground a later action reference in its actual, complete adjacent context.

Unrelated fields remain independent. Reciprocal references require an explicit pair.
"""

from helpers.retained_assertions import continue_assertions, retained_assertion
from dataclasses import replace
from functools import lru_cache
from types import SimpleNamespace

import pytest
import emlis_ai_grounded_human_reception as reception
import emlis_ai_grounded_observation_gate as gate
import emlis_ai_grounded_sentence_surface as sentence_surface
from cocolon_meaning_experience_engine import MeaningExperienceEngine
from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning, build_updated_grounded_plan
from cocolon_meaning_experience_engine.emlis_thread_projection import project_thread_meaning
from test_cmee_emlis_q3_thread import begin

SOURCES = (
    '休憩したら、頭の切り替えができた感じ。',
    '作業を終えて、頭の切り替えができた感じ。',
    '少し休んで、頭の切り替えができた感じ。',
)
ACTIONS = ('机の上を片づけた。', '短いメモを書いた。')


@lru_cache(maxsize=None)
def artifacts(memo=SOURCES[0], action=ACTIONS[0]):
    request = begin(memo, action)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = sentence_surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    result = MeaningExperienceEngine().generate(request)
    assert result.artifact is not None, result.reason_codes
    return plan, sentence, result.artifact.text, resolver, selected


@pytest.mark.parametrize('memo', SOURCES)
@pytest.mark.parametrize('action', ACTIONS)
@continue_assertions
def test_complete_background_is_not_recited_as_reciprocal_context(memo, action):
    plan, sentence, body, resolver, selected = artifacts(memo, action)
    follow = body.split('Emlisから：', 1)[1].strip()
    # These fields contain no evidence that the action provided the
    # background for the feeling, or that either was the other's cause.
    assert follow == (memo.rstrip('。') + 'という変化を見過ごさず、受け止めています。'
                      + action.rstrip('。') + 'ことを大切に思っています。')
    assert follow.count(action.rstrip('。')) == follow.count(memo.rstrip('。')) == 1
    assert not any(m.support_nucleus_ids for m in plan.response_plan.human_reception_plan.moves)
    retained_assertion(lambda: (len(plan.response_plan.human_reception_plan.moves) == 2), 'len(plan.response_plan.human_reception_plan.moves) == 2')
    retained_assertion(lambda: (all(m.required for m in plan.response_plan.human_reception_plan.moves)), 'all((m.required for m in plan.response_plan.human_reception_plan.moves))')
    retained_assertion(lambda: (gate.evaluate_grounded_surface_body_inverse(
        body=body.encode(), plan=plan, sentence_plan=sentence,
        resolver=resolver, selected_subjective_input=selected).passed), 'gate.evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed')


@pytest.mark.parametrize('mutation', (
    'drop_action_source', 'source_actor', 'source_time', 'source_negation',
    'drop_context_source', 'drop_subjectivity', 'context_actor', 'context_time',
    'drop_first_sentence', 'swap_sentences', 'other_action', 'generic_action',
    'invent_cause', 'drop_coordination', 'negate_reception', 'new_actor',
    'new_time', 'wrong_case', 'add_background_marker', 'drop_action_reception',
    'missing_case', 'another_object',
))
@continue_assertions
def test_inverse_requires_actual_adjacent_sources_not_author_replay(monkeypatch, mutation):
    plan, sentence, body, resolver, selected = artifacts()
    follow = body.split('Emlisから：', 1)[1].strip()
    def forbidden(*a, **k):
        raise AssertionError('Independent inverse must not use the author or its reuse rule')
    # Freeze already resolved lexical references; the actual independent
    # sentence/antecedent check is neither replaced nor made to use the author.
    original_resolver = gate.resolve_grounded_reception_move_referent
    refs = {m.move_id: original_resolver(
        plan.response_plan.human_reception_plan, m,
        {n.nucleus_id: n for n in plan.nuclei}, resolver,
        allow_short_anchor=False, recovery_stage='full', allow_anaphoric_topic=True,
        final_source_fidelity=True, plan=plan)
        for m in plan.response_plan.human_reception_plan.moves}
    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)
    monkeypatch.setattr(reception, '_source_grounded_adjacent_action_context', forbidden)
    monkeypatch.setattr(gate, 'resolve_grounded_reception_move_referent',
                        lambda *a, **k: refs[(k.get('move') or a[1]).move_id])
    def passes(text):
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan',
                            lambda *a, **k: SimpleNamespace(text=text))
        return gate.evaluate_grounded_surface_body_inverse(
            body=body.replace(follow, text).encode(), plan=plan, sentence_plan=sentence,
            resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    if mutation == 'wrong_case':
        assert passes(follow.replace('ことを大切に', 'ことを、大切に'))
    first, second = follow.split('。')[:2]
    old, new = {
        'drop_action_source': (ACTIONS[0].rstrip('。') + 'こと', ''),
        'source_actor': ('机の上を片づけた', '友人が机の上を片づけた'),
        'source_time': ('机の上を片づけた', '来月は机の上を片づけた'),
        'source_negation': ('片づけたこと', '片づけなかったこと'),
        'drop_context_source': (SOURCES[0].rstrip('。'), '何かが変わった感じ'),
        'drop_subjectivity': ('できた感じ', 'できた'),
        'context_actor': (SOURCES[0].rstrip('。'), '友人が' + SOURCES[0].rstrip('。')),
        'context_time': (SOURCES[0].rstrip('。'), '先月は' + SOURCES[0].rstrip('。')),
        'drop_first_sentence': (first + '。', ''),
        'swap_sentences': (follow, second + '。' + first + '。'),
        'other_action': ('机の上を片づけたこと', '別の行動'),
        'generic_action': ('机の上を片づけたこと', 'その行動'),
        'invent_cause': ('。机の上を', '。そのため、机の上を'),
        'drop_coordination': ('。机の上を', '机の上を'),
        'negate_reception': ('大切に思っています', '大切に思っていません'),
        'new_actor': ('。机の上を', '。友人は机の上を'),
        'new_time': ('。机の上を', '。先週、机の上を'),
        'wrong_case': ('片づけたことを', '片づけたことに'),
        'missing_case': ('片づけたことを', '片づけたこと'),
        'another_object': ('片づけたことを', '片づけたことを忘れ、別の約束を'),
        'add_background_marker': ('。机の上を', '。別の背景の中で、机の上を'),
        'drop_action_reception': ('を大切に思っています。', '。'),
    }[mutation]
    changed = follow.replace(old, new, 1)
    retained_assertion(lambda: (changed != follow and not passes(changed)), 'changed != follow and (not passes(changed))')


@pytest.mark.parametrize('role,binding', (
    ('felt_response', 'を'), ('felt_response', 'を、'),
    ('attention', 'に目が留まり、それを'), ('attention', 'を見過ごさず、'),
    ('significance', 'を見失わず、'),
))
def test_performed_action_case_and_selected_stance_hold_through_the_predicate(role, binding):
    read = gate._body_inverse_performed_action_tail
    predicate = '大切に思っています。'
    assert read(binding + predicate, role, None)
    assert not read(binding + '別の約束を' + predicate, role, None)
    assert not read(binding + '大切に思っていません。', role, None)
    selected = SimpleNamespace(subjective_proposition=SimpleNamespace(
        appraisal_content=SimpleNamespace(operation='LEAVE_UNFINISHED')))
    guarded = binding + '結論を急がずに、' + predicate
    assert read(guarded, role, selected)
    assert not read(guarded, role, None)
    assert not read(binding + predicate, role, selected)


def _reciprocal_plan(plan):
    independent = plan.response_plan.human_reception_plan
    earlier, action = independent.moves
    earlier = replace(earlier, support_nucleus_ids=action.target_nucleus_ids)
    move = replace(action, support_nucleus_ids=earlier.target_nucleus_ids,
                   reference_mode='anaphoric_first')
    reception_plan = replace(independent, moves=(earlier, move))
    return replace(plan, response_plan=replace(plan.response_plan, human_reception_plan=reception_plan))


def test_only_a_reciprocal_pair_can_bind_the_older_action_reference():
    # The older reading is still checked against its own input contract.
    # Neither an unlinked pair nor a newly invented cause may reuse it.
    plan, _, _, resolver, _ = artifacts()
    first = '机の上を片づけたことを背景に、休憩したら、頭の切り替えができた感じという変化を見過ごさず、受け止めています。'
    second = 'また、その行動を大切に思っています。'

    def accepts(candidate, before, current):
        rp = candidate.response_plan.human_reception_plan
        origin, reference = rp.moves
        body = (before + current).encode()
        split = len(before.encode())
        return gate._body_inverse_adjacent_action_context(
            body, SimpleNamespace(utf8_byte_start=split, utf8_byte_end=len(body)),
            SimpleNamespace(utf8_byte_start=0, utf8_byte_end=split),
            SimpleNamespace(move_ids=(reference.move_id,)), SimpleNamespace(move_ids=(origin.move_id,)),
            reference, rp, candidate, resolver)

    paired = _reciprocal_plan(plan)
    assert not accepts(plan, first, second)
    assert accepts(paired, first, second)
    assert not accepts(paired, first.split('、', 1)[1], second)
    for phrase, replacement in (
        ('また、', ''), ('また、', 'そのため、'), ('その行動', '別の行動'),
        ('その行動', '実際の行動'), ('その行動', '友人のその行動'),
        ('その行動', '来月のその行動'), ('その行動を', 'その行動に'),
        ('大切に思っています', '大切に思っていません'),
    ):
        changed = second.replace(phrase, replacement)
        assert changed != second and not accepts(paired, first, changed)


@pytest.mark.parametrize('axis', (
    'first_move', 'not_required', 'not_adjacent_reference', 'missing_context',
    'same_target', 'recovery', 'other_actor', 'future', 'not_retained', 'quoted',
))
@continue_assertions
def test_reference_choice_does_not_cross_source_or_recovery_boundary(axis):
    plan, _, _, resolver, _ = artifacts()
    # The normal reading above does not authorize anaphora. Exercise
    # its lower-level contract with a separately constructed, linked pair.
    independent = plan.response_plan.human_reception_plan
    indices = {n.nucleus_id: n for n in plan.nuclei}
    assert reception._source_grounded_adjacent_action_context(
        independent, independent.moves[1], plan, indices, resolver, 'full') is None
    plan = _reciprocal_plan(plan)
    reception_plan = plan.response_plan.human_reception_plan
    earlier, move = reception_plan.moves
    resolve = reception._source_grounded_adjacent_action_context
    assert resolve(reception_plan, move, plan, indices, resolver, 'full') == earlier
    stage = 'full'
    if axis == 'first_move':
        move = reception_plan.moves[0]
    elif axis == 'recovery':
        stage = 'hedged'
    elif axis in {'other_actor', 'future', 'not_retained'}:
        n = indices[move.target_nucleus_ids[0]]
        if axis == 'not_retained':
            n = replace(n, retention='optional')
        else:
            frame = replace(n.semantic_frame, **(
                {'actor': 'other'} if axis == 'other_actor' else {'modality': 'intention'}))
            n = replace(n, semantic_frame=frame)
        indices[n.nucleus_id] = n
    elif axis == 'quoted':
        original = resolver
        resolver = SimpleNamespace(resolve_many=lambda *a: (
            SimpleNamespace(source_field='memo', raw_text='「別の人の言葉」'),),
            span_ids=original.span_ids)
    else:
        changes = {
            'not_required': {'required': False},
            'not_adjacent_reference': {'reference_mode': 'short_anchor_if_ambiguous'},
            'missing_context': {'support_nucleus_ids': ()},
            'same_target': {'support_nucleus_ids': move.target_nucleus_ids},
        }[axis]
        move = replace(move, **changes)
        reception_plan = replace(reception_plan, moves=(reception_plan.moves[0], move))
        plan = replace(plan, response_plan=replace(plan.response_plan, human_reception_plan=reception_plan))
    retained_assertion(lambda: (resolve(reception_plan, move, plan, indices, resolver, stage) is None), 'resolve(reception_plan, move, plan, indices, resolver, stage) is None')
