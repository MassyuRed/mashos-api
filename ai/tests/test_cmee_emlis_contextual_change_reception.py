"""Independent subjective change and action, plus the linked grammar contract.

Public synthetic sources extend test_cmee_emlis_subjective_change_reception.
The original saved singleton expectation is not overwritten by these tests.
"""

from helpers.retained_assertions import continue_assertions, retained_assertion
from dataclasses import replace
from functools import lru_cache
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import emlis_ai_grounded_human_reception as reception
import emlis_ai_grounded_observation_gate as gate
import emlis_ai_grounded_sentence_surface as sentence_surface
from cocolon_meaning_experience_engine import MeaningExperienceEngine
from cocolon_meaning_experience_engine.emlis_answer_update import (
    prepare_emlis_meaning, build_updated_grounded_plan,
)
from cocolon_meaning_experience_engine.emlis_thread_projection import project_thread_meaning
from test_cmee_emlis_q3_thread import begin
from test_cmee_emlis_subjective_change_reception import SOURCES, ACTION


@lru_cache(maxsize=None)
def contextual_artifacts(memo):
    request = begin(memo, ACTION)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    resolver = prepared.thread.resolver()
    sentence = sentence_surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    captured = []
    original = reception._source_grounded_target_np

    def capture(move, realization, **kwargs):
        if kwargs['material_change_object']:
            captured.append(realization)
        return original(move, realization, **kwargs)

    with patch.object(reception, '_source_grounded_target_np', side_effect=capture):
        result = MeaningExperienceEngine().generate(request)
    assert result.artifact is not None, result.reason_codes
    assert captured
    return plan, sentence, result.artifact.text, resolver, projection.selected_reception, captured[0]


@pytest.mark.parametrize('memo', SOURCES)
@continue_assertions
def test_contextual_subjective_change_keeps_background_and_separate_action(memo):
    plan, sentence, body, resolver, selected, realization = contextual_artifacts(memo)
    follow = body.split('Emlisから：', 1)[1].strip()
    moves = plan.response_plan.human_reception_plan.moves
    assert [(m.move_role, m.reception_act) for m in moves] == [
        ('attention', 'recognize_lived_change'), ('felt_response', 'honor_concrete_effort')]
    assert all(m.required and not m.support_nucleus_ids for m in moves)
    assert realization.reference_mode == 'EXPLICIT'
    assert realization.target_slot_count == 1 and not realization.context_slots
    assert realization.semantic_fragments == (memo.rstrip('。'),) and not realization.relations
    assert not reception._source_grounded_contextual_subjective_change(realization, 0)
    assert follow == (memo.rstrip('。') + 'という変化を見過ごさず、受け止めています。'
                      + ACTION.rstrip('。') + 'ことを大切に思っています。')
    retained_assertion(lambda: (gate.evaluate_grounded_surface_body_inverse(
        body=body.encode(), plan=plan, sentence_plan=sentence,
        resolver=resolver, selected_subjective_input=selected).passed), 'gate.evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed')


@pytest.mark.parametrize('mutation', (
    'drop_background', 'background_actor', 'background_time', 'background_negation',
    'invent_cause', 'drop_subjectivity', 'target_actor', 'target_time',
    'drop_attention', 'negate_attention', 'negate_reception', 'replace_case', 'drop_action',
))
@continue_assertions
def test_contextual_inverse_reads_both_sources_without_author_replay(monkeypatch, mutation):
    memo = SOURCES[0]
    plan, sentence, body, resolver, selected, _ = contextual_artifacts(memo)
    follow = body.split('Emlisから：', 1)[1].strip()

    def forbidden(*args, **kwargs):
        raise AssertionError('An independent inverse must not invoke the author')

    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)
    monkeypatch.setattr(reception, '_source_grounded_contextual_subjective_change', forbidden)

    def passes(text):
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan',
                            lambda *a, **k: SimpleNamespace(text=text))
        return gate.evaluate_grounded_surface_body_inverse(
            body=body.replace(follow, text).encode(), plan=plan, sentence_plan=sentence,
            resolver=resolver, selected_subjective_input=selected).passed

    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    context = ACTION.rstrip('。') + 'こと'
    before, after = {
        'drop_background': (context, ''),
        'background_actor': (context, '友人が' + context),
        'background_time': (context, '来月は' + context),
        'background_negation': ('片づけたこと', '片づけなかったこと'),
        'invent_cause': (memo.rstrip('。'), context + 'が原因で、' + memo.rstrip('。')),
        'drop_subjectivity': ('できた感じ', 'できた'),
        'target_actor': (memo.rstrip('。'), '友人が' + memo.rstrip('。')),
        'target_time': (memo.rstrip('。'), '先月は' + memo.rstrip('。')),
        'drop_attention': ('見過ごさず、', ''),
        'negate_attention': ('見過ごさず、', '見過ごして、'),
        'negate_reception': ('受け止めています', '受け止めていません'),
        'replace_case': ('という変化を', 'という変化に'),
        'drop_action': (context + 'を大切に思っています。', ''),
    }[mutation]
    changed = follow.replace(before, after, 1)
    retained_assertion(lambda: (changed != follow and not passes(changed)), 'changed != follow and (not passes(changed))')


