import asyncio
from dataclasses import replace
import hashlib
import json
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
import analysis_semantic_map as maps
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
    POOL_KEY, REVIEW_KEY, _selection, _strength, reconcile_admitted_structure_order, witnessed_axes,
)
from test_analysis_primary_structures import FIRST, OWNER, SECOND, scenario, v3_reading
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v13_separate_record_titles import wire


def test_actual_admitted_conditions_bind_exact_records_and_root_spans():
    prepared, plan, bodies = scenario(FIRST, SECOND, version='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    choices = v3_reading()
    bindings = []
    axes = core._read_primary_structures(prepared, material, nodes, [choices], retained=bindings)
    proof, = witnessed_axes(prepared, nodes, bindings, axes)
    originals = [member['original']['id'] for member in json.loads(prepared.source_snapshot_json)['members']]
    assert proof['records'] == sorted(originals)
    assert proof['contrasts'] == [dict(records=sorted(originals), roots=proof['roots'], different_choices=True)]
    assert len(proof['roots']) == 2 and all(ref.startswith('analysis-evidence:') for ref in proof['roots'])
    assert _strength(proof) == (1, 1)
    repeated = dict(proof, contrasts=proof['contrasts'] * 2)
    assert _strength(repeated) == (1, 1)


def witness(factor, *record_ids, contrasts=()):
    return dict(factor=factor, records=list(record_ids), roots=['range-' + record for record in record_ids],
        contrasts=[dict(records=[left, right], roots=['range-' + left, 'range-' + right], different_choices=opposite)
                   for left, right, opposite in contrasts])


def test_existing_slots_reorder_and_new_comparison_can_enrich_the_same_source_reading():
    first = witness('先に選べる', 'r1')
    second = witness('提出を守る', 'r2', 'r3', contrasts=[('r2', 'r3', True)])
    more_first = witness('先に選べる', 'r1', 'r4', contrasts=[('r1', 'r4', True)])
    third = witness('任せ方を決める', 'r5')
    assert _selection([third, second, more_first], [first, second]) == [(2, False), (1, True), (0, False)]


def test_same_written_choice_survives_reordered_conditions_and_legacy_source_witness():
    old = witness('手袋', 'r1', 'r2', contrasts=[('r1', 'r2', True)])
    choice = '苗の移動を引き受ける'
    old_group = dict(old, choice_group=choice)
    new_group = dict(witness('台車', 'r3', 'r4', 'r1', 'r2',
        contrasts=[('r3', 'r4', True), ('r1', 'r2', True)]), choice_group=choice)
    assert _selection([new_group], [old_group]) == [(0, False)]
    assert _selection([new_group], [old]) == [(0, False)]
    unrelated = dict(new_group, choice_group='植木鉢を運ぶ')
    assert _selection([unrelated], [old_group]) is None
    unproven = dict(old, contrasts=[])
    assert _selection([new_group], [unproven]) is None


def test_new_fourth_slot_has_to_beat_omitted_prior_witness_not_repeat_a_record():
    first = witness('先に選べる', 'r1', 'r2', contrasts=[('r1', 'r2', True)])
    second = witness('提出を守る', 'r3', 'r4', contrasts=[('r3', 'r4', True)])
    third = witness('任せ方を決める', 'r5', 'r6', contrasts=[('r5', 'r6', False)])
    tied = witness('人に任せる', 'r7', 'r8', 'r9',
                   contrasts=[('r7', 'r8', False), ('r7', 'r9', False)])
    stronger = witness('休む条件', 'r7', 'r8', contrasts=[('r7', 'r8', True)])
    overlapping = witness('違うタイトル', 'r5', 'r9', contrasts=[('r5', 'r9', True)])
    assert _selection([first, second, tied], [first, second, third]) is None
    assert _selection([first, second, overlapping], [first, second, third]) is None
    assert _selection([second, stronger, first], [first, second, third]) == [(2, True), (0, True), (1, False)]
    assert _selection([third, second, first, tied], [first, second, third]) == [(2, True), (1, True), (0, True)]
    assert _selection([third, second, first, stronger], [first, second, third]) == [(2, True), (1, True), (3, False)]


def test_private_predecessor_read_is_bound_to_exact_owner_and_saved_id(monkeypatch):
    expected = witness('そこまで引き受ける', 'r1')
    axis = dict(scope='in_this_record', title='結論', criterion='状況に合わせて選びます。',
                description='状況に合わせて選びます。この場面では手元を先に確かめました。', node_refs=['n1'])
    row = dict(id='00000000-0000-0000-0000-000000000005', content_json=dict(watashiMap=dict(
        wire_kind='watashi.map.v3', overview=dict(primary_structures=[axis]))))
    get = AsyncMock(return_value=httpx.Response(200, json=[{'proof': [expected]}]))
    monkeypatch.setattr('supabase_client.sb_get', get)
    assert asyncio.run(service._previous_plus_axes(OWNER, row)) == ([axis], [expected])
    assert get.await_args.args == ('/rest/v1/analysis_observed_artifacts',)
    assert get.await_args.kwargs['params'] == {'select': f'proof:private_evidence->graph->meaning_review->{REVIEW_KEY}',
        'id': 'eq.' + row['id'], 'user_id': 'eq.' + OWNER, 'source_profile': 'eq.cumulative.v1', 'limit': '1'}
    get.return_value = httpx.Response(200, json=[{'proof': None}])
    assert asyncio.run(service._previous_plus_axes(OWNER, row)) == ([axis], None)
    get.return_value = httpx.Response(200, json=[{'proof': [dict(expected, records=[])]}])
    with pytest.raises(service.HTTPException) as rejected:
        asyncio.run(service._previous_plus_axes(OWNER, row))
    assert rejected.value.status_code == 503


def admitted_map(prepared, plan, bodies, notes, relation):
    plan_wire = packet(prepared, [[[(i, note)]] for i, note in enumerate(notes, 1)])
    phases = []
    for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                           (plan_wire, wire(prepared, plan, bodies), relation), strict=True):
        messages = core.semantic_node_local_v4_messages(prepared, phase, plan=plan if phase != 'PLAN' else None,
            nodes=bodies if phase == 'RELATIONS' else None, direct_structure_reading=True)
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        phases.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
                           raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    authored = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    return maps.build_semantic_map(prepared, response(prepared, authored))[0]


