import asyncio
from copy import deepcopy
import json

import httpx
import pytest

import analysis_job_progress as progress
import analysis_merge_wire as wire
import analysis_model_source as sources
import analysis_plan_source_choices as choices
import analysis_semantic_map as maps
import structure_dict
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_merge_transport import packets


FIRST = '朝は庭の土を確かめた。'
SECOND = '夕方は植木鉢を洗った。'
READING = '夕方に鉢を洗ったことを記録している。'


def _prepared_plan():
    snapshot = source_snapshot(1)
    snapshot['members'][0]['original'].update(memo=FIRST + SECOND, memo_action='')
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    material = json.loads(prepared.messages()[1]['content'])
    _, table, _ = choices.restore_view(material)
    cue = {quote: key for (field, key), quote in table.items() if field == 1}
    plan = dict(schema_version=core._semantic_v4_schema('PLAN'),
        source_choices_sha256=material['source_choices_sha256'],
        nodes=[
            dict(node_id='n1', units=[dict(evidence=[dict(field=1, quote=cue.get(text, text))])
                for text in (FIRST, SECOND)]),
            dict(node_id='n2', units=[dict(evidence=[dict(field=1, quote=cue.get(SECOND, SECOND))])]),
        ])
    return prepared, plan


def _authored_nodes(prepared, plan, *, repeated):
    fact_sources = core._semantic_node_fact_sources(plan, json.loads(prepared.material_json), prepared.prompt_version)
    nodes = {}
    for planned in plan['nodes']:
        node = planned['node_id']
        units = {}
        for i, unit in enumerate(planned['units'], 1):
            unit_id = f'u{i}'
            parts = {core._semantic_fact_part_key(unit['evidence'], j): root['quote']
                for j, root in enumerate(unit['evidence'])}
            for (ref_node, ref_unit, key), (number, _) in fact_sources.items():
                if (ref_node, ref_unit) == (node, unit_id):
                    parts[key] = number
            units[unit_id] = dict(evidence_ref=f'{node}.{unit_id}', source_mode='RECORDED',
                fact_parts=parts, unknowns=[])
        nodes[node] = dict(units=units, node_kind='STATE_CONTEXT', perspective='SELF',
            title=SECOND, meaning=READING)
    if not repeated:
        nodes['n1'].update(title=FIRST, meaning='朝に土を確かめ、夕方は鉢を洗った。')
    return dict(schema_version=core._semantic_v4_schema('NODES'),
        plan_sha256=core.semantic_map_hash(['analysis.node-facts.v1', 'NODES', prepared.request_ref, plan]),
        nodes=nodes)


