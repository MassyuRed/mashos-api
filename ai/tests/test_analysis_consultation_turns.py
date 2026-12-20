"""Keep the reasons for listening and asking with their respective topics."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.consultation_turns import CONSULT_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_v24_direct_capacity_recovery import bind_reply


RECORDS = (
    ('同僚から異動について相談された。事情を知りたかったので、私は最後まで話を聞いた。'
     'その後、経験者の意見を聞きたかったので、私は同僚に資格について相談した。', ''),
    ('勉強の進め方を決めたかったので、私は同僚に研修について相談した。'
     'その後、同僚から転職について相談された。気持ちを理解したかったので、私は黙って話を聞いた。', ''))


def _save(records, *, cited=None, reading=None):
    reading = reading or ('recurring_consultations' if cited else 'consultation_turns')
    prepared = _prepare(records)
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            selections = [[] for _ in records]
            for f in fields:
                sentences = core._semantic_qualification_spans(f['text'])
                indexes = cited[f['record'] - 1] if cited else range(len(sentences))
                citations = [(f['field'], sentences[i]) for i in indexes]
                selections[f['record'] - 1].extend(citations[i:i + 4] for i in range(0, len(citations), 4))
            raw = packet(prepared, selections)
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
            assert next(iter(variants)) == reading
            messages = variants[reading]
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


def test_changing_roles_in_both_directions_survives_saved_plan_projections():
    assert not _recorded_pairs(RECORDS, 'timed_contacts')
    saved = _save(RECORDS)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert all(body.startswith('同僚の相談を聞いたときと、自分から相談したとき') for body in (opening, brief, detail))
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == [
        '異動について同僚の話を聞いた／同僚に資格の相談をした',
        '同僚に研修の相談をした／転職について同僚の話を聞いた']
    assert [n['explanation'] for n in premium['nodes']] == [memo for memo, _ in RECORDS]
    assert [n['context'] for n in premium['nodes']] == [
        ['選んだ理由', '異動の話を聞いたのは、事情を知りたかったから。資格の相談をしたのは、経験者の意見を聞きたかったから'],
        ['選んだ理由', '研修の相談をしたのは、勉強の進め方を決めたかったから。転職の話を聞いたのは、気持ちを理解したかったから']]
    assert '事情を知りたかったので、最後まで話を聞きました。' in brief
    assert '経験者の意見を聞きたかったので、同僚に資格について相談しました。' in brief
    assert '勉強の進め方を決めたかったので、同僚に研修について相談しました。' in brief
    assert '気持ちを理解したかったので、黙って話を聞きました。' in brief
    assert '先に自分の相談をしたときもあります。' in detail
    assert '経験者の意見を聞きたくて、同僚に資格について相談しました。' in detail
    assert '黙って話を聞いたのは、気持ちを理解したかったからです。' in detail
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == CONSULT_EDGE
    caption = plus['edges'][0]['explanation']
    assert '相談する側と話を聞く側が途中で入れ替わっています。' in caption and caption in brief
    assert all(not n['context'] for n in plus['nodes'] + free['nodes'])
    assert '気持ちを理解したかった' not in opening
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    saved['nodes'][0]['explanation'] = RECORDS[1][0]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_same_turn_order_is_not_used_as_evidence_of_a_reversal_between_records():
    records = (
        ('友人から仕事の相談を受け、僕は少しでも力になりたくてじっくり話を聞いた。'
         '今度は僕は意見がほしかったから、友人に進路の相談をした。', ''),
        ('友人から家族の相談を受けた。話の続きを聞きたくて、僕は話を聞いた。'
         'それから、予定を確認したかったので、僕は友人に旅行について相談した。', ''))
    graph, detail = map_projection_for_plan(_save(records), 'premium')
    assert '先に自分の相談をした' not in detail
    assert '進路の相談をしたのは、意見がほしかったから' in graph['nodes'][0]['context'][1]
    assert '家族の話を聞いたのは、話の続きを聞きたかったから' in graph['nodes'][1]['context'][1]


@pytest.mark.parametrize('before,after', [
    ('私は黙って', '同僚は黙って'), ('私は同僚に', '姉が同僚に'),
    ('私は同僚に', '私は上司に'), ('私は黙って', '黙って'),
    ('同僚から', '先輩から'), ('勉強の', 'もし勉強の'),
    ('相談した。', '相談したかった。'), ('話を聞いた。', '話を聞いたつもりだった。'),
    ('気持ちを理解したかったので、', ''), ('その後、', ''),
    ('研修', '仮定'), ('聞いた。', '聞いた。後で訂正した。'),
])
def test_reject_unclear_or_unconfirmed_consultations(before, after):
    second = RECORDS[1][0].replace(before, after)
    assert not _recorded_pairs((RECORDS[0], (second, '')), 'consultation_turns')


@pytest.mark.parametrize('mode', ['RECORDED', 'PERSON_WISH', 'DECIDED_PLAN', 'partial', 'observed', 'unknown'])
def test_require_all_recorded_sentences_even_when_citations_are_grouped_out_of_order(mode):
    prepared = _prepare(RECORDS)
    material = json.loads(prepared.material_json)
    nodes = []
    for f in material['fields']:
        passages = core._semantic_qualification_spans(f['text'])
        citations = [dict(field=f['field'], quote=passages[i]) for i in (2, 1, 0)]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=citations)
        nodes.append(dict(node_id=f"n{f['field']}", perspective='SELF', units=[unit]))
    unit = nodes[0]['units'][0]
    if mode == 'partial':
        unit['evidence'].pop(1)
    elif mode == 'observed':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'unknown':
        unit['unknowns'] = [dict(source_field=1, source_quote='異動')]
    else:
        unit['source_mode'] = mode
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('consultation_turns'))
    assert any(e['connection'] and e['connection'][1] == CONSULT_EDGE for e in entries) == (mode == 'RECORDED')


THREE = (
    ('予算を決めたかったので、私は先輩に印刷について相談した。次に、先輩から展示について相談された。'
     '事情を知りたかったので、私は話を聞いた。その後、私は先輩に搬入について相談した。', ''),
    ('先輩から広報について相談された。私は最後まで話を聞いた。次に、場所を決めたかったので、私は先輩に撮影について相談した。'
     'その後、先輩から会計について相談された。力になりたかったので、私は話を聞いた。', ''))
FOUR = (
    (THREE[0][0] + '続いて、先輩から音響の相談を受け、私は一緒に考えたくてじっくり話を聞いた。', ''),
    (THREE[1][0] + '続いて、日程を確認したかったので、私は先輩に撤収の相談をした。', ''))


@pytest.mark.parametrize('records,counts', [
    (THREE, '二度入れ替わっています。'),
    (FOUR, '三度入れ替わっています。'),
    ((THREE[0], FOUR[1]), '一つ目の記録では二度、二つ目の記録では三度'),
])
def test_alternating_turns_keep_every_action_and_only_explicit_purposes(records, counts):
    assert not any(e['connection'][1] == CONSULT_EDGE for e in _recorded_pairs(records, 'consultation_turns'))
    saved = _save(records, cited=((0, 3), (2, 4)))
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert all(counts in text for text in (opening, brief, detail, premium['edges'][0]['explanation']))
    assert '予算' not in opening and all(not n['context'] for n in free['nodes'] + plus['nodes'])
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    for graph in (plus, premium):
        assert [n['explanation'] for n in graph['nodes']] == [memo for memo, _ in records]
        assert graph['nodes'][0]['title'].startswith('印刷の相談をした／展示の話を聞いた／搬入の相談をした')
        assert graph['nodes'][1]['title'].startswith('広報の話を聞いた／撮影の相談をした／会計の話を聞いた')
    for text in (brief, detail):
        assert text.index('印刷') < text.index('展示') < text.index('搬入') < text.index('広報') < text.index('撮影') < text.index('会計')
        assert 'その後、先輩に搬入について相談しました。' in text
        assert '別の記録では、先輩から広報の相談を受け、最後まで話を聞きました。' in text
    assert all(n['summary'] == n['title'] for n in plus['nodes'] + free['nodes'])
    assert all(n['summary'] == n['context'][1] + '。' for n in premium['nodes'])
    first, second = [n['context'][1] for n in premium['nodes']]
    assert first.startswith('印刷の相談をしたのは、予算を決めたかったから。展示の話を聞いたのは、事情を知りたかったから')
    assert second.startswith('撮影の相談をしたのは、場所を決めたかったから。会計の話を聞いたのは、力になりたかったから')
    assert '搬入' not in first and '広報' not in second
    if records[0] == FOUR[0]:
        assert '音響の話を聞いたのは、一緒に考えたかったから' in first
        assert premium['nodes'][0]['title'].endswith('／音響の話を聞いた')
    if records[1] == FOUR[1]:
        assert '撤収の相談をしたのは、日程を確認したかったから' in second
        assert premium['nodes'][1]['title'].endswith('／撤収の相談をした')
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    saved['nodes'][0]['explanation'] = records[0][0].replace('先輩から', '後輩から')
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('before,after', [
    ('先輩から展示', '友人から展示'), ('私は話を', '後輩は話を'), ('私は話を', '話を'),
    ('次に、', ''), ('話を聞いた。', '話を聞きたかった。'), ('話を聞いた。', '話を聞かなかった。'),
    ('その後、', 'もしその後、'), ('相談した。', '相談した。取り消した。'),
    ('搬入', '印刷'), ('私は先輩に搬入', '先輩が私に搬入'),
    ('先輩から展示について相談された。事情を知りたかったので、私は話を聞いた。', '私は先輩に展示の相談をした。'),
])
def test_multiple_turns_do_not_absorb_uncertain_statements_or_changes_of_person(before, after):
    invalid = (THREE[0][0].replace(before, after), '')
    pairs = _recorded_pairs((invalid, THREE[1]), 'recurring_consultations')
    assert not any(e['connection'][1] == CONSULT_EDGE for e in pairs)


@pytest.mark.parametrize('problem', ['none', 'one', 'duplicate', 'partial', 'foreign', 'wish', 'unresolved', 'fragment'])
def test_unselected_turn_requires_two_independent_first_person_actions_in_a_complete_record(problem):
    prepared = _prepare(THREE)
    material = json.loads(prepared.material_json)
    nodes = []
    for field, indexes in zip(material['fields'], ((0, 3), (2, 4)), strict=True):
        sentences = core._semantic_qualification_spans(field['text'])
        citations = [dict(field=field['field'], quote=sentences[i]) for i in indexes]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=citations)
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[unit]))
    unit = nodes[0]['units'][0]
    if problem == 'one':
        unit['evidence'].pop()
    elif problem == 'duplicate':
        unit['evidence'][1] = unit['evidence'][0]
    elif problem == 'partial':
        unit['evidence'][0]['quote'] = '予算を決めたかった'
    elif problem == 'foreign':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    elif problem == 'wish':
        unit['source_mode'] = 'PERSON_WISH'
    elif problem == 'unresolved':
        unit['unknowns'] = [dict(source_field=1, source_quote='展示')]
    elif problem == 'fragment':
        material['fields'][0]['fragment_is_complete_field'] = False
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('recurring_consultations'))
    assert any(e['connection'] and e['connection'][1] == CONSULT_EDGE for e in entries) == (problem == 'none')


def test_one_reason_per_conversation_stays_with_its_own_decision():
    records = ((THREE[0][0].replace('事情を知りたかったので、', ''), ''),
               (THREE[1][0].replace('力になりたかったので、', ''), ''))
    saved = _save(records, cited=((0, 3), (1, 2)))
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert [n['context'] for n in graph['nodes']] == [
        ['記録にある理由', '印刷の相談をしたのは、予算を決めたかったから'],
        ['記録にある理由', '撮影の相談をしたのは、場所を決めたかったから']]
    assert '力になりたかった' not in detail and '事情を知りたかった' not in detail
    no_reasons = (records[0][0].replace('予算を決めたかったので、', ''), '')
    pairs = _recorded_pairs((no_reasons, records[1]), 'recurring_consultations')
    assert not any(e['connection'][1] == CONSULT_EDGE for e in pairs)