@pytest.mark.parametrize('axis_count, grouped', [(1, False), (2, False), (3, False), (1, True)])
def test_additional_nonmatching_reason_preserves_the_supported_choice_contrast(axis_count, grouped):
    from analysis_plan_source_choices import WholeMapTitle

    groups = (
        ('取っ手を固定できたので、私は携帯ランタンを選んだ。',
         '取っ手を固定できなかったので、私は携帯ランタンを見送った。'),
        ('担当を代われたので、私は苗箱の運搬を引き受けた。',
         '担当を代われなかったので、私は苗箱の運搬を断った。'),
        ('壁に固定できたので、私は木の掲示枠を買った。',
         '壁に固定できなかったので、私は木の掲示枠を買わなかった。'),
    )
    prior = tuple(note for group in groups[:axis_count] for note in group)
    if grouped:
        prior += ('予備電池が入ったので、私は携帯ランタンを選んだ。',
                  '予備電池が入らなかったので、私は携帯ランタンを見送った。')
    notes = (*prior, '色が好みだったので、私は携帯ランタンを選んだ。')
    edges = [[f'n{i}', f'n{i + 1}'] for i in range(1, len(prior), 2)]
    expected = [['n1', 'n2', 'n3', 'n4']] if grouped else edges

    def make_artifact(notes):
        ordinary, plan, bodies = scenario(*notes, version='karen.v3')
        prepared = maps.prepare_semantic_map(OWNER, json.loads(ordinary.source_snapshot_json),
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
            recover_witnessed_structures=True)
        for body in bodies['nodes'].values():
            body['units']['u1']['source_mode'] = 'RECORDED'
        nodes = core._semantic_v4_join(plan, bodies)
        material = json.loads(prepared.material_json)
        relation = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
            qualification_review={}, edges=[], primary_structures=[],
            overview=dict(node_refs=[node['node_id'] for node in nodes], title_proposal='',
                          title=WholeMapTitle(material, nodes).neutral))
        return admitted_map(prepared, plan, bodies, notes, relation)

    previous = make_artifact(prior)
    old_axes = previous.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures']
    old_proof = previous.private_evidence()['graph']['meaning_review'][REVIEW_KEY]
    assert [axis['node_refs'] for axis in old_axes] == expected
    artifact = make_artifact(notes)
    assert [axis['node_refs'] for axis in artifact.safe_projection(
        authenticated_owner_scope=OWNER)['overview']['primary_structures']] == expected

    retained = reconcile_admitted_structure_order(artifact, old_axes, old_proof)
    retained_projection = retained.safe_projection(authenticated_owner_scope=OWNER)
    assert retained_projection['overview']['primary_structures'] == old_axes
    public, text = service.map_projection_for_plan(retained_projection, 'plus')
    assert [axis['description'] for axis in public['overview']['primary_structures']] == [
        axis['description'] for axis in old_axes]
    assert [[edge['from_ref'], edge['to_ref']] for edge in public['edges']] == edges
    assert '色が好み' not in text


