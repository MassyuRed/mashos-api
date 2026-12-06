"""A recorded, separately answered additional request is only one scene."""
import asyncio
from copy import deepcopy
import json

import httpx
import pytest

import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
import test_analysis_merge_scoped_commitments as merge_tests
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact, response
from test_analysis_v24_direct_capacity_recovery import bind_reply


THOUGHT = ('対応できる範囲は先に伝えた。'
           '追加の依頼も担当する前提で話が進められていた。運ぶ時刻まで決めた覚えはない。')
ACTION = '最初に引き受けた作業と後から依頼された件について、それぞれに回答した。'


def test_current_merge_preserves_the_actual_reply_and_only_its_reported_context():
    snapshot = source_snapshot(2, tier='plus')
    snapshot['members'][0]['original'].update(
        memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。',
        memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='日が差してきて気持ちがよかった。', memo_action='窓を開けた。')
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    old_projection = core.assemble_semantic_node_local_v4(stage, older)
    assert old_projection['overview']['primary_structures'] == []
    phases = []

    def model_request(request):
        data = json.loads(request.content)
        system, user = wire.legacy_messages(data['messages'])
        phase = json.loads(user['content'])['author_phase']
        previous = older['phases'][len(phases)]
        phases.append(phase)
        if phase == 'RELATIONS':
            assert '実際に分けて返事をした内容' in system['content']
            assert previous['messages_sha256'] != core.semantic_map_hash(data['messages'])
        else:
            assert previous['messages_sha256'] == core.semantic_map_hash(data['messages'])
        return httpx.Response(200, json=dict(model=data['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=previous['raw']))]))

    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='synthetic', api_key='synthetic', transport=httpx.MockTransport(model_request),
        semantic_prompt_version=stage.prompt_version)
    current = json.loads(asyncio.run(model(stage)).raw)
    assert phases == ['PLAN', 'NODES', 'RELATIONS']
    assert core.assemble_semantic_node_local_v4(stage, older) == old_projection
    finished = core.build_semantic_stage(stage, response(stage, current)).artifact
    projection = finished.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'in_this_record'
    assert axis['node_refs'] == ['n1', 'n2']
    assert '追加で頼まれた分を分けて返事をしました' in axis['description']
    assert '前提で話が進んでいたと記録しています' in axis['description']
    assert '時刻' not in axis['description']
    assert '断った' not in axis['description']
    assert '了承した' not in axis['description']
    assert '分担' not in axis['description']
    edge, = projection['edges']
    assert edge['relation_kind'] == 'SHARED_MEANING'
    roots = finished.private_evidence()['graph']['meaning_review']['original_scoped_commitment_roots']
    assert [len(scene) for scene in roots] == [1, 1]
    assert len({root for scene in roots for root in scene}) == 2
    for field in ('messages_sha256', 'logical_messages_sha256'):
        mismatched = deepcopy(current)
        mismatched['phases'][-1][field] = older['phases'][-1][field]
        with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
            core.assemble_semantic_node_local_v4(stage, mismatched)


@pytest.mark.parametrize(('thought', 'action', 'origin_options', 'eligible'), [
    (THOUGHT, ACTION, {}, True),
    ('手伝える範囲を伝えたあとで、残りも引き受ける前提で話が進んでいた。',
     '引き受けていた部分と追加のお願いは区別して返答しました。', {}, True),
    ('対応できる範囲を伝えた後、追加分も担当する前提で話が進んだ。',
     '引き受けた範囲と、追加で依頼された分を分けて返事した。', {}, True),
    (THOUGHT, '最初に引き受けた作業と後から依頼された件について、それぞれに返答しようと思った。', {}, False),
    (THOUGHT, '同僚は最初に引き受けた作業と後から依頼された件について、それぞれに回答した。', {}, False),
    (THOUGHT, ACTION + '先ほどの記述は例文だった。', {}, False),
    (THOUGHT, '別件で連絡した。' + ACTION, {}, False),
    (THOUGHT, ACTION + '実際に返事をしたかは覚えていない。', {}, False),
    (THOUGHT, ACTION, {'perspective': 'OBSERVED_INTERACTION'}, False),
    (THOUGHT, ACTION, {'source_mode': 'DECIDED_PLAN'}, False),
    (THOUGHT, ACTION, {'active_source_updates': True}, False),
    ('追加の依頼も担当する前提で話が進められていた。', ACTION, {}, False),
    ('対応できる範囲は先に伝えたいと思った。追加の依頼も担当する前提で話が進められていた。', ACTION, {}, False),
])
def test_commitment_distinction_requires_recorded_scope_and_reply(thought, action, origin_options, eligible):
    fields = [
        dict(field=1, record=1, source_role='ORIGINAL_INPUT', field_path='memo', text=thought),
        dict(field=2, record=1, source_role='ORIGINAL_INPUT', field_path='memo_action', text=action),
    ]
    prepared = type('Prepared', (), dict(fields=tuple((field['field'], field['text']) for field in fields),
        active_source_updates=origin_options.get('active_source_updates', False), map_correction_sources_json=''))()
    unit = dict(source_mode=origin_options.get('source_mode', 'RECORDED'), unknowns=[],
                evidence=[dict(field=2, quote=action)])
    node = dict(node_id='n1', perspective=origin_options.get('perspective', 'SELF'), units=[unit])
    assert (core._v3_commitment_distinction_case(prepared, dict(fields=fields), [node]) is not None) is eligible


@pytest.mark.parametrize('leaf_mode', ['RECORDED', 'PERSON_WISH'])
def test_verified_leaf_reply_recovers_omitted_merge_action_without_aliasing_nodes(monkeypatch, caplog, leaf_mode):
    snapshot = source_snapshot(2, tier='plus')
    snapshot['members'][0]['original'].update(
        memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。',
        memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='日が差してきて気持ちがよかった。', memo_action='窓を開けた。')

    def leaf_authored(messages):
        kind, phase, packet = bind_reply(messages)
        if phase == 'NODES':
            material = json.loads(messages[1]['content'])
            for node in material['plan']['nodes']:
                for index, unit in enumerate(node['units'], 1):
                    if any(root['quote'] == ACTION for root in unit['evidence']):
                        packet['nodes'][node['node_id']]['units'][f'u{index}']['source_mode'] = leaf_mode
        return kind, phase, packet

    monkeypatch.setattr(merge_tests, 'bind_reply', leaf_authored)
    stage = _merge_snapshot(snapshot)
    material = json.loads(stage.material_json)
    action_field, = [field['field'] for field in material['fields'] if field['text'] == ACTION]
    calls = []

    def model_request(request):
        data = json.loads(request.content)
        messages = data['messages']
        kind, phase, packet = bind_reply(messages)
        calls.append(phase)
        assert kind == 'MERGE'
        system, user = wire.legacy_messages(messages)
        if phase == 'PLAN':
            codec = wire.response_codec(messages)
            logical = codec.decode(packet)
            logical['nodes'] = [node for node in logical['nodes']
                                if node['units'][0]['evidence'][0]['field'] != action_field]
            for index, node in enumerate(logical['nodes'], 1):
                node['node_id'] = f'n{index}'
            packet = codec.encode(logical)
        elif phase == 'RELATIONS':
            registry = json.loads(user['content'])['candidate_nodes']
            assert all(root['field'] != action_field for node in registry for unit in node['units']
                       for root in unit['evidence'])
            assert ('分割時に選んだ実際の返事' in system['content']) is (leaf_mode == 'RECORDED')
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=data['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='synthetic', api_key='synthetic', transport=httpx.MockTransport(model_request),
        semantic_prompt_version=stage.prompt_version)
    with caplog.at_level('INFO', logger='analysis_model_source'):
        current = asyncio.run(model(stage))
    assert calls == ['PLAN', 'NODES', 'RELATIONS']
    retained = []
    joined = core.assemble_semantic_node_local_v4(stage, json.loads(current.raw), retained_axes=retained)
    assert joined['overview']['primary_structures'] == []
    assert all(root['field'] != action_field for node in joined['nodes'] for unit in node['units']
               for root in unit['evidence'])
    assembled = 1 if leaf_mode == 'RECORDED' else 0
    assert f'proposed=0 assembled={assembled}' in caplog.text
    artifact = core.build_semantic_stage(stage, current).artifact
    projection = artifact.safe_projection(authenticated_owner_scope=OWNER)
    if leaf_mode != 'RECORDED':
        assert not retained and not projection['overview']['primary_structures']
        return
    raw_axis, proof = retained[0]
    assert raw_axis['node_refs'] == [] and proof['commitment_distinction_from_leaf']
    axis, = projection['overview']['primary_structures']
    assert axis['node_refs'] == ['n1', 'n2'] and axis['scope'] == 'in_this_record'
    assert [node['title'] for node in projection['nodes']] == ['先に伝えた範囲', '二つを分けた返事']
    edge, = projection['edges']
    assert edge['relation_kind'] == 'SHARED_MEANING'
    roots = artifact.private_evidence()['graph']['meaning_review']['original_scoped_commitment_roots']
    assert roots[1] == [core._semantic_map_evidence(stage.parent, dict(field=action_field, quote=ACTION))[1]['evidence_id']]


@pytest.mark.parametrize(('selected', 'mode', 'unknown', 'eligible'), [
    ('後から依頼された件について、それぞれに回答', 'RECORDED', None, True),
    ('それぞれに回答', 'RECORDED', '後から依頼された件', True),
    ('それぞれに回答', 'RECORDED', '回答した', False),
    ('それぞれに回答', 'PERSON_WISH', None, False),
    ('後から依頼された件', 'RECORDED', None, False),
    ('それぞれに回', 'RECORDED', None, False),
])
def test_leaf_excerpt_retains_literal_reply_with_only_unrelated_unknowns(selected, mode, unknown, eligible):
    match = core._COMMITMENT_REPLY.fullmatch(ACTION)
    candidate = {
        2: ([dict(field=1, quote=THOUGHT)], [(ACTION, match['split'], match['reply'])]),
    }
    node = dict(node_id='n1', perspective='SELF')
    unit = dict(source_mode=mode, unknowns=[dict(source_field=2, source_quote=unknown)] if unknown else [])
    stats = {}
    result = core._v3_witnessed_commitment_replies([(node, unit, dict(field=2), selected)], candidate,
                                                   from_leaf=True, diagnostics=stats)
    assert bool(result) is eligible
    assert stats['leaf_action_anchors'] == 1
    if eligible:
        (_, _, roots), = result.values()
        assert roots == [dict(field=2, quote=ACTION)]
    assert all(isinstance(count, int) for count in stats.values())


@pytest.mark.parametrize(('selected', 'mode', 'eligible'), [
    ('後から依頼された件', 'OBSERVED_INTERACTION', True),
    ('それぞれに回答', 'OBSERVED_INTERACTION', False),
    ('回答した', 'OBSERVED_INTERACTION', False),
])
def test_final_reply_conflict_is_distinct_from_same_field_other_excerpt(selected, mode, eligible):
    snapshot = source_snapshot(2, tier='plus')
    snapshot['members'][0]['original'].update(
        memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。', memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='日が差してきて気持ちがよかった。', memo_action='窓を開けた。')
    stage = _merge_snapshot(snapshot)
    material = json.loads(stage.material_json)
    action_field, = [field['field'] for field in material['fields'] if field['text'] == ACTION]
    nodes = [dict(node_id='n1', perspective=mode,
                  units=[dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=action_field, quote=selected)])])]
    stats = {}
    result = core._v3_commitment_distinction_case(stage, material, nodes, diagnostics=stats)
    assert (result is not None) is eligible
    assert stats['literal_pairs'] == 1
    assert stats['final_reply_conflicts'] == int(not eligible)
    if eligible:
        assert result[0] is None and stats['leaf_reply_matches'] == 1


