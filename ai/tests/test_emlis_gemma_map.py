"""Synthetic CMEE inputs and native admission checks for the staging bridge."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

import test_analysis_if_routes as routes
from test_analysis_occurrence_v17_record_owners import core, packet, prepared


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools'))
    import emlis_gemma_map
    return emlis_gemma_map


def _map(bridge, notes):
    stage = prepared(notes, core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    return dict(model=bridge.native.OCCURRENCE_V24_9B_MODEL, messages=stage.messages()), stage


@pytest.mark.parametrize('count', [1, 2, 3])
def test_independent_records_have_one_slot_each_and_cannot_share_an_answer(bridge, count):
    notes = ['駅に着いたとき、私は姉に連絡した。', '学校では、私は妹を探した。', '雨の中、私は傘を買った。'][:count]
    body, stage = _map(bridge, notes)
    before = deepcopy(body)
    schema = bridge.native.semantic_output_schema(body['messages'])
    material = json.loads(body['messages'][1]['content'])
    nodes = schema['properties']['nodes']
    bridge._bind_complete_sources(nodes, material)
    assert len(nodes['prefixItems']) == count
    for number, node in enumerate(nodes['prefixItems'], 1):
        props = node['properties']
        assert props['node_id']['enum'] == [f'n{number}']
        unit, = props['units']['prefixItems']
        evidence, = unit['properties']['evidence']['prefixItems']
        assert evidence['properties']['field']['enum'] == [number]
        assert len(evidence['properties']['quote']['enum']) >= 2
    assert bridge.map_grammar(body).startswith('root ::= ')
    assert before == body
    pytest.importorskip('lmformatenforcer')
    value = packet(stage, [[[(i, note)]] for i, note in enumerate(notes, 1)])
    raw = bridge._json(value)
    bridge.validate_completion(body, raw)
    wrong = deepcopy(value)
    proof = wrong['nodes'][0]['units'][0]['evidence']
    proof.append(deepcopy(proof[0]))
    for invalid in (raw[:-1], raw + '{}', bridge._json(wrong)):
        with pytest.raises(ValueError):
            bridge.validate_completion(body, invalid)


def test_multiple_independent_facts_in_one_record_retain_the_original_choice(bridge):
    body, _ = _map(bridge, ['私は昨日バスに乗った。今日は映画館まで歩いた。'])
    schema = bridge.native.semantic_output_schema(body['messages'])
    nodes = schema['properties']['nodes']
    original = deepcopy(nodes)
    bridge._bind_complete_sources(nodes, json.loads(body['messages'][1]['content']))
    assert original == nodes
    assert bridge.map_grammar(body)


@pytest.mark.parametrize('count,per_node,branches', [(1, 1, 0), (2, 1, 2), (7, 1, 42), (8, 1, 8), (12, 2, 12)])
def test_no_self_edge_and_bounded_expansion_even_at_full_capacity(bridge, count, per_node, branches):
    registry = [dict(node_id=f'n{i}', units=[dict(evidence=[dict(quote=f'場面{i}の発言{j}')])
                                            for j in range(per_node)]) for i in range(1, count + 1)]
    ids = [node['node_id'] for node in registry]
    props = dict(overview=dict(properties=dict(node_refs=dict(items=dict(enum=ids), maxItems=8))),
                 edges=dict(items=dict(properties={}), maxItems=48))
    bridge._bind_relations(props, dict(candidate_nodes=registry))
    edges = props['edges']
    if not branches:
        assert edges['maxItems'] == 0
        return
    choices = edges['items']['oneOf']
    assert len(choices) == branches
    for edge in choices:
        refs = edge['properties']
        assert set(refs['from']['enum']).isdisjoint(refs['to']['enum'])
        if count <= 7:
            for key in ('from', 'to'):
                assert refs[key + '_unit']['enum'] == [refs[key]['enum'][0] + '.u1']
                assert refs[key + '_source']['enum'] == [f"場面{refs[key]['enum'][0][1:]}の発言0"]


def test_route_and_map_contracts_cannot_be_exchanged(bridge):
    body, _ = _map(bridge, ['冷たい水を飲んだ。'])
    case = routes.if_route.prepare_if_model_request(routes.request(count=3))
    request = dict(model=bridge.native.QWEN_9B_ANALYSIS_ALIAS, messages=case.messages())
    grammar = bridge.if_grammar(request)
    assert '相手が話している間は、話を遮りたくない。' in grammar
    for fn, wrong in [(bridge.map_grammar, request), (bridge.if_grammar, body),
                      (bridge.map_grammar, dict(body, messages=request['messages'])),
                      (bridge.if_grammar, dict(request, messages=body['messages']))]:
        with pytest.raises(ValueError):
            fn(wrong)
    content = json.loads(body['messages'][1]['content'])
    content['merge_wire_version'] = 'unknown'
    body['messages'][1]['content'] = json.dumps(content)
    with pytest.raises(ValueError):
        bridge.map_grammar(body)


@pytest.mark.parametrize('phase', ['PLAN', 'NODES'])
def test_compact_history_requires_the_original_binding_and_wire_format(bridge, phase):
    pytest.importorskip('lmformatenforcer')
    from test_analysis_merge_response_parser import exchange
    messages, logical, wire, _ = exchange(phase)
    body = dict(model=bridge.native.OCCURRENCE_V24_9B_MODEL, messages=messages)
    assert wire['h'] in bridge.map_grammar(body)
    bridge.validate_completion(body, bridge._json(wire))
    for invalid in (logical, dict(wire, h='0' * 64)):
        with pytest.raises(ValueError):
            bridge.validate_completion(body, bridge._json(invalid))


def test_two_leaf_receipts_bind_every_comparison_to_the_original_judgment_table(bridge):
    pytest.importorskip('lmformatenforcer')
    import analysis_merge_wire as wire
    from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact, source_snapshot
    snapshot = source_snapshot(2, tier='premium')
    notes = ['風の予報が出ていたので、私はフェリーの予約を見送った。',
             '今日は風の予報が出ていなかったので、私はフェリーの予約をした。']
    for member, note in zip(snapshot['members'], notes):
        member['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    plan = nodes = None
    for row in merge_artifact(stage, source_reading=True)['phases']:
        phase = row['phase']
        messages = core.semantic_node_local_v4_wire_messages(
            stage, phase, plan=plan, nodes=nodes, merge_source_reading=True, merge_choice_groups=True)
        body = dict(model=bridge.native.OCCURRENCE_V24_9B_MODEL, messages=messages)
        assert bridge.map_grammar(body).startswith('root ::= ')
        bridge.validate_completion(body, row['raw'])
        raw = json.loads(row['raw'])
        value = wire.response_codec(messages).decode(raw)
        if phase == 'PLAN':
            plan = core.admit_semantic_node_local_v4_plan_response(
                stage, value, merge_anchors=True, merge_action_sources=True)
        elif phase == 'NODES':
            nodes = core.admit_semantic_node_local_v4_nodes_response(
                stage, plan, value, bound_titles=True, ordered_titles=True)
        else:
            assert raw['comparisons']
            codec = wire.response_codec(messages)
            kept = skipped = 0
            for choice in codec.judgments[0]:
                selected = dict(raw, comparisons=[choice])
                bridge.validate_completion(body, bridge._json(selected))
                issued = codec.decode(selected)['edges']
                if issued:
                    kept += 1
                    with pytest.raises(ValueError):
                        bridge.validate_completion(body, bridge._json(dict(selected, edges=issued)))
                else:
                    skipped += 1
            assert kept and skipped
            raw['comparisons'][0][1] = '本人の記録にない予定'
            with pytest.raises(ValueError):
                bridge.validate_completion(body, bridge._json(raw))


@pytest.mark.parametrize('count', [2, 3])
def test_explicit_comparison_reserves_both_directions_without_losing_other_pairs(bridge, count):
    ids = [f'n{i}' for i in range(1, count + 1)]
    registry = [dict(node_id=ref, units=[dict(evidence=[dict(quote='この記録は別の場面で起きたことを述べています。')])])
                for ref in ids]
    props = dict(overview=dict(properties=dict(node_refs=dict(items=dict(enum=ids), maxItems=8))),
                 edges=dict(items=dict(properties={}), maxItems=48))
    bridge._bind_relations(props, dict(candidate_nodes=registry),
                           comparisons=[dict(from_unit='n1.u1', to_unit='n2.u1')])
    if count == 2:
        assert props['edges']['maxItems'] == 0
    else:
        pairs = [(e['properties']['from_unit']['enum'][0], e['properties']['to_unit']['enum'][0])
                 for e in props['edges']['items']['oneOf']]
        assert set(pairs) == {('n1.u1', 'n3.u1'), ('n3.u1', 'n1.u1'),
                              ('n2.u1', 'n3.u1'), ('n3.u1', 'n2.u1')}