@pytest.mark.parametrize(('prior_report', 'current_report'), [
    (None, None), (None, 'reflection'), ('reflection', None),
    ('reflection', 'reflection'), ('original-reflection', 'edited-reflection'),
])
def test_complete_admission_reconciliation_keeps_artifact_identity_and_bound_body(prior_report, current_report):
    from analysis_plan_source_choices import WholeMapTitle

    prepared, plan, bodies = scenario(FIRST, SECOND, version='karen.v3')
    joined = core._semantic_v4_join(plan, bodies)
    material = json.loads(prepared.material_json)
    relation = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(joined),
        qualification_review={}, edges=[], primary_structures=[v3_reading()],
        overview=dict(node_refs=['n1', 'n2'], title_proposal='', title=WholeMapTitle(material, joined).neutral))
    artifact = admitted_map(prepared, plan, bodies, (FIRST, SECOND), relation)
    public = artifact.safe_projection(authenticated_owner_scope=OWNER)
    review = json.loads(artifact.graph.meaning_review_json)
    proof = [dict(proof) for proof in review[REVIEW_KEY]]
    if prior_report:
        proof[0]['self_report_root'] = prior_report
    if current_report:
        review[REVIEW_KEY][0]['self_report_root'] = current_report
        artifact = replace(artifact, graph=replace(artifact.graph, meaning_review_json=json.dumps(review)))
    private = artifact.private_evidence()
    old = dict(public['overview']['primary_structures'][0], title='先に自分で決める余地')
    reconciled = reconcile_admitted_structure_order(artifact, [old], proof)
    projection = reconciled.safe_projection(authenticated_owner_scope=OWNER)
    expected = [old] if prior_report == current_report else public['overview']['primary_structures']
    assert projection['overview']['primary_structures'] == expected
    assert projection['projection_of'] == public['projection_of'] == reconciled.private_evidence()['projection_of']
    assert projection['nodes'] == public['nodes'] and projection['edges'] == public['edges']
    assert expected[0]['title'] in reconciled.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    assert reconciled.private_evidence()['graph_commitment'] == private['graph_commitment']
    assert REVIEW_KEY not in json.dumps(projection)