@pytest.mark.parametrize(('variant', 'eligible'), [
    ('exact', True),
    ('abbreviated_cue', True),
    ('different_title', False),
    ('different_kind', False),
    ('different_actor', False),
    ('not_observed', False),
    ('unknown', False),
    ('memo_missing', False),
    ('other_source', False),
    ('multi_sentence', False),
])
def test_generated_actor_conflict_requires_the_exact_leaf_and_both_originals(variant, eligible):
    action = '引き受けた範囲と、後から依頼された分を分けて返事をした。'
    selected = action if variant != 'abbreviated_cue' else '引き受けた範囲と'
    match = core._COMMITMENT_REPLY.fullmatch(action)
    candidates = {2: ([dict(field=1, quote=THOUGHT)], [(action, match['split'], match['reply'])])}
    node = dict(node_id='n1', perspective='SELF', node_kind='CHOICE_OUTPUT', title=action)
    unit = dict(source_mode='RECORDED', unknowns=[], evidence=[
        dict(field=2, quote=selected), dict(field=1, quote='対応できる範囲は先に伝えた。')])
    field = dict(field=2, text=action)
    if variant == 'different_title':
        node['title'] = '二件へ返事をした'
    elif variant == 'different_kind':
        node['node_kind'] = 'STATE_CONTEXT'
    elif variant == 'different_actor':
        node['perspective'] = 'OBSERVED_INTERACTION'
    elif variant == 'not_observed':
        unit['source_mode'] = 'DECIDED_PLAN'
    elif variant == 'unknown':
        unit['unknowns'] = [dict(source_field=1, source_quote='対応できる範囲')]
    elif variant == 'memo_missing':
        unit['evidence'].pop()
    elif variant == 'other_source':
        unit['evidence'].append(dict(field=3, quote='別の日の原文。'))
    elif variant == 'multi_sentence':
        field['text'] += '荷物も運んだ。'
    result = core._v3_witnessed_commitment_replies([(node, unit, field, selected)], candidates,
        from_leaf=True, resolving_conflict=True)
    assert bool(result) is eligible
    if eligible:
        (node_ref, _, evidence), = result.values()
        assert node_ref is None and evidence == [dict(field=2, quote=action)]


@pytest.mark.parametrize('source', [
    'その返事をしたのは姉だった。',
    '追加の件には返答していない。',
    '実際にはまとめて返事をした。',
    'まだ返事をする予定だった。',
    '姉が代わりに返事をした。',
    '返事をしたのは私ではなかった。',
    '返事をした覚えはない。',
    '返事したか分からない。',
])
def test_original_reply_conflict_survives_between_models(source):
    assert core._COMMITMENT_REPLY_SOURCE_CONFLICT.search(source) is not None
    assert core._COMMITMENT_REPLY_SOURCE_CONFLICT.search(THOUGHT) is None
