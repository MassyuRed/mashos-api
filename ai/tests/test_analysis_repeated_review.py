"""Repeated reviews keep the original material and the stated purpose of each pass."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.repeated_review import REVIEW_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_v24_direct_capacity_recovery import bind_reply


def _save(records):
    prepared = _prepare(records)
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            raw = packet(prepared, [[[(f['field'], s) for s in core._semantic_qualification_spans(f['text'])]
                                     for f in fields if f['record'] == record]
                                    for record in range(1, len(records) + 1)])
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
            assert next(iter(variants)) == 'repeated_review'
            messages = variants['repeated_review']
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


DRAFT = (
    ('私は午前中に発表の原稿を三回読み返した。二回目は発音を確かめたかったからだ。', ''),
    ('私は夕方に発表の原稿を四回読み返した。四回目は時間を確認したかったからだ。', ''),
)
REPORT = (
    ('朝、僕は調査の報告書を4回見直した。4回目は、誤字を直したかったからだ。1回目は、日付を確かめたかったからだ。', ''),
    ('夜、僕は調査の報告書を３回見直した。２回目は、合計を確認したかったからだ。', ''),
)


@pytest.mark.parametrize('records', [DRAFT, REPORT])
def test_every_view_keeps_each_explanation_with_its_original_record(records):
    assert not _recorded_pairs(records, 'recurring_consultations')
    saved = _save(records)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening)
    assert all(not n['context'] and n['explanation'] == n['title'] for n in free['nodes'])
    assert all(n['summary'] == n['title'] and not n['context'] for n in plus['nodes'])
    assert all(n['summary'] == n['context'][1] + '。' and n['summary'] != n['title'] for n in premium['nodes'])
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert [n['explanation'] for n in premium['nodes']] == [s for s, _ in records]
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert plus['edges'][0]['label'] == REVIEW_EDGE
    assert 'どちらの記録にも、ほかの回の理由は書かれていません。' in detail
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    if records == DRAFT:
        assert '午前中に発表の原稿を三回読み返しました。二回目は、発音を確かめたかったからです。' in brief
        assert '四回目に読み返したのは、時間を確認したかったからです。' in detail
        assert '二回目は発音を確かめたかった' in premium['nodes'][0]['context'][1]
        assert '発音' not in str(premium['nodes'][1])
    else:
        assert '1回目は、日付を確かめたかったからです。4回目は、誤字を直したかったからです。' in brief
        assert '２回目に見直したのは、合計を確認したかったからです。' in detail
        assert '合計' not in str(premium['nodes'][0])


def test_identical_action_and_position_do_not_make_answers_interchangeable():
    notes = (DRAFT[0], (DRAFT[0][0].replace('発音', '順序'), ''))
    saved = _save(notes)
    graph, text = map_projection_for_plan(saved, 'premium')
    assert len({n['title'] for n in graph['nodes']}) == 2
    assert '発音' in graph['nodes'][0]['context'][1] and '順序' in graph['nodes'][1]['context'][1]
    assert '別の記録では' in text


@pytest.mark.parametrize('before,after', [
    ('私は', '先輩は'), ('私は', ''), ('発表の原稿', '研究の原稿'), ('読み返した', '書き直した'),
    ('読み返した', '読み返したい'), ('三回', '何度か'), ('二回目', '四回目'), ('二回目', 'ある回'),
    ('発音を', '母が発音を'), ('発音を', 'たぶん発音を'),
    ('からだ。', 'からだ。二度目は時間を確認したかったからだ。'),
    ('からだ。', 'からだ。後で間違いに気づいた。'), ('からだ。', 'と思っただけだ。'),
])
def test_incomplete_or_competing_readings_do_not_become_a_comparison(before, after):
    records = ((DRAFT[0][0].replace(before, after), ''), DRAFT[1])
    assert not any(e['connection'][1] == REVIEW_EDGE for e in _recorded_pairs(records, 'repeated_review'))


@pytest.mark.parametrize('state', ['missing', 'other', 'wish', 'unknown'])
def test_both_the_action_and_reason_require_citations(state):
    prepared = _prepare(DRAFT)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=field['field'], quote=s)])
                 for s in core._semantic_qualification_spans(field['text'])]
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    if state == 'missing':
        nodes[0]['units'].pop()
    elif state == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    elif state == 'wish':
        nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    else:
        nodes[0]['units'][1]['unknowns'] = [dict(source_field=1, source_quote='二回目は発音を確かめたかったからだ。')]
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('repeated_review'))
    assert not any(e['connection'] and e['connection'][1] == REVIEW_EDGE for e in entries)