@pytest.mark.parametrize('model_already_chose_three', [False, True])
def test_source_recovery_pool_replaces_a_weaker_slot_and_delivers_its_matching_line(model_already_chose_three):
    from analysis_plan_source_choices import WholeMapTitle

    notes = ('手袋が使えたので、私は温室の苗の移動を引き受けた。',
             '手袋が破れていたので、私は温室の苗の移動を断った。',
             '棚が空いていたので、私は石膏の模型を買った。',
             '棚がふさがっていたので、私は石膏の模型を買わなかった。',
             '照明がついたので、私は灰色の案内板を選んだ。',
             '照明が消えていたので、私は灰色の案内板を選ばなかった。',
             '予算が足りたので、私は琥珀の箱を買った。',
             '予算が足りなかったので、私は琥珀の箱を見送った。')
    default, plan, bodies = scenario(*notes, version='karen.v3')
    prepared = maps.prepare_semantic_map(OWNER, json.loads(default.source_snapshot_json),
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
        recover_witnessed_structures=True)
    for body in bodies['nodes'].values():
        body['units']['u1']['source_mode'] = 'RECORDED'
    nodes = core._semantic_v4_join(plan, bodies)
    material = json.loads(prepared.material_json)
    raw = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=[],
        overview=dict(node_refs=[node['node_id'] for node in nodes], title_proposal='',
                      title=WholeMapTitle(material, nodes).neutral))
    if model_already_chose_three:
        authored = [
            ('手袋と苗の移動', '手袋', '手袋を使えるかで苗の移動を引き受けるかを決めています。',
             '手袋が使えたときは苗の移動を引き受けました。手袋が破れていたときは苗の移動を断りました。'),
            ('模型を置く棚', '棚が空いて', '棚が空いているかで模型を買うかを決めています。',
             '棚が空いていたときは石膏の模型を買いました。棚がふさがっていたときは石膏の模型を買いませんでした。'),
            ('案内板を選ぶ明るさ', '照明', '照明に合わせて灰色の案内板を選ぶかを決めています。',
             '照明がついたときは灰色の案内板を選びました。照明が消えていたときは灰色の案内板を選びませんでした。'),
        ]
        raw['primary_structures'] = [dict(scope='across_records',
            anchors=[f'n{i}.u1.e1', f'n{i + 1}.u1.e1'], heading=heading,
            decision_factor=factor, criterion=criterion, case_reading=reading)
            for i, (heading, factor, criterion, reading) in zip((1, 3, 5), authored, strict=True)]
    artifact = admitted_map(prepared, plan, bodies, notes, raw)
    public = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()['graph']['meaning_review']
    first, second, third = public['overview']['primary_structures']
    assert [axis['node_refs'] for axis in (first, second, third)] == [['n1', 'n2'], ['n3', 'n4'], ['n5', 'n6']]
    if model_already_chose_three:
        assert [axis['title'] for axis in (first, second, third)] == [entry[0] for entry in authored]
    fourth, = private[POOL_KEY]
    assert fourth['axis']['node_refs'] == ['n7', 'n8']
    shown, _ = service.map_projection_for_plan(public, 'plus')
    assert [edge['to_ref'] for edge in shown['edges']] == ['n2', 'n4', 'n6']
    proof = private[REVIEW_KEY]
    tied = reconcile_admitted_structure_order(artifact, [first, second, third], proof)
    assert tied.safe_projection(authenticated_owner_scope=OWNER) == public

    weak_raw = dict(anchors=['n3.u1.e1'], scope='in_this_record', decision_factor='棚が空いていた',
        heading='棚と石膏の模型', criterion='棚が空いていたことが、石膏の模型を買った理由です。',
        case_reading='棚が空いていたため、石膏の模型を買いました。')
    bindings = []
    weak, = core._read_primary_structures(prepared, material, nodes, [weak_raw], retained=bindings)
    weak_proof, = witnessed_axes(prepared, nodes, bindings, [weak])
    promoted = reconcile_admitted_structure_order(artifact, [first, weak, third], [proof[0], weak_proof, proof[2]])
    result, text = service.map_projection_for_plan(promoted.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert [axis['node_refs'] for axis in result['overview']['primary_structures']] == [['n1', 'n2'], ['n7', 'n8'], ['n5', 'n6']]
    matching_line, = [edge for edge in result['edges'] if edge['to_ref'] == 'n8']
    assert '予算が足りた' in matching_line['label'] and '見送った' in matching_line['label']
    assert second['description'] not in text
    assert POOL_KEY not in promoted.private_evidence()['graph']['meaning_review']
    legacy = service.map_response_for_renderer({'meta': result, 'content_text': text}, 'semantic.v1')
    assert POOL_KEY not in json.dumps(legacy) and REVIEW_KEY not in json.dumps(legacy)
