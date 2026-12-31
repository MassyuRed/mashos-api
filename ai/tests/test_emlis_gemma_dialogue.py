"""The same two sentence handles must not become separate diary entries."""
import json
from copy import deepcopy
import pytest
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_occurrence_v17_record_owners import core, packet, maps
from test_emlis_gemma_map import bridge as bridge


def example(bridge, notes):
    snap = source_snapshot(len(notes), tier='plus')
    for member, note in zip(snap['members'], notes, strict=True):
        member['original'].update(memo=note, memo_action='', category=['友人'])
    prepared = maps.prepare_semantic_map(OWNER, snap, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        primary_structures='karen.v3', recover_witnessed_structures=True)
    body = dict(model=bridge.native.OCCURRENCE_V24_9B_MODEL, messages=prepared.messages())
    material = json.loads(body['messages'][1]['content'])
    schema = bridge.native.semantic_output_schema(body['messages'])
    return body, material, schema['properties']['nodes'], prepared


A = '友達から映画に誘われた。私は「早起きするから行けない」と返した。'
B = '妹から映画に誘われた。「行く」と言おうとした。まだ返事はしていない。'
C = '友人に誘われて、僕は「時間があるから行くよ」と答えた。'


@pytest.mark.parametrize('notes', [(A,B),(A,C),(C,A,B),(A,C,B,A)])
def test_exchange_scopes_and_exact_coverage(bridge, notes):
    import itertools
    body, material, nodes, stage = example(bridge, notes)
    pristine = deepcopy(body)
    original, lookup, allowed = bridge.native._semantic_plan_choice_view(material)
    bridge._bind_complete_sources(nodes, material)
    assert body == pristine and len(nodes['prefixItems']) == len(notes)
    for n, (node, note) in enumerate(zip(nodes['prefixItems'], notes, strict=True), 1):
        props = node['properties']
        assert props['node_id']['enum'] == ['n'+str(n)]
        for units in props['units']['oneOf']:
            assert 1 <= units['maxItems'] <= 2
            for arrangement in itertools.product(*(u['properties']['evidence']['oneOf'] for u in units['prefixItems'])):
                texts = []
                for block in arrangement:
                    for slot in block['prefixItems']:
                        assert slot['properties']['field']['enum'] == [n]
                        quotes = slot['properties']['quote']['enum']
                        restored = {lookup.get((n,q),q) for q in quotes}
                        assert len(restored)==1 and restored <= allowed[n]
                        texts.append(restored.pop())
                assert ''.join(texts) == note
    assert bridge.map_grammar(body)
    choices = [[[(n, s) for s in bridge.native._semantic_choice_module().choices_for_field(f)[0]]]
               for n, f in enumerate(original['fields'], 1)]
    good = packet(stage, choices)
    bridge.validate_completion(body, bridge._json(good))
    assert core.admit_semantic_node_local_v4_plan_response(stage, good)
    duplicate = deepcopy(good)
    evidence = duplicate['nodes'][0]['units'][0]['evidence']
    evidence.append(deepcopy(evidence[0]))
    with pytest.raises(ValueError):
        bridge.validate_completion(body, bridge._json(duplicate))


@pytest.mark.parametrize('notes', [(A,), (A,'昨日眠った。今朝出かけた。'),
    (A,'友人に「行こう」と言った。予約した。仕事が入った。取り消した。'),
    (A,'友人に「行くよ」と答えた。何かを忘れた。何かを忘れた。'),
    (A,B,C,A,B)])
def test_keep_existing_choice_for_unbounded_or_incomplete_cases(bridge,notes):
    _, material, nodes, _ = example(bridge,notes)
    before = deepcopy(nodes)
    bridge._bind_complete_sources(nodes,material)
    assert nodes == before


@pytest.mark.parametrize('mode', ['correction','answer','history','fragment','different_profile','conflict','merge'])
def test_no_other_source_or_qualified_interpretation(bridge,mode):
    _, material, nodes, _ = example(bridge,(A,B))
    original, lookup, allowed = bridge.native._semantic_plan_choice_view(material)
    owners = bridge.native._semantic_choice_module().record_plan_owners(original)
    by_number = {p['properties']['field']['enum'][0]:p for p in
        nodes['items']['properties']['units']['items']['properties']['evidence']['items']['oneOf']}
    if mode == 'merge':
        bridge._bind_complete_sources(nodes,material,merge=True)
        assert 'prefixItems' not in nodes
        return
    if mode == 'correction':
        original['map_corrections'] = [{}]
    if mode == 'answer':
        original['fields'][1]['source_role'] = 'USER_DEEP_INSIGHT_ANSWER'
    if mode == 'fragment':
        original['fields'][0]['fragment_is_complete_field'] = False
    if mode == 'history':
        original['history_stage'] = {'kind':'LEAF'}
    if mode == 'different_profile':
        original.pop('primary_structure_reading')
    if mode == 'conflict':
        original['emlis_source_materials'] = [{'conflicts':['unresolved']}]
    assert bridge._dialogue_slots(nodes, original, by_number, owners, lookup, allowed) is None