@pytest.mark.parametrize('axis', (
    'reference', 'target_count', 'target_owner', 'context_slot', 'target_kind',
    'target_actor', 'target_modality', 'target_quote', 'background_kind',
    'background_actor', 'background_modality', 'background_quote',
    'background_future', 'background_not_performed', 'background_not_past',
))
@continue_assertions
def test_contextual_object_requires_proven_single_target_and_performed_background(axis):
    # The two real sources above are independent. Only a plan with a
    # declared support edge can exercise the lower-level context grammar.
    plan, _, _, resolver, _, independent = contextual_artifacts(SOURCES[0])
    assert not reception._source_grounded_contextual_subjective_change(independent, 0)
    original = plan.response_plan.human_reception_plan
    change, action = original.moves
    linked = replace(change, support_nucleus_ids=action.target_nucleus_ids,
                     source_evidence_span_ids=change.source_evidence_span_ids + action.source_evidence_span_ids)
    linked_plan = replace(original, moves=(linked, action))
    plan = replace(plan, response_plan=replace(plan.response_plan, human_reception_plan=linked_plan))
    realization = reception._project_source_grounded_reception_move_realization(
        linked_plan, linked, {n.nucleus_id: n for n in plan.nuclei}, resolver,
        plan=plan, recovery_stage='full', clause_form='FINITE')
    reception._validate_source_grounded_move_ir(realization)
    assert realization.reference_mode == 'COMPOSITE'
    assert realization.target_slot_count == 1 and realization.context_slots == (1,)
    assert realization.semantic_fragments == (SOURCES[0].rstrip('。'), ACTION.rstrip('。'))
    assert not realization.relations
    target, background = realization.semantic_profiles
    changes = {
        'reference': dict(reference_mode='ANAPHORIC'),
        'target_count': dict(target_slot_count=2),
        'context_slot': dict(context_slots=()),
        'target_kind': dict(semantic_profiles=(replace(target, nucleus_kind='action'), background)),
        'target_actor': dict(semantic_profiles=(replace(target, actor_kind='OTHER'), background)),
        'target_modality': dict(semantic_profiles=(replace(target, modality='fact'), background)),
        'target_quote': dict(semantic_profiles=(replace(target, quoted_boundary=True), background)),
        'background_kind': dict(semantic_profiles=(target, replace(background, nucleus_kind='reaction'))),
        'background_actor': dict(semantic_profiles=(target, replace(background, actor_kind='OTHER'))),
        'background_modality': dict(semantic_profiles=(target, replace(background, modality='intention'))),
        'background_quote': dict(semantic_profiles=(target, replace(background, quoted_boundary=True))),
        'background_future': dict(semantic_profiles=(target, replace(background, future_action=True))),
        'background_not_performed': dict(semantic_profiles=(target, replace(background, performed_action=False))),
        'background_not_past': dict(semantic_fragments=(realization.semantic_fragments[0], '片づける')),
    }.get(axis, {})
    retained_assertion(lambda: (reception._source_grounded_contextual_subjective_change(realization, 0)), 'reception._source_grounded_contextual_subjective_change(realization, 0)')
    retained_assertion(lambda: (not reception._source_grounded_contextual_subjective_change(
        replace(realization, **changes), 1 if axis == 'target_owner' else 0)), "not reception._source_grounded_contextual_subjective_change(replace(realization, **changes), 1 if axis == 'target_owner' else 0)")