@pytest.mark.parametrize('outcome', ['recovered', 'duplicate', 'invalid_facts', 'provider_error', 'interrupted', 'original'])
def test_v24_only_retries_an_admission_failure_for_a_repeated_reading(outcome, caplog, monkeypatch):
    caplog.set_level('INFO', logger=sources.__name__)
    monkeypatch.setattr(structure_dict, 'load_structure_dict', lambda: {
        '役割': {'sections': {'定義': '場面における役割。', '注記（Mash視点）': 'テスト用の注記。'}}})
    prepared, plan_reply = _prepared_plan()
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, plan_reply)
    duplicate = _authored_nodes(prepared, plan, repeated=True)
    with pytest.raises(core.AnalysisSemanticMapError, match=core.SEMANTIC_REPEATED_AUTHORED_READING):
        core.admit_semantic_node_local_v4_nodes_response(prepared, plan, duplicate)
    valid = _authored_nodes(prepared, plan, repeated=False)
    nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, valid)
    if outcome == 'duplicate':
        nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, duplicate,
            preserve_repeated_facts=True)
    node_messages = core.semantic_node_local_v4_wire_messages(prepared, 'NODES', plan=plan)
    repaired_messages = core.semantic_node_local_v4_nodes_retry_messages(node_messages)
    relation_messages = core.semantic_node_local_v4_wire_messages(prepared, 'RELATIONS', plan=plan, nodes=nodes)
    relation_view = json.loads(relation_messages[1]['content'])
    registry = relation_view['candidate_nodes']
    relation_reply = dict(schema_version=core._semantic_v4_schema('RELATIONS'),
        nodes_sha256=core.semantic_map_hash(registry), qualification_review={}, edges=[],
        overview=dict(node_refs=['n1', 'n2'], title=choices.WholeMapTitle(relation_view, registry).neutral))
    requests = []

    def reply(body):
        messages = body['messages']
        if messages == node_messages:
            requests.append(('NODES', False))
            assert body['max_tokens'] == 4076
            return valid if outcome == 'original' else duplicate
        if messages == repaired_messages:
            requests.append(('NODES', True))
            assert body['max_tokens'] == 4056
            if outcome == 'invalid_facts':
                conflicting = deepcopy(duplicate)
                parts = conflicting['nodes']['n2']['units']['u1']['fact_parts']
                parts[next(iter(parts))] = '架空の行動を追加した。'
                return conflicting
            return duplicate if outcome == 'duplicate' else valid
        if messages == relation_messages:
            requests.append(('RELATIONS', False))
            if outcome == 'interrupted' and requests.count(('RELATIONS', False)) == 1:
                return None
            assert body['max_tokens'] == (4056 if outcome in {'interrupted', 'original'} else 4036)
            return relation_reply
        assert messages == core.semantic_node_local_v4_wire_messages(prepared)
        requests.append(('PLAN', False))
        return plan_reply

    def handler(request):
        body = json.loads(request.content)
        packet = reply(body)
        if packet is None or (outcome == 'provider_error' and body['messages'] == node_messages):
            return httpx.Response(503)
        return httpx.Response(200, json=dict(model='test-model', usage=dict(completion_tokens=20),
            choices=[dict(finish_reason='stop', message=dict(role='assistant',
                content=core.semantic_map_canonical(packet)))]))

    async def check():
        return None

    async def run():
        source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
            model='test-model', api_key='synthetic-only', semantic_prompt_version=prepared.prompt_version,
            transport=httpx.MockTransport(handler))
        with progress.map_job_progress(check, check, history=progress.MapHistoryProgress()):
            if outcome in {'invalid_facts', 'provider_error', 'interrupted'}:
                with pytest.raises(RuntimeError, match='analysis_model_source_unavailable'):
                    await source(prepared)
            if outcome not in {'invalid_facts', 'provider_error'}:
                result = await source(prepared)
                artifact = json.loads(result.raw)
                assert [row['phase'] for row in artifact['phases']] == ['PLAN', 'NODES', 'RELATIONS']
                expected = node_messages if outcome == 'original' else repaired_messages
                assert artifact['phases'][1]['messages_sha256'] == core.semantic_map_hash(expected)
                assert json.loads(artifact['phases'][1]['raw']) == (duplicate if outcome == 'duplicate' else valid)
                joined = core.assemble_semantic_node_local_v4(prepared, artifact)
                if outcome == 'duplicate':
                    first, second = joined['nodes']
                    assert [first['meaning'], second['meaning']] == [READING, '']
                    assert [unit['fact'] for unit in first['units']] == [FIRST, SECOND]
                    assert [unit['fact'] for unit in second['units']] == [SECOND]
                    saved_map, coverage = maps.build_semantic_map(prepared, result)
                    assert coverage['mapped_count'] == 1
                    assert len(saved_map.safe_projection(authenticated_owner_scope=OWNER)['nodes']) == 2
                else:
                    assert [node['title'] for node in joined['nodes']] == [FIRST, SECOND]
                wrong = deepcopy(artifact)
                wrong['phases'][1]['messages_sha256'] = '0' * 64
                with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
                    core.assemble_semantic_node_local_v4(prepared, wrong)

    asyncio.run(run())
    expected = [('PLAN', False), ('NODES', False)]
    if outcome not in {'provider_error', 'original'}:
        expected.append(('NODES', True))
    if outcome not in {'invalid_facts', 'provider_error'}:
        expected.append(('RELATIONS', False))
    if outcome == 'interrupted':
        expected.append(('RELATIONS', False))
    assert requests == expected
    if outcome == 'duplicate':
        assert core.SEMANTIC_REPEATED_AUTHORED_READING in caplog.text


def test_compact_merge_replays_a_repaired_nodes_receipt_with_both_exact_message_hashes(monkeypatch):
    stage, _, artifact = packets(monkeypatch)
    original = core.assemble_semantic_node_local_v4(stage, artifact)
    version = artifact['merge_wire_version']
    messages = core.semantic_node_local_v4_wire_messages(stage, 'NODES', wire_version=version)
    repaired = core.semantic_node_local_v4_nodes_retry_messages(messages, wire_version=version)
    logical = wire.legacy_messages(repaired)
    assert logical[1] == wire.legacy_messages(messages)[1]
    assert repaired != messages
    artifact['phases'][1].update(messages_sha256=core.semantic_map_hash(repaired),
        logical_messages_sha256=core.semantic_map_hash(logical))
    assert core.assemble_semantic_node_local_v4(stage, artifact) == original
    artifact['phases'][1]['logical_messages_sha256'] = '0' * 64
    with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
        core.assemble_semantic_node_local_v4(stage, artifact)
