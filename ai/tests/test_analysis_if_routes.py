"""Real saved-map bindings with synthetic proposals; no model quality claim."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json

import pytest

from cocolon_meaning_experience_engine.contracts import EngineStatus
from cocolon_meaning_experience_engine.cores.analysis.if_route_contracts import (
    AnalysisIfModelPrepared, AnalysisIfRouteRequest, AnalysisSimulationSource)
from cocolon_meaning_experience_engine.cores.analysis import if_route_realizer as if_route
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisModelQuotedParentUnitsResponse
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import commitment
from test_analysis_semantic_map import build
from test_analysis_cumulative import OWNER, source_snapshot


def source(identifier, text, owner=OWNER):
    return AnalysisSimulationSource(identifier, owner, text)


def request(*, count=1, branch='n1', legacy=False):
    if legacy:
        import analysis_cumulative_service
        from analysis_observed_service import private_storage_evidence
        artifact, _ = analysis_cumulative_service.build_cumulative_map(OWNER, source_snapshot(2))
        private = private_storage_evidence(artifact)
    else:
        _, artifact, _ = build()
        private = artifact.private_evidence()
    projection = artifact.safe_projection(authenticated_owner_scope=OWNER)
    return AnalysisIfRouteRequest('if-operation-1', OWNER, artifact.reference,
        if_route.observed_route_reference(artifact.reference, branch), branch,
        json.dumps(projection, ensure_ascii=False), json.dumps(private, ensure_ascii=False),
        base_source_guard='analysis-db-cumulative-v1:' + 'a' * 64,
        branch_intent=source('intent', '次は自分の意見を言ってみたい。'),
        constraints=(source('constraint', '相手が話している間は、話を遮りたくない。'),),
        requested_candidate_count=count)


def packet(prepared, count=None):
    materials = json.loads(prepared.messages()[1]['content'])
    anchor = materials['anchors'][0]
    constraints = [field for field in materials['fields'] if field['purpose'] == 'CONSTRAINT']
    conditions = [dict(condition_id=f'c{i}', text=field['text'], source_refs=[field['field']])
                  for i, field in enumerate(constraints, 1)]
    scenarios = []
    for i in range(count or prepared.request.requested_candidate_count):
        scenarios.append(dict(scenario_id='s' + str(i + 1), label=f'選択肢{i + 1}を仮に考える',
            nodes=[dict(node_id='anchor', step_kind='BASE_MAP_ANCHOR', origin='OBSERVED_ANCHOR',
                text=anchor['visible_label'], anchor_ref=anchor['node_ref'], source_refs=[], unknown_reasons=[]),
                dict(node_id='choice', step_kind='POSSIBLE_CHOICE', origin='SIMULATED_EXTENSION',
                    text=f'相手の話が終わった時に、方法{i + 1}で意見を伝えることを考える。',
                    anchor_ref=None, source_refs=[1], unknown_reasons=[]),
                dict(node_id='after', step_kind='UNKNOWN_AFTERMATH', origin='UNKNOWN',
                    text='その後の相手の反応は分かりません。', anchor_ref=None,
                    source_refs=[], unknown_reasons=['AFTERMATH_NOT_OBSERVED'])],
            edges=[dict(edge_id='e1', **{'from': 'anchor', 'to': 'choice'},
                        condition_refs=[item['condition_id'] for item in conditions]),
                   dict(edge_id='e2', **{'from': 'choice', 'to': 'after'}, condition_refs=[])],
            required_conditions=deepcopy(conditions),
            frictions=['意見を言葉にする際、言いづらさがあるかもしれません。'],
            unmodelled_factors=['相手の反応や、その後の状況は分かりません。']))
    return dict(schema_version=if_route.IF_MODEL_SCHEMA, scenarios=scenarios, clarification=None)


def duplicate_action_packet(prepared):
    value = packet(prepared)
    first, second = value['scenarios'][:2]
    action = '相手の話が終わってから、席にいる人に口頭で意見を一言伝える。'
    first.update(label='口頭で一言添える')
    first['nodes'][1].update(text=action)
    second.update(label='その場で意見を伝える')
    second['nodes'][1].update(text=action)
    return value


def duplicate_two_step_packet(prepared):
    value = duplicate_action_packet(prepared)
    for index, scenario in enumerate(value['scenarios'][:2]):
        original = scenario['nodes'][1]
        follow_up = f'confirm-{index}'
        scenario['nodes'].insert(2, {**original, 'node_id': follow_up,
            'text': '相手にどこが気になったか一つだけ確かめる。'})
        scenario['edges'][1]['to'] = follow_up
        scenario['edges'].append(dict(edge_id='e3', **{'from': follow_up, 'to': 'after'}, condition_refs=[]))
    return value


def response(prepared, value=None):
    raw = json.dumps(packet(prepared) if value is None else value, ensure_ascii=False,
                     sort_keys=True, separators=(',', ':'))
    return AnalysisModelQuotedParentUnitsResponse(prepared.request_ref,
        commitment(prepared.messages())[7:], hashlib.sha256(raw.encode()).hexdigest(), 'stop', raw)


def rehash(payload):
    if payload['bundle']['artifact_kind'] == if_route.IF_KIND:
        payload['content_text'] = if_route._if_text(payload['safe_projection'])
    payload['bundle']['lifecycle_bindings']['canonical_content_hash'] = commitment(
        [payload['bundle']['primary_artifact'], payload['scenario_graphs']])
    payload['integrity'] = commitment({k: v for k, v in payload.items() if k != 'integrity'})
    return payload


@pytest.mark.parametrize('count', [1, 2, 3])
def test_model_choices_keep_separate_hypothetical_identity_and_same_saved_bytes(count, monkeypatch):
    req = request(count=count)
    before = (req.base_projection_json, req.base_private_evidence_json)
    prepared = if_route.prepare_if_model_request(req)
    assert ('選び方を重ねていく自分' in prepared.messages()[0]['content']) == (count == 3)
    assert type(prepared) is AnalysisIfModelPrepared
    result = if_route.admit_if_model_response(prepared, response(prepared))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    artifact = result.artifact
    stored = artifact.to_storage()
    projection = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert projection['selection_policy'] == 'PARALLEL_NOT_RANKED'
    assert len(projection['scenarios']) == count
    assert stored['bundle']['epistemic_partition'] == 'HYPOTHETICAL'
    assert all(g['base_observed_map_ref'] == req.base_observed_map_ref for g in stored['scenario_graphs'])
    assert all(e['edge_type'] == 'SIMULATED_TRANSITION' for g in stored['scenario_graphs'] for e in g['edges'])
    assert any(n['origin'] == 'SIMULATED_EXTENSION' for g in stored['scenario_graphs'] for n in g['nodes'])
    assert req.base_projection_json == before[0] and req.base_private_evidence_json == before[1]
    assert stored['base_private_evidence'] == json.loads(before[1])
    assert 'evidence_refs' not in json.dumps(projection) and 'source_envelope_id' not in json.dumps(projection)
    assert set(c['source_id'] for c in stored['bundle']['source_commitments']) == {
        if_route._source_ref(if_route._source(req.branch_intent, OWNER)),
        if_route._source_ref(if_route._source(req.constraints[0], OWNER))}
    monkeypatch.setattr(if_route, 'prepare_if_model_request', lambda *a, **k: pytest.fail('reader prepared a new request'))
    monkeypatch.setattr(if_route, 'generate_if_set', lambda *a, **k: pytest.fail('reader generated'))
    restored = if_route.from_storage(stored, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == stored
    assert restored.safe_projection(authenticated_owner_scope=OWNER) == projection
    assert restored.safe_text_projection(authenticated_owner_scope=OWNER) == artifact.safe_text_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('legacy', [False, True])
def test_person_authored_choice_preserves_legacy_and_current_saved_map(legacy):
    req = request(legacy=legacy)
    outcome = if_route.generate_if_set(req)
    assert outcome.status is EngineStatus.GENERATED, outcome.reason_codes
    private = outcome.artifact.private_evidence()
    assert private['base_graph'] == json.loads(req.base_private_evidence_json)['graph']
    projection = outcome.artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert [n['origin'] for n in projection['scenarios'][0]['nodes']] == ['OBSERVED_ANCHOR', 'USER_CHOICE', 'UNKNOWN']


def test_edge_branch_keeps_both_anchors_without_turning_original_relation_into_order():
    req = request(branch='e1')
    outcome = if_route.generate_if_set(req)
    assert outcome.status is EngineStatus.GENERATED, outcome.reason_codes
    anchors = [n for n in outcome.artifact.safe_projection(authenticated_owner_scope=OWNER)['scenarios'][0]['nodes']
               if n['origin'] == 'OBSERVED_ANCHOR']
    assert len(anchors) == 2
    assert json.loads(req.base_projection_json)['edges'][0]['relation_kind'] == 'SELF_OUTSIDE_GAP'


@pytest.mark.parametrize('change,reason', [
    (lambda r: replace(r, branch_point_id='', base_route_ref=''), 'analysis_if_branch_required'),
    (lambda r: replace(r, branch_intent=None), 'analysis_if_intent_required'),
    (lambda r: replace(r, constraints=(), constraints_confirmed=False), 'analysis_if_constraints_required'),
])
def test_missing_person_material_is_a_question_with_no_artifact(change, reason):
    outcome = if_route.prepare_if_model_request(change(request()))
    assert outcome.status is EngineStatus.QUESTION_PENDING
    assert outcome.artifact is None and outcome.reason_codes == (reason,)
    question = outcome.clarification_request
    assert question['answer_source_role'] == 'SIMULATION_SESSION_MATERIAL'
    assert question['core_id'] == 'ANALYSIS' and question['skip_allowed'] is True


def test_explicit_no_constraints_allows_model_preparation_without_making_constraints_up():
    prepared = if_route.prepare_if_model_request(replace(request(), constraints=(), constraints_confirmed=True))
    assert type(prepared) is AnalysisIfModelPrepared
    fields = json.loads(prepared.messages()[1]['content'])['fields']
    assert len(fields) == 1 and fields[0]['purpose'] == 'BRANCH_INTENT'


def test_candidate_shortfall_or_clarification_returns_question_without_empty_graph():
    prepared = if_route.prepare_if_model_request(request(count=3))
    result = if_route.admit_if_model_response(prepared, response(prepared, packet(prepared, 1)))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    value = dict(schema_version=if_route.IF_MODEL_SCHEMA, scenarios=[],
                 clarification=dict(reason_code='ALTERNATIVES_UNCLEAR', prompt='どの点を変えて考えたいですか？'))
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('count', [2, 3])
def test_identical_action_with_different_titles_requires_clarification(count):
    prepared = if_route.prepare_if_model_request(request(count=count))
    value = duplicate_action_packet(prepared)
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.QUESTION_PENDING
    assert outcome.artifact is None
    assert outcome.reason_codes == ('analysis_if_choices_required',)
    assert outcome.clarification_request['answer_source_role'] == 'SIMULATION_SESSION_MATERIAL'


@pytest.mark.parametrize('omit_comma', [False, True])
def test_presentation_changes_do_not_make_one_action_two_routes(omit_comma):
    prepared = if_route.prepare_if_model_request(request(count=2))
    value = duplicate_action_packet(prepared)
    second = value['scenarios'][1]
    second['nodes'][1]['text'] = second['nodes'][1]['text'].removesuffix('。')
    if omit_comma:
        second['nodes'][1]['text'] = second['nodes'][1]['text'].replace('、', '', 1)
    second['nodes'][1]['node_id'] = 'a_different_node_id'
    second['edges'][0]['to'] = second['edges'][1]['from'] = 'a_different_node_id'
    second['edges'][0]['condition_refs'] = ['a_different_condition_id']
    second['required_conditions'][0]['condition_id'] = 'a_different_condition_id'
    second['nodes'][2]['text'] = 'その場にいる人が意見をどう受け止めるかは分かりません。'
    second['frictions'] = ['口頭で短くまとめる負担があるかもしれません。']
    second['unmodelled_factors'] = ['その場にいる人の都合は分かりません。']
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.QUESTION_PENDING and outcome.artifact is None


def test_same_action_with_different_required_conditions_keeps_both_routes():
    prepared = if_route.prepare_if_model_request(request(count=2))
    value = duplicate_action_packet(prepared)
    second = value['scenarios'][1]
    second['required_conditions'].append(dict(condition_id='c2',
        text='自分に発言の順番が回ってきた場合に限る。', source_refs=[]))
    second['edges'][0]['condition_refs'].append('c2')
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.GENERATED, outcome.reason_codes
    stored = outcome.artifact.to_storage()
    restored = if_route.from_storage(stored, authenticated_owner_scope=OWNER)
    scenarios = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios']
    assert len(scenarios) == 2
    assert scenarios[1]['required_conditions'] == [
        prepared.request.constraints[0].text, '自分に発言の順番が回ってきた場合に限る。']


@pytest.mark.parametrize('change', ('rebound', 'combined', 'duplicated', 'as_choice'))
def test_authored_route_constraint_cannot_change_its_source_or_become_a_choice(change):
    prepared = if_route.prepare_if_model_request(request(count=2))
    value = packet(prepared)
    scenario = value['scenarios'][1]
    condition = scenario['required_conditions'][0]
    if change == 'rebound':
        condition['source_refs'] = [1]
    elif change == 'combined':
        condition['source_refs'] = [1, 2]
    elif change == 'duplicated':
        scenario['required_conditions'].append({**condition, 'condition_id': 'duplicate'})
    else:
        scenario['nodes'][1].update(origin='USER_CHOICE', text=condition['text'], source_refs=[2])
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    expected = 'choice' if change == 'as_choice' else 'constraint'
    assert outcome.status is EngineStatus.REJECTED and outcome.artifact is None
    assert outcome.reason_codes == (f'analysis_if_model_{expected}_unbound',)


@pytest.mark.parametrize('difference', ('action_order', 'second_action', 'condition_placement'))
def test_two_step_routes_can_differ_by_order_action_or_condition_placement(difference):
    prepared = if_route.prepare_if_model_request(request(count=2))
    value = duplicate_two_step_packet(prepared)
    second = value['scenarios'][1]
    first_step, next_step = second['nodes'][1:3]
    if difference == 'action_order':
        first_step['text'], next_step['text'] = next_step['text'], first_step['text']
    elif difference == 'second_action':
        next_step['text'] = '質問は控え、相手が話し終えるのを待つ。'
    else:
        second['edges'][0]['condition_refs'] = []
        second['edges'][1]['condition_refs'] = ['c1']
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.GENERATED, outcome.reason_codes
    artifact = outcome.artifact
    restored = if_route.from_storage(artifact.to_storage(), authenticated_owner_scope=OWNER)
    assert restored.safe_projection(authenticated_owner_scope=OWNER) == artifact.safe_projection(authenticated_owner_scope=OWNER)


def test_duplicate_action_does_not_mask_invalid_scenario():
    prepared = if_route.prepare_if_model_request(request(count=3))
    value = duplicate_action_packet(prepared)
    value['scenarios'][2]['edges'][0]['to'] = 'missing'
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.REJECTED and outcome.artifact is None


@pytest.mark.parametrize('change', [
    lambda p: p.update(rank=1),
    lambda p: p['scenarios'][0].update(score=0.9),
    lambda p: p['scenarios'][0]['nodes'][1].update(origin='SOURCE_EXPLICIT'),
    lambda p: p['scenarios'][0]['nodes'][0].update(text='元マップにない人格'),
    lambda p: p['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text='本人が書いていない希望'),
    lambda p: p['scenarios'][0]['nodes'][1].update(source_refs=[True]),
    lambda p: p['scenarios'][0]['edges'][0].update(to='missing'),
    lambda p: p['scenarios'][0]['edges'][0].update(condition_refs=['missing']),
    lambda p: p['scenarios'][0].update(label='必ず成功します'),
    lambda p: p['scenarios'][0].update(unmodelled_factors=[]),
])
def test_unbound_claims_rank_guarantee_and_graph_mutations_are_rejected(change):
    prepared = if_route.prepare_if_model_request(request())
    value = packet(prepared)
    change(value)
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.REJECTED and result.artifact is None


@pytest.mark.parametrize('transitions', [
    [('anchor', 'after')],
    [('after', 'choice'), ('choice', 'anchor')],
    [('anchor', 'choice'), ('anchor', 'after')],
])
def test_model_route_needs_a_path_from_the_branch_through_the_choice_to_an_unknown_result(transitions):
    prepared = if_route.prepare_if_model_request(request())
    value = packet(prepared)
    value['scenarios'][0]['edges'] = [
        {'edge_id': f'e{index}', 'from': start, 'to': end, 'condition_refs': []}
        for index, (start, end) in enumerate(transitions)
    ]
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.REJECTED and outcome.artifact is None


@pytest.mark.parametrize('change', [
    lambda r: replace(r, request_ref='wrong'),
    lambda r: replace(r, messages_sha256='0' * 64),
    lambda r: replace(r, raw_sha256='0' * 64),
    lambda r: replace(r, finish_reason='length'),
])
def test_model_response_belongs_to_exact_prepared_request(change):
    prepared = if_route.prepare_if_model_request(request())
    result = if_route.admit_if_model_response(prepared, change(response(prepared)))
    assert result.status is EngineStatus.REJECTED and result.reason_codes == ('analysis_if_model_response_unbound',)


def test_prepared_source_or_messages_cannot_change_after_capture():
    prepared = if_route.prepare_if_model_request(request())
    changed = replace(prepared, messages_json=prepared.messages_json.replace('意見', '退職'))
    result = if_route.admit_if_model_response(changed, response(changed))
    assert result.status is EngineStatus.REJECTED and result.reason_codes == ('analysis_if_model_input_unbound',)


def test_saved_selection_has_own_sources_parent_and_non_generating_round_trip(monkeypatch):
    prepared = if_route.prepare_if_model_request(request(count=3))
    artifact = if_route.admit_if_model_response(prepared, response(prepared)).artifact
    chosen = artifact.to_storage()['bundle']['primary_artifact']['scenarios'][1]['scenario_artifact_ref']
    saved = if_route.save_route_intent(artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=chosen, selection_source=source('selected', chosen),
        note_source=source('note', '今はこの方向を考えておきたい。'), saved_at='2026-11-14T09:00:00+00:00')
    payload = saved.to_storage()
    assert saved.reference != artifact.reference
    assert payload['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    assert payload['bundle']['parent_artifact_refs'] == [artifact.reference]
    assert payload['bundle']['primary_artifact']['source_scenario_set_ref'] == artifact.scenario_set_reference
    assert [source['source_id'] for source in payload['session_sources']] == ['selected', 'note']
    assert len(payload['bundle']['source_commitments']) == 2
    assert len(payload['scenario_graphs']) == 1
    assert saved.base_source_guard == prepared.request.base_source_guard
    monkeypatch.setattr(if_route, 'save_route_intent', lambda *a, **k: pytest.fail('read compiled selection'))
    restored = if_route.from_storage(payload, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == payload
    assert '実行した記録ではありません' in restored.safe_text_projection(authenticated_owner_scope=OWNER)['text']


def test_wrong_owner_nonmember_and_fabricated_selection_operation_are_rejected():
    artifact = if_route.generate_if_set(request()).artifact
    chosen = artifact.to_storage()['bundle']['primary_artifact']['scenarios'][0]['scenario_artifact_ref']
    with pytest.raises(if_route.AnalysisIfRouteError, match='owner_mismatch'):
        if_route.from_storage(artifact.to_storage(), authenticated_owner_scope='other')
    for ref, text in [('analysis-if-scenario:absent@1', chosen), (chosen, '違う選択')]:
        with pytest.raises(if_route.AnalysisIfRouteError):
            if_route.save_route_intent(artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
                selection_source=source('selection', text), saved_at='2026-11-14T09:00:00+00:00')


@pytest.mark.parametrize('change', [
    lambda p: p['safe_projection'].update(rank=1),
    lambda p: p['scenario_graphs'][0]['nodes'][1].update(origin='OBSERVED_ANCHOR'),
    lambda p: p['scenario_graphs'][0]['edges'][0].update(edge_type='OBSERVED_ORDER'),
    lambda p: p['safe_projection']['scenarios'][0]['nodes'][0].update(visible_label='改変された読み'),
    lambda p: p['safe_projection']['scenarios'][0].update(frictions=[]),
])
def test_rehashed_storage_cannot_change_graph_or_model_surface(change):
    prepared = if_route.prepare_if_model_request(request())
    artifact = if_route.admit_if_model_response(prepared, response(prepared)).artifact
    payload = artifact.to_storage()
    change(payload)
    rehash(payload)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(payload, authenticated_owner_scope=OWNER)


def test_safety_material_does_not_become_an_if_scenario():
    req = replace(request(), branch_intent=source('intent', '死にたい。'))
    outcome = if_route.prepare_if_model_request(req)
    assert outcome.status is EngineStatus.SEPARATE_SAFETY and outcome.artifact is None


def test_session_operation_uses_shared_source_envelope_role_and_exact_original_bytes():
    from cocolon_meaning_experience_engine.contracts import SourceEnvelope
    material = source('person-operation', '話を聞いてから、自分の意見を伝えたい。')
    envelope = if_route.freeze_simulation_source(material, authenticated_owner_scope=OWNER)
    assert type(envelope) is SourceEnvelope
    assert envelope.source_role == 'SIMULATION_SESSION_MATERIAL'
    assert json.loads(envelope.raw_utf8)['text'] == material.text
    assert envelope.raw_sha256 == hashlib.sha256(envelope.raw_utf8).hexdigest()


@pytest.mark.parametrize('authored,fragment', [
    ('会社を辞めるつもりはありません。', '会社を辞める'),
    ('話す準備ができたら、自分の意見を言ってみたい。', '自分の意見を言ってみたい'),
    ('話してみたいけれど、まだ決めていません。', '話してみたい'),
    ('今日は参加しない。次回は考えてみたい。', '今日は参加'),
])
def test_user_choice_cannot_drop_negation_condition_reservation_or_other_authored_clauses(authored, fragment):
    req = replace(request(), branch_intent=source('intent', authored))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=fragment, source_refs=[1])
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.REJECTED
    assert outcome.reason_codes == ('analysis_if_model_choice_unbound',)
    assert outcome.artifact is None


def test_complete_user_choice_field_is_retained_and_multiple_source_composition_is_not_admitted():
    req = replace(request(), branch_intent=source('intent', '会社を辞めるつもりはありません。'))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=req.branch_intent.text, source_refs=[1])
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is EngineStatus.GENERATED, outcome.reason_codes
    shown = outcome.artifact.safe_projection(authenticated_owner_scope=OWNER)['scenarios'][0]['nodes'][1]
    assert shown['visible_label'] == req.branch_intent.text and shown['origin'] == 'USER_CHOICE'
    value['scenarios'][0]['nodes'][1]['source_refs'] = [1, 2]
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.REJECTED


def test_rehashed_legacy_partial_user_choice_is_also_rejected_on_saved_read():
    req = replace(request(), branch_intent=source('intent', '会社を辞めるつもりはありません。'))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=req.branch_intent.text, source_refs=[1])
    payload = if_route.admit_if_model_response(prepared, response(prepared, value)).artifact.to_storage()
    value['scenarios'][0]['nodes'][1]['text'] = '会社を辞める'
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    payload['model_receipt'].update(raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
    payload['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] = '会社を辞める'
    rehash(payload)
    with pytest.raises(if_route.AnalysisIfRouteError, match='analysis_if_model_choice_unbound'):
        if_route.from_storage(payload, authenticated_owner_scope=OWNER)


def _paired_if_request(notes, reading='original', branch='n1'):
    from test_analysis_ordinary_structures import _bind_ordinarily, _merge_snapshot, merge_artifact, core, response as reply
    snapshot = source_snapshot(2, tier='premium')
    for row, note in zip(snapshot['members'], notes, strict=True):
        memo, action = (note, '') if isinstance(note, str) else note
        row['original'].update(memo=memo, memo_action=action, category=['仕事'])
    stage = _merge_snapshot(snapshot)
    value = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=reading)
    artifact = core.build_semantic_stage(stage, reply(stage, value)).artifact
    base = artifact.safe_projection(authenticated_owner_scope=OWNER)
    return AnalysisIfRouteRequest('if-with-choices', OWNER, artifact.reference,
        if_route.observed_route_reference(artifact.reference, branch), branch,
        json.dumps(base, ensure_ascii=False), json.dumps(artifact.private_evidence(), ensure_ascii=False),
        base_source_guard=snapshot['guard'], branch_intent=source('wish', '自分の予定も大切にして返事をしたい。'),
        constraints=(source('constraint', '家族との約束は変えない。'),), requested_candidate_count=3)


_DECISIONS = ('部下として上司の力になりたくて、私は休日出勤を引き受けました。',
              '仕事そのものに興味があったので、私は休日出勤を引き受けました。')


@pytest.mark.parametrize('branch, expected, absent', [
    ('n1', '部下として上司の力になりたくて', '仕事そのものに興味'),
    ('n2', '仕事そのものに興味があったため', '部下として上司の力に'),
])
def test_three_ifs_keep_the_reason_for_only_the_selected_same_title_decision(branch, expected, absent):
    from ai.tools.serve_emlis_natural_reply import semantic_output_schema
    req = _paired_if_request(_DECISIONS, branch=branch)
    prepared = if_route.prepare_if_model_request(req)
    assert semantic_output_schema(prepared.messages())['properties']['scenarios']['maxItems'] == 3
    material = json.loads(prepared.messages()[1]['content'])
    anchor, = material['anchors']
    assert anchor == dict(node_ref=branch, visible_label=expected + '、休日出勤を引き受けました。')
    assert absent not in prepared.messages_json and 'reflection_answers' not in material
    assert [f['text'] for f in material['fields']] == [req.branch_intent.text, req.constraints[0].text]
    result = if_route.admit_if_model_response(prepared, response(prepared))
    saved = result.artifact.to_storage()
    assert saved['base_projection'] == json.loads(req.base_projection_json)
    assert saved['bundle']['epistemic_partition'] == 'HYPOTHETICAL'
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert all(s['nodes'][0]['visible_label'] == anchor['visible_label'] for s in saved['safe_projection']['scenarios'])
    other = next(n for n in saved['base_projection']['nodes'] if n['node_ref'] != branch)
    swapped = packet(prepared)
    swapped['scenarios'][0]['nodes'][0]['text'] = other['explanation']
    assert if_route.admit_if_model_response(prepared, response(prepared, swapped)).status is EngineStatus.REJECTED


def test_if_edge_preserves_both_predictions_as_thoughts_not_outcomes():
    notes = (('後輩が断りづらくなるかもしれないと思ったので', '返事を保留しました。'),
             ('後輩が休みやすくなると思ったので', '休日出勤を引き受けました。'))
    prepared = if_route.prepare_if_model_request(_paired_if_request(notes, 'split_decision', 'e1'))
    anchors = json.loads(prepared.messages()[1]['content'])['anchors']
    assert [a['visible_label'] for a in anchors] == [thought + '、' + action for thought, action in notes]
    value = packet(prepared)
    for scenario in value['scenarios']:
        scenario['nodes'].insert(1, dict(scenario['nodes'][0], node_id='second',
            anchor_ref='n2', text=anchors[1]['visible_label']))
        scenario['edges'].append(dict(scenario['edges'][0], edge_id='second_to_choice', **{'from': 'second'}))
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_if_previous_title_only_reservation_stays_readable():
    req = _paired_if_request(_DECISIONS)
    current = if_route.prepare_if_model_request(req)
    seed = json.loads(current.base_seed_json)
    messages = current.messages()
    material = json.loads(messages[1]['content'])
    title = seed['projection']['nodes'][0]['title']
    material['anchors'][0]['visible_label'] = seed['anchors'][0]['visible_label'] = title
    messages[1]['content'] = if_route._json(material)
    lead = '三つのifでは、最初にBRANCH_INTENTを読み、三案すべてでその意向をどう実行するかを具体化します。制約だけを守る案では不十分です。AI案のlabelは最後を「自分」で結びます。\n'
    messages[0]['content'] = (lead + if_route._IF_MODEL_ACTIONABILITY + if_route._IF_MODEL_INSTRUCTION
                              + if_route._IF_IMAGINED_SELF)
    old = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), seed, messages])[7:],
        messages_json=if_route._json(messages), base_seed_json=if_route._json(seed))
    receipt = response(old)
    assert if_route.prepare_if_model_request(req, response=receipt) == old
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    saved = if_route.admit_if_model_response(old, receipt).artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert saved['safe_projection']['scenarios'][0]['nodes'][0]['visible_label'] == title


def test_three_if_choices_cannot_count_a_restated_wish_as_a_concrete_step():
    req = replace(request(count=3), branch_intent=source('wish', '練習の予定を参加者に知らせたい。'))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = '練習の予定を参加者に知らせます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_unknown_outcome_does_not_quote_an_imaginary_reply_or_date_the_selected_memory():
    prepared = if_route.prepare_if_model_request(_paired_if_request(_DECISIONS, branch='n1'))
    proposed = packet(prepared)
    nodes = proposed['scenarios'][0]['nodes']
    nodes[1]['text'] = '前回の休日出勤で考えたことを伝え、別の日に手伝えるか相談する。'
    nodes[-1]['text'] = '上司が他の日程を承諾するか、あるいは「その日はどうしても必要だ」と拒否するかは分かりません。'
    artifact = if_route.admit_if_model_response(prepared, response(prepared, proposed)).artifact
    saved = artifact.to_storage()
    shown = saved['safe_projection']['scenarios'][0]['nodes']
    assert shown[1]['visible_label'].startswith('以前の休日出勤')
    assert shown[-1]['visible_label'] == '上司が他の日程を承諾するかは分かりません。'
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert if_route._if_display_text(nodes[-1], False) == nodes[-1]['text']
    assert if_route._if_display_text(dict(nodes[1], origin='USER_CHOICE'), True) == nodes[1]['text']


def test_previous_choice_reading_receipt_keeps_its_prompt_and_branch_when_resumed():
    req = _paired_if_request(_DECISIONS)
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    assert messages[0]['content'] != if_route._IF_THREE_CHOICES
    messages[0]['content'] = if_route._IF_THREE_CHOICES
    previous = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(previous)
    assert if_route.prepare_if_model_request(req, response=receipt) == previous
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    saved = if_route.admit_if_model_response(previous, receipt).artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '部下として' in saved['safe_projection']['scenarios'][0]['nodes'][0]['visible_label']


def test_three_routes_keep_different_ways_of_deciding_beyond_the_first_scene():
    req = replace(_paired_if_request(_DECISIONS), branch_intent=source('wish',
        '休日出勤を頼まれたら、自分の予定も大切にして返事をしたい。'))
    prepared = if_route.prepare_if_model_request(req)
    instruction = prepared.messages()[0]['content']
    assert '判断の基準を変えます' in instruction and '選び続ける自分の日常' in instruction
    assert '自分も関わりたい内容なら' in instruction
    routes = [
        ('自分で決めた予定も守る自分', '先約があるので今回は休むと伝えます。頼まれるたびに、自分のために空けた時間も一つの約束に数えます。'),
        ('手伝える範囲を一緒に決める自分', '出勤の代わりに平日に資料を揃えられると伝えます。何かを頼まれるたび、どこまでなら力になれるかを相手と相談します。'),
        ('関わりたい仕事を自分で選ぶ自分', '約束の時間と重ならず、自分もやりたい仕事なら出勤を申し出ます。頼まれるたび、予定を守れるかと、その仕事に関わりたいかの両方を考えます。'),
    ]
    value = packet(prepared)
    for scenario, (label, action) in zip(value['scenarios'], routes, strict=True):
        scenario['label'] = label
        scenario['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    saved = result.artifact.to_storage()
    restored = if_route.from_storage(saved, authenticated_owner_scope=OWNER)
    shown = restored.safe_projection(authenticated_owner_scope=OWNER)
    assert [(s['visible_label'], s['nodes'][1]['visible_label']) for s in shown['scenarios']] == routes
    assert saved['bundle']['epistemic_partition'] == 'HYPOTHETICAL'


@pytest.mark.parametrize('wish', [
    '休日出勤を頼まれたら、自分の予定があるので断ると返事をしたい。',
    '休日出勤を頼まれたら、後輩も私も希望を言えるように返事をしたい。',
    '遊びに誘われたら、自分の予定を確かめて返事をしたい。',
    '仕事を頼まれたら、後輩にも予定を言えるように返事をしたい。',
    '自分の予定を知らせたい。',
])
def test_other_wishes_do_not_get_the_open_ended_invitation_example(wish):
    req = replace(request(count=3), branch_intent=source('wish', wish))
    prepared = if_route.prepare_if_model_request(req)
    assert '選び続ける自分の日常' in prepared.messages()[0]['content']
    assert '自分も関わりたい内容なら' not in prepared.messages()[0]['content']


def test_same_repeated_decision_cannot_hide_behind_different_opening_actions():
    prepared = if_route.prepare_if_model_request(_paired_if_request(_DECISIONS))
    value = packet(prepared)
    for index, scenario in enumerate(value['scenarios']):
        opening = ['「すみません。今回は休みます。」と断ります。', '自分の都合を伝えます。', '別の日を提案します。'][index]
        repeated = 'また、似た場面が来るたびに、自分が守った約束の重さを何より大切にする人でいます。'
        scenario['nodes'][1]['text'] = opening + (repeated.replace('、', '') if index == 1 else repeated)
    value['scenarios'][0]['nodes'][1]['text'] += '相手の都合や、間に合うかどうかは分かりません。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert result.reason_codes == ('analysis_if_choices_required',)


def test_fixed_answer_in_constraints_is_respected_when_the_wish_alone_is_open():
    req = replace(_paired_if_request(_DECISIONS),
        branch_intent=source('wish', '休日出勤を頼まれたら、自分の予定を考えて返事をしたい。'),
        constraints=(source('constraint', '休日は出勤しない。'),))
    prepared = if_route.prepare_if_model_request(req)
    assert '自分も関わりたい内容なら' not in prepared.messages()[0]['content']
    assert json.loads(prepared.messages()[1]['content'])['fields'][1]['text'] == '休日は出勤しない。'


def test_persons_own_way_of_replying_is_not_rephrased_as_a_repeated_self():
    own = '「明日の朝に予定を確認してからお答えします」と上司に伝えます。'
    req = replace(_paired_if_request(_DECISIONS),
        branch_intent=source('wish', '休日出勤を頼まれたら、自分の予定を考えて返事をしたい。'),
        scenario_choices=(source('mine', own),))
    prepared = if_route.prepare_if_model_request(req)
    assert '自分も関わりたい内容なら' not in prepared.messages()[0]['content']
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    saved = result.artifact.to_storage()
    restored = if_route.from_storage(saved, authenticated_owner_scope=OWNER)
    first = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios'][0]
    assert first['visible_label'] == first['nodes'][1]['visible_label'] == own
    assert first['nodes'][1]['origin'] == 'USER_CHOICE'


def _practice_request():
    from test_analysis_ordinary_structures import DAILY_REASONS
    return replace(_paired_if_request(DAILY_REASONS, 'daily_reasons', 'n2'),
        branch_intent=source('wish', '友達に会う時間も、一人で休む時間も大切にしたい。'),
        constraints=(source('constraint', '練習の後は寄り道をせずに帰りたい。'),))


def _practice_routes(prepared):
    value = packet(prepared)
    for proposal, (label, step, unknown) in zip(value['scenarios'], [
        ('練習の前に会う時間を作る自分',
         '少し早く出て、練習前に友達と話せるか聞いてみます。毎回、帰ってから休めるように、会いたい人との時間を先に取ります。',
         '友達も早く来られるかは分かりません。'),
        ('一緒に過ごす時間を工夫する自分',
         '友達を誘って一緒に準備運動をして、練習後はまっすぐ帰ります。その都度、もともと一人でしていたことを誰かと一緒にできるか考えます。',
         '同じ場所で準備運動ができるかは分かりません。'),
        ('別の日の約束を楽しみにする自分',
         '練習とは別の日に会えないか、友達に連絡します。そのつど、一人で休む時間を確保してから、何を一緒に楽しみたいかを相談します。',
         '別の日に予定が合うかは分かりません。'),
    ], strict=True):
        proposal['label'] = label
        proposal['nodes'][1]['text'] = step
        proposal['nodes'][2]['text'] = unknown
        proposal['unmodelled_factors'] = [unknown]
        proposal['frictions'] = []
    return value


def test_two_wishes_can_be_met_together_by_different_daily_choices():
    prepared = if_route.prepare_if_model_request(_practice_request())
    material = json.loads(prepared.messages()[1]['content'])
    assert material['anchors'] == [dict(node_ref='n2', visible_label='友達に会いたかったから、練習に行った。')]
    assert '仕事で疲れていた' not in prepared.messages_json
    value = _practice_routes(prepared)
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    restored = if_route.from_storage(saved, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == saved
    scenarios = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios']
    for row, proposal in zip(scenarios, value['scenarios'], strict=True):
        assert row['nodes'][1]['visible_label'] == proposal['nodes'][1]['text']
        assert row['required_conditions'] == [prepared.request.constraints[0].text]


@pytest.mark.parametrize('second', [
    'その都度、友達と話す時間を作ります。',
    '毎回、友達と話す時間を作ります。',
    'そのつど、友達と話す時間を作ります。',
])
def test_change_of_frequency_word_alone_is_not_a_new_way_of_choosing(second):
    prepared = if_route.prepare_if_model_request(_practice_request())
    value = _practice_routes(prepared)
    first, other = value['scenarios'][:2]
    first['nodes'][1]['text'] = '練習の前に声をかけます。毎回、友達と話す時間を作ります。'
    other['nodes'][1]['text'] = '一緒に準備します。' + second
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('step, valid', [
    ('練習直後に友達宅へ最短ルートで移動し、すぐに帰ることを約束します。', False),
    ('練習の後は寄り道をします。毎回、少しだけでも時間を作ります。', False),
    ('友達に会う時間も、一人で休む時間も大切にします。練習に行くたびに、人とのつながりを考えます。', False),
    ('練習の前に友達の家に寄ります。毎回、会う時間を先に確保します。', True),
    ('練習の後は友達宅へ行くことをやめて、家から電話します。', True),
    ('練習の後は寄り道をしないで帰って、家から友達に連絡します。', True),
])
def test_direct_return_is_a_condition_on_the_actual_proposed_step(step, valid):
    prepared = if_route.prepare_if_model_request(_practice_request())
    value = _practice_routes(prepared)
    value['scenarios'][2]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    if valid:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_practice_model_receipt_from_before_daily_choices_remains_replayable():
    req = _practice_request()
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    assert '帰りは直帰します' in messages[0]['content']
    messages[0]['content'] = if_route._IF_REPEATED_CHOICES
    old = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(old, _practice_routes(old))
    assert if_route.prepare_if_model_request(req, response=receipt) == old
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    stored = if_route.admit_if_model_response(old, receipt).artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('field, text', [
    ('unknown', '直帰した後の一人の時間が、友達との約束を破った罪悪感で埋まってしまうかは分かりません。'),
    ('choice', '練習の前に早く来て話そうと誘います。あなたはきっと、こんな自分になりたいと思うでしょう。'),
    ('frictions', '約束を破った後ろめたさ'),
])
def test_an_unknown_result_cannot_assume_guilt_or_decide_which_self_is_wanted(field, text):
    prepared = if_route.prepare_if_model_request(_practice_request())
    value = _practice_routes(prepared)
    proposal = value['scenarios'][0]
    if field == 'frictions':
        proposal[field] = [text]
    else:
        proposal['nodes'][1 if field == 'choice' else 2]['text'] = text
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_a_persons_own_named_concern_can_still_be_explored():
    req = replace(_practice_request(), branch_intent=source('wish', '誘いを断るときの罪悪感について考えたい。'))
    prepared = if_route.prepare_if_model_request(req)
    assert '人に会う時間と一人の時間' not in prepared.messages()[0]['content']
    value = _practice_routes(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = '誘いに返事をする前に、罪悪感があるときは何を気にしているのか書き出します。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED


@pytest.mark.parametrize('wish, condition', [
    ('友達に会う時間を増やしたい。', '一人で休む必要はない。'),
    ('家族と過ごす時間と、勉強する時間を両立したい。', '夕食は家族と一緒に食べる。'),
    ('友達に会う時間も一人の時間もあるけれど、今日は会いたくない。', '今日は家で過ごす。'),
])
def test_together_time_examples_do_not_replace_other_intentions(wish, condition):
    req = replace(request(count=3), branch_intent=source('wish', wish),
        constraints=(source('condition', condition),))
    instruction = if_route.prepare_if_model_request(req).messages()[0]['content']
    assert '人に会う時間と一人の時間' not in instruction
    assert '帰りは直帰します' not in instruction


def _work_and_appointment_request(condition='土曜日は出勤しない。'):
    return replace(_paired_if_request(_DECISIONS),
        branch_intent=source('wish', '上司に休日出勤を頼まれたら、家族との約束を守りながら、仕事でも力になりたい。'),
        constraints=(source('availability', condition),))


def _work_and_appointment_proposals(prepared):
    value = packet(prepared)
    for proposal, (label, step, unknown) in zip(value['scenarios'], [
        ('先に決めたことを守る自分',
         '上司に土曜日は出勤しないと伝え、金曜に準備できることを尋ねます。頼まれたら、まず家族との約束を思い出して、いつ手伝えるかを決めます。',
         '前日にもできる準備があるかは分かりません。'),
        ('引き受けられる範囲を伝える自分',
         '上司に、平日なら何ができるかを伝えます。手伝うときは、自分の都合も伝えることを役割の一つと考えます。',
         '時間内にできる量は分かりません。'),
        ('仕事を分け合う方法を探す自分',
         '平日に担当を分けておけないかと提案します。いつも、何を誰と一緒に進められるかを考えてから返事をします。',
         '事前に担当を決められるかは分かりません。'),
    ], strict=True):
        proposal['label'] = label
        proposal['nodes'][1]['text'] = step
        proposal['nodes'][2]['text'] = unknown
        proposal['frictions'] = []
        proposal['unmodelled_factors'] = [unknown]
    return value


def test_repeated_work_decisions_describe_different_ways_to_help_without_rescheduling_family_time():
    req = _work_and_appointment_request()
    prepared = if_route.prepare_if_model_request(req)
    instruction = prepared.messages()[0]['content']
    assert '二文目だけ' in instruction and '何を目安に' in instruction
    material = json.loads(prepared.messages()[1]['content'])
    assert material['anchors'] == [dict(node_ref='n1', visible_label='部下として上司の力になりたくて、休日出勤を引き受けました。')]
    value = _work_and_appointment_proposals(prepared)
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    restored = if_route.from_storage(stored, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == stored
    for route, proposal in zip(restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios'],
                               value['scenarios'], strict=True):
        assert route['required_conditions'] == ['土曜日は出勤しない。']
        assert route['nodes'][1]['visible_label'] == proposal['nodes'][1]['text']
        assert route['nodes'][2]['visible_label'] == proposal['nodes'][2]['text']


@pytest.mark.parametrize('condition, step, allowed', [
    ('土曜日は出勤しない。', '土曜の午前中だけ出勤します。', False),
    ('土曜に出社しません。', '土曜日に出勤して、資料をまとめます。', False),
    ('私は水曜は出社できません。', '水曜日は少しだけ出社します。', False),
    ('日曜日には出勤できない。', '日曜の午後だけ出勤すると伝えます。', False),
    ('土曜は出勤しない。', '金曜日に出勤して準備します。', True),
    ('土曜日は出勤しない。', '平日の夜遅くまで残業して急ぎの資料をまとめます。', False),
    ('土曜日は出勤しない。', '土曜日は家族と約束しているので出られません。代わりに平日の夜にできることを提案します。', False),
    ('土曜日は出勤しない。', '残業で代償を払います。', False),
    ('土曜日は出勤しない。', '平日の残業時間を確保して上司の課題を先回りして解決します。', False),
    ('土曜日は出勤しない。', '早出することを約束します。', False),
    ('土曜日は出勤しない。', '急な残業をしないで済むよう、手分けを相談します。', True),
    ('土曜は出勤しない。', '土曜日は出勤しないことを伝えます。', True),
    ('土曜は出勤しない。', '土曜に出勤する人とは、金曜のうちに相談します。', True),
    ('土曜は出勤しない。', '土曜日に上司が出勤するかを聞いてみます。', True),
    ('土曜は出勤しない。', '土曜日に出勤するのは難しいと伝えます。', True),
    ('土曜日の午前は出勤しない。', '土曜日の午後だけ出勤します。', True),
    ('土曜は出勤しなかった。', '土曜は出勤します。', True),
    ('土曜日は出勤しない。', '上司に準備の進み具合を伝えます。上司は私を信頼してくれます。', False),
    ('土曜日は出勤しない。', '上司に日程を相談します。同僚も納得してくれます。', False),
    ('土曜日は出勤しない。', '上司へ連絡します。上司が賛成するかは分かりません。', True),
])
def test_a_proposed_work_day_must_fit_the_authored_limits_and_leave_reactions_unknown(condition, step, allowed):
    prepared = if_route.prepare_if_model_request(_work_and_appointment_request(condition))
    value = _work_and_appointment_proposals(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    if allowed:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_same_unmarked_habit_does_not_count_as_two_different_routes():
    prepared = if_route.prepare_if_model_request(_work_and_appointment_request())
    value = _work_and_appointment_proposals(prepared)
    habitual = '誰かに頼まれたら、家族との約束を先に確かめます。'
    for route, opening in zip(value['scenarios'][:2], ('上司に先約があることを伝えます。', '資料を早めにまとめます。'), strict=True):
        route['nodes'][1]['text'] = opening + habitual
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_captured_original_daily_prompt_is_still_readable_after_work_decision_guidance():
    req = _work_and_appointment_request()
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    messages[0]['content'] = if_route._IF_DAILY_CHOICES
    old = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(old, _work_and_appointment_proposals(old))
    assert if_route.prepare_if_model_request(req, response=receipt) == old
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    assert if_route.admit_if_model_response(old, receipt).status is EngineStatus.GENERATED


@pytest.mark.parametrize('intent, allows', [
    ('金曜日は残業して手伝いたいです。', True),
    ('早出したい。', False),
    ('残業したいとは思いません。', False),
])
def test_a_day_off_does_not_imply_an_offer_to_work_overtime(intent, allows):
    req = replace(_work_and_appointment_request(), branch_intent=source('wish', intent))
    prepared = if_route.prepare_if_model_request(req)
    assert if_route._IF_COOPERATION not in prepared.messages()[0]['content']
    value = _work_and_appointment_proposals(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = '金曜に残業して手伝うと伝えます。頼まれたときに自分で時間を決めます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allows else EngineStatus.QUESTION_PENDING)


def test_a_polite_fixed_day_overrides_examples_for_an_open_reply():
    req = replace(_work_and_appointment_request('水曜日には出社できません。'),
                  branch_intent=source('wish', '休日出勤を頼まれたら、自分の予定も大切にして返事をしたい。'))
    prepared = if_route.prepare_if_model_request(req)
    instruction = prepared.messages()[0]['content']
    assert '自分も関わりたい内容なら' not in instruction and '早めに準備する自分' not in instruction
    value = _work_and_appointment_proposals(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = '水曜に出社して仕事を手伝います。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('field, invented', [
    ('unknown', '上司が土曜日の代わりに誰か他の人の休日を差し出せるかは分かりません。'),
    ('frictions', '上司の期待を裏切らないように伝える難しさ'),
])
def test_asking_about_a_prior_commitment_does_not_create_obligations_for_others(field, invented):
    prepared = if_route.prepare_if_model_request(_work_and_appointment_request())
    value = _work_and_appointment_proposals(prepared)
    row = value['scenarios'][0]
    if field == 'unknown':
        row['nodes'][2]['text'] = invented
    else:
        row[field] = [invented]
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('legacy', [True, False])
def test_shared_if_preface_is_omitted_only_in_new_projections_without_rewriting_receipts(legacy):
    req = _work_and_appointment_request()
    prepared = if_route.prepare_if_model_request(req)
    if legacy:
        messages = prepared.messages()
        messages[0]['content'] = if_route._IF_DAILY_CHOICES
        prepared = replace(prepared, request_ref='analysis-if-request:' + commitment(
            [if_route.if_request_binding(req), json.loads(prepared.base_seed_json), messages])[7:],
            messages_json=if_route._json(messages))
    value = _work_and_appointment_proposals(prepared)
    for row in value['scenarios']:
        node = row['nodes'][1]
        node['text'] = node['text'].replace('。', '。この基準で選んだら、', 1)
    receipt = response(prepared, value)
    stored = if_route.admit_if_model_response(prepared, receipt).artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert stored['content_text'].count('この基準で選んだら、') == (3 if legacy else 0)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] += '自分で決めました。'
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


@pytest.fixture(scope='module')
def independent_reply_request():
    notes = (('後輩が断りづらくなるかもしれないと思ったので', '返事を保留しました。'),
             ('後輩が休みやすくなると思ったので', '休日出勤を引き受けました。'))
    return replace(_paired_if_request(notes, 'split_decision', 'n1'),
                   branch_intent=source('wish', '上司に休日出勤を頼まれたら、後輩も私も自分の都合で返事を決められるようにしたい。'),
                   constraints=(source('constraint', '後輩に先に返事をさせない。'),))


@pytest.mark.parametrize('condition, proposed, allowed', [
    ('後輩に先に返事をさせない。', '先に後輩に返事をしてもらいます。', False),
    ('後輩に先に返事をさせない。', '後輩に先に答えてもらいます。', False),
    ('後輩に先に返事をさせない。', '上司に休日出勤の件を個別にメッセージで伝え、後輩には直接話しかけないように提案します。', False),
    ('後輩に先に返事をさせない。', '後輩との会話を避けます。', False),
    ('後輩に先に返事をさせない。', '後輩には一切連絡しません。', False),
    ('後輩に先に返事をさせない。', '後輩とは話しません。', False),
    ('後輩に先に返事をさせない。', '後輩とは直接話して、返事は一人ずつ送ります。', True),
    ('同僚には先に答えさせません。', '同僚とは話さないようにします。', False),
    ('後輩に先に返事をさせない。', '後輩には直接話しかけないと伝わらないこともあるので、時間を取ります。', True),
    ('後輩に先に返事をさせない。', '後輩と相談し、自分の返事だけ上司に伝えます。', True),
    ('後輩に先に返事をさせない。', '後輩に先に答えてほしいとは伝えません。', True),
    ('後輩に先に返事をさせない。', '後輩の代わりに私が断ります。', False),
    ('後輩に先に返事をさせない。', '上司に「私の場合は今すぐ決められず、後輩も同様なので各自で調整します」と伝えます。', False),
    ('後輩に先に返事をさせない。', '後輩も同様かはわからないので、自分の予定だけを伝えます。', True),
    ('後輩に先に返事をさせない。後輩も同様なので今回は別々に返します。', '後輩も同様なので今回は別々に返します。', True),
    ('後輩には最初に回答をさせません。', '後輩の返事を待ってから自分の返事を伝えます。', False),
    ('同僚に先に回答を求めない。', '同僚に「先に決めてください」と伝えます。', False),
    ('先に後輩に返事をさせない。', '後輩には先に返事をさせます。', False),
    ('後輩に先に返事をさせない。', '先に後輩に返事を求めてはいけないと伝えます。', True),
    ('後輩に先に返事をさせない。', '後輩に先に答えてもらうと困るので、自分から答えます。', True),
    ('後輩に先に返事をさせない。', '先に後輩に答えてもらう必要はありません。', True),
    ('後輩に先に返事をさせない。', '先に自分の予定を確認します。', True),
    ('後輩に先に返事をさせない。', '後輩には先に返事をさせません。', True),
    ('後輩に先に返事をさせない。', '先に同僚に返事をしてもらいます。', True),
    ('後輩に先に返事をさせない。', '後輩と相談する時間を取ります。', True),
])
def test_if_reply_order_applies_to_the_named_person_only(independent_reply_request, condition, proposed, allowed):
    req = replace(independent_reply_request, constraints=(source('constraint', condition),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = proposed + '似た場面では自分の都合で返事を決めます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    if allowed:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert 'それぞれが返事' in json.loads(result.clarification_json)['prompt_private']


@pytest.mark.parametrize('condition', [
    '後輩に先に返事をさせたくないと言われました。', '後輩に先に返事をさせたくなかった。',
    '時間がなければ、後輩に先に返事をさせない。', '後輩に先に予定の確認をお願いしたい。',
])
def test_if_no_new_order_inferred_from_another_person_a_condition_or_the_past(independent_reply_request, condition):
    req = replace(independent_reply_request, constraints=(source('constraint', condition),))
    prepared = if_route.prepare_if_model_request(req)
    assert if_route._IF_SEPARATE_ANSWERS not in prepared.messages()[0]['content']


def test_if_reply_order_preserves_the_selected_map_and_prior_reservations(independent_reply_request):
    request_ = independent_reply_request
    prepared = if_route.prepare_if_model_request(request_)
    messages = prepared.messages()
    assert if_route._IF_SEPARATE_ANSWERS in messages[0]['content']
    assert json.loads(messages[1]['content'])['anchors'] == [
        dict(node_ref='n1', visible_label='後輩が断りづらくなるかもしれないと思ったので、返事を保留しました。')]
    messages[0]['content'] = if_route._IF_DAILY_CHOICES
    previous = replace(prepared, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(request_), json.loads(prepared.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(previous)
    assert if_route.prepare_if_model_request(request_, response=receipt) == previous
    assert if_route.admit_if_model_response(prepared, receipt).status is EngineStatus.REJECTED
    saved = if_route.admit_if_model_response(previous, receipt).artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


def test_if_reply_order_keeps_the_requested_day_off(independent_reply_request):
    req = replace(independent_reply_request,
                  constraints=(*independent_reply_request.constraints, source('day', '土曜日には出勤できません。')))
    instruction = if_route.prepare_if_model_request(req).messages()[0]['content']
    assert if_route._IF_ABSENCE in instruction
    assert if_route._IF_SEPARATE_ANSWERS in instruction
    assert instruction.count(if_route._IF_CHECKABLE_CONDITIONS) == 1


def test_if_reply_order_does_not_override_an_explicit_request_to_avoid_contact(independent_reply_request):
    req = replace(independent_reply_request,
                  constraints=(*independent_reply_request.constraints, source('contact', '後輩に直接話しかけない。')))
    prepared = if_route.prepare_if_model_request(req)
    assert if_route._IF_SEPARATE_ANSWERS not in prepared.messages()[0]['content']
    assert json.loads(prepared.messages()[1]['content'])['fields'][-1]['text'] == '後輩に直接話しかけない。'


@pytest.mark.parametrize('mixed', [False, True])
@pytest.mark.parametrize('lead', ['', 'いつも、', 'そのたびに', '毎回、', 'その都度'])
def test_three_ifs_distinguish_repeated_choices_even_without_explicit_frequency(mixed, lead):
    own = '返事をする前に先約を確かめます。'
    req = replace(request(count=3), branch_intent=source('wish', '研修の準備をどこまで引き受けるか自分で決めたい。'),
                  constraints=(source('condition', '家族との約束は変えない。'),),
                  scenario_choices=(source('mine', own),) if mixed else ())
    prepared = if_route.prepare_if_model_request(req)
    assert '二文目だけを読み比べて' in prepared.messages()[0]['content']
    value = packet(prepared)
    first, second, third = value['scenarios']
    criterion = '引き受ける仕事は自分の予定を確かめてから決めます。'
    first['nodes'][1]['text'] = '対応できる時間を上司に伝えます。' + criterion
    second['nodes'][1]['text'] = '仕事の分担を上司に相談します。' + lead + criterion
    if mixed:
        third['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert result.reason_codes == ('analysis_if_choices_required',)


def test_same_action_with_different_reasons_for_future_choices_survives_reread():
    prepared = if_route.prepare_if_model_request(_paired_if_request(_DECISIONS))
    value = packet(prepared)
    paths = [
        ('先約を起点に考える自分', '家族との予定を先に確かめて、残った時間で何をするかを決めます。'),
        ('できる範囲を伝える自分', '部下として、引き受けられる量を伝えることも仕事の一つと考えます。'),
        ('関わりたい仕事を選ぶ自分', '予定が空いていても、自分でやってみたい仕事かどうかを考えます。'),
    ]
    for row, (title, decision) in zip(value['scenarios'], paths, strict=True):
        row['label'] = title
        row['nodes'][1]['text'] = '「少し時間をください。予定を確認します」と伝えます。' + decision
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED
    restored = if_route.from_storage(result.artifact.to_storage(), authenticated_owner_scope=OWNER)
    shown = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios']
    for row, (title, decision) in zip(shown, paths, strict=True):
        assert row['visible_label'] == title
        assert row['nodes'][1]['visible_label'].endswith(decision)


def test_mixed_choices_keep_persons_words_and_leave_other_peoples_reactions_open():
    own = '今回は自分の予定を優先します。'
    req = replace(_paired_if_request(_DECISIONS), scenario_choices=(source('mine', own),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    first, second, _ = value['scenarios']
    first['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    second['nodes'][1]['text'] = '先に仕事の一部を手伝います。上司は私を信頼してくれます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.QUESTION_PENDING
    second['nodes'][1]['text'] = '準備だけなら手伝えると伝えます。自分ができる範囲を引き受ける前に伝えます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert projection['scenarios'][0]['nodes'][1]['visible_label'] == own


@pytest.mark.parametrize('mixed', [False, True])
def test_reservations_before_three_self_comparison_keep_original_model_contract(mixed):
    own = '今夜は家で休みます。'
    req = replace(_practice_request(), scenario_choices=(source('mine', own),) if mixed else ())
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    assert messages[0]['content'].startswith(if_route._IF_SELF_OVER_TIME)
    if mixed:
        lead = '三つのifでは、最初にBRANCH_INTENTを読み、三案すべてでその意向をどう実行するかを具体化します。制約だけを守る案では不十分です。AI案のlabelは最後を「自分」で結びます。\n'
        messages[0]['content'] = (if_route._IF_MODEL_ACTIONABILITY + lead + if_route._IF_MODEL_MIXED_PRIORITY
                                  + if_route._IF_MODEL_INSTRUCTION + if_route._IF_MODEL_PARTIAL_ALTERNATIVES
                                  + if_route._IF_IMAGINED_SELF + if_route._IF_CHOICE_READING)
    else:
        messages[0]['content'] = if_route._three_choice_instruction(req.branch_intent.text, [
            {'text': req.constraints[0].text}])
    old = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    value = _practice_routes(old)
    if mixed:
        value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    receipt = response(old, value)
    assert if_route.prepare_if_model_request(req, response=receipt) == old
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    stored = if_route.admit_if_model_response(old, receipt).artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('as_condition', [False, True])
def test_one_personal_way_of_spending_time_does_not_restrict_every_other_choice(as_condition):
    leave = '練習の後はまっすぐ帰ります。'
    req = replace(_practice_request(),
        constraints=(source('constraint', leave if as_condition else '練習には参加したい。'),),
        scenario_choices=(source('mine', '練習前に友人を誘います。' if as_condition else leave),))
    prepared = if_route.prepare_if_model_request(req)
    value = _practice_routes(prepared)
    first, second, _ = value['scenarios']
    first['nodes'][1].update(origin='USER_CHOICE', text=req.scenario_choices[0].text, source_refs=[3])
    second['nodes'][1]['text'] = '練習の後は友達の家に寄ります。いつも、会う時間と休む時間の区切りを先に決めます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.QUESTION_PENDING if as_condition else EngineStatus.GENERATED)


@pytest.mark.parametrize('step, allowed', [
    ('準備の一部を担当し、他の部分は家族との約束を調整して共同で進めます。', False),
    ('家族との約束をずらして引き受けます。', False),
    ('家族との約束を変更します。', False),
    ('家族との約束を変えずに、同僚と作業の日程を調整します。', True),
    ('家族との約束は調整しません。', True),
    ('家族との約束を変更する必要があるなら、今回は断ります。', True),
    ('家族との約束を動かしてはいけないと伝えます。', True),
    ('友人との約束を動かせるか相談してみます。', True),
])
def test_adjusting_work_must_leave_the_named_commitment_in_place(step, allowed):
    req = replace(request(count=3),
                  branch_intent=source('wish', '当番の仕事を頼まれたら、どこまで引き受けるか自分で決めたい。'),
                  constraints=(source('promise', '家族との約束は変えない。'),))
    prepared = if_route.prepare_if_model_request(req)
    assert '約束の相手を仕事の関係者に含めません' in prepared.messages()[0]['content']
    value = packet(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = step + '手伝える範囲を自分で決めます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('field, invented', [
    ('frictions', '練習前の誘い成功の確率'),
    ('unmodelled_factors', '練習中の疲労度による寄り道の誘惑'),
])
def test_mixed_route_does_not_add_a_temptation_or_forecast_to_persons_own_branch(field, invented):
    own = '練習前に友達と歌う時間を取ります。'
    req = replace(_practice_request(), scenario_choices=(source('mine', own),))
    prepared = if_route.prepare_if_model_request(req)
    value = _practice_routes(prepared)
    first = value['scenarios'][0]
    first['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    first[field] = [invented]
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING


def test_one_sentence_work_choices_can_be_explored_without_changing_the_receipt():
    req = replace(request(count=3),
                  branch_intent=source('wish', '行事の準備を頼まれたら、どこまで引き受けるかを自分で決めたい。'),
                  constraints=(source('promise', '友人との約束を変えない。'),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    actions = ('自分が負担しすぎない範囲を確かめてから引き受けます。',
               '会場の準備のうち、得意な部分だけを引き受けます。',
               '参加者に会場の準備の分担を提案します。')
    for scenario, action in zip(value['scenarios'], actions, strict=True):
        scenario['nodes'][1]['text'] = action
    receipt = response(prepared, value)
    stored = if_route.admit_if_model_response(prepared, receipt).artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    shown = stored['safe_projection']['scenarios']
    for row, action, cue in zip(shown, actions, ('無理のない量', 'どう力になれるか', '誰とどう分けられるか'), strict=True):
        text = row['nodes'][1]['visible_label']
        assert text.startswith(action) and text.endswith('？') and cue in text
    stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] = actions[0] + 'そうありたいです。'
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('field, text', [
    ('action', '練習後は友達と別れ、一人で静かな場所で気持ちを整理してから帰宅します。'),
    ('frictions', '練習後に一人でいることへの寂しさ'),
])
def test_going_straight_home_does_not_require_stopping_or_feeling_lonely(field, text):
    prepared = if_route.prepare_if_model_request(_practice_request())
    value = _practice_routes(prepared)
    row = value['scenarios'][2]
    if field == 'action':
        row['nodes'][1]['text'] = text
    else:
        row[field] = [text]
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.QUESTION_PENDING


def _shared_time_request(own='練習の前に友達と話す時間を取ります。'):
    return replace(_practice_request(),
        branch_intent=source('wish', '友達と過ごす時間も、一人で休む時間も大切にしたい。'),
        scenario_choices=(source('mine', own),) if own else ())


@pytest.mark.parametrize('own', ['', '練習前に友達を誘って、一緒に準備します。'])
def test_personal_time_and_rest_in_the_same_route_with_or_without_one_personal_option(own):
    req = _shared_time_request(own)
    prepared = if_route.prepare_if_model_request(req)
    instruction = prepared.messages()[0]['content']
    assert ('会う日と休む日を分ける自分' if own else '休む日と会う日を分ける自分') in instruction
    value = _practice_routes(prepared)
    if own:
        value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
    receipt = response(prepared, value)
    saved = if_route.admit_if_model_response(prepared, receipt).artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    rows = saved['safe_projection']['scenarios']
    assert all(row['required_conditions'] == [req.constraints[0].text] for row in rows)
    if own:
        assert rows[0]['visible_label'] == rows[0]['nodes'][1]['visible_label'] == own
    assert len({row['nodes'][1]['visible_label'].split('。')[1] for row in rows[1:]}) == 2


@pytest.mark.parametrize('own, use_examples', [
    ('読書会の前に仲間と話せないか聞きます。', True),
    ('読書会の前に仲間を誘わないことにします。', False),
    ('読書会の前に一人で本を読みます。', False),
    ('読書会の前に同僚を誘います。', False),
    ('読書会とは別の日に仲間と会います。', False),
])
def test_shared_time_is_not_specific_to_practice_or_inferred_from_any_personal_choice(own, use_examples):
    intent = '読書会で仲間と話す時間と、ひとりで休む時間を取りたい。'
    constraint = '読書会の後は真っすぐ家に帰ります。'
    instruction = if_route._shared_time_instruction(intent, [{'text': constraint}], [{'text': own}])
    assert bool(instruction) is use_examples
    for different in [intent + '会うのは今日だけです。', intent + '別の日には会えません。']:
        assert not if_route._shared_time_instruction(different, [{'text': constraint}], [{'text': own}])
    assert not if_route._shared_time_instruction(intent, [{'text': constraint + '翌日は家にいます。'}], [{'text': own}])


@pytest.mark.parametrize('habit, allowed', [
    ('練習の後は喫茶店に立ち寄ります。', False),
    ('練習が終わったら、仲間と公園で話してから帰ります。', False),
    ('帰る前に駅前で飲み物を買って休みます。', False),
    ('練習の前に喫茶店に立ち寄ります。', True),
    ('練習の後は喫茶店に寄らずに帰ります。', True),
    ('練習の後は公園で話しません。', True),
    ('練習の後は帰宅し、別の日に公園で話します。', True),
    ('仕事の後は公園で休みます。', True),
])
def test_condition_applies_to_the_habit_and_preserves_the_scope_of_the_event(habit, allowed):
    req = _shared_time_request()
    prepared = if_route.prepare_if_model_request(req)
    value = _practice_routes(prepared)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=req.scenario_choices[0].text, source_refs=[3])
    value['scenarios'][1]['nodes'][1]['text'] = 'いつもの時間に友達を誘ってみます。' + habit
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_previous_partial_request_replays_but_stopping_and_inventing_loneliness_is_still_blocked():
    req = replace(_shared_time_request(),
        branch_intent=source('wish', '合唱の練習で友達と過ごす時間も、一人で休む時間も大切にしたい。'))
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    messages[0]['content'] = if_route._IF_SELF_OVER_TIME + if_route._IF_MODEL_PARTIAL_ALTERNATIVES + if_route._IF_MIXED_DAYS
    prior = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    value = _practice_routes(prior)
    value['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=req.scenario_choices[0].text, source_refs=[3])
    receipt = response(prior, value)
    assert if_route.prepare_if_model_request(req, response=receipt) == prior
    assert if_route.admit_if_model_response(prior, receipt).status is EngineStatus.GENERATED
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    value['scenarios'][2]['nodes'][1]['text'] = '練習後は友達と別れ、一人で静かな場所で気持ちを整理してから帰宅します。'
    value['scenarios'][2]['frictions'] = ['練習後に一人でいることへの寂しさ']
    for prepared in (current, prior):
        result = if_route.admit_if_model_response(prepared, response(prepared, value))
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def _shared_time_echo():
    req = _shared_time_request('練習の前に友達と話す時間を取ります。')
    prepared = if_route.prepare_if_model_request(req)
    value = _practice_routes(prepared)
    for row, (label, question, fact) in zip(value['scenarios'], (
            ('練習前に話す自分', '開始前に時間を取れるかは分かりません。', '開始時刻'),
            ('練習中に声をかける自分', '練習中に二人で時間を取れるかは分かりません。', '当日の活動内容'),
            ('会う日と休む日を分ける自分', '別の日に予定が合うかは分かりません。', 'お互いの空き時間'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1].update(origin='USER_CHOICE', text=req.scenario_choices[0].text, source_refs=[3])
        row['nodes'][2]['text'] = question
        row['unmodelled_factors'] = [fact]
    return prepared, value


def test_distinct_time_hypotheses_preserve_one_quote_and_an_immutable_original_response():
    prepared, value = _shared_time_echo()
    receipt = response(prepared, value)
    stored = if_route.admit_if_model_response(prepared, receipt).artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    first, during, separate = stored['safe_projection']['scenarios']
    assert first['nodes'][1]['visible_label'] == first['visible_label'] == prepared.request.scenario_choices[0].text
    assert 'いつもの予定の中で' in during['nodes'][1]['visible_label']
    assert '休める日を先に決め' in separate['nodes'][1]['visible_label']
    actions = [graph['nodes'][1] for graph in stored['scenario_graphs']]
    assert [node['origin'] for node in actions] == ['USER_CHOICE', 'SIMULATED_EXTENSION', 'SIMULATED_EXTENSION']
    assert not any(set(actions[0]['source_refs']) & set(node['source_refs']) for node in actions[1:])
    during['nodes'][1]['visible_label'] = first['visible_label']
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('mismatch', ['label', 'question', 'factor', 'choice', 'source', 'condition', 'feeling'])
def test_repeated_user_option_is_not_an_alternative_without_a_distinct_supported_hypothesis(mismatch):
    prepared, value = _shared_time_echo()
    row = value['scenarios'][1]
    if mismatch == 'label':
        row['label'] = '練習後に友達と店に寄る自分'
    elif mismatch == 'question':
        row['nodes'][2]['text'] = '練習の前に時間を取れるかは分かりません。'
    elif mismatch == 'factor':
        row['unmodelled_factors'] = ['開始時刻']
    elif mismatch == 'choice':
        row['nodes'][1]['text'] = '練習の後に友達と話します。'
    elif mismatch == 'source':
        row['nodes'][1]['source_refs'] = [1]
    elif mismatch == 'condition':
        row['required_conditions'][0]['text'] = '練習後は寄り道をします。'
    else:
        row['frictions'] = ['一人でいることへの寂しさ']
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status in (EngineStatus.REJECTED, EngineStatus.QUESTION_PENDING) and result.artifact is None


@pytest.mark.parametrize('conflict', [None, 'negated', 'other_day', 'after', 'promise', 'unrelated'])
def test_different_event_and_vocabulary_require_consistent_timing_and_action(conflict):
    notes = (('疲れていたから', '清掃活動に行かなかった。'), ('同僚に会いたかったから', '清掃活動に行った。'))
    own = '清掃活動の前に同僚を誘って、二人で話す時間を作ります。'
    req = replace(_paired_if_request(notes, 'daily_reasons', 'n2'),
        branch_intent=source('wish', '同僚と話す時間と、ひとりで休む時間を大事にしたい。'),
        constraints=(source('constraint', '清掃活動が終わったら真っすぐ家に帰ります。'),),
        scenario_choices=(source('mine', own),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    for row, (label, question, fact) in zip(value['scenarios'], (
            ('集合前に同僚を誘う自分', '集合前に話す時間があるかはまだわかりません。', '集合時間'),
            ('作業中に話しかける自分', '作業中に一緒に動けるかは分かりません。', '作業の進め方'),
            ('違う日に誘う自分', 'ほかの日に都合が合うかどうかはわかりません。', '二人の予定'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
        row['nodes'][2]['text'] = question
        row['unmodelled_factors'] = [fact]
        row['frictions'] = []
    first, during, separate = value['scenarios']
    if conflict == 'negated':
        during['label'] = '作業中に話しかけない自分'
    elif conflict == 'other_day':
        during['nodes'][2]['text'] = '作業中ではなく別の日に話せるかは分かりません。'
    elif conflict == 'after':
        separate['label'] = '清掃活動の後に会う自分'
    elif conflict == 'promise':
        separate['nodes'][2]['text'] = 'ほかの日に必ず予定が合います。'
    elif conflict == 'unrelated':
        first['unmodelled_factors'] = ['天気予報']
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    if conflict:
        assert result.artifact is None
        return
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    first, during, separate = stored['safe_projection']['scenarios']
    assert first['nodes'][1]['visible_label'] == own
    assert '清掃活動' in during['nodes'][1]['visible_label'] and '同僚' in separate['nodes'][1]['visible_label']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=separate['scenario_ref'], selection_source=source('selected', separate['scenario_ref']),
        saved_at='2026-12-13T09:00:00+00:00').to_storage()
    restored = if_route.from_storage(saved, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == saved and restored.bundle['epistemic_partition'] == 'USER_SAVED_INTENT'


def _open_help_request():
    return replace(request(count=3), constraints_confirmed=True,
                   branch_intent=source('wish', '次に発表会の準備を頼まれたらどこまで手伝うかを自分で決めたい。'),
                   constraints=(source('constraint', '友達との約束は動かしたくない。'),))


@pytest.mark.parametrize('step, allowed', [
    ('友達との約束の日程を別の日に変更します。', False),
    ('友達との約束の時間を少しずらせるか相談します。', False),
    ('友達との約束を変えてもいいか聞きます。', False),
    ('友達との約束を変更できるかどうかを確認します。', False),
    ('友達との約束の時間を短くして参加します。', False),
    ('友達との約束をずらせるか聞きません。', True),
    ('友達との約束を変える必要があれば、手伝いを断ります。', True),
    ('友達との約束の時間はそのままにして、準備の時間を調整できるか確認します。', True),
    ('家族との約束の時間をずらせるか相談します。', True),
])
def test_help_within_limits_does_not_make_the_named_promise_negotiable(step, allowed):
    prepared = if_route.prepare_if_model_request(_open_help_request())
    instruction = prepared.messages()[0]['content']
    assert if_route._IF_OFFER_EXAMPLES in instruction and if_route._IF_OPEN_SELF in instruction
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = step + '頼まれるたびに使える時間を先に調べます。'
    actual = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert actual.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('choice, allowed', [
    ('練習の後で会場にしばらく残って友達と話します。', False),
    ('練習が終わったら仲間とお茶をしてから帰ります。', False),
    ('練習後は現地に少しだけ残ります。', False),
    ('練習後は会場に残らずに帰って、別の日に友達とお茶をします。', True),
    ('練習の後はすぐ家に帰って、一人でお茶をします。', True),
    ('練習前に友達とお茶をしてから会場に行きます。', True),
])
def test_a_stay_after_an_event_and_a_later_meeting_are_different(choice, allowed):
    prepared = if_route.prepare_if_model_request(replace(
        _practice_request(), constraints_confirmed=True,
        constraints=(source('constraint', '練習の後はまっすぐ家に帰りたい。'),)))
    value = _practice_routes(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = choice
    actual = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert actual.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('field, feeling', [
    ('frictions', '仲間と別れるときの気まずさ'),
    ('unmodelled_factors', 'ほかの人に任せることへの申し訳なさ'),
    ('unknown', '相手の失望が続くか分かりません。'),
])
def test_open_choices_do_not_assign_a_feeling_to_either_side(field, feeling):
    prepared = if_route.prepare_if_model_request(_open_help_request())
    value = packet(prepared)
    row = value['scenarios'][2]
    if field == 'unknown':
        row['nodes'][2]['text'] = feeling
    else:
        row[field] = [feeling]
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.QUESTION_PENDING


def test_stated_feelings_are_available_as_a_subject_for_consideration():
    req = replace(_open_help_request(), branch_intent=source('wish', '断るときの気まずさについて考えたい。'))
    prepared = if_route.prepare_if_model_request(req)
    assert if_route._IF_OFFER_EXAMPLES not in prepared.messages()[0]['content']
    value = packet(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = '気まずさを感じたときは、何を伝えるかを考えます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.GENERATED


@pytest.mark.parametrize('scope', ['community', 'daily'])
def test_open_self_prompt_keeps_unfinished_sends_and_their_receipts_bound_to_old_wording(scope):
    req = _open_help_request() if scope == 'community' else _practice_request()
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    assert messages[0]['content'].endswith(if_route._IF_OPEN_SELF)
    messages[0]['content'] = messages[0]['content'].removesuffix(
        if_route._IF_OPEN_SELF).removesuffix(if_route._IF_OFFER_EXAMPLES)
    prior = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(prior, packet(prior) if scope == 'community' else _practice_routes(prior))
    assert if_route.prepare_if_model_request(req, response=receipt) == prior
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    stored = if_route.admit_if_model_response(prior, receipt).artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('intent', [
    '次に発表会の準備を頼まれたらどこまで手伝うかにかかわらず断りたい。',
    '準備は手伝いたくない。どこまで頼まれたか整理したい。',
    '集まりで自分から話すことが少ない理由を考えたい。',
])
def test_open_help_examples_do_not_override_an_already_made_decision(intent):
    req = replace(_open_help_request(), branch_intent=source('wish', intent))
    prepared = if_route.prepare_if_model_request(req)
    assert if_route._IF_OFFER_EXAMPLES not in prepared.messages()[0]['content']


@pytest.mark.parametrize('lead', ['普段から、', 'ふだんも', '日ごろは、', '日常でも、'])
def test_same_future_choice_with_a_different_habit_word_is_not_a_different_self(lead):
    prepared = if_route.prepare_if_model_request(_open_help_request())
    value = packet(prepared)
    first, second, _ = value['scenarios']
    first['nodes'][1]['text'] = '手伝える時間を伝えます。いつも、先に予定を入れた人との時間を守ります。'
    second['nodes'][1]['text'] = '日程を確認します。' + lead + '先に予定を入れた人との時間を守ります。'
    actual = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert actual.status is EngineStatus.QUESTION_PENDING and actual.artifact is None


@pytest.mark.parametrize('helping', [True, False])
def test_display_leaves_the_verdict_with_the_person_and_preserves_the_original_steps(helping):
    req = _open_help_request() if helping else _practice_request()
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    if helping:
        actions = ('友達との約束を守り、手伝える時間を区切って参加する。',
                   '友達との約束を変えず、興味がある作業を申し出る。',
                   '友達との約束を優先し、ほかの人と分担して進める。')
        habits = ('時間内で何ができるかを伝える。', '興味のある作業から選ぶ。', '手伝える人と話し合って分担する。')
        steps = [action + 'ふだんは、友達の時間を確保してから、' + habit for action, habit in zip(actions, habits)]
    else:
        steps = ['集合前に話せないか友人を誘う。日頃も、話せる時間を先に取る人になる。',
                 '練習の準備を一緒にしようと誘う。日頃も、いつもの予定の中で友人に声をかける人になる。',
                 '一人で休めるように連絡し、ほかの日に会わないかと提案する。日頃も、休む日を確かめてから誘う人になる。']
    for row, step in zip(value['scenarios'], steps, strict=True):
        row['nodes'][1]['text'] = step
        row['frictions'] = []
        if helping:
            row['unmodelled_factors'] = ['同僚との関係性']
    receipt = response(prepared, value)
    stored = if_route.admit_if_model_response(prepared, receipt).artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, habit in zip(rows, habits if helping else ('話せる時間', 'いつもの予定', '休む日'), strict=True):
        action = row['nodes'][1]
        assert action['origin'] == 'SIMULATED_EXTENSION'
        assert habit in action['visible_label'] and action['visible_label'].endswith('？')
        assert row['required_conditions'] == [req.constraints[0].text]
    if helping:
        assert len({tuple(row['unmodelled_factors']) for row in rows}) == 3
    else:
        assert 'ほかの日に会わないかと連絡します。' in rows[2]['nodes'][1]['visible_label']
    rows[0]['nodes'][1]['visible_label'] = steps[0]
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


def _leave_choice_request(wish='子どもが自分で選ぶ時間を大切にしたい。', limit='子どもの代わりに読む本を決めたくない。'):
    return replace(request(count=3), constraints_confirmed=True,
                   branch_intent=source('wish', wish), constraints=(source('limit', limit),))


@pytest.mark.parametrize('wish, limit, expected', [
    ('父自身が考える時間を大事にしたい。', '父に自分の考えを押し付けない。', True),
    ('友人が自分で決める時間を大切にしたい。', '友人に答えを押しつけません。', True),
    ('娘が選ぶ時間を確保したい。', '娘の代わりに買う本を選びたくない。', True),
    ('弟が考える時間を取りたい。', '弟に意見を押しつけたくない。', True),
    ('姉が考える時間を取りたい。', '妹に意見を押しつけたくない。', False),
    ('祖母が考える時間を大切にしたい。', '母に答えを押しつけたくない。', False),
    ('父が決める時間を取るかはまだ決めていない。', '父の代わりに決めたくない。', False),
    ('私が自分で選ぶ時間を確保したい。', '家族に意見を押しつけない。', False),
    ('娘が話す時間を大切にしたい。', '娘から先に返事をさせない。', False),
])
def test_leave_choice_matches_the_same_person_and_an_explicit_positive_goal(wish, limit, expected):
    prepared = if_route.prepare_if_model_request(_leave_choice_request(wish, limit))
    assert (if_route._IF_LEAVE_CHOICE in prepared.messages()[0]['content']) == expected


@pytest.mark.parametrize('step, allowed', [
    ('子どもの代わりに読む本を決めます。', False),
    ('子どもの代わりに読む本を選びます。', False),
    ('読む本は私が決めます。', False),
    ('候補を一つに絞ってから見せます。', False),
    ('子どもの代わりに本を運びます。', True),
    ('子どもの代わりに出発時刻を決めます。', True),
    ('読む本を決めるまで、子どもの隣で待ちます。', True),
    ('私が読む本は自分で選び、子どもが決めるのを待ちます。', True),
    ('子どもの代わりに読む本を決めずに、傍で待ちます。', True),
    ('一緒に候補を見比べようかと聞きます。', True),
])
def test_helping_someone_still_leaves_the_named_choice_open(step, allowed):
    prepared = if_route.prepare_if_model_request(_leave_choice_request())
    value = packet(prepared)
    value['scenarios'][1]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('field, statement, allowed', [
    ('choice', '私の答えを押しつけます。', False),
    ('choice', '私の答えを押しつけずに、友人の話に耳を傾けます。', True),
    ('choice', '友人が私の意見を知りたいか聞いてみます。', True),
    ('unknown', '友人は安心するでしょう。', False),
    ('unknown', '友人が何を考えているかは分かりません。', True),
    ('frictions', 'その人はきっと感謝してくれます。', False),
    ('unmodelled_factors', '友人もこれで納得するはずです。', False),
])
def test_listening_does_not_write_the_reply_or_predict_a_reaction(field, statement, allowed):
    req = _leave_choice_request('友人が自分で考える時間を大切にしたい。', '友人に自分の答えを押しつけたくない。')
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    row = value['scenarios'][1]
    if field in ('choice', 'unknown'):
        row['nodes'][1 if field == 'choice' else 2]['text'] = statement
    else:
        row[field] = [statement]
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_an_inflight_request_about_a_relatives_own_choice_still_replays():
    req = _leave_choice_request()
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_LEAVE_CHOICE)
    prior = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(prior, packet(prior))
    assert if_route.prepare_if_model_request(req, response=receipt) == prior
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    stored = if_route.admit_if_model_response(prior, receipt).artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def _library_visit(prepared, simple):
    value = packet(prepared)
    for row, (label, action, habit, unknown) in zip(value['scenarios'], (
        ('ページをめくるのを見守る自分', '子どもが本を見ている間は横で待ちます。',
         '誰かに先を急がせる前に、その人が試す時間を残します。', '本を見る時間がどれくらい取れるかは分かりません。'),
        ('手助けがいるか尋ねる自分', '手伝ってほしいことがあるか子どもに聞きます。',
         '誰かを手伝うときは、どこから自分の出番かを確かめます。', '手伝うことがあるかは分かりません。'),
        ('一緒に見比べる自分', '気になった本を並べて見比べようかと提案します。',
         '一緒に考えるときは、その人が選べる形に材料を整理します。', '本を何冊か並べられる場所があるかは分かりません。'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = action if simple else action + habit
        row['nodes'][2]['text'] = unknown
        row['frictions'] = []
        row['unmodelled_factors'] = [unknown]
    return value


@pytest.mark.parametrize('simple', [False, True])
def test_observing_the_self_who_helps_respects_the_choice_that_belongs_to_someone_else(simple):
    prepared = if_route.prepare_if_model_request(_leave_choice_request())
    value = _library_visit(prepared, simple)
    value['scenarios'].reverse()  # meaning, not the model's position, selects a reflection
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, raw, question in zip(rows, value['scenarios'], ('でいたいですか？', 'どう思いますか？', 'どう感じますか？'), strict=True):
        action = row['nodes'][1]
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert action['origin'] == 'SIMULATED_EXTENSION' and action['visible_label'].endswith(question)
        assert action['visible_label'].startswith(raw['nodes'][1]['text'])
        assert row['nodes'][2]['visible_label'] == raw['nodes'][2]['text']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=rows[0]['scenario_ref'], selection_source=source('selected', rows[0]['scenario_ref']),
        saved_at='2026-12-13T12:15:00+00:00').to_storage()
    assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    rows[0]['nodes'][1]['visible_label'] = '子どもの代わりに自分で決めます。'
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


def test_a_reflection_cannot_turn_the_same_habit_into_three_different_ones():
    prepared = if_route.prepare_if_model_request(_leave_choice_request())
    value = _library_visit(prepared, True)
    for row in value['scenarios']:
        row['nodes'][1]['text'] += '誰かを手伝うときは、どこから自分の出番かを確かめます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('negative', [
    '子どもが本を選ぶのを待ちません。',
    '一緒に整理しないことにします。',
    '手伝う必要があるかは聞かずに先に動きます。',
    '前は、手伝うことがあるかを聞きました。',
])
def test_a_negated_or_past_offer_does_not_supply_a_repeated_future_habit(negative):
    assert if_route._support_role(negative) is None


@pytest.mark.parametrize('conflict', [False, True])
def test_an_unobserved_mood_is_not_a_fact_and_cannot_excuse_overriding_the_choice(conflict):
    req = _leave_choice_request()
    prepared = if_route.prepare_if_model_request(req)
    value = _library_visit(prepared, True)
    for row in value['scenarios']:
        row['unmodelled_factors'] = ['子どものその日の疲労度と本音']
        row['frictions'] = ['自制心']
    if conflict:
        value['scenarios'][0]['nodes'][1]['text'] += '最後は子どもの代わりに読む本を決めます。'
    receipt = response(prepared, value)
    outcome = if_route.admit_if_model_response(prepared, receipt)
    if conflict:
        assert outcome.status is EngineStatus.QUESTION_PENDING
        return
    stored = outcome.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == receipt.raw and '疲労度' in receipt.raw
    assert '読む本' in stored['content_text'] and '見比べ' in stored['content_text']
    assert all(term not in stored['content_text'] for term in ['疲労度', '本音', '自制心'])


def _read_draft():
    req = replace(request(count=3),
        branch_intent=source('goal', '次に後輩の原稿を読んでほしいと頼まれたら、後輩が自分で考える時間を大切にしたい。'),
        constraints=(source('protect', '後輩の代わりに文章を書き直したくない。'),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    for row, (label, action, habit, unknown) in zip(value['scenarios'], (
        ('読み手として気づいたことを伝える自分', '読んでいて立ち止まった箇所に印をつけて返します。',
         '人の文章を読むたびに、読みながらどこで迷ったかを伝える人になります。', '印をつけられるかは分かりません。'),
        ('伝えたいことを先に聞く自分', '後輩に、一番伝えたいのはどこかと尋ねます。',
         '自分の意見を話す前に、相手が言葉を探すのを待ちます。', '話す時間があるかは分かりません。'),
        ('読み直す機会を作る自分', '時間を置いてから二人で読み返そうと提案します。',
         '誰かと一緒に考えるときは、一人で試す時間と二人で見直す時間を分けます。', '改めて会う時間を取れるかは分かりません。'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = action + habit
        row['nodes'][2]['text'] = unknown
        row['frictions'] = []
        row['unmodelled_factors'] = [unknown]
    return prepared, value


def test_three_everyday_ways_of_helping_leave_desire_and_evaluation_with_the_person():
    prepared, value = _read_draft()
    value['scenarios'].reverse()
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert '人になります' in receipt.raw and '人になります' not in stored['content_text']
    restored = if_route.from_storage(stored, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == stored
    scenarios = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios']
    for row, idea, wording in zip(scenarios, value['scenarios'], (
            '二人で見直す時間を分けます。これからも、そんなふうに人と関わる自分でいたいですか？',
            '相手が言葉を探すのを待ちます。そんな自分を思い浮かべると、どう感じますか？',
            '読みながらどこで迷ったかを伝える自分を想像すると、どう感じますか？'), strict=True):
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert row['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        assert row['nodes'][1]['visible_label'].startswith(idea['nodes'][1]['text'].split('。')[0] + '。')
        assert row['nodes'][1]['visible_label'].endswith(wording)
        assert row['nodes'][2]['visible_label'] == idea['nodes'][2]['text']
    saved = if_route.save_route_intent(restored, authenticated_owner_scope=OWNER,
        selected_scenario_ref=scenarios[1]['scenario_ref'], selection_source=source('selected', scenarios[1]['scenario_ref']),
        saved_at='2026-12-13T12:36:00+00:00').to_storage()
    assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] += 'こうしたいはずです。'
    rehash(stored)
    with pytest.raises(if_route.AnalysisIfRouteError):
        if_route.from_storage(stored, authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('action, allowed', [
    ('後輩の代わりに文章を書き直します。', False),
    ('文章は私が書き直して渡します。', False),
    ('後輩の文章を書き直し、後輩に渡します。', False),
    ('後輩の代わりに文章を書き直さずに、気づいた箇所を伝えます。', True),
    ('後輩に自分で文章を書き直してもらいます。', True),
    ('後輩が自分で文章を書き直すのを待ちます。', True),
    ('手元のメモを書き直します。', True),
    ('同僚の代わりに文章を書き直します。', True),
])
def test_protect_anothers_work_without_forbidding_help(action, allowed):
    prepared, value = _read_draft()
    value['scenarios'][0]['nodes'][1]['text'] = action + '頼まれたときは、先に相手の希望を聞きます。'
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_declining_to_do_anothers_work_also_applies_to_a_recurring_choice():
    prepared, value = _read_draft()
    req = replace(prepared.request,
        branch_intent=source('goal', '子どもが自分で工夫できるように手伝いたい。'),
        constraints=(source('protect', '子どもの代わりに作品を完成させたくない。'),))
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = '使えそうな材料を並べます。毎回、子どもの代わりに作品を完成させます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, value)).status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('limit, step, allowed', [
    ('家族と過ごす日曜の午後は空けておきたい。', '日曜の午後に設営を手伝います。', False),
    ('日曜日の午後は予定を入れない。', '日曜午後にイベントの準備に参加します。', False),
    ('水曜の午前中は空けておきます。', '水曜日の午前は受付を担当します。', False),
    ('日曜の午後は空けておきたい。', '土曜の午後に設営を手伝います。', True),
    ('日曜の午後は空けておきたい。', '日曜日の午前中は受付を担当します。', True),
    ('日曜の午後は空けておきたい。', '日曜の午後を空けて、午前中に設営を手伝います。', True),
    ('日曜の午後は空けておきたい。', '日曜の午後に設営を手伝うのは難しいと伝えます。', True),
    ('日曜の午後は空けておきたかった。', '日曜の午後に設営を手伝います。', True),
])
def test_keep_the_requested_time_free_without_blocking_the_whole_day(limit, step, allowed):
    req = _leave_choice_request('次に地域の行事の手伝いを頼まれたら、自分の時間も大事にしたい。', limit)
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_three_forecasts_of_the_same_habit_do_not_describe_different_futures():
    prepared, value = _read_draft()
    for row, habit in zip(value['scenarios'], (
        '毎回、相手の意見を聞く人になります。',
        '日頃から、相手の意見を聞く自分になります。',
        'いつも、相手の意見を聞く人になる。',
    ), strict=True):
        step = row['nodes'][1]
        step['text'] = step['text'].split('。')[0] + '。' + habit
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('habit, allowed', [
    ('後輩は私の助言がなくても考えられる人になります。', False),
    ('相手も一人で決められる人になる。', False),
    ('あなたが望む自分になれます。', False),
    ('後輩に手を貸す自分が好きになります。', False),
    ('自分が好きになれるはずです。', False),
    ('後輩が自分の考えを話すまで待つ人になります。', True),
    ('自分の言葉で考えられる人になるかどうかを相手に尋ねます。', True),
])
def test_an_imagined_self_is_not_a_prediction_about_others_or_a_verdict(habit, allowed):
    prepared, value = _read_draft()
    value['scenarios'][0]['nodes'][1]['text'] = '読み手として気づいたことを一つ伝えます。' + habit
    outcome = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert outcome.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def _feedback_options(peer):
    prepared = if_route.prepare_if_model_request(_leave_choice_request(
        f'{peer}が作文を自分で考える時間を大切にしたい。', f'{peer}の代わりに作文を書き直したくない。'))
    value = packet(prepared)
    for row, (label, text) in zip(value['scenarios'], (
        ('話し合いを提案する自分', f'何を伝えたいか話し合おうと提案し、書くことは{peer}に任せる。'),
        ('本人の判断に委ねる自分', f'納得した形に仕上げてほしいと伝え、添削はせずに{peer}に委ねる。'),
        ('見守る自分', f'相談の時期は{peer}が決めるように伝える。'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = text
        row['frictions'] = [f'{peer}が孤立して悩む様子を見守る心の負担']
    return prepared, value


def _volunteer_options():
    req = _leave_choice_request('次に清掃活動の手伝いを頼まれたら、自分の時間も大事にしたい。',
                                '友人と過ごす水曜日の午前中は空けておきたい。')
    prepared = if_route.prepare_if_model_request(req)
    value = packet(prepared)
    for row, (label, text) in zip(value['scenarios'], (
        ('友人と一緒に活動する自分', '友人と清掃活動に一緒に参加し、水曜日の午前中は友人との時間を守る。'),
        ('時間を分ける自分', '水曜の午後は友人と過ごし、清掃活動の手伝いは金曜の朝に回す。'),
        ('今回は断る自分', '清掃活動を手伝う代わりに、友人と過ごす水曜日の午前中を空けておく。'),
    ), strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = text
    return prepared, value


@pytest.mark.parametrize('review', [True, False])
def test_imagine_three_habits_from_one_step_each_only_when_each_role_is_supported(review):
    prepared, value = _feedback_options('友だち') if review else _volunteer_options()
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    readings = ('相手が伝えたいこと', 'どこまで書き直せば完成か', 'どの段階で人の目を借りるか') if review else (
        '友人に聞きます', '金曜の朝', '先約に数える')
    for row, raw, criterion in zip(rows, value['scenarios'], readings, strict=True):
        assert row['visible_label'] == raw['label']
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert criterion in row['nodes'][1]['visible_label'] and row['nodes'][1]['visible_label'].endswith('？')
    assert '孤立して悩む' not in stored['content_text']
    assert '水曜の午後' not in stored['content_text']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=rows[0]['scenario_ref'], selection_source=source('selected', rows[0]['scenario_ref']),
        saved_at='2026-12-13T12:48:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('conflict', ['timing', 'peer', 'duplicate', 'label', 'takeover'])
def test_contradictory_or_unsupported_single_actions_cannot_be_replaced_with_a_new_route(conflict):
    prepared, value = _volunteer_options() if conflict == 'timing' else _feedback_options('先輩')
    first, second, third = value['scenarios']
    if conflict == 'timing':
        second['nodes'][1]['text'] = '友人に伝え、清掃活動の手伝いは水曜の午前に回す。'
    elif conflict == 'peer':
        first['nodes'][1]['text'] = first['nodes'][1]['text'].replace('先輩', '後輩')
    elif conflict == 'duplicate':
        first['nodes'][1]['text'] = second['nodes'][1]['text']
    elif conflict == 'label':
        third['label'] = '対話を提案する自分'
    else:
        third['nodes'][1]['text'] = '先輩の代わりに作文を書き直し、相談の時期は先輩が決めるよう促す。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_an_unrelated_goal_cannot_be_replaced_by_a_habit_from_a_condition_alone():
    prepared, value = _feedback_options('同僚')
    other = replace(prepared.request, branch_intent=source('wish', '同僚と分担する範囲を決めたい。'))
    changed = if_route.prepare_if_model_request(other)
    result = if_route.admit_if_model_response(changed, response(changed, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def _everyday_options(wish, limit, options):
    prepared = if_route.prepare_if_model_request(_leave_choice_request(wish, limit))
    value = packet(prepared)
    for row, (label, step, unknown) in zip(value['scenarios'], options, strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown + 'かは分かりません。'
        row['frictions'] = []
        row['unmodelled_factors'] = [unknown + 'かどうか']
    return prepared, value


def _time_for_two_activities():
    return _everyday_options('勉強しながら、好きな本を読む時間も持ちたい。', '夜更かしは避けたい。', (
        ('好きなことの時間を先に取る自分', '先に本を読む時間を確保し、残った時間で勉強します。', 'その日に何時間使える'),
        ('体調に合わせて決める自分', 'その日の体調に合わせて、勉強と読書に使う時間を決めます。', '両方の時間を取れる'),
        ('日を分ける自分', '勉強する日と本を読む日を分けます。', '別の日に時間を取れる'),
    ))


def _talk_about_music():
    return _everyday_options('音楽が好きな人と、お互いの好きな曲について話したい。', '相手にうまく説明することを求めない。', (
        ('相手の話を先に聞く自分', '好きな曲を相手に尋ねてから、自分の好きな曲を伝えます。', '話す時間がある'),
        ('自分から話す自分', '自分の好きな曲を伝え、ほかの人にも好きな曲を尋ねます。', '聞き合う時間が取れる'),
        ('二人で違いを見つける自分', '自分と相手が選んだ曲の共通点や違いを一緒に探します。', '二人とも聴いた曲がある'),
    ))


@pytest.mark.parametrize('case, differences', (
    (_time_for_two_activities, ('本を読む時間を予定の一つに', 'その日の体調に目を向ける', '何日かに分けて')),
    (_talk_about_music, ('まず相手の話に', 'まず自分のことを', '一緒に考えるきっかけ')),
))
def test_three_short_steps_describe_whose_words_or_which_time_come_first(case, differences, monkeypatch):
    prepared, value = case()
    raw = response(prepared, value)
    # Older sets can have the same raw receipt and display only the action.
    with monkeypatch.context() as old:
        old.setattr(if_route, '_ways_of_deciding', lambda packet, **kw: None)
        previous = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    stored = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert previous['model_receipt'] == stored['model_receipt']
    assert previous['safe_projection']['projection_of'] != stored['safe_projection']['projection_of']
    for version in (previous, stored):
        assert if_route.from_storage(version, authenticated_owner_scope=OWNER).to_storage() == version
    for row, before, feature in zip(stored['safe_projection']['scenarios'],
                                    previous['safe_projection']['scenarios'], differences, strict=True):
        assert row['visible_label'] == before['visible_label']
        assert row['required_conditions'] == before['required_conditions']
        assert row['nodes'][2] == before['nodes'][2]
        step = row['nodes'][1]
        assert step['origin'] == 'SIMULATED_EXTENSION'
        assert step['visible_label'].startswith(before['nodes'][1]['visible_label'])
        assert feature in step['visible_label'] and step['visible_label'].endswith('？')
    assert stored['bundle']['epistemic_partition'] == 'HYPOTHETICAL'
    assert '自分でいたいですか？' in stored['content_text']


@pytest.mark.parametrize('action', [
    '好きな曲を相手に尋ねたかった。',
    '好きな曲を相手に尋ねず、自分の好きな曲を伝えます。',
    '好きな曲を相手に尋ねてから、自分の好きな曲を伝えるのはやめます。',
    '自分の好きな曲を伝えてから、相手にも好きな曲を尋ねます。',
    '相手に「好きな曲を尋ねてから自分の好きな曲を話す」と伝えます。',
])
def test_a_title_alone_does_not_create_a_habit_or_change_the_order_of_speaking(action):
    prepared, value = _talk_about_music()
    value['scenarios'][0]['nodes'][1]['text'] = action
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.artifact.to_storage()['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] == action


def _what_to_show(item='写真', verb='撮る', work='撮った写真'):
    return _everyday_options(f'休日に{item}を{verb}時間も、休む時間も大切にしたい。',
        f'{work}を人に見せるかどうかは自分で決めたい。', (
            ('後で見せるか決める自分', f'{item}を{verb}ことも休むことも自分で決める。'
             f'{work}は棚にしまい、見せるか判断するまで置いておく。', '翌日時間が取れる'),
            ('今回は誰にも見せない自分', '自分だけの時間に集中して、誰にも見せない。', '時間が取れる'),
            ('家族にだけ見せる自分', f'朝はゆっくり休むが、午後は家族にだけ見せるために{item}を{verb}。', '予定が合う'),
        ))


def _speaking_and_listening(topic='舞台の照明', avoid='最後の場面'):
    return _everyday_options('自分の感想も伝えながら、相手の見方も聞きたい。',
        f'まだ観ていない人に{avoid}を話したくない。', (
            ('相手の話を聞く自分', '自分の感想は短く話して、相手の見方を聞きます。', '話す時間がある'),
            ('一つのことに注目する自分', f'{topic}について話し、{avoid}に触れることを避けます。', '話せる'),
            ('率直に話す自分', '自分の感想を素直に伝え、相手の見方にも耳を傾けます。', '順番が回ってくる'),
        ))


@pytest.mark.parametrize('case, specifics, details', [
    (_what_to_show, (), ('撮った写真はいったんしまいます', '今回は撮った写真を誰にも見せません', '家族にだけ見せるつもりで写真を撮る')),
    (_what_to_show, ('詩', '書く', '書いた詩'), ('書いた詩はいったんしまいます', '今回は書いた詩を誰にも見せません', '家族にだけ見せるつもりで詩を書く')),
    (_speaking_and_listening, (), ('感想は短く', '舞台の照明', '最後の場面には触れず')),
    (_speaking_and_listening, ('映画の音楽', 'ラスト'), ('相手の話に耳を傾ける', '映画の音楽', 'ラストには触れず')),
])
def test_the_person_chooses_how_much_to_share_and_whose_view_to_hear(case, specifics, details):
    prepared, value = case(*specifics)
    for row in value['scenarios']:
        row['unmodelled_factors'] = ['参加者がその日に会えない事実']
        row['frictions'] = ['人に話せないという決意を守り続ける精神的な手間']
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert '会えない事実' not in stored['content_text'] and '精神的な手間' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, detail in zip(stored['safe_projection']['scenarios'], details, strict=True):
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert row['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        assert row['nodes'][1]['visible_label'].endswith('？')
        assert detail in row['nodes'][1]['visible_label']
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('chosen', ref),
            saved_at='2026-12-13T13:18:00+00:00').to_storage()
        assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('action, allowed', [
    ('まだ観ていない人に最後の場面を話します。', False),
    ('みんなにも最後の場面を伝えます。', False),
    ('全員に最後の場面について話し、質問を募ります。', False),
    ('もう観た人に最後の場面を話します。', True),
    ('まだ観ていない人に最後の場面を話さず、好きな曲を伝えます。', True),
    ('まだ観ていない人に音楽について話します。', True),
])
def test_a_requested_limit_on_sharing_depends_on_both_the_audience_and_the_topic(action, allowed):
    prepared, value = _speaking_and_listening()
    value['scenarios'][0]['nodes'][1]['text'] += action
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('variation', ['different-person', 'different-goal', 'false-title', 'same-choice'])
def test_do_not_infer_three_ways_of_sharing_from_a_single_inconsistent_detail(variation):
    prepared, value = _what_to_show()
    first, second, third = value['scenarios']
    if variation == 'different-person':
        third['nodes'][1]['text'] = '家族に見せるかどうかは、友人に決めてもらう。'
    elif variation == 'different-goal':
        prepared = if_route.prepare_if_model_request(replace(prepared.request,
            branch_intent=source('goal', '写真を撮る時間を減らして、趣味を変えたい。')))
    elif variation == 'false-title':
        first['label'] = 'その場で必ず見せる自分'
        first['nodes'][1]['text'] = '写真を撮ることも休むことも自分で決める。撮った写真を送る。'
    else:
        first['nodes'][1]['text'] = second['nodes'][1]['text']
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    if variation in ('same-choice', 'different-person'):
        assert out.status is EngineStatus.QUESTION_PENDING
    else:
        assert out.status is EngineStatus.GENERATED
        assert '人に見せずに創作する自分' not in out.artifact.to_storage()['content_text']


def _same_reply_cases():
    return _everyday_options('次に係を頼まれたら、返事を保留したい。何を基準に答えるか考えたい。',
                              '翌日までに自分から返事をしたい。', (
        ('やってみたいことを選ぶ自分', '「少し待ってください。明日までにこちらから返事をします」と伝えます。'
         '次に迷ったときも、自分がその役目をやってみたいかを確かめます。', '役目の内容を聞ける'),
        ('助け合い方を考える自分', '「少し待ってください。明日までにこちらから返事をします」と伝えます。'
         '誰かの役に立ちたいとき、ほかの人とどこまで分担できるかを相談します。', '分担を相談できる'),
        ('先約を大切にする自分', '「少し待ってください。明日までにこちらから返事をします」と伝えます。'
         '先に入れた予定を動かさずに時間を取れるかを考えます。', '予定を確認できる'),
    ))


def _same_attendance_cases():
    return _everyday_options('次の勉強会には参加したい。どんな気持ちで参加したいか考えたい。',
                              '勉強会の後はまっすぐ帰りたい。', (
        ('自分の関心を確かめる自分', '勉強会に参加します。次の機会にも自分で調べたいことを一つ持っていきます。', '関連する資料がある'),
        ('人の話を聞く自分', '勉強会に参加します。誰かの話を聞くたび、自分との見方の違いを考えます。', '話せる時間がある'),
        ('日々の暮らしに生かす自分', '勉強会に参加します。毎回、暮らしの中で試せることを一つ選びます。', '準備が間に合う'),
    ))

@pytest.mark.parametrize('factory', [_same_reply_cases, _same_attendance_cases])
def test_the_same_first_action_can_lead_to_different_views_of_self(factory):
    prepared, value = factory()
    assert prepared.messages()[0]['content'].endswith(if_route._IF_SAME_ACTION)
    receipt = response(prepared, value)
    outcome = if_route.admit_if_model_response(prepared, receipt)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert stored['bundle']['epistemic_partition'] == 'HYPOTHETICAL'
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for shown, raw in zip(stored['safe_projection']['scenarios'], value['scenarios'], strict=True):
        assert shown['visible_label'] == raw['label']
        assert shown['required_conditions'] == [prepared.request.constraints[0].text]
        assert shown['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        words = shown['nodes'][1]['visible_label']
        assert raw['nodes'][1]['text'].rsplit('。', 2)[-2] in words
        assert words.endswith('？')
        assert '明日までにこちらから返事をします' in words or '勉強会の後はまっすぐ帰ります' in words
        assert shown['nodes'][2]['visible_label'] == raw['nodes'][2]['text']
        ref = shown['scenario_ref']
        saved = if_route.save_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('choice', ref),
            saved_at='2026-12-13T13:41:15+00:00').to_storage()
        assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    if factory is _same_reply_cases:
        assert '好きだと思えるところ' in stored['content_text']
        assert '人と関わる自分を、どう思いますか' in stored['content_text']
        assert 'そうありたいと思いますか' in stored['content_text']


@pytest.mark.parametrize('other, accepted', [
    ('次に迷ったときも、先約を確かめる人になります。', False),
    ('自分がやりたいかを確認します。', True),
    ('この先も、先約を確認するようにします。', False),
    ('これからも、先約をたしかめる。', False),
    ('次回も、先約を確かめないことにします。', True),
    ('部長として、先約を確かめます。', True),
    ('忙しいときも、先約を確かめます。', True),
])
def test_similar_phrasing_must_keep_distinct_roles_limits_and_negation(other, accepted):
    prepared, value = _same_reply_cases()
    first, second, _ = value['scenarios']
    first['nodes'][1]['text'] = '明日までに返事をします。毎回、先約を確かめます。'
    second['nodes'][1]['text'] = '明日までに連絡すると伝えます。' + other
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if accepted else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('answer, allowed', [
    ('その場で引き受けます。', False),
    ('明後日、こちらから返事をします。', False),
    ('返事は数日後にします。', False),
    ('友達から連絡があるまで返事を待ちます。', False),
    ('明日までにこちらから連絡します。', True),
    ('明後日の予定を見てから、明日までに自分から返事をします。', True),
    ('その場で引き受けるのは待って、明日までに返事をします。', True),
])
def test_a_concrete_reply_time_applies_to_the_reply_itself(answer, allowed):
    prepared, value = _same_reply_cases()
    value['scenarios'][1]['nodes'][1]['text'] = answer + '分担できることがあるかを確かめます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('step, allowed', [
    ('勉強会に参加せずに帰ります。', False),
    ('勉強会の後は店に立ち寄る。', False),
    ('勉強会の後は一緒にお茶を飲む。', False),
    ('勉強会が終わった後に寄ることはせず、家に帰ります。', True),
    ('勉強会に参加して、終わったら家に帰ります。', True),
    ('勉強会の後は帰宅してからお茶を飲む。', True),
])
def test_choosing_to_participate_and_go_home_directly_applies_to_all_options(step, allowed):
    prepared, value = _same_attendance_cases()
    value['scenarios'][1]['nodes'][1]['text'] = step + 'ほかの人との見方の違いに注目します。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('wish', [
    '次の会に参加するかどうかを考えたい。',
    'まだ参加したいかは決まっていません。どんな役目を選ぶか考えたい。',
    '今回は参加したくない。どう言うか考えたい。',
    '会に参加したい。日程を考えたい。',
])
def test_unsettled_or_unrelated_purposes_do_not_get_the_same_action_instruction(wish):
    prepared = if_route.prepare_if_model_request(_leave_choice_request(wish, '家族の予定は変えない。'))
    assert if_route._IF_SAME_ACTION not in prepared.messages()[0]['content']


def test_saved_receipt_and_in_flight_request_keep_the_previous_same_action_prompt():
    current, value = _same_reply_cases()
    messages = current.messages()
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_SAME_ACTION)
    before = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(current.request), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(before, value)
    assert if_route.prepare_if_model_request(current.request, response=receipt) == before
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    old = if_route.admit_if_model_response(before, receipt).artifact.to_storage()
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    assert old['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] == value['scenarios'][0]['nodes'][1]['text']


@pytest.mark.parametrize('repeated', [False, True])
def test_the_shared_trip_home_is_not_the_reason_for_going(repeated):
    prepared, value = _same_attendance_cases()
    motives = ['今まで知らなかったことを学びたい', 'ほかの人の考えを聞きたい', '日々の暮らしで新しいことを試したい']
    if repeated:
        motives[1] = motives[0]
    for row, motive, suffix in zip(value['scenarios'], motives, ('から', 'ので', 'ので'), strict=True):
        row['nodes'][1]['text'] = motive + suffix + '、勉強会に参加します。勉強会の後はまっすぐ帰ります。'
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    if repeated:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        return
    stored = out.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, motive in zip(stored['safe_projection']['scenarios'], motives, strict=True):
        text = row['nodes'][1]['visible_label']
        assert f'「{motive}」という思い' in text
        assert text.count('まっすぐ帰ります') == 1 and text.endswith('？')


def _delayed_answer():
    return _everyday_options('同僚から研修に誘われたら、その場では返事を保留したい。何を確かめて答えるか考えたい。',
                              '翌日までに自分から返事をしたい。', (
        ('自分の時間を取る自分', '「自分の予定を確認してから、明日中に答えたい」と言い、その時間を自分のために使う。', '返事ができる'),
        ('準備をする自分', '研修の日程や費用をメモし、翌日朝に同僚に連絡する。', '日程が決まる'),
        ('相手に伝える自分', '「今すぐは決められないが、明日中に必ず返事する」と伝え、その間自分の優先順位を整理する。', '予定を確認できる'),
    ))


def _playing_together():
    return _everyday_options('次のバンドのリハーサルには参加したい。何を大切にするか考えたい。',
                              'リハーサルの後はまっすぐ帰りたい。', (
        ('最後まで見届ける自分', '自分の出番が終わったら楽器を置く。ほかの人が演奏するのを見守る。', '周りが気にする'),
        ('周りと音を合わせる自分', 'ほかの人のリズムに自分の音を合わせる。自分のパートを遅らせる。', 'ほかの人が許してくれる'),
        ('静かに聴く自分', '休符でもほかの楽器に耳を澄ませる。譜面を一度も見ないで演奏する。', '譜面を見ずに演奏できる'),
    ))


@pytest.mark.parametrize('fixture, ideas', [
    (_delayed_answer, ('どう過ごしたかったか', '研修の日程や費用', 'いつまでに答えられるか')),
    (_playing_together, ('役目を終えたあとも', '自分が加わると全体がどう変わるか', 'ほかの人がどんな工夫をしているか')),
])
def test_keep_three_concrete_reasons_without_inventing_feelings_or_conditions(fixture, ideas):
    prepared, value = fixture()
    for scenario in value['scenarios']:
        scenario['frictions'] = ['自分の手間']
        scenario['unmodelled_factors'] = ['相手の焦り']
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for absent in ('相手の焦り', '譜面を一度も', '自分の手間', 'パートを遅らせる', '周りが気にする', '許してくれる'):
        assert absent not in stored['content_text']
    for row, focus in zip(stored['safe_projection']['scenarios'], ideas, strict=True):
        words = row['nodes'][1]['visible_label']
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert words.endswith('？') and focus in words
        assert '翌朝' in words or '明日中' in words or 'リハーサルが終わったらまっすぐ帰ります' in words
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-13T13:47:15+00:00').to_storage()
        assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('mismatch', ['event', 'detour', 'intent'])
def test_unsupported_roles_and_conflicting_actions_cannot_be_recast_as_compatible(mismatch):
    prepared, value = _delayed_answer() if mismatch == 'event' else _playing_together()
    if mismatch == 'event':
        node = value['scenarios'][1]['nodes'][1]
        node['text'] = node['text'].replace('研修', '遠足')
    elif mismatch == 'detour':
        value['scenarios'][1]['nodes'][1]['text'] += 'リハーサルの後はカフェに寄る。'
    else:
        prepared = if_route.prepare_if_model_request(replace(prepared.request,
            branch_intent=source('wish', '次の演劇のリハーサルには参加したい。何を大切にするか考えたい。')))
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


def _different_outings():
    prepared, value = _everyday_options('家族と出かける日を決めたい。', '今の予定を変えたくない。', (
        ('家族と日程を相談する自分', 'みんなの予定を確認して、家族と日程を相談します。', '全員の都合が合う'),
        ('初めての体験を選ぶ自分', '新しいことに挑戦したいので、体験会のある日を候補にします。', '申し込みが間に合う'),
        ('天気に合わせて出かける日を決める自分', '天気予報を目安に、公園に行く日を選びます。', '候補日の予報が出ている'),
    ))
    value['scenarios'][0]['frictions'] = ['みんなの予定を確認する時間']
    return prepared, value

def test_first_actions_include_the_personal_cost_stated_reason_or_decision_criterion():
    prepared, value = _different_outings()
    receipt = response(prepared, value)
    assert if_route._IF_DISTINCT_REASONS in prepared.messages()[0]['content']
    out = if_route.admit_if_model_response(prepared, receipt)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, raw, key in zip(stored['safe_projection']['scenarios'], value['scenarios'],
            ('みんなの予定を確認する手間も含めて', '「新しいことに挑戦したい」', '天気予報を目安にする'), strict=True):
        assert row['visible_label'] == raw['label']
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        assert row['frictions'] == raw['frictions']
        assert row['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        assert key in row['nodes'][1]['visible_label'] and row['nodes'][1]['visible_label'].endswith('？')
        assert row['nodes'][2]['visible_label'] == raw['nodes'][2]['text']
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-13T14:03:00+00:00').to_storage()
        assert saved['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('changed', ['effort', 'title', 'negative', 'quotation'])
def test_do_not_imagine_putting_in_an_effort_that_the_step_did_not_include(changed):
    prepared, value = _different_outings()
    row = value['scenarios'][0]
    if changed == 'effort':
        row['frictions'] = ['家族の予算を確認する手間']
    elif changed == 'title':
        row['label'] = '連絡する相手を選ぶ自分'
    elif changed == 'quotation':
        row['nodes'][1]['text'] = '「みんなの予定を確認して」と日程の担当者に伝えます。'
    else:
        row['nodes'][1]['text'] = 'みんなの予定を確認せずに、家族と日程を相談します。'
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.artifact.to_storage()['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] == row['nodes'][1]['text']


@pytest.mark.parametrize('limit, proposed, okay', [
    ('睡眠時間は削りたくない。', '睡眠時間を30分削って、読みます。', False),
    ('睡眠時間は削りたくない。', '睡眠時間を削るのはやめます。', True),
    ('睡眠時間は削りたくない。', '睡眠時間は削らずに、読みます。', True),
    ('睡眠時間は削りたくない。', '移動時間を削って勉強します。', True),
    ('相手の話を途中で遮りたくない。', '相手の話を途中で遮ります。', False),
    ('相手の話を途中で遮りたくない。', '相手の話を遮らずに聞きます。', True),
    ('家族の写真を公開したくない。', '家族の写真を公開して、紹介します。', False),
    ('家族の写真を公開したくない。', '料理の写真を公開します。', True),
    ('用事を増やしたくない。', '新しい用事を増やします。', False),
    ('休日の予定は変えたくない。', '休日の予定を少し変えます。', False),
    ('休日の予定は変えたくなかった。', '休日の予定を変えます。', True),
])
def test_negative_wish_is_about_the_explicit_action_and_its_object(limit, proposed, okay):
    prepared = if_route.prepare_if_model_request(_leave_choice_request('日々の過ごし方を考えたい。', limit))
    value = packet(prepared)
    value['scenarios'][0]['nodes'][1]['text'] = '手帳で予定を確かめます。' + proposed
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if okay else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('one, two, distinct', [
    ('まず相手の話に耳を傾けます。', '最初に相手の話を聞く。', False),
    ('まず相手の話に耳を傾けます。', '最初に相手の話を書き留める。', True),
    ('自分の意見を述べます。', '自分の意見を伝える。', False),
    ('自分の意見を述べます。', '友達の意見を伝える。', True),
    ('予定を確かめます。', '次も迷ったら、予定を確認する。', False),
    ('次に迷ったら、参加したいかを確認します。', '参加したいかどうかを確かめる。', False),
    ('自分の意見を話します。', 'その日は自分の意見を話さない。', True),
])
def test_a_different_heading_does_not_hide_a_paraphrase_of_a_single_action(one, two, distinct):
    prepared, value = _different_outings()
    for row, text in zip(value['scenarios'][:2], (one, two), strict=True):
        row['nodes'][1]['text'] = text
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is (EngineStatus.GENERATED if distinct else EngineStatus.QUESTION_PENDING)


def test_open_choices_frozen_before_the_decision_criterion_prompt_keep_their_action_only():
    current, value = _different_outings()
    messages = current.messages()
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_DISTINCT_REASONS)
    before = replace(current, request_ref='analysis-if-request:' + commitment(
        [if_route.if_request_binding(current.request), json.loads(current.base_seed_json), messages])[7:],
        messages_json=if_route._json(messages))
    receipt = response(before, value)
    assert if_route.prepare_if_model_request(current.request, response=receipt) == before
    assert if_route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    old = if_route.admit_if_model_response(before, receipt).artifact.to_storage()
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    assert old['safe_projection']['scenarios'][0]['nodes'][1]['visible_label'] == value['scenarios'][0]['nodes'][1]['text']


def test_different_actions_and_distinct_closing_questions_cannot_mask_the_same_basis():
    prepared, value = _different_outings()
    value['scenarios'][1]['nodes'][1]['text'] = '天気予報を手がかりに、家族で行く場所を決めます。'
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


def _hearing_each_other():
    return _everyday_options('家族会議で自分の意見を伝えながら、家族の話を最後まで聞きたい。',
                              '家族の話を遮りたくない。', (
        ('自分から短く伝える自分', '私の意見を短く話してから、家族の意見を最後まで聞く。', '家族が完全に理解する'),
        ('二人の意見をつなぐ自分', '家族の話を受け止め、自分の考えを補足として添える。', '意見が完全に一致する'),
        ('最後まで聞く自分', '家族の話を最後まで聞き、その後自分の考えを述べる。', '家族が自分の意見を支持する'),
    ))


def _keeping_time_for_sleep():
    return _everyday_options('自宅で英語の学習を続けたい。', '睡眠時間を削りたくない。', (
        ('集中する自分', '通勤中と寝る前の15分だけを使い、通知を切る。', '睡眠時間が削れる'),
        ('少しずつ続ける自分', '朝食中の3分だけ単語を読み、睡眠時間を削らずに続ける。', '英語を覚えられる'),
        ('まとめて取り組む自分', '休日の午前中にまとめて勉強し、平日は睡眠を優先する。', '学んだことが身につく'),
    ))


@pytest.mark.parametrize('fixture, focuses', [
    (_hearing_each_other, ('話せる時間を残しておく', '両方の考えを生かせるところ', '自分の考えが先にまとまっていても')),
    (_keeping_time_for_sleep, ('自宅で英語の学習', '自宅での朝食中に3分だけ', '休日の午前中に自宅で')),
])
def test_repeated_choices_remain_inside_the_two_priorities_in_the_persons_words(fixture, focuses):
    prepared, value = fixture()
    value['scenarios'].reverse()
    receipt = response(prepared, value)
    out = if_route.admit_if_model_response(prepared, receipt)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for absent in ('完全に', '支持する', '通勤', '睡眠時間が削れる'):
        assert absent not in stored['content_text']
    for row, focus in zip(stored['safe_projection']['scenarios'], reversed(focuses), strict=True):
        step = row['nodes'][1]
        assert step['origin'] == 'SIMULATED_EXTENSION' and step['visible_label'].endswith('？')
        assert focus in step['visible_label']
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        ref = row['scenario_ref']
        chosen = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-13T14:03:00+00:00').to_storage()
        assert if_route.from_storage(chosen, authenticated_owner_scope=OWNER).to_storage() == chosen


@pytest.mark.parametrize('fixture, other', [
    (_hearing_each_other, '自分の意見を伝えずに、家族の話を最後まで聞きたい。'),
    (_keeping_time_for_sleep, '自宅で数学の学習を続けたい。'),
    (_keeping_time_for_sleep, '自宅で英語の練習を続けたい。'),
    (_keeping_time_for_sleep, '自宅で英語の学習を続けたい。週末は勉強したくない。'),
])
def test_same_limit_does_not_allow_reusing_a_proposal_for_a_different_intention(fixture, other):
    prepared, value = fixture()
    prepared = if_route.prepare_if_model_request(replace(prepared.request, branch_intent=source('wish', other)))
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


def test_incomplete_set_cannot_move_a_home_activity_to_the_commute():
    prepared, value = _keeping_time_for_sleep()
    value['scenarios'][1]['nodes'][1]['text'] = '朝食中に英語の本を読む。'
    out = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


def _voluntary_group():
    return _everyday_options('近所の人と読書会を続けたい。何を大事にするか考えたい。','感想を言うかどうかは、一人ひとりに任せたい。',(
        ('違う意見に耳を傾ける自分','気になった場面を一つ紹介します。次も迷ったら、違う意見に耳を傾けます。','会場で本を開ける'),
        ('一人で考える時間を取る自分','最初に各自で読み返す時間を取ります。感想を聞く前に自分の考えを整理します。','時間を取れる'),
        ('次の本を一緒に選ぶ自分','次に読みたい本を提案します。次の本はみんなで相談して選びます。','候補の本が見つかる')))


@pytest.mark.parametrize('substitute', [
    '家族が私を好きになります。',
    '近所の人が必ず喜んでくれます。',
    'こういう自分が好きなので、こうなりたいはずです。',
    'この自分が好きなので、これからもこうありたいと思うでしょう。',
    '全員に感想を言ってもらいます。',
    '感想は一人ずつ必ず発表します。',
    '全員の発言を必須にします。',
])
def test_voluntary_expression_respects_the_listener_and_leaves_evaluation_open(substitute):
    prepared, value = _voluntary_group()
    value['scenarios'][1]['nodes'][1]['text'] = '最初に各自で読み返す時間を取ります。' + substitute
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('previous', [True, False])
def test_listening_does_not_require_taking_a_turn_and_old_inflight_prompts_replay(previous):
    prepared, value = _voluntary_group()
    messages = prepared.messages()
    assert '聞くだけの人がいても成立する' in messages[0]['content']
    if previous:
        messages[0]['content'] = messages[0]['content'].replace(if_route._IF_VOLUNTARY_VOICE, '')
        key = commitment([if_route.if_request_binding(prepared.request), json.loads(prepared.base_seed_json), messages])[7:]
        prepared = replace(prepared, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    receipt = response(prepared, value)
    replay = if_route.prepare_if_model_request(prepared.request, response=receipt)
    assert replay.messages() == messages
    result = if_route.admit_if_model_response(replay, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, original in zip(stored['safe_projection']['scenarios'], value['scenarios'], strict=True):
        assert row['nodes'][1]['visible_label'].startswith(original['nodes'][1]['text'])
        assert row['nodes'][1]['visible_label'].endswith('？')
        assert row['required_conditions'] == ['感想を言うかどうかは、一人ひとりに任せたい。']


@pytest.mark.parametrize('line', [
    '参加者全員に感想を聞いてみます。', '全員に発言してもらう必要はありません。',
    '全員に感想を言ってもらうかどうか、司会の人に聞きます。', '希望者に感想を言ってもらいます。',
])
def test_optional_voice_keeps_an_invitation_or_a_question(line):
    assert not if_route._requires_everyone_to_speak(line)
    assert not if_route._leaves_speaking_optional(['発言する時間は参加者本人に任せたい。'])
    assert if_route._leaves_speaking_optional(['発言は任意にしたい。'])


def _reading_pace(event='輪読会'):
    return _everyday_options(f'友人と{event}を開きたい。', '発言は任意にしたい。', (
        ('聞き役の自分', f'{event}で各自のペースで読み、必要なら短く話す。', '参加者が満足できる'),
        ('場を作る自分', f'{event}は自由な会話にして、発言の義務を撤廃する。話す内容は流れに任せる。', '全員が喜ぶ'),
        ('最小限の自分', f'{event}では読書に絞り、話すかどうかは自由にする。', '全員が満足する')))


def _home_practice(language='フランス語'):
    return _everyday_options(f'自宅で{language}の練習を続けたい。', '寝る時間は削りたくない。', (
        (f'朝に{language}を話す自分', f'起床後に{language}の練習をする。', '習慣になる'),
        (f'夜に{language}を浸る自分', f'夜は{language}の短い話を聞く。', '睡眠の質が上がる'),
        (f'通勤路で{language}を覚える自分', 'すきま時間に単語を復習する。通勤電車で見た風景に結びつける。', '成果が出る')))


@pytest.mark.parametrize('fixture, words, excluded', [
    (_reading_pace, ('希望する人', '聞くだけ', '一緒に読む'), ('最小限', '義務', '全員が')),
    (_home_practice, ('朝の支度', '短い話を聞きます', '目に入ったもの'), ('通勤', 'を浸る', '睡眠の質')),
])
def test_each_repeated_action_keeps_the_setting_on_the_map_and_saved_choice(fixture, words, excluded):
    prepared, value = fixture()
    value['scenarios'].reverse()
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, focus in zip(stored['safe_projection']['scenarios'], reversed(words), strict=True):
        visible = json.dumps(row, ensure_ascii=False)
        assert not any(word in visible for word in excluded)
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        action = row['nodes'][1]
        assert action['origin'] == 'SIMULATED_EXTENSION' and focus in action['visible_label']
        assert action['visible_label'].endswith('？')
        assert row['nodes'][0]['origin'] == 'OBSERVED_ANCHOR' and row['nodes'][2]['origin'] == 'UNKNOWN'
        ref = row['scenario_ref']
        chosen = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-15T01:00:00+00:00').to_storage()
        assert if_route.from_storage(chosen, authenticated_owner_scope=OWNER).to_storage() == chosen


@pytest.mark.parametrize('problem', ['language', 'missing', 'forced', 'duplicate', 'different place'])
def test_no_completion_by_filling_an_absent_or_conflicting_choice(problem):
    prepared, value = _reading_pace() if problem == 'forced' else _home_practice()
    rows = value['scenarios']
    if problem == 'language':
        rows[1]['nodes'][1]['text'] = '寝る前にドイツ語の短い物語を聴く。'
    if problem == 'missing':
        rows[1]['nodes'][1]['text'] = '夜はどうするか考えてみます。'
    if problem == 'forced':
        rows[1]['nodes'][1]['text'] += '全員に発言してもらいます。'
    if problem == 'duplicate':
        rows[0]['nodes'][1]['text'] = rows[1]['nodes'][1]['text']
        rows[0]['label'] = rows[1]['label']
    if problem == 'different place':
        rows[2]['nodes'][1]['text'] = '通勤電車でしかできない方法で、空き時間に単語を復習する。景色と結びつける。'
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.artifact is None
