"""Final authoring, admission and public read of grounded primary structures."""
import asyncio
import hashlib
import json
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

import analysis_cumulative_service as service
import analysis_semantic_map as maps
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER
from test_analysis_node_local_native_profile import accepts
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v11_display import map_stages
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v13_separate_record_titles import wire

FIRST = '会議では、自分で選んだ仕事なので私から引き受けた。'
SECOND = '家では手伝うと決められてしまい、自分で決めたかったので断った。'


def scenario(*notes, self_report=False, version=True):
    old, plan, bodies = map_stages(*notes)
    snapshot = json.loads(old.source_snapshot_json)
    if self_report:
        snapshot['members'][0]['original'].update(emotions=['自己理解'])
    p = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures=version)
    for node in bodies['nodes'].values():
        node['units']['u1'].update(unknowns=[], source_mode='PERSON_JUDGMENT')
    return p, plan, bodies


def reading(scope='across_records', anchors=('n1.u1.e1', 'n2.u1.e1')):
    return dict(anchors=list(anchors), scope=scope, heading='自分で選ぶ余地',
                reading='手を貸すかを決める場面では、ご自身で引き受けるかどうかを選べることを大切にしています。')


def v2_reading():
    return dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
                criterion='手を貸すかを考えるとき、ご自身で引き受けるかどうかを決められることを大切にしています。',
                case_reading='会議では自分から手を挙げ、家では断った二つの選択に、決める余地があったかどうかが表れています。',
                heading='自分で選ぶ余地')


def v3_reading():
    return dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records', decision_factor='選べる余地',
                criterion='引き受けるとき、ご自身で選べる余地があることを大切にしています。',
                case_reading='会議では自分で選んだ仕事を引き受け、家では先に手伝うと決まっていて断ったことに、選べる余地の違いが表れています。',
                heading='引き受ける前のひと言')


def test_same_observed_action_can_have_two_bound_reasons():
    first = '自分で準備できたので、私は資料確認を引き受けた。'
    second = '相手が困っていたので、私は資料確認を引き受けた。'
    p, plan, bodies = scenario(first, second, version='karen.v3')
    material = json.loads(p.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records', decision_factor='引き受ける理由',
        criterion='同じ資料確認でも、引き受ける理由は場面ごとに違っています。',
        case_reading='引き受ける理由が自分で準備できたことだった日も、相手が困っていた日も、資料確認を引き受けました。',
        heading='同じ手伝いを選んだ二つの場面')
    # The authored contrast must pair each source condition with its own action.
    assert core._read_primary_structures(p, material, nodes, [axis]) == []
    axis['case_reading'] = ('自分で準備できたときは資料確認を引き受けました。'
                            '相手が困っていたときも資料確認を引き受け、引き受ける理由が異なっています。')
    assert core._read_primary_structures(p, material, nodes, [axis])[0]['criterion'] == axis['criterion']


@pytest.mark.parametrize('statement,should_admit', [
    ('提出に間に合う日には連絡も引き受けた。', True),
    ('提出に間に合う日には連絡も引き受ける。', False),
    ('提出に間に合う日には同僚が連絡も引き受けた。', False),
])
def test_case_071_deadline_condition_highlights_the_two_actual_choices(statement, should_admit):
    first = '翌日の提出に遅れる見込みだったので仕事を断った。'
    prepared, plan, bodies = scenario(first, statement, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'], decision_factor='提出',
        criterion='提出への影響を見て、手伝える範囲を決めています。',
        case_reading='翌日の提出に遅れる見込みだったため仕事を断りました。提出に間に合う日は連絡も引き受けました。',
        heading='手伝える範囲')
    material = json.loads(prepared.material_json)
    axes = core._read_primary_structures(prepared, material, nodes, [axis])
    if not should_admit:
        assert not axes
        return
    admitted, = axes
    assert admitted['criterion'] == axis['criterion']
    assert admitted['node_refs'] == ['n1', 'n2']
    assert admitted['description'].endswith(axis['case_reading'])
    edge = core._v3_source_contrast_edge(material, nodes, axes, [])
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
    assert edge['label'] == '翌日の提出に遅れる見込みだった → 仕事を断った／提出に間に合う → 連絡も引き受けた'


def test_case_071_thought_conditions_still_draw_a_map_with_separate_action_fields():
    from test_analysis_cumulative import source_snapshot

    sources = (
        ('翌日の提出に遅れる見込みだったので仕事を断った。', '相手へ代わりの相談先だけ伝えた。'),
        ('提出に間に合う日には連絡も引き受けた。', '資料確認と連絡案を作った。'),
    )
    snapshot = source_snapshot(2)
    for member, (thought, action) in zip(snapshot['members'], sources, strict=True):
        member['original'].update(memo=thought, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                                         primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    thought_refs = []
    raw_plan, raw_nodes = [], {}
    for record in material['records']:
        node_id = 'n' + str(len(raw_plan) + 1)
        plan_units, body_units = [], {}
        for field in material['fields']:
            if field['record'] != record['record']:
                continue
            unit_id = 'u' + str(len(plan_units) + 1)
            if field['field_path'] == 'memo':
                thought_refs.append(node_id)
            quote = field['text']
            roots = [dict(quote=quote, field=field['field'])]
            plan_units.append(dict(evidence=roots))
            body_units[unit_id] = dict(evidence_ref=f'{node_id}.{unit_id}', source_mode='RECORDED',
                fact_parts={core._semantic_fact_part_key(roots, 0): quote}, unknowns=[])
        raw_plan.append(dict(node_id=node_id, units=plan_units))
        title = plan_units[0]['evidence'][0]['quote']
        raw_nodes[node_id] = dict(units=body_units, node_kind='STATE_CONTEXT',
                                 perspective='SELF', title=title, meaning='')
    plan = dict(schema_version=core._semantic_v4_schema('PLAN'), nodes=raw_plan)
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'),
                  plan_sha256=core.semantic_map_hash(plan), nodes=raw_nodes)
    axis = dict(scope='across_records', anchors=[ref + '.u1.e1' for ref in thought_refs], decision_factor='提出',
        criterion='提出への影響を見て、手伝える範囲を決めています。',
        case_reading='翌日の提出に遅れる見込みだったため仕事を断りました。提出に間に合う日は連絡も引き受けました。',
        heading='手伝える範囲')
    joined = core._semantic_v4_join(plan, bodies)
    relations = dict(schema_version=core._semantic_v4_schema('RELATIONS'),
        nodes_sha256=core.semantic_map_hash(joined), qualification_review={}, primary_structures=[axis], edges=[],
        overview=dict(node_refs=list(raw_nodes), title_proposal='', title='2件の記録を振り返って'))
    accepted = core.semantic_node_local_v4_relations(prepared, plan, bodies, relations)
    assert accepted['overview']['primary_structures'][0]['criterion'] == axis['criterion']
    edge, = accepted['edges']
    assert [edge['from'], edge['to']] == thought_refs
    assert '→ 連絡も引き受けた' in edge['label']
    assert [len(node['units']) for node in accepted['nodes']] == [2, 2]

def observed_v2_repeated_conclusion():
    # The complete, authored axis from the second fictional RELATIONS run.
    return dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
                criterion='自分で選んだ仕事か、手伝うと決められてしまったか。',
                case_reading='会議では自分で選んだ仕事は引き受けたが、家では手伝うと決められてしまい、自分で決めたかったので断った。',
                heading='自分で選んだ仕事か、手伝うと決められてしまったか。')


def v3_renamed_previous_response():
    previous = observed_v2_repeated_conclusion()
    return dict(anchors=previous['anchors'], scope=previous['scope'], decision_factor='自分で選んだ',
                criterion=previous['criterion'], case_reading=previous['case_reading'], heading='自分の返事')


@pytest.mark.parametrize('version, authored, publish, current_prompt, unbound_sibling, punctuation', [
    ('karen.v1', reading, True, True, False, True), ('karen.v2', v2_reading, True, True, False, True),
    ('karen.v2', observed_v2_repeated_conclusion, False, True, False, True),
    ('karen.v3', v3_reading, True, True, False, True), ('karen.v3', v3_renamed_previous_response, False, True, False, True),
    ('karen.v3', v3_reading, True, False, False, True),
    ('karen.v3', v3_reading, True, True, True, True),
    ('karen.v3', v3_reading, True, True, False, False),
])
def test_final_native_receipt_and_saved_graph_show_conditional_conclusion_and_hide_private_anchors(
        version, authored, publish, current_prompt, unbound_sibling, punctuation, monkeypatch):
    notes = [FIRST, SECOND] if punctuation else [note.removesuffix('。') for note in (FIRST, SECOND)]
    p, plan, bodies = scenario(*notes, version=version)
    axis = authored()
    description = axis.get('reading') or axis['criterion'] + axis['case_reading']
    nodes = core._semantic_v4_join(plan, bodies)
    plan_wire = packet(p, [[[(i, note)]] for i, note in enumerate(notes, 1)])
    material = json.loads(p.material_json)
    from analysis_plan_source_choices import WholeMapTitle
    scope = WholeMapTitle(material, nodes).neutral
    axes = [axis]
    if unbound_sibling:
        repeated_anchor = dict(axis, anchors=[axis['anchors'][0]] * 2)
        with pytest.raises(core.AnalysisSemanticMapError, match='analysis_primary_structure_unbound'):
            core._read_primary_structures(p, material, nodes, [repeated_anchor])
        axes.insert(0, repeated_anchor)
    rel = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
               qualification_review={}, edges=[], overview=dict(node_refs=['n1', 'n2'], title_proposal='', title=scope),
               primary_structures=axes)
    receipts = []
    for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                            (plan_wire, wire(p, plan, bodies), rel), strict=True):
        messages = core.semantic_node_local_v4_messages(p, phase, plan=plan if phase != 'PLAN' else None,
            nodes=bodies if phase == 'RELATIONS' else None, direct_structure_reading=current_prompt)
        if phase == 'RELATIONS':
            assert json.loads(messages[1]['content'])['primary_structure_reading'] == version
            assert accepts(value, messages)
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
                             raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    received = dict(schema_version=core.semantic_node_local_v4_artifact_schema(p), phases=receipts)
    artifact, coverage = maps.build_semantic_map(p, response(p, received))
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    text = artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    assert coverage['mapped_count'] == 2
    expected = [dict(scope='across_records', title=axis['heading'], description=description, node_refs=['n1', 'n2'])]
    if version == 'karen.v3':
        expected[0]['criterion'] = axis['criterion']
    assert graph['overview']['primary_structures'] == (expected if publish else [])
    if version == 'karen.v3' and publish:
        free, free_text = service.map_projection_for_plan(graph, 'free')
        plus, plus_text = service.map_projection_for_plan(graph, 'plus')
        assert [n['node_ref'] for n in free['nodes']] == ['n1', 'n2']
        assert free['edges'][0]['label'] == plus['edges'][0]['label']
        assert '私から引き受けた' in free['edges'][0]['label'] and '断った' in free['edges'][0]['label']
        assert axis['case_reading'] not in free_text
        assert axis['case_reading'] in plus_text
    assert (description in text) == publish
    assert 'n1.u1.e1' not in json.dumps(graph)
    assert 'decision_factor' not in json.dumps(graph)
    private = artifact.private_evidence()['graph']['meaning_review']['node_local_plan']['phase_artifact']
    assert private['phases'][-1]['raw'] == receipts[-1]['raw']
    row = dict(id=str(UUID(artifact.artifact_id[9:])), content_text=text, source_profile='cumulative.v1',
               report_mode='standard', content_json=dict(report_mode='standard', watashiMap=graph, map_context=coverage))
    stored = dict(items=[row], subscription_tier='free', matched=True, history_limit=2)
    monkeypatch.setattr(service, '_rpc', AsyncMock(return_value=json.loads(json.dumps(stored))))
    refetched, = asyncio.run(service.read_maps(OWNER, report_id=row['id']))['items']
    assert refetched == row
    payload = dict(meta=refetched['content_json']['watashiMap'], item=refetched, content_text=refetched['content_text'])
    assert service.map_response_for_renderer(payload, 'semantic.v2')['meta'] == graph
    old = service.map_response_for_renderer(payload, 'semantic.v1')
    assert 'primary_structures' not in old['meta']['overview']
    assert 'primary_structures' not in old['item']['content_json']['watashiMap']['overview']
    assert 'primary_structures' in graph['overview']


@pytest.mark.parametrize('fault', ['one_record', 'copied_note', 'unknown_anchor', 'same_anchor', 'only_other_person',
                                   'four_claims', 'duplicated_axis', 'wish_only', 'claim_as_source'])
def test_reject_unbound_repeated_or_overgeneralised_readings(fault):
    p, plan, bodies = scenario(FIRST, FIRST if fault == 'copied_note' else SECOND)
    nodes = core._semantic_v4_join(plan, bodies)
    axes = [reading()]
    if fault == 'one_record':
        axes = [reading(anchors=['n1.u1.e1'])]
    if fault == 'unknown_anchor':
        axes = [reading(anchors=['n1.u99.e1'])]
    if fault == 'same_anchor':
        axes = [reading(anchors=['n1.u1.e1'] * 2)]
    if fault == 'only_other_person':
        for node in nodes:
            node['perspective'] = 'OBSERVED_INTERACTION'
    if fault in ('four_claims', 'duplicated_axis'):
        axes *= 4 if fault == 'four_claims' else 2
    if fault == 'wish_only':
        for node in nodes:
            node['units'][0]['source_mode'] = 'PERSON_WISH'
    if fault == 'claim_as_source':
        axes[0]['reading'] = FIRST
    with pytest.raises(core.AnalysisSemanticMapError):
        core._read_primary_structures(p, json.loads(p.material_json), nodes, axes)


def test_single_self_interpretation_and_one_off_event_have_different_scope():
    p, plan, bodies = scenario('人と過ごした後は一人で本を読む時間も大切だと思った。', self_report=True)
    material = json.loads(p.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axes = [reading('self_report', ['n1.u1.e1'])]
    assert core._read_primary_structures(p, material, nodes, axes)[0]['scope'] == 'self_report'
    material['records'][0]['selected_emotions'] = ['喜び']
    with pytest.raises(core.AnalysisSemanticMapError):
        core._read_primary_structures(p, material, nodes, axes)
    assert core._read_primary_structures(p, material, nodes, [reading('in_this_record', ['n1.u1.e1'])])
    assert core._read_primary_structures(p, material, nodes, []) == []
    material['fields'][0]['field_path'] = 'memo_action'
    with pytest.raises(core.AnalysisSemanticMapError):
        core._read_primary_structures(p, material, nodes, [reading('in_this_record', ['n1.u1.e1'])])


def test_v3_single_choice_requires_the_anchored_reason_and_same_recorded_choice():
    prepared, plan, bodies = scenario(FIRST, version='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(scope='in_this_record', anchors=['n1.u1.e1'], heading='会議で仕事を引き受けた場面',
                decision_factor='自分で選んだ仕事',
                criterion='自分で選んだ仕事だったことが、この場面で引き受けた理由です。',
                case_reading='会議では、自分で選んだ仕事だったため、引き受けました。')
    assert core._read_primary_structures(prepared, material, nodes, [axis])[0]['scope'] == 'in_this_record'
    for unsupported in (
        dict(axis, decision_factor='昇進', criterion='昇進を大切にしています。',
             case_reading='会議では昇進を考えて引き受けました。'),
        dict(axis, case_reading=axis['case_reading'].replace('引き受けました', '断りました')),
        dict(axis, criterion='自分で選んだ仕事を引き受けた後、別の仕事は断ったと書いています。'),
    ):
        assert core._read_primary_structures(prepared, material, nodes, [unsupported]) == []


@pytest.mark.parametrize('ending,accepted', [
    ('と思った。', True),
    ('と思いました。', True),
    ('と感じました。', True),
    ('と気づきました。', True),
    ('と考えました。', True),
    ('と考えています。', False),
    ('とは考えませんでした。', False),
])
def test_v3_self_report_requires_the_anchored_statement_and_the_self_insight_selection(ending, accepted):
    statement = '説明書を読める時間を大切にしたい'
    initial, plan, bodies = scenario(statement + ending, self_report=True, version='karen.v3')
    snapshot = json.loads(initial.source_snapshot_json)
    action = '説明書を読める時間が取れたので組み立てを引き受けた。'
    snapshot['members'][0]['original']['memo_action'] = action
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=initial.prompt_version,
                                        primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    nodes[0]['units'].append(dict(source_mode='RECORDED', unknowns=[], fact=action,
                                  evidence=[dict(field=2, quote=action)]))
    axis = dict(scope='self_report', anchors=['n1.u1.e1', 'n1.u2.e1'], heading='組み立てを引き受けた条件',
                decision_factor='説明書を読める時間',
                criterion='説明書を読める時間が、組み立てを引き受けたときの条件でした。',
                case_reading='説明書を読める時間が取れたため、組み立てを引き受けました。')
    axes = core._read_primary_structures(prepared, material, nodes, [axis])
    assert [item['scope'] for item in axes] == (['self_report'] if accepted else [])
    assert core._read_primary_structures(prepared, material, nodes, [dict(axis, anchors=['n1.u1.e1'])]) == []
    invented = dict(axis, decision_factor='昇進', criterion='昇進を大切にしています。',
                    case_reading='会議では昇進を考えて引き受けました。')
    assert core._read_primary_structures(prepared, material, nodes, [invented]) == []
    material['records'][0]['selected_emotions'] = ['喜び']
    assert core._read_primary_structures(prepared, material, nodes, [axis]) == []


@pytest.mark.parametrize('case_reading', [
    '11月8日に残した自己理解です。',
    '「説明書を確認する時間を大切にしたい」と振り返っています。',
])
def test_self_report_quotation_does_not_supply_a_structural_conclusion(case_reading):
    memo = '説明書を確認する時間を大切にしたいと考えました。'
    prepared, plan, bodies = scenario(memo, self_report=True, version='karen.v3')
    bodies['nodes']['n1']['units']['u1']['source_mode'] = 'PERSON_WISH'
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(scope='self_report', anchors=['n1.u1.e1'], heading='説明書を読む前の気づき',
                decision_factor='説明書を確認する時間',
                criterion='「説明書を確認する時間を大切にしたい」と記しています。', case_reading=case_reading)
    assert core._read_primary_structures(prepared, material, nodes, [axis]) == []


def test_direct_v3_uses_only_admitted_sources_to_suggest_choice_anchors():
    accepted = '自分の集計が終わっていて、できる範囲も先に聞いてくれたので引き受けた。'
    spoken = '返却本の整理を全部引き受けると間に合わないので、棚一列ならできると伝えた。'
    realized = '一列を片づけてから集計を提出した。'
    realization = '時間があるかだけで決めていないと気づいた。'
    prepared, plan, nodes = scenario(accepted, spoken, realized, realization, version='karen.v3')
    plan_prompt, _ = core.semantic_node_local_v4_messages(prepared)
    relation_prompt, _ = core.semantic_node_local_v4_messages(prepared, 'RELATIONS', plan=plan, nodes=nodes)
    assert 'その一文を丸ごと引用します' in plan_prompt['content']
    assert '実際に一部を引き受けた場面にはその範囲を書き' in relation_prompt['content']
    assert '出典番号はanchorsだけに書きます' in relation_prompt['content']
    assert '自己理解を選択した記録がないので、self_reportは使いません' in relation_prompt['content']
    assert '条件と実際の選択が原文一文にある出典の候補は n1.u1.e1（記録1） です。' in relation_prompt['content']
    assert 'その場面に限定したin_this_recordを検討します' in relation_prompt['content']

    material = json.loads(prepared.material_json)
    joined = core._semantic_v4_join(plan, nodes)
    across = dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
        decision_factor='集計提出の優先度と時間的余裕', criterion='自分の集計が終わっているか、閉館までに提出できるか',
        case_reading=('n1 では集計が完了しており余裕があったため、同僚の頼みを「できる範囲」で引き受けた。'
                      'n2 では集計提出の約束があり時間的制約があったため、頼みを「一列だけ」という条件付きで引き受けた。'),
        heading='手伝える範囲を決める要因')
    assert core._read_primary_structures(prepared, material, joined, [across]) == []
    single = dict(anchors=['n1.u1.e1'], scope='in_this_record', decision_factor='できる範囲',
        criterion='集計が終わり、できる範囲を先に聞いてもらえたこの場面では引き受けました。',
        case_reading='自分の集計が終わっていて、できる範囲も先に聞いてくれたので引き受けました。',
        heading='整理を引き受けた場面')
    assert core._read_primary_structures(prepared, material, joined, [single])[0]['criterion'] == single['criterion']

    prepared, plan, nodes = scenario(realization, accepted, self_report=True, version='karen.v3')
    relation_prompt, _ = core.semantic_node_local_v4_messages(prepared, 'RELATIONS', plan=plan, nodes=nodes)
    assert '自己理解を選択した一記録に本人が明記した気づき' in relation_prompt['content']


@pytest.mark.parametrize('action,admitted', [
    ('一緒に申請書を二枚確認した。', True),
    ('同僚が申請書を二枚確認した。', False),
    ('一緒に領収書を二枚確認した。', False),
    ('一緒に申請書を二枚確認しようと思った。', False),
    ('一緒に申請書を二枚確認しなかった。', False),
    ('申請書を運んで領収書を二枚確認した。', False),
])
def test_recover_only_a_completed_action_for_the_same_recorded_request(action, admitted):
    from test_analysis_cumulative import source_snapshot

    request = '同僚に申請書の確認を頼まれた。'
    reason = '時間が空いていたので引き受けた。'
    snapshot = source_snapshot(1)
    snapshot['members'][0]['original'].update(memo=request + reason, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
        recover_witnessed_structures=True)
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id='n1', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
        evidence=[dict(field=1, quote=request), dict(field=1, quote=reason), dict(field=2, quote=action)])])]
    retained = []
    axes = core._v3_read_witnessed_request_acceptance(prepared, material, nodes,
        [dict(scope='across_records', anchors=['n1.u1.e2'])], retained)
    if admitted:
        axis, = axes
        assert axis['scope'] == 'in_this_record' and axis['node_refs'] == ['n1']
        assert axis['criterion'] == '時間が空いていたので、申請書の確認を引き受けました。'
        assert axis['description'] == axis['criterion'] + '一緒に申請書を二枚確認しました。'
        assert retained[0][1]['anchors'] == ['n1.u1.e1', 'n1.u1.e2', 'n1.u1.e3']
    else:
        assert not axes and not retained


@pytest.mark.parametrize('first_action,second_action,admitted', [
    ('一段を整理してから報告書を提出した。', '報告書を提出してから、資料の棚を一段整理した。', True),
    ('一段を整理してから報告書を提出する予定だった。', '報告書を提出してから、資料の棚を一段整理した。', False),
    ('一段を整理してから報告書を提出しなかった。', '報告書を提出してから、資料の棚を一段整理した。', False),
    ('同僚が一段を整理してから、私は報告書を提出した。', '報告書を提出してから、資料の棚を一段整理した。', False),
    ('一段を整理してから報告書を提出した。', '報告書を提出してから、同僚が資料の棚を一段整理した。', False),
    ('一段を整理してから報告書を提出した。', '報告書を提出してから、道具の棚を一段整理した。', False),
    ('一段を整理してから報告書を提出した。', '報告書を提出してから、資料の棚を二段整理した。', False),
    ('一段を整理してから報告書を提出した。', '一段を整理してから報告書を提出した。', False),
])
def test_portion_order_requires_two_observed_sequences_of_the_same_tasks(first_action, second_action, admitted):
    from test_analysis_cumulative import source_snapshot

    sources = [(
        '閉館までに報告書を出す約束があった。',
        '資料の整理を全部引き受けると間に合わないので、棚一段ならできると伝えた。', first_action), (
        '報告書を先に出す約束と、同僚を手伝いたい気持ちの両方があった。',
        '手伝うのは報告書を出した後の一段にすると自分で決めた。', second_action)]
    snapshot = source_snapshot(2)
    nodes = []
    for index, (member, (condition, choice, action)) in enumerate(zip(snapshot['members'], sources, strict=True), 1):
        member['original'].update(memo=condition + choice, memo_action=action)
        notes = dict(field=index * 2 - 1, quote=condition), dict(field=index * 2 - 1, quote=choice)
        nodes.append(dict(node_id=f'n{index}', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
            evidence=[*notes, dict(field=index * 2, quote=action)])]))
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        primary_structures='karen.v3', recover_witnessed_structures=True)
    retained = []
    axes = core._v3_read_witnessed_portion_order(prepared, json.loads(prepared.material_json), nodes, retained)
    if not admitted:
        assert axes == retained == []
        return
    axis, = axes
    assert axis['scope'] == 'across_records' and axis['node_refs'] == ['n1', 'n2']
    assert axis['criterion'] == '資料の棚を一段整理した二つの場面では、整理と報告書の提出の順番が異なりました。'
    assert '棚一段ならできると伝えました。一段を整理してから報告書を提出しました。' in axis['description']
    assert '一段にすると自分で決めました。報告書を提出してから、資料の棚を一段整理しました。' in axis['description']
    assert '断' not in axis['description']
    assert [roots for roots, _, _ in retained[0][1]['witnessed_portion_order']] == [
        ['n1.u1.e1', 'n1.u1.e2', 'n1.u1.e3'], ['n2.u1.e1', 'n2.u1.e2', 'n2.u1.e3']]


@pytest.mark.parametrize('version', ['karen.v1', 'karen.v2', 'karen.v3'])
def test_history_merge_native_parser_preserves_structure_and_leaf_never_authors_one(version):
    from dataclasses import replace

    import analysis_merge_wire as merge
    from test_analysis_merge_transport import source_merge
    from test_analysis_node_local_native_profile import advance
    from test_emlis_natural_reply_probe_http import probe
    from analysis_plan_source_choices import WholeMapTitle

    p, plan, bodies = scenario(FIRST, SECOND, version=version)
    stage = source_merge([FIRST, SECOND])
    material = json.loads(stage.material_json)
    material['primary_structure_reading'] = version
    stage = replace(stage, parent=p, material_json=core.semantic_map_canonical(material))
    messages = core.semantic_node_local_v4_wire_messages(stage, 'RELATIONS', plan=plan, nodes=bodies)
    codec = merge.response_codec(messages)
    overview = dict(node_refs=['n1', 'n2'], title_proposal='', title=WholeMapTitle(
        material, core._semantic_v4_join(plan, bodies)).neutral)
    authored = {'karen.v1': reading, 'karen.v2': v2_reading, 'karen.v3': v3_reading}
    rel = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=codec.binding,
               qualification_review={}, edges=[], overview=overview, primary_structures=[authored[version]()])
    physical = codec.encode(rel)
    raw = merge.compact_json(physical)
    alphabet = ''.join(dict.fromkeys(merge.compact_json(messages) + raw))
    completed = advance(probe.semantic_json_parser(messages, alphabet), raw)
    assert completed.can_end() and json.loads(completed.projected_prefix()) == rel
    joined = core.semantic_node_local_v4_relations(stage, plan, bodies, codec.decode(physical))
    assert joined['overview']['primary_structures'][0]['node_refs'] == ['n1', 'n2']
    refs = tuple(m.saved_record_ref for m in p.frozen.members)
    leaf = core.prepare_semantic_leaf(p, refs)
    leaf_messages = core.semantic_node_local_v4_messages(leaf, 'RELATIONS', plan=plan, nodes=bodies)
    assert 'primary_structures' not in probe.semantic_output_schema(leaf_messages)['properties']


def test_history_merge_keeps_24_record_bindings_and_draws_the_admitted_choice_pair():
    import analysis_merge_wire as merge
    from analysis_plan_source_choices import WholeMapTitle, source_node_titles
    from test_analysis_cumulative import source_snapshot
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    notes = [f'{n}番の見本を確認した。' for n in range(1, 25)]
    # The two choices live in different leaves and are both u2, not the
    # leading source in their respective nodes.
    notes[1], notes[13] = FIRST, SECOND
    snapshot = source_snapshot(24, tier='premium')
    for member, note in zip(snapshot['members'], notes, strict=True):
        member['original'].update(memo=note, memo_action='')
    parent = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    refs = tuple(member.saved_record_ref for member in parent.frozen.members)

    def receipt(phase, messages, authored):
        raw = merge.compact_json(authored)
        return dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
                    raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100)

    leaves = []
    for index in (0, 12):
        leaf = core.prepare_semantic_leaf(parent, refs[index:index + 12])
        plan = nodes = None
        receipts = []
        for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
            messages = core.semantic_node_local_v4_wire_messages(leaf, phase, plan=plan, nodes=nodes)
            _, _, authored = bind_reply(messages)
            receipts.append(receipt(phase, messages, authored))
            if phase == 'PLAN':
                plan = core.admit_semantic_node_local_v4_plan_response(leaf, authored)
            if phase == 'NODES':
                nodes = core.admit_semantic_node_local_v4_nodes_response(leaf, plan, authored)
        leaves.append((leaf, response(leaf, dict(schema_version=core.semantic_node_local_v4_artifact_schema(leaf),
                                                  phases=receipts))))

    stage = core.prepare_semantic_merge(parent, tuple(leaves))
    material = json.loads(stage.material_json)
    assert [field['text'] for field in material['fields']] == notes
    assert all(field['fragment_is_complete_field'] for field in material['fields']) and not material['omitted_ranges']
    units = [[[(i, notes[i - 1])]] for i in range(1, 25)]
    raw_plan = packet(stage, [units[i] + units[i + 1] for i in range(0, len(units), 2)])
    plan = core.admit_semantic_node_local_v4_plan_response(stage, raw_plan, merge_anchors=True,
        merge_action_sources=True, context_sources=True, distinct_context_sources=True,
        speaker_context_sources=True, attributed_context_sources=True)
    fact_slots = core._semantic_node_fact_sources(plan, material, stage.prompt_version)
    raw_nodes = dict(schema_version=core._semantic_v4_schema('NODES'), plan_sha256=core.semantic_map_hash(
        ['analysis.node-facts.v1', 'NODES', stage.request_ref, plan]), nodes={})
    for node in plan['nodes']:
        ref = node['node_id']
        title = source_node_titles(material, node['units'], ())[0]
        raw_nodes['nodes'][ref] = dict(node_kind='CHOICE_OUTPUT', perspective='SELF', title=title, meaning='', units={
            unit: dict(evidence_ref=f'{ref}.{unit}', source_mode='RECORDED', fact_parts={key: ordinal}, unknowns=[])
            for (node_id, unit, key), (ordinal, _) in fact_slots.items() if node_id == ref})
    nodes = core.admit_semantic_node_local_v4_nodes_response(stage, plan, raw_nodes, bound_titles=True, ordered_titles=True)
    joined = core._semantic_v4_join(plan, nodes)
    axis = dict(v3_reading(), anchors=['n1.u2.e1', 'n7.u2.e1'])
    invalid = dict(axis, scope='self_report', anchors=['n1.u2.e1'])
    rel = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(joined),
               qualification_review={}, edges=[], primary_structures=[invalid, axis],
               overview=dict(node_refs=list(nodes['nodes']), title_proposal='', title=WholeMapTitle(material, joined).neutral))

    def receipts_for(*, source_reading, primary_structures=None):
        receipts = []
        relations = rel if primary_structures is None else dict(rel, primary_structures=primary_structures)
        for phase, logical in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES, (raw_plan, raw_nodes, relations), strict=True):
            args = dict(plan=plan if phase != 'PLAN' else None, nodes=nodes if phase == 'RELATIONS' else None)
            messages = core.semantic_node_local_v4_wire_messages(stage, phase, **args, merge_source_reading=source_reading)
            restored = merge.legacy_messages(messages)
            if source_reading:
                old = core.semantic_node_local_v4_wire_messages(stage, phase, **args, merge_source_reading=False)
                assert restored[1] == merge.legacy_messages(old)[1]
                assert len(core.semantic_map_canonical(messages).encode()) <= len(core.semantic_map_canonical(old).encode())
            if phase == 'PLAN' and source_reading:
                assert '一文を丸ごと引用' in messages[0]['content']
            if phase == 'RELATIONS' and source_reading:
                assert 'self_reportは使いません。' in messages[0]['content']
                assert 'n1.u2.e1 (record 2), n7.u2.e1 (record 14)' in messages[0]['content']
            assert len(core.semantic_map_canonical(messages).encode()) < core.SEMANTIC_HISTORY_MERGE_MAX_PROMPT_BYTES
            physical = merge.response_codec(messages).encode(logical)
            receipts.append(dict(receipt(phase, messages, physical), logical_messages_sha256=core.semantic_map_hash(restored)))
        return dict(schema_version=core.semantic_node_local_v4_artifact_schema(stage),
                    merge_wire_version=merge.JUDGMENT_VERSION, phases=receipts)

    previous, current = receipts_for(source_reading=False), receipts_for(source_reading=True)
    assert core.assemble_semantic_node_local_v4(stage, previous)['edges'] == []
    unsupported = core.assemble_semantic_node_local_v4(stage, receipts_for(source_reading=True, primary_structures=[invalid]))
    assert unsupported['overview']['primary_structures'] == unsupported['edges'] == []
    result = core.build_semantic_stage(stage, response(stage, current))
    assert result.coverage['mapped_count'] == 24
    private = result.artifact.private_evidence()
    assert {ref for node in private['graph']['nodes'] for ref in node['record_refs']} == set(refs)
    public = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert len(public['overview']['primary_structures']) == 1
    assert public['overview']['primary_structures'][0]['criterion'] == axis['criterion']
    edge, = public['edges']
    assert ('n1', 'n7') == (edge['from_ref'], edge['to_ref'])
    assert '私から引き受けた' in edge['label'] and '断った' in edge['label']
    for tier in ('free', 'plus', 'premium'):
        graph, description = service.map_projection_for_plan(public, tier)
        expected = dict(edge, explanation=edge['label'] if tier == 'free' else axis['case_reading'])
        assert graph['edges'] == [expected]
        assert axis['criterion'] in description
        assert (axis['case_reading'] in description) == (tier != 'free')

    for anchors in (['n1.u2.e1', 'n1.u2.e1'], ['n1.u2.e1', 'n99.u1.e1']):
        rejected = dict(axis, anchors=anchors)
        repaired = receipts_for(source_reading=True, primary_structures=[rejected, axis])
        graph = core.build_semantic_stage(stage, response(stage, repaired)).artifact.safe_projection(
            authenticated_owner_scope=OWNER)
        assert {key: value for key, value in graph.items() if key != 'projection_of'} == {
            key: value for key, value in public.items() if key != 'projection_of'}
        with pytest.raises(core.AnalysisSemanticMapError, match='analysis_primary_structure_unbound'):
            core.assemble_semantic_node_local_v4(stage, receipts_for(
                source_reading=True, primary_structures=[rejected]))
        with pytest.raises(core.AnalysisSemanticMapError, match='analysis_primary_structure_unbound'):
            core.assemble_semantic_node_local_v4(stage, receipts_for(
                source_reading=False, primary_structures=[rejected, axis]))


@pytest.mark.parametrize('model_generation, configured, enabled', [
    ('4B', None, False), ('4B', 'karen.v3', False), ('4B', 'free_plus.v1', False),
    ('9B', None, False), ('9B', 'karen.v3', 'karen.v3'), ('9B', 'free_plus.v1', 'karen.v3'),
])
def test_direct_transport_primary_structure_mode_requires_the_pinned_9b_alias(monkeypatch, model_generation, configured, enabled):
    import analysis_model_source as sources

    monkeypatch.delenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING', raising=False)
    monkeypatch.delenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', raising=False)
    if configured == 'free_plus.v1':
        monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', configured)
    elif configured:
        monkeypatch.setenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING', configured)
    model = sources.SEMANTIC_OCCURRENCE_V24_MODEL if model_generation == '4B' else sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL
    source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/v1/chat/completions',
        model=model, api_key='synthetic', semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    assert sources.analysis_model_primary_structure_reading(source) == enabled


@pytest.mark.parametrize('fault', ['one_wish', 'one_record', 'duplicate_quote', 'unrelated_cases',
                                   'repeat_heading', 'raw_reference', 'raw_node_identifier',
                                   'raw_unit_identifier', 'question', 'copied_source',
                                   'multiple_record_self_report', 'multiple_record_single_scope', 'invented_force'])
def test_v3_keeps_the_graph_when_optional_structure_lacks_a_complete_reading(fault):
    p, plan, bodies = scenario(FIRST, FIRST if fault == 'duplicate_quote' else SECOND, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    material = json.loads(p.material_json)
    axis = v3_reading()
    if fault == 'one_wish':
        nodes[1]['units'][0]['source_mode'] = 'PERSON_WISH'
    elif fault == 'one_record':
        axis['anchors'].pop()
    elif fault == 'unrelated_cases':
        axis['case_reading'] = '会議では自分から手を挙げ、家では断ったという記録です。'
    elif fault == 'repeat_heading':
        axis['heading'] = axis['criterion'].rstrip('。')
    elif fault == 'raw_reference':
        axis['case_reading'] = 'n1.u1.e1とn2.u1.e1に選べる余地が書かれています。'
    elif fault == 'raw_node_identifier':
        axis['case_reading'] += '会議（n1）での選択です。'
    elif fault == 'raw_unit_identifier':
        axis['heading'] += '（ｎ２．ｕ１）'
    elif fault == 'question':
        axis = v3_renamed_previous_response()
    elif fault == 'copied_source':
        copied = '選べる余地が大切です。'
        axis['criterion'] = copied
        nodes[0]['units'][0]['evidence'][0]['quote'] = copied
    elif fault == 'multiple_record_self_report':
        axis['scope'] = 'self_report'
    elif fault == 'multiple_record_single_scope':
        axis['scope'] = 'in_this_record'
    elif fault == 'invented_force':
        axis['case_reading'] = '家では強制されて選べる余地がなかったので断りました。'
    assert core._read_primary_structures(p, material, nodes, [axis]) == []


def test_archived_real_list_only_response_is_readable_only_on_its_original_contract():
    # Verbatim model-authored axis from the one-shot fictional 4B RELATIONS run.
    old_axis = dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records', heading='選択の基準',
                    reading='会議では自分で選んだ仕事は引き受けたが、家では手伝うと決められて断った。')
    for version in ('karen.v1', 'karen.v2'):
        p, plan, bodies = scenario(FIRST, SECOND, version=version)
        material = json.loads(p.material_json)
        nodes = core._semantic_v4_join(plan, bodies)
        if version == 'karen.v1':
            assert core._read_primary_structures(p, material, nodes, [old_axis])[0]['description'] == old_axis['reading']
            continue
        with pytest.raises(core.AnalysisSemanticMapError):
            core._read_primary_structures(p, material, nodes, [old_axis])
        for incomplete in (dict(v2_reading(), criterion=''), dict(v2_reading(), criterion=FIRST),
                           dict(v2_reading(), criterion=v2_reading()['case_reading'])):
            with pytest.raises(core.AnalysisSemanticMapError):
                core._read_primary_structures(p, material, nodes, [incomplete])


def test_worker_selects_new_grammar_only_for_explicitly_enabled_9b_map(monkeypatch):
    import analysis_model_source as sources
    import analysis_if_model_source as if_sources
    from test_emlis_natural_reply_probe_http import probe

    for model, setting, enabled, if_alias in [
        (sources.SEMANTIC_OCCURRENCE_V24_MODEL, 'karen.v3', False, sources.SEMANTIC_EVENT_PLAN_BASE_MODEL),
        (sources.SEMANTIC_OCCURRENCE_V24_MODEL, 'free_plus.v1', False, sources.SEMANTIC_EVENT_PLAN_BASE_MODEL),
        (sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, None, False, sources.SEMANTIC_ANALYSIS_9B_MODEL),
        (sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, 'karen.v2', False, sources.SEMANTIC_ANALYSIS_9B_MODEL),
        (sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, 'karen.v3', 'karen.v3', sources.SEMANTIC_ANALYSIS_9B_MODEL),
        (sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, 'free_plus.v1', 'karen.v3', sources.SEMANTIC_ANALYSIS_9B_MODEL),
    ]:
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_SOURCE', sources.SEMANTIC_SELECTOR)
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL', model)
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_ENDPOINT', 'https://synthetic.invalid/v1/chat/completions')
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_API_KEY', 'synthetic')
        monkeypatch.delenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING', raising=False)
        monkeypatch.delenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', raising=False)
        if setting == 'free_plus.v1':
            monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', setting)
        elif setting:
            monkeypatch.setenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING', setting)
        assert if_sources.application_analysis_if_model_source().model == if_alias
        source = sources.application_analysis_model_source()
        assert source.prompt_version == core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
        assert sources.analysis_model_primary_structure_reading(source) == enabled
        p, plan, bodies = scenario(FIRST, SECOND, version=enabled)
        messages = core.semantic_node_local_v4_messages(p, 'RELATIONS', plan=plan, nodes=bodies)
        props = probe.semantic_output_schema(messages)['properties']
        assert ('primary_structures' in props) == bool(enabled)
        assert json.loads(messages[1]['content']).get('primary_structure_reading', False) == enabled

def test_native_9b_server_accepts_ordinary_and_v3_v24_with_one_pinned_identity():
    from http.server import ThreadingHTTPServer
    from threading import Thread
    import httpx
    from test_emlis_natural_reply_probe_http import probe

    old_model, new_model = probe.OCCURRENCE_V24_MODEL, probe.OCCURRENCE_V24_9B_MODEL

    def generate(messages, end, *, profile, output_tokens):
        return 'fictional transport result', 'stop', {'completion_tokens': 2}

    with ThreadingHTTPServer(('127.0.0.1', 0), probe.make_handler(generate,
            api_key='synthetic', model_name=probe.QWEN_9B_ANALYSIS_ALIAS, event_plan_model=new_model,
            max_new_tokens=4096, request_seconds=210, max_requests=0, deadline=float('inf'))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'
            with httpx.Client(trust_env=False) as client:
                for model, reading_version, accepted in [
                    (old_model, False, False), (old_model, 'karen.v3', False),
                    (new_model, False, True), (new_model, 'karen.v3', True),
                    (new_model, 'karen.v1', False), (new_model, 'karen.v2', False),
                ]:
                    p, plan, bodies = scenario(FIRST, SECOND, version=reading_version)
                    messages = core.semantic_node_local_v4_messages(p, 'RELATIONS', plan=plan, nodes=bodies)
                    reply = client.post(url, headers={'Authorization': 'Bearer synthetic'},
                        json=dict(model=model, messages=messages, max_tokens=2048, generation_seconds=30,
                                  stream=False, temperature=0, chat_template_kwargs={'enable_thinking': False}))
                    assert reply.status_code == (200 if accepted else 400)
                    if accepted:
                        assert reply.json()['model'] == model
        finally:
            server.shutdown()
            thread.join()

def test_omission_preserves_neighbors_and_checks_every_origin_before_publication():
    p, plan, bodies = scenario(FIRST, SECOND, version='karen.v2')
    nodes = core._semantic_v4_join(plan, bodies)
    material = json.loads(p.material_json)
    first = v2_reading()
    omitted = observed_v2_repeated_conclusion()
    last = dict(anchors=['n2.u1.e1'], scope='in_this_record',
                criterion='家での手伝いについては、ご自身にも決める余地があることを重んじています。',
                case_reading='手伝うと先に決まっていたことが、断るという選択につながっています。',
                heading='頼まれたときの返事')
    public = core._read_primary_structures(p, material, nodes, [first, omitted, last])
    assert [(axis['title'], axis['node_refs']) for axis in public] == [
        (first['heading'], ['n1', 'n2']), (last['heading'], ['n2'])]
    for bad in (dict(omitted, anchors=['n9.u1.e1']), dict(omitted, scope='across_records', anchors=['n1.u1.e1'])):
        with pytest.raises(core.AnalysisSemanticMapError):
            core._read_primary_structures(p, material, nodes, [first, bad, last])


@pytest.mark.parametrize('mode', ['karen.v3', 'free_plus.v1'])
def test_viewer_needs_a_paid_plan_to_read_one_saved_version(monkeypatch, mode):
    from copy import deepcopy
    from datetime import datetime, timedelta, timezone
    from fastapi import HTTPException
    from report_artifact_read_service import get_detail

    rid = str(UUID(int=840))
    node_refs = ['n1', 'n2', 'n3', 'n4', 'n5', 'n6']
    nodes = [dict(node_ref=ref, node_kind='CHOICE_OUTPUT', perspective='SELF', title=f'{ref}の選択',
                  summary=f'{ref}の有料要約', explanation=f'{ref}の有料詳細', context=[f'{ref}の有料条件'],
                  unknowns=[f'{ref}の有料未確認'], evidence_badge_count=1) for ref in node_refs]
    edges = [dict(edge_ref=f'e{i}', from_ref=left, to_ref=right, relation_kind='CONTEXT_CONTRAST',
                  label=f'{i}の違い', explanation=f'{i}の有料関係')
             for i, (left, right) in enumerate((('n2', 'n3'), ('n3', 'n5'), ('n1', 'n4'), ('n1', 'n5')), 1)]
    nodes[2].update(explanation='11月6日の記録：棚を一段調べた。\n12月5日 18:23の記録：地図を開いた。',
                    summary='考えたこと・感じたこと\n棚の寸法を調べたい。')
    edges[1]['explanation'] = '11月6日の記録：棚を一段調べた。\n12月5日の記録：地図を開いた。'
    axes = [dict(scope='across_records', title=title, description=criterion + '有料の比較説明です。',
                 criterion=criterion, node_refs=refs)
            for title, criterion, refs in [('優先', '時間を優先します。', ['n2', 'n3', 'n5']),
                                           ('確認', '確認を先にします。', ['n1', 'n4']),
                                           ('納得', '納得して進めます。', ['n6'])]]
    graph = dict(schema_version='cocolon.analysis.semantic_map.v1', wire_kind='watashi.map.v3',
                 projection_of=f'artifact:{UUID(rid).hex}@1', artifact_version=1, period_label='すべての記録',
                 overview=dict(title='本人の選び方', summary='有料の全体要約', primary_structures=axes),
                 nodes=nodes, edges=edges, accessibility_linear_order=node_refs)
    coverage = dict(profile='cumulative.v1', source_count=6, processed_count=6, mapped_count=6,
                    unparsed_count=0, excluded_count=0, exclusion_reasons={}, stale_supplement_count=0)
    row = dict(id=rid, report_type='latest', report_mode='standard', source_profile='cumulative.v1',
               title='わたしマップ', period_start='2026-01-01', period_end='2026-11-01', generated_at='2026-11-02',
               snapshot_month=None, captured_at=None, content_text=service._projection_text(graph),
               content_json=dict(watashiMap=graph, report_mode='standard', map_context=coverage))
    source = deepcopy(row)
    month = datetime.now(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    tier = 'free'
    calls = []

    async def rpc(name, payload):
        calls.append(name)
        if name == 'analysis_cumulative_evidence':
            return {'tier': tier, 'items': []}
        if name == 'analysis_cumulative_retained_read':
            return dict(items=[], matched=False, subscription_tier=tier,
                        history_limit={'free': 2, 'plus': 12, 'premium': None}[tier])
        assert name == 'analysis_cumulative_read'
        item = deepcopy(source)
        if payload['p_month'] or payload['p_history']:
            item.update(report_type='monthly', snapshot_month=month, captured_at='2026-11-02')
        if payload['p_metadata_only']:
            item.pop('content_text')
            item.pop('content_json')
        return dict(items=[item], matched=True, subscription_tier=tier,
                    history_limit={'free': 2, 'plus': 12, 'premium': None}[tier])

    monkeypatch.setattr(service, '_rpc', rpc)
    monkeypatch.setattr('analysis_observed_service.observed_enabled', lambda: True)
    monkeypatch.setattr(service, '_project_evidence', lambda _owner, raw: raw['items'])
    switch = ('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT' if mode == 'free_plus.v1' else
              'COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING')
    monkeypatch.setenv(switch, mode)

    def current(renderer='semantic.v3'):
        result = asyncio.run(service.ensure_map(OWNER, ensure=False, paid_only=True))
        return service.map_response_for_renderer(result, renderer)

    def monthly(renderer='semantic.v3'):
        result = asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False, paid_only=True))
        return service.map_response_for_renderer(result, renderer)

    def detail(renderer='semantic.v3'):
        result = asyncio.run(get_detail(user_id=OWNER, family='self_structure', report_id=rid, month=month))
        return service.map_response_for_renderer(result, renderer)

    free = current()
    for renderer in ('semantic.v3', 'semantic.v2', 'semantic.v1', None):
        for unavailable in (current(renderer), monthly(renderer)):
            assert unavailable['map_subscription_tier'] == 'free'
            assert unavailable['report_id'] is unavailable['content_text'] is unavailable['meta'] is None
            assert unavailable['has_visible_content'] is False
        with pytest.raises(HTTPException) as no_detail:
            detail(renderer)
        assert no_detail.value.status_code == 403
        assert no_detail.value.detail == service.WATASHI_MAP_PAID_PLAN_REQUIRED
    assert asyncio.run(service.map_history(OWNER))['items'] == []
    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(service.map_evidence(OWNER, rid, 'n2', month=month))
    assert unauthorized.value.status_code == 403
    assert unauthorized.value.detail == service.WATASHI_MAP_PAID_PLAN_REQUIRED
    assert 'analysis_cumulative_evidence' not in calls

    tier = 'plus'
    plus = current()
    assert plus['map_subscription_tier'] == 'plus'
    assert plus['report_id'] == rid and plus['meta']['projection_of'] == graph['projection_of']
    assert [axis['description'] for axis in plus['meta']['overview']['primary_structures']] == [axis['description'] for axis in axes]
    assert plus['meta']['overview']['summary'] == plus['content_text']
    assert [edge['edge_ref'] for edge in plus['meta']['edges']] == ['e1', 'e2', 'e3']
    assert [edge['explanation'] for edge in plus['meta']['edges']] == ['1の有料関係', '有料の比較説明です。', '3の有料関係']
    assert 'n6' not in plus['meta']['accessibility_linear_order']
    assert next(node for node in plus['meta']['nodes'] if node['node_ref'] == 'n1')['explanation'] == 'n1の有料詳細'
    assert next(node for node in plus['meta']['nodes'] if node['node_ref'] == 'n3')['explanation'] == 'n3の選択'
    assert asyncio.run(service.map_evidence(OWNER, rid, 'n1', month=month)) == {'items': []}
    assert 'analysis_cumulative_evidence' not in calls
    saved_detail = detail()['item']
    saved_monthly = monthly()
    assert saved_detail['id'] == saved_monthly['report_id'] == rid
    assert saved_detail['content_text'] == saved_monthly['content_text'] == plus['content_text']
    assert saved_detail['content_json']['watashiMap'] == saved_monthly['meta'] == plus['meta']
    assert saved_monthly['snapshot_month'] == month
    assert [item['id'] for item in asyncio.run(service.map_history(OWNER))['items']] == [rid]
    if mode == 'free_plus.v1':
        assert current('semantic.v1')['meta']['overview']['summary'] == plus['content_text']
        assert '有料の比較説明' in current('semantic.v1')['meta']['overview']['summary']

    tier = 'premium'
    assert current()['meta'] == plus['meta']
    assert detail()['map_subscription_tier'] == 'premium'
    tier = 'free'
    assert current() == free
    tier = 'plus'
    assert current() == plus
    assert row == source
    assert all(call.startswith('analysis_cumulative_') for call in calls)

    # With no independently supported relationship, the same verified conclusion
    # remains readable. A saved result with no accepted conclusion reveals no details.
    unsupported = deepcopy(graph)
    unsupported['edges'] = []
    figureless, text = service.map_projection_for_plan(unsupported, 'premium')
    assert figureless['nodes'] == [] and figureless['edges'] == []
    assert text == plus['content_text']
    unsupported['overview']['primary_structures'] = []
    figureless, text = service.map_projection_for_plan(unsupported, 'premium')
    assert figureless['nodes'] == [] and figureless['overview']['primary_structures'] == []
    assert '有料' not in text

    monkeypatch.delenv(switch)
    archived = current('semantic.v1')
    assert archived['map_plan_scoped']
    assert archived['report_id'] == rid
    assert archived['content_text'] == plus['content_text']

    source['content_json']['watashiMap'] = unsupported
    source['content_text'] = service._projection_text(unsupported)
    historical = current('semantic.v1')
    assert historical['map_plan_scoped'] and historical['meta'] is None
    assert '有料' not in json.dumps(historical, ensure_ascii=False)

    repeated = '「先に本を選ぶ時間を大切にしたい」と記しています。'
    unsupported['overview']['primary_structures'] = [dict(scope='self_report', title='本を選ぶ時間',
        criterion=repeated, description=repeated + '11月8日に残した自己理解です。', node_refs=['n1'])]
    source['content_text'] = service._projection_text(unsupported)
    assert current()['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert monthly()['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert asyncio.run(service.read_maps(OWNER, report_id=rid))['items'] == []


def test_v3_rejects_unwritten_priority_and_does_not_repeat_the_same_roots():
    prepared, plan, bodies = scenario(FIRST, SECOND, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    material = json.loads(prepared.material_json)
    grounded = v3_reading()
    overstated = dict(grounded, heading='最も重要な基準')
    repeated = dict(grounded, heading='引き受ける前の判断', decision_factor='余地',
                    criterion='引き受けるかどうかを自分で判断できる余地を大切にしています。',
                    case_reading='会議では余地があるため引き受け、家では先に決められていて断っています。',
                    anchors=list(reversed(grounded['anchors'])))
    admitted = core._read_primary_structures(prepared, material, nodes, [overstated, grounded, repeated])
    assert [axis['title'] for axis in admitted] == [grounded['heading']]


@pytest.mark.parametrize('shape', ['supported', 'recorded', 'unpunctuated', 'reversed', 'thin', 'thin_recorded',
                                   'planned', 'unpunctuated_planned'])
def test_v3_only_keeps_independent_decisions_supported_by_original_conditions(shape):
    from analysis_plan_source_choices import WholeMapTitle

    notes = ['通路に置ける幅だったので、私は小さい棚を買った。',
             '通路をふさぐ幅だと確かめたので、私は大きい棚を買わなかった。']
    axis = dict(v3_reading(), decision_factor='通路', heading='棚を選んだときの条件',
                criterion='この二つの場面では、通路をふさがずに置ける幅かどうかで棚を選んでいます。',
                case_reading='通路に置ける幅だったので、小さい棚を買いました。'
                             '通路をふさぐ幅だったので、大きい棚は買いませんでした。')
    label = '置ける幅で小さい棚を買ったが、通路をふさぐ幅で大きい棚を買わなかった。'
    if shape == 'reversed':
        axis.update(case_reading='通路に置ける幅だったので小さい棚を買いました。'
                                 '通路をふさぐ幅でしたが通路への影響は問題ないと確かめ、大きい棚は買いませんでした。')
        label = '置ける幅で小さい棚を買ったが、通路をふさぐ幅でも問題ないため大きい棚を買わなかった。'
    elif shape in ('thin', 'thin_recorded'):
        notes = ['川を見た。', '紅茶を飲んだ。']
        axis.update(decision_factor='対象物', criterion='この二つの場面では、対象物で行為を選んでいます。',
                    case_reading='川という対象物は見ました。紅茶という対象物は飲みました。')
        label = '川という対象では見ましたが、紅茶という対象では飲みました。'
    elif shape in ('planned', 'unpunctuated_planned'):
        notes[1] = '通路をふさぐ幅だと確かめたので、私は大きい棚を買わないつもりだった。'
    if shape.startswith('unpunctuated'):
        notes = [note.removesuffix('。') for note in notes]
    prepared, plan, bodies = scenario(*notes, version='karen.v3')
    if shape in ('recorded', 'thin_recorded'):
        for node in bodies['nodes'].values():
            node['units']['u1']['source_mode'] = 'RECORDED'
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    edge = {'from': 'n1', 'to': 'n2', 'from_unit': 'n1.u1', 'to_unit': 'n2.u1',
            'from_source': notes[0][:16], 'to_source': notes[1][:16],
            'label': label, 'relation_kind': 'CONTEXT_CONTRAST'}
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=[edge], primary_structures=[axis],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title=WholeMapTitle(material, nodes).neutral))
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    assert [node['node_id'] for node in joined['nodes']] == ['n1', 'n2']
    assert bool(joined['edges']) == (shape in ('supported', 'recorded', 'unpunctuated'))
    assert bool(joined['overview']['primary_structures']) == (shape in ('supported', 'recorded', 'unpunctuated'))
    assert packet['edges'] == [edge]
    assert packet['primary_structures'] == [axis]


@pytest.mark.parametrize('case', ['written_reason', 'verified_action_field', 'temporal_scope', 'same_field',
                                  'separate_fields', 'other_action', 'other_actor', 'wanted_action',
                                  'missing_negation', 'comparison'])
def test_v3_directional_choice_requires_the_written_reason_for_that_action(case):
    from test_analysis_cumulative import source_snapshot

    condition = '木の板を固定できた'
    action = '私は小さい棚を買った'
    memo, memo_action = f'{condition}ので、{action}。', ''
    if case == 'verified_action_field':
        memo_action = f'{action}。'
    elif case == 'temporal_scope':
        memo = f'{condition}日には、{action}。'
    elif case in ('same_field', 'comparison'):
        memo = f'{condition}。{action}。'
    elif case == 'separate_fields':
        memo, memo_action = f'{condition}。', f'{action}。'
    elif case == 'other_action':
        memo = f'{condition}ので、私は作業を引き受けた。{action}。'
    elif case == 'other_actor':
        action = '弟が小さい棚を買った'
        memo = f'{condition}ので、{action}。'
    elif case == 'wanted_action':
        action = '私は小さい棚を買いたかった'
        memo = f'{condition}ので、{action}。'
    elif case == 'missing_negation':
        condition = '木の板を固定でき'
        memo = f'{condition}なかったので、{action}。'

    snapshot = source_snapshot(1, tier='plus')
    snapshot['members'][0]['original'].update(memo=memo, memo_action=memo_action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                                         primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    fields = {field['field_path']: field['field'] for field in material['fields']}
    native_case = case in ('verified_action_field', 'separate_fields', 'comparison')
    reason_quote, action_quote = condition, action
    if native_case:
        reason_quote = memo if memo_action else condition + '。'
        action_quote += '。'
    plan_nodes = []
    body_nodes = {}
    for index, (quote, field, kind) in enumerate((
        (reason_quote, fields['memo'], 'STATE_CONTEXT'),
        (action_quote, fields['memo_action'] if memo_action else fields['memo'], 'CHOICE_OUTPUT'),
    ), 1):
        ref = f'n{index}'
        roots = [dict(field=field, quote=quote)]
        plan_nodes.append(dict(node_id=ref, units=[dict(evidence=roots)]))
        body_nodes[ref] = dict(units={
            'u1': dict(evidence_ref=ref + '.u1', source_mode='RECORDED',
                       fact_parts={core._semantic_fact_part_key(roots, 0): quote}, unknowns=[]),
        }, node_kind=kind, perspective='SELF', title=quote, meaning='')
    plan = dict(schema_version=core._semantic_v4_schema('PLAN'), nodes=plan_nodes)
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'),
                  plan_sha256=core.semantic_map_hash(plan), nodes=body_nodes)
    core.semantic_node_local_v4_nodes(prepared, plan, bodies)
    joined = core._semantic_v4_join(plan, bodies)
    comparison_label = '棚を買った場面と板を固定したこと'
    label = comparison_label if case == 'comparison' else '板を固定できたことだけで選びました。'
    edge = dict({'from': 'n1', 'to': 'n2'}, from_unit='n1.u1', to_unit='n2.u1',
                from_source=reason_quote[:16], to_source=action_quote[:16], label=label,
                relation_kind='CONTEXT_CONTRAST' if case == 'comparison' else 'CRITERION_EXPRESSION')
    axes = []
    if case == 'verified_action_field':
        axes.append(dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='in_this_record', decision_factor='固定',
            criterion='この場面では、木の板を固定できたことが小さい棚を買った理由として書かれています。',
            case_reading='木の板を固定できたので、小さい棚を買いました。', heading='小さい棚を買った理由'))
    relations = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(joined),
                     qualification_review={}, edges=[edge],
                     overview=dict(node_refs=['n1', 'n2'], title='棚を買った場面'), primary_structures=axes)

    projected = core.semantic_node_local_v4_relations(prepared, plan, bodies, relations)
    assert relations['edges'][0]['label'] == label
    assert len(projected['nodes']) == 2
    if case in ('written_reason', 'verified_action_field', 'comparison'):
        accepted, = projected['edges']
        assert (accepted['from'], accepted['to']) == ('n1', 'n2')
        assert accepted['label'] == (comparison_label if case == 'comparison' else f'{condition}ので')
    else:
        assert projected['edges'] == []
    if native_case:
        choices = [[[(root['field'], root['quote']) for root in unit['evidence']] for unit in node['units']]
                   for node in plan_nodes]
        receipts = []
        for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                (packet(prepared, choices), wire(prepared, plan, bodies), relations), strict=True):
            messages = core.semantic_node_local_v4_messages(prepared, phase, plan=plan if phase != 'PLAN' else None,
                nodes=bodies if phase == 'RELATIONS' else None)
            assert accepts(value, messages), phase
            raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
            receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
                raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
        received = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=receipts)
        artifact, _ = maps.build_semantic_map(prepared, response(prepared, received))
        graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
        assert [edge['label'] for edge in graph['edges']] == [edge['label'] for edge in projected['edges']]
        assert len(graph['overview']['primary_structures']) == len(axes)


def test_v3_keeps_a_written_choice_when_its_optional_meaning_adds_an_action():
    first = '通路に置ける幅だったので、私は小さい棚を買った。'
    second = '通路をふさぐ幅だと確かめたので、私は大きい棚を買わなかった。'
    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    material = json.loads(prepared.material_json)
    for node in bodies['nodes'].values():
        node.update(node_kind='CHOICE_OUTPUT', perspective='SELF')
        node['units']['u1']['source_mode'] = 'RECORDED'
    invented = '通路の寸法を確認し、小さい棚を選びました。'
    grounded = '通路をふさぐ幅だと確認し、大きい棚を買いませんでした。'
    bodies['nodes']['n1']['meaning'] = invented
    bodies['nodes']['n2']['meaning'] = grounded
    nodes = core._semantic_v4_join(plan, bodies)
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=[], primary_structures=[],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    assert [node['meaning'] for node in joined['nodes']] == ['', grounded]
    assert [node['units'][0]['evidence'][0]['quote'] for node in joined['nodes']] == [first, second]
    assert bodies['nodes']['n1']['meaning'] == invented
    assert packet['nodes_sha256'] == core.semantic_map_hash(nodes)

    sentences = core._semantic_display_sentences(material)
    fields = material['fields']
    left = core._bound_choice(fields[0], first, sentences)
    right = core._bound_choice(fields[1], second, sentences)
    assert core._choice_comparison_covers('通路に置ける幅で小さい棚を買いました。' + grounded, left, right)
    assert not core._choice_comparison_covers('通路に置ける幅だと確かめて小さい棚を買いました。' + grounded, left, right)
    assert not core._choice_comparison_covers('通路に置ける幅なので店員に話して買いました。' + grounded, left, right)
    assert core._choice_added_action('妨げになる可能性を排除した。', second)
    assert core._choice_added_action('通路をふさぐ幅か確認しなかった。', second)


def test_v3_across_records_allows_short_quotes_but_rejects_combined_full_sources():
    first = '通路に置ける幅だったので、私は小さい棚を買いました。'
    second = '通路をふさぐ幅だったので、私は大きい棚を買いませんでした。'
    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(v3_reading(), decision_factor='通路', heading='棚を選んだときの条件',
                criterion='この二つの場面では、通路をふさがずに置ける幅かどうかで棚を選んでいます。',
                case_reading='「通路に置ける幅」のときは小さい棚を買いました。'
                             '「通路をふさぐ幅」では大きい棚を買いませんでした。')
    admitted = core._read_primary_structures(prepared, material, nodes, [axis])
    assert admitted[0]['description'] == axis['criterion'] + axis['case_reading']

    for combined in (first + second, second + first):
        assert core._read_primary_structures(prepared, material, nodes, [dict(axis, case_reading=combined)]) == []


@pytest.mark.parametrize('fault', [None, 'planned', 'other_actor', 'revoked', 'unsupported_root', 'same_time',
                                   'no_action_roots', 'grouped_action_roots',
                                   'unbound_no_action_roots', 'unbound_planned', 'explicit_self_report',
                                   'explicit_self_report_no_action_roots', 'explicit_self_report_alt',
                                   'explicit_self_report_library', 'explicit_self_report_garden',
                                   'explicit_self_report_garden_no_action_roots', 'explicit_self_report_garden_unrelated_request',
                                   'garden_no_self_report', 'extra_untimed_decline',
                                   'explicit_self_report_without_prefix', 'explicit_self_report_long_scenes',
                                   'explicit_self_report_unrelated_prefix',
                                   'explicit_self_report_other_actor', 'explicit_self_report_unrelated_request'])
def test_v3_compares_assignment_choices_without_a_causal_time_claim(fault):
    from analysis_plan_source_choices import WholeMapTitle
    from test_analysis_cumulative import source_snapshot

    declined = '今日は時間はあったけれど、連絡係は引き受けていないと伝え、担当表の名前を外してもらった。'
    accepted = '持ち帰れる時間は少なかったが、初めの一面だけを見直すと伝えて引き受けた。'
    remainder = '残りは別の当番に任せた。'
    if fault in ('planned', 'unbound_planned'):
        accepted = accepted.replace('引き受けた。', '引き受けるつもりだった。')
    elif fault == 'other_actor':
        accepted = accepted.replace('初めの一面', '同僚が初めの一面')
    elif fault == 'revoked':
        remainder = '結局は引き受けなかった。'
    elif fault == 'same_time':
        accepted = accepted.replace('持ち帰れる時間は少なかった', '時間はあった')
    has_insight = bool(fault and fault.startswith('explicit_self_report'))
    learned = '自分でできる範囲を決めてから返事ができると、手伝いたいと思うことがある。'
    prefix = '私は手伝いそのものが嫌なのではない。'
    left_thought = '連絡係の名前に私が先に載っていて、返事をしていないのに決まったようで腹が立った。名前を外せたので、そのあと少し落ち着いた。'
    right_thought = '配布チラシの見直しを頼まれた。自分で範囲を選べるよう最初に聞いてくれたのが嬉しかった。'
    if fault == 'explicit_self_report_alt':
        declined = declined.replace('連絡係', '受付係')
        accepted = accepted.replace('初めの一面だけを見直す', '最初の二箱だけを整理する')
        left_thought = '返事をする前に、受付係として私の名前が載っていた。'
        right_thought = '展示札の整理を頼まれました。自分で担当する範囲を決められるように先に聞かれた。'
        learned = '私は自分で担当できる範囲を選んでから返事をすると、協力したいと感じることがあります。'
        prefix = '私は、協力が嫌なわけではありません。'
    elif fault == 'explicit_self_report_library':
        declined = 'その日は時間は十分あったが、朗読係は引き受けていないと伝え、当番表の名前を外してもらいました。'
        accepted = '作業に使える時間は限られていたが、返却箱の絵本だけを整理すると伝えて引き受けました。'
        left_thought = '返事をする前に朗読係として私の名前が載っていた。'
        right_thought = '返却箱の絵本の整理を頼まれた。自分で担当する範囲を選べるように聞いてくれました。'
        learned = '私は、自分でできる範囲を選んでから返事をすると、手伝いたいと思うことがあります。'
        prefix = ''
    elif fault in ('explicit_self_report_garden', 'explicit_self_report_garden_no_action_roots',
                   'explicit_self_report_garden_unrelated_request', 'garden_no_self_report'):
        declined = '園芸係は引き受けていないと伝え、当番表の名前を外してもらいました。'
        accepted = '最初の二鉢だけを確認すると伝えて引き受けました。'
        left_thought = '返事をする前に、園芸係として私の名前が載っていた。'
        right_thought = '苗の確認を頼まれました。自分で担当する範囲を決められるように先に聞かれた。'
        if fault == 'explicit_self_report_garden_unrelated_request':
            right_thought = right_thought.replace('確認', '運搬')
        prefix = ''
    elif fault == 'explicit_self_report_without_prefix':
        prefix = ''
    elif fault == 'explicit_self_report_long_scenes':
        role = '文化祭展示資料の保管場所の外部受付担当者'
        declined = (f'今日は時間はあったけれど、{role}は引き受けていないと伝え、'
                    '文化祭実行委員会の参加者受付案内当番の業務分担名簿から'
                    '受付案内当番用連絡先資料の最終確認版の名前を外してもらった。')
        accepted = ('持ち帰れる時間は少なかったが、外部出展団体参加申込確認資料の入口受付担当者用案内資料の'
                    '初回確認版だけを見直すと伝えて引き受けた。')
        left_thought = f'返事をする前に、{role}として私の名前が載っていた。'
        right_thought = '外部出展団体の案内資料の見直しを頼まれた。自分で範囲を選べるよう最初に聞いてくれたのが嬉しかった。'
    elif fault == 'explicit_self_report_unrelated_prefix':
        prefix = '今日は別のことが気にかかった。'
    elif fault == 'explicit_self_report_other_actor':
        learned = '姉は' + learned
    elif fault == 'explicit_self_report_unrelated_request':
        right_thought = right_thought.replace('見直し', '配布')
    extra = fault == 'extra_untimed_decline'
    extra_decline = '園芸係は引き受けていないと伝え、当番表の名前を外してもらいました。'
    snapshot = source_snapshot(3 if has_insight or extra else 2, 'plus')
    if extra:
        snapshot['members'][2]['original'].update(memo='', memo_action=extra_decline)
    for member, action in zip(snapshot['members'][:2], [declined, accepted + remainder], strict=True):
        member['original'].update(memo='', memo_action=action)
    if fault in ('no_action_roots', 'unbound_no_action_roots'):
        for member, note in zip(snapshot['members'], ('机を片づけた。', '窓を閉めた。'), strict=True):
            member['original']['memo'] = note
    if has_insight:
        for member, thought in zip(snapshot['members'],
                (left_thought, right_thought, prefix + learned), strict=True):
            member['original']['memo'] = thought
        snapshot['members'][-1]['original']['emotions'] = ['自己理解']
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
        recover_witnessed_structures=True)
    material = json.loads(prepared.material_json)
    if fault in ('no_action_roots', 'unbound_no_action_roots', 'explicit_self_report_no_action_roots',
                 'explicit_self_report_long_scenes', 'explicit_self_report_garden_no_action_roots'):
        selected = [(field['field'], field['text']) for field in material['fields'] if field['field_path'] == 'memo']
    elif has_insight:
        actions = [field for field in material['fields'] if field['field_path'] == 'memo_action']
        thought = next(field for field in material['fields'] if field['record'] == 3)
        selected = [(actions[0]['field'], declined), (actions[1]['field'], accepted), (thought['field'], thought['text'])]
    else:
        selected = [(1, declined), (2, accepted)]
        if fault == 'unsupported_root':
            selected[1] = (2, remainder)
        if extra:
            selected.append((3, extra_decline))
    allocation = [[[root]] for root in selected]
    if fault == 'grouped_action_roots':
        allocation[1][0].append((2, remainder))
    raw_plan = packet(prepared, allocation)
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw_plan)
    authored = {}
    for node in plan['nodes']:
        ref = node['node_id']
        unit, = node['units']
        roots = unit['evidence']
        authored[ref] = dict(units={'u1': dict(evidence_ref=ref + '.u1', source_mode='RECORDED',
            fact_parts={core._semantic_fact_part_key(roots, i): root['quote'] for i, root in enumerate(roots)}, unknowns=[])},
            node_kind='CHOICE_OUTPUT', perspective='SELF', title=roots[0]['quote'], meaning='')
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'), nodes=authored, plan_sha256=core.semantic_map_hash(plan))
    nodes = core._semantic_v4_join(plan, bodies)
    relations = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, primary_structures=[], edges=[],
        overview=dict(node_refs=list(authored), title_proposal='', title=WholeMapTitle(material, nodes).neutral))
    if fault in ('unbound_no_action_roots', 'unbound_planned'):
        relations['primary_structures'] = [dict(v3_reading(), anchors=['n1.u1.e1', 'n1.u1.e1'])]
    receipts = []
    for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                            (raw_plan, wire(prepared, plan, bodies), relations), strict=True):
        messages = core.semantic_node_local_v4_messages(prepared, phase, plan=plan if phase != 'PLAN' else None,
            nodes=bodies if phase == 'RELATIONS' else None)
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
            raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    received = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=receipts)
    if fault == 'unbound_planned':
        with pytest.raises(core.AnalysisSemanticMapError, match='analysis_primary_structure_unbound'):
            maps.build_semantic_map(prepared, response(prepared, received))
        return
    artifact, coverage = maps.build_semantic_map(prepared, response(prepared, received))
    assert coverage['source_count'] == coverage['mapped_count'] == len(snapshot['members'])
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    axes = graph['overview']['primary_structures']
    original_fallback = fault in ('unsupported_root', 'no_action_roots', 'grouped_action_roots',
                                  'unbound_no_action_roots')
    if ((fault and not original_fallback and not has_insight and not extra)
            or fault == 'explicit_self_report_garden_unrelated_request'):
        assert not axes and not graph['edges']
        return
    axis, = axes
    expected_context = fault in ('explicit_self_report', 'explicit_self_report_no_action_roots',
                                 'explicit_self_report_alt', 'explicit_self_report_library',
                                 'explicit_self_report_garden', 'explicit_self_report_garden_no_action_roots',
                                 'explicit_self_report_without_prefix',
                                 'explicit_self_report_long_scenes')
    if expected_context:
        assert axis['title'] == '引き受ける範囲と返事の余地'
        assert axis['criterion'] == ('この二つの場面では、引き受ける範囲を自分で選んでから'
                                     '返事ができるかで、引き受け方が分かれています。')
        with_prefix = f'「{prefix}{learned.removesuffix("。")}」'
        without_prefix = f'「{learned.removesuffix("。")}」'
        full_description = axis['description'].replace(without_prefix, with_prefix)
        assert with_prefix in axis['description'] or len(full_description) > 360
        assert learned.removesuffix('。') in axis['description']
        assert '返事をする前に' in axis['description']
        assert '自分で範囲を選べるように聞かれました。' in axis['description']
        assert axis['description'].endswith('という自己理解は、範囲を選んで一部を引き受けた場面にも表れています。')
        assert '手がかり' not in axis['description']
        assert '見比べられます' not in axis['description']
        assert '理由' not in axis['description']
        if fault in ('explicit_self_report_garden', 'explicit_self_report_garden_no_action_roots'):
            assert '時間' not in axis['description']
            assert declined in axis['description'] and accepted in axis['description']
    else:
        assert axis['description'] == axis['criterion'] + (
            '今日は時間はあったけれど、連絡係は引き受けていないと伝え、担当表の名前を外してもらいました。'
            '持ち帰れる時間は少なかったが、初めの一面だけを見直すと伝えて引き受けました。')
    plus, plus_text = service.map_projection_for_plan(graph, 'plus')
    assert axis['description'] in plus_text
    edge, *other_edges = plus['edges']
    assert (edge['from_ref'], edge['to_ref'], edge['relation_kind']) == ('n1', 'n2', 'CONTEXT_CONTRAST')
    assert '理由' not in edge['label'] and '→' not in edge['label']
    private_graph = artifact.private_evidence()['graph']
    private = private_graph['meaning_review']
    if expected_context:
        assert edge['label'] == '返事の前に範囲を選べたか'
        assert [node['title'] for node in plus['nodes']] == [
            '返事の前に名前が載った場面', '範囲を選んで一部を引き受けた場面', '自己理解にある返事の余地']
        assert plus['nodes'][2]['node_kind'] == 'SELF_POSITION'
        assert plus['nodes'][2]['explanation'] == prefix + learned
        connection, = other_edges
        assert (connection['from_ref'], connection['to_ref'], connection['relation_kind']) == ('n2', 'n3', 'SHARED_MEANING')
        assert 'という自己理解と、一部を引き受けた行動が重なります。' in connection['explanation']
        assert [len(roots) for roots in private['original_assignment_contrast_roots']] == [2, 2]
        evidence, = private_graph['nodes'][2]['evidence_refs']
        assert evidence['evidence_id'] == private['original_assignment_self_report_root']
        assert evidence['literal_sha256'] == hashlib.sha256((prefix + learned).encode()).hexdigest()
    elif original_fallback:
        assert not other_edges
        assert len(private['original_assignment_contrast_roots']) == 2
        assert 'original_choice_contrast_roots' not in private
        assert all(len(refs) == 1 for refs in private['original_assignment_contrast_roots'])
    else:
        assert not other_edges
        assert private['original_choice_contrast_roots'] == [['n1.u1.e1', 'n2.u1.e1']]
    assert private['node_local_plan']['phase_artifact']['phases'][-1]['raw'] == receipts[-1]['raw']


@pytest.mark.parametrize('misclassified', [False, True])
@pytest.mark.parametrize(('wish', 'with_reservation'), [
    ('次に頼まれたときも、何時までとどこまでなら引き受けられるかを確認してから、具体的に返事をしてみたいです。', False),
    ('次に頼まれたときも、何時までとどこまでなら引き受けられるかを確認してから、具体的に返事をしてみたいです。', True),
    ('次は、作業できる時間を確かめてから、返事をしてみたいと思っています。', False),
    ('次回は引き継ぐ人がいるか確かめてから返事をしたいです', False),
    ('次は、休みの日に30分で試せることから始めたいです。', False),
    ('次回は、相手が最後まで聞けると分かるまで待ちたいです。', False),
    ('次は、一日で元に戻せない方法は選びたくないと思っています。', True),
    ('私は、休みの日に30分で試せることから始めたいです。', False),
    ('僕は、一日で元に戻せない方法は選びたくないと思っています。', True),
])
def test_v3_keeps_answered_handoff_and_future_wish_as_separate_source_readings(misclassified, wish, with_reservation):
    from test_analysis_cumulative import source_snapshot

    handoff = ('でも閉館までに終わらない日は、無理に途中でばらばらの場所へ置くより、'
               '未整理の本を返却箱にまとめて次の当番に場所を伝える形に見直しました。')
    past = '私は、前に配布チラシを見直したときは、持ち帰れる時間が少なくても、最初の一面だけと決めて引き受けました。'
    reservation = 'まだ毎回そうできているわけではありません。'
    wish_source = wish + reservation if with_reservation else wish
    unsupported = '担当する範囲と時間を毎回事前に確認してから引き受けています。'
    written_wish = ('次に頼まれたら、引き受ける時間と範囲を確かめてから返事をしたいと考えています。'
                    if wish.startswith('次に頼まれたときも') else '今後の返事の前に確かめたいことを書いています。')
    original_answers = [
        '閉館前に一人で整理するときは、返ってきた本を全部棚に戻すと決めていました。' + handoff
        + '次の人が探し回りそうだと分かったときは、誰も見ていなくても自分で決めたルールを変えます。',
        'その日に終われる時刻と、どこまでが私の担当か、残りを引き継ぐ人がいるかを先に確かめます。'
        + past + wish + (reservation if wish.endswith('。') else ''),
    ]
    snapshot = source_snapshot(2, 'plus')
    for member, answer, theme in zip(snapshot['members'], original_answers, ['自分の価値観', 'これからのこと'], strict=True):
        member['original'].update(memo=answer, memo_action='', category=[], emotions=[], emotion_details=[])
        member['deep_insight'] = dict(user_id=OWNER, lane='theme', theme=theme,
            question_text='選ぶ前にどんなことを確かめますか？', issued_on='2025-01-01')
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    raw_plan = packet(prepared, [[[(1, handoff)]], [[(2, past)], [(2, wish_source)]]])
    assert accepts(raw_plan, prepared.messages())
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw_plan)
    authored = {}
    for node in plan['nodes']:
        ref = node['node_id']
        units = {}
        for i, unit in enumerate(node['units'], 1):
            roots = unit['evidence']
            use_wish_mode = roots[0]['quote'] == wish_source and not misclassified
            units[f'u{i}'] = dict(evidence_ref=f'{ref}.u{i}', source_mode='PERSON_WISH' if use_wish_mode else 'RECORDED',
                fact_parts={core._semantic_fact_part_key(roots, 0): roots[0]['quote']}, unknowns=[])
        authored[ref] = dict(units=units, node_kind='STATE_CONTEXT', perspective='SELF',
            title=handoff if ref == 'n1' else past, meaning='' if ref == 'n1' else (
                unsupported if misclassified else written_wish))
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'), nodes=authored, plan_sha256=core.semantic_map_hash(plan))
    nodes = core._semantic_v4_join(plan, bodies)
    relations = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=[],
        overview=dict(node_refs=list(authored), title='手順の見直しと次の返事'))
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, relations)
    handoff_unit, = joined['nodes'][0]['units']
    past_unit, wish_unit = joined['nodes'][1]['units']
    assert handoff_unit['source_mode'] == past_unit['source_mode'] == 'RECORDED'
    assert [unit['fact'] for unit in (handoff_unit, past_unit, wish_unit)] == [handoff, past, wish_source]
    assert wish_unit['source_mode'] == 'PERSON_WISH'
    assert joined['nodes'][1]['meaning'] == ('' if misclassified else written_wish)
    assert bodies['nodes']['n2']['units']['u2']['source_mode'] == ('RECORDED' if misclassified else 'PERSON_WISH')
    assert bodies['nodes']['n2']['meaning'] == (unsupported if misclassified else written_wish)
    assert joined['edges'] == joined['overview']['primary_structures'] == []
    receipts = []
    for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                            (raw_plan, wire(prepared, plan, bodies), relations), strict=True):
        messages = core.semantic_node_local_v4_messages(prepared, phase, plan=plan if phase != 'PLAN' else None,
            nodes=bodies if phase == 'RELATIONS' else None)
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
            raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    received = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=receipts)
    artifact, coverage = maps.build_semantic_map(prepared, response(prepared, received))
    assert coverage['source_count'] == coverage['mapped_count'] == 2
    text = artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    assert all(sentence in text for sentence in (handoff, past, wish_source))
    assert unsupported not in text
    assert (written_wish in text) is not misclassified
    private = artifact.private_evidence()['graph']['meaning_review']
    assert private['node_local_plan']['phase_artifact']['phases'][1]['raw'] == receipts[1]['raw']


@pytest.mark.parametrize('axis_count', [1, 2, 3])
def test_v3_draws_each_grounded_structure_and_all_cases_in_one_structure(axis_count):
    from analysis_plan_source_choices import WholeMapTitle

    # Same category across all records. The choices and their conditions
    # determine the structures, including more conditions in a single topic.
    axes = [
        ('マイクのある会場', 'マイク', '朗読を引き受けるかはマイクを使えるかで決めています。', (
            ('マイクが用意されていた', '朗読を引き受けた', '朗読を引き受けました'),
            ('マイクが別の部屋にあった', '朗読を断った', '朗読を断りました'),
            ('マイクを交換できた', '朗読を引き受けた', '朗読を引き受けました'),
            ('マイクが故障していた', '朗読を断った', '朗読を断りました'),
        )),
        ('展示台を運ぶには', '重さ', '展示台は、一人で運べる重さかを見て選んでいます。', (
            ('一人で運べる重さだった', '展示台を選んだ', '展示台を選びました'),
            ('一人で運べる重さではなかった', '展示台を見送った', '展示台を見送りました'),
        )),
        ('時計を修理できる条件', '交換部品', '時計は、交換部品を用意できるかを見て買っています。', (
            ('交換部品が店に並んでいた', '時計を買った', '時計を買いました'),
            ('交換部品が廃番だった', '時計を見送った', '時計を見送りました'),
        )),
    ][:axis_count]
    if axis_count > 1:
        title, factor, criterion, cases = axes[0]
        axes[0] = (title, factor, criterion, cases[:2])
    originals = [f'{condition}ので、私は{choice}。'
                 for _, _, _, cases in axes for condition, choice, _ in cases]
    prepared, plan, bodies = scenario(*originals, version='karen.v3')
    for node in bodies['nodes'].values():
        node['units']['u1']['source_mode'] = 'RECORDED'
    nodes = core._semantic_v4_join(plan, bodies)
    authored = []
    offset = 1
    for title, factor, criterion, cases in axes:
        anchors = [f'n{i}.u1.e1' for i in range(offset, offset + len(cases))]
        authored.append(dict(anchors=anchors, scope='across_records', heading=title,
            decision_factor=factor, criterion=criterion,
            case_reading=''.join(f'「{condition}」ときは{polite}。' for condition, _, polite in cases)))
        offset += len(cases)
    material = json.loads(prepared.material_json)
    raw = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=authored,
        overview=dict(node_refs=[node['node_id'] for node in nodes], title_proposal='',
            title=WholeMapTitle(material, nodes).neutral))
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, raw)
    assert len(joined['overview']['primary_structures']) == axis_count
    projected_edges = joined['edges']
    assert projected_edges and not raw['edges']
    scoped_edges = []
    for axis, reading in zip(joined['overview']['primary_structures'], authored, strict=True):
        refs = set(axis['node_refs'])
        assert refs == {anchor.split('.')[0] for anchor in reading['anchors']}
        own_edges = [edge for edge in projected_edges if {edge['from'], edge['to']} <= refs]
        assert {edge[side] for edge in own_edges for side in ('from', 'to')} == refs
        scoped_edges.extend(own_edges)
        for edge in own_edges:
            assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
            for side, clause in zip(('from', 'to'), edge['label'].split('／'), strict=True):
                condition, choice = clause.split(' → ')
                quote = originals[int(edge[side][1:]) - 1]
                assert quote == f'{condition}ので、{choice}。'
    assert len({frozenset((edge['from'], edge['to'])) for edge in scoped_edges}) == len(projected_edges)

    # Another structure can refer to the same nodes for different source
    # units. No new line belongs only to the first structure in that case.
    visible = joined['overview']['primary_structures'][0]
    shared = [(visible, authored[0]), (dict(visible), authored[0])]
    edges = []
    core._v3_admitted_choice_contrast_edges(material, nodes, shared, edges)
    assert edges == []


@pytest.mark.parametrize('raw_kind', ['absent', 'contradictory_edge', 'valid_edge', 'contradictory_axis'])
def test_v3_diagram_uses_exact_choices_after_independent_axis_admission(raw_kind):
    notes = ('机で見返せるので、私は作業手順をノートに書いた。',
             '作業場所で見返せないので、私は作業手順をノートに書かなかった。')
    prepared, plan, bodies = scenario(*notes, version='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(v3_reading(), decision_factor='見返せるか', heading='作業手順を残す条件',
                criterion='作業手順をノートに書くかは、その場で見返せるかどうかで選んでいます。',
                case_reading='見返せるかが違い、机で見返せるときはノートに書きました。'
                             '作業場所で見返せないときは書きませんでした。')
    raw_label = '机で見返せるときは書きました。一方、作業場所で見返せないときも書きました。'
    if raw_kind == 'valid_edge':
        raw_label = '机で見返せるときは書きました。一方、作業場所で見返せないときは書きませんでした。'
    elif raw_kind == 'contradictory_axis':
        axis['case_reading'] = axis['case_reading'].replace('書きませんでした', '書きました')
    edge = {'from': 'n1', 'to': 'n2', 'from_unit': 'n1.u1', 'to_unit': 'n2.u1',
            'from_source': notes[0][:16], 'to_source': notes[1][:16],
            'label': raw_label, 'relation_kind': 'CONTEXT_CONTRAST'}
    raw_edges = [] if raw_kind == 'absent' else [edge]
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=raw_edges, primary_structures=[axis],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    assert packet['edges'] == raw_edges == ([] if raw_kind == 'absent' else [edge])
    if raw_kind == 'contradictory_axis':
        assert not joined['edges'] and not joined['overview']['primary_structures']
        return
    assert joined['overview']['primary_structures'][0]['description'].endswith(axis['case_reading'])
    admitted, = joined['edges']
    assert (admitted['from_unit'], admitted['to_unit']) == ('n1.u1', 'n2.u1')
    expected = ('机で見返せる → 私は作業手順をノートに書いた／'
                '作業場所で見返せない → 私は作業手順をノートに書かなかった')
    assert admitted['label'] == (raw_label if raw_kind == 'valid_edge' else expected)


@pytest.mark.parametrize('variant', ['independent', 'different_target', 'another_person', 'future',
                                     'multiple_same_target', 'two_independent_conditions',
                                     'alternative_positive_state', 'three_states_and_conflicting_outcome',
                                     'same_condition_other_outcome', 'unpunctuated_counterexample'])
def test_v3_recovers_only_independent_complete_original_choice_groups(variant):
    from analysis_plan_source_choices import WholeMapTitle

    originals = [
        '手袋が使えたので、私は温室の苗の移動を引き受けた。',
        '手袋が破れていたので、私は温室の苗の移動を断った。',
        '棚に空きがあったので、私は石膏の模型を買った。',
        '棚に空きがなかったので、私は石膏の模型を買わなかった。',
    ]
    if variant == 'different_target':
        originals[1] = originals[1].replace('苗の移動', '植木鉢の移動')
    elif variant == 'another_person':
        originals[1] = originals[1].replace('私は', '姉は')
    elif variant == 'future':
        originals[1] = originals[1].replace('断った', '断るつもりだった')
    elif variant == 'multiple_same_target':
        originals.append('手袋を受け取れたので、私は温室の苗の移動を引き受けた。')
    elif variant == 'alternative_positive_state':
        originals.append('手袋が手元にあったので、私は温室の苗の移動を引き受けた。')
    elif variant == 'three_states_and_conflicting_outcome':
        originals.extend(('手袋が共有だったので、私は温室の苗の移動を引き受けなかった。',
                          '手袋が使えたので、私は温室の苗の移動を断った。'))
    elif variant in ('same_condition_other_outcome', 'unpunctuated_counterexample'):
        counterexample = '手袋が使えたので、私は温室の苗の移動を断った。'
        originals.append(counterexample.removesuffix('。') if variant == 'unpunctuated_counterexample' else counterexample)
    elif variant == 'two_independent_conditions':
        originals.extend(('台車を使えたので、私は温室の苗の移動を引き受けた。',
                          '台車が故障していたので、私は温室の苗の移動を断った。'))

    old, plan, bodies = scenario(*originals, version='karen.v3')
    prepared = maps.prepare_semantic_map(OWNER, json.loads(old.source_snapshot_json),
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
        recover_witnessed_structures=True)
    for node in bodies['nodes'].values():
        node['units']['u1']['source_mode'] = 'RECORDED'
    nodes = core._semantic_v4_join(plan, bodies)
    material = json.loads(prepared.material_json)
    refs = [node['node_id'] for node in nodes]
    raw = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=[dict(v3_reading(), anchors=[
            ref + '.u1.e1' for ref in refs[:4]], criterion='どの場面でも予定を優先します。')],
        overview=dict(node_refs=refs, title_proposal='', title=WholeMapTitle(material, nodes).neutral))
    retained = []
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, raw, retained_axes=retained)
    surfaces = joined['overview']['primary_structures']
    expected = {'independent': [['n1', 'n2']],
                'alternative_positive_state': [['n1', 'n5', 'n2']],
                'two_independent_conditions': [['n1', 'n2', 'n5', 'n6']]}.get(variant, []) + [['n3', 'n4']]
    assert [axis['node_refs'] for axis in surfaces] == expected
    expected_edges = [
        axis[i:i + 2] for axis in expected for i in range(0, len(axis), 2)]
    if variant == 'alternative_positive_state':
        expected_edges = [['n1', 'n2'], ['n5', 'n2'], ['n3', 'n4']]
        assert '手袋が手元にあったので' in surfaces[0]['description']
        from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import witnessed_axes

        comparison, _ = witnessed_axes(prepared, joined['nodes'], retained, surfaces)
        assert len(comparison['roots']) == 3 and len(comparison['contrasts']) == 2
    assert [[edge['from'], edge['to']] for edge in joined['edges']] == expected_edges
    assert all('どの場面でも' not in axis['description'] for axis in surfaces)
    assert [bind['anchors'] for _, bind in retained] == [[f'{ref}.u1.e1' for ref in pair] for pair in expected]
    assert all(bind['criterion'] + bind['case_reading'] == axis['description'] for axis, bind in retained)


@pytest.mark.parametrize('counterevidence', ['same_condition', 'other_person', 'scoped', 'scoped_budget', 'same_scope_budget'])
@pytest.mark.parametrize('authored_axis', [False, True])
def test_v24_bounded_merge_reads_only_supported_complete_counterevidence(
        monkeypatch, counterevidence, authored_axis):
    import analysis_merge_wire as merge
    from test_analysis_cumulative import source_snapshot
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    notes = (
        '手袋が使えたので、私は温室の苗の移動を引き受けた。',
        '手袋が破れていたので、私は温室の苗の移動を断った。',
        '帰宅して窓を閉めた。',
        '棚に空きがあったので、私は石膏の模型を買った。',
        '棚に空きがなかったので、私は石膏の模型を買わなかった。',
    )
    hidden = '手袋が使えたので、' + ('姉は' if counterevidence == 'other_person' else '私は') + '温室の苗の移動を断った。'
    spare = '午後は帰宅して玄関の靴を片づけてから本棚の埃を拭き取り，下の段に置いた雑誌を紙袋にまとめた。'
    scoped_counterexample = counterevidence in ('scoped', 'scoped_budget', 'same_scope_budget')
    competing_scopes = counterevidence in ('scoped_budget', 'same_scope_budget')
    if scoped_counterexample:
        hidden = '手袋が使えても、受付当番が重なった日には、私は温室の苗の移動を断った。'
    if counterevidence == 'scoped_budget':
        notes = (*notes[:3], '展示箱が使えたので、私は石膏の模型を買った。',
                 '展示箱が破れていたので、私は石膏の模型を買わなかった。', '玄関先で雨が止むのを待った。')
        spare = '展示箱が使えても、午後の受付当番と片づけの時間が重なった日には、私は石膏の模型を買わなかった。'
    elif counterevidence == 'same_scope_budget':
        notes += ('玄関先で雨が止むのを待った。',)
        spare = '手袋が使えても、先に搬入口の案内を頼まれた日には、私は温室の苗の移動を断った。'
    snapshot = source_snapshot(len(notes), 'plus')
    for member, note in zip(snapshot['members'], notes, strict=True):
        member['original'].update(memo=note, memo_action='')
    snapshot['members'][2]['original']['memo_action'] = hidden
    if scoped_counterexample:
        snapshot['members'][-1 if competing_scopes else 3]['original']['memo_action'] = spare
    parent = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    refs = tuple(member.saved_record_ref for member in parent.frozen.members)

    fields = {field['text']: field['field'] for field in json.loads(parent.material_json)['fields']}
    hidden_field = fields[hidden]

    def packet_for(stage, *, drop_fields=()):
        plan = nodes = None
        receipts = []
        for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
            messages = core.semantic_node_local_v4_wire_messages(stage, phase, plan=plan, nodes=nodes)
            kind, _, authored = bind_reply(messages)
            codec = merge.response_codec(messages)
            if phase == 'PLAN':
                expanded = codec.decode(authored) if codec else authored
                if drop_fields or (kind == 'MERGE' and scoped_counterexample):
                    kept = [node for node in expanded['nodes']
                            if node['units'][0]['evidence'][0]['field'] not in drop_fields]
                    assert len(kept) == len(expanded['nodes']) - len(drop_fields)
                    if kind == 'MERGE' and scoped_counterexample:
                        kept.sort(key=lambda node: node['units'][0]['evidence'][0]['field'] == hidden_field)
                    expanded['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(kept, 1)]
                    authored = codec.encode(expanded) if codec else expanded
                plan = core.admit_semantic_node_local_v4_plan_response(stage, expanded, merge_anchors=bool(codec),
                    merge_action_sources=bool(codec), context_sources=bool(codec), distinct_context_sources=bool(codec),
                    speaker_context_sources=bool(codec), attributed_context_sources=bool(codec))
            if phase == 'NODES':
                nodes = core.admit_semantic_node_local_v4_nodes_response(
                    stage, plan, codec.decode(authored) if codec else authored, bound_titles=bool(codec),
                    ordered_titles=bool(codec))
            if phase == 'RELATIONS' and kind == 'MERGE':
                expanded = codec.decode(authored)
                expanded['primary_structures'] = []
                if authored_axis:
                    expanded['primary_structures'].append(dict(
                        anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
                        heading='温室の苗の移動を引き受ける条件', decision_factor='手袋の状況',
                        criterion='温室の苗の移動を引き受けるかは、手袋の状況で決めています。',
                        case_reading=notes[0].replace('引き受けた。', '引き受けました。')
                        + notes[1].replace('断った。', '断りました。') + '両日で手袋の状況が違いました。'))
                    if counterevidence == 'scoped_budget':
                        expanded['primary_structures'].append(dict(
                            anchors=['n4.u1.e1', 'n5.u1.e1'], scope='across_records',
                            heading='石膏の模型を買う条件', decision_factor='展示箱の状況',
                            criterion='石膏の模型を買うかは、展示箱の状況で決めています。',
                            case_reading=notes[3].replace('買った。', '買いました。')
                            + notes[4].replace('買わなかった。', '買いませんでした。') + '両日で展示箱の状況が違いました。'))
                authored = codec.encode(expanded)
            raw = merge.compact_json(authored)
            receipt = dict(phase=phase, messages_sha256=core.semantic_map_hash(messages),
                raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100)
            if codec:
                receipt['logical_messages_sha256'] = core.semantic_map_hash(merge.legacy_messages(messages))
            receipts.append(receipt)
        packet = dict(schema_version=core.semantic_node_local_v4_artifact_schema(stage), phases=receipts)
        if kind == 'MERGE':
            packet['merge_wire_version'] = merge.JUDGMENT_VERSION
        return packet

    leaves = (core.prepare_semantic_leaf(parent, refs[:3]), core.prepare_semantic_leaf(parent, refs[3:]))
    omitted_in_leaves = [(hidden_field,), (fields[spare],) if scoped_counterexample else ()]
    bound_leaves = tuple((leaf, response(leaf, packet_for(leaf, drop_fields=omitted_fields)))
                         for leaf, omitted_fields in zip(leaves, omitted_in_leaves, strict=True))
    full = core.prepare_semantic_merge(parent, bound_leaves)
    assert hidden in full.material_json and json.loads(full.material_json)['omitted_ranges'] == []
    full_size = len(core.semantic_map_canonical(full.messages()).encode('utf-8'))
    if scoped_counterexample:
        with monkeypatch.context() as smaller_budget:
            smaller_budget.setattr(core, 'SEMANTIC_HISTORY_MERGE_MAX_PROMPT_BYTES', 1)
            too_large = core.prepare_semantic_merge(parent, bound_leaves)
            assert hidden not in too_large.material_json
            if competing_scopes:
                assert core._prefer_complete_scoped_choice_fields(json.loads(too_large.material_json),
                    json.loads(full.material_json)['fields']) == {hidden_field, fields[spare]}
    monkeypatch.setattr(core, 'SEMANTIC_HISTORY_MERGE_MAX_PROMPT_BYTES', full_size - 1)
    bounded = core.prepare_semantic_merge(parent, bound_leaves)
    material = json.loads(bounded.material_json)
    omitted_text = spare if scoped_counterexample else hidden
    assert material['omitted_ranges'] == [dict(field=fields[omitted_text], ranges=[[0, len(omitted_text)]],
        reason='NO_LEAF_EVIDENCE')]
    assert omitted_text not in bounded.material_json and omitted_text not in core.semantic_map_canonical(bounded.messages())
    if competing_scopes:
        assert len(core.semantic_map_canonical(bounded.messages()).encode('utf-8')) <= full_size - 1
    packet = packet_for(bounded)
    assert omitted_text not in core.semantic_map_canonical(packet)
    result = core.build_semantic_stage(bounded, response(bounded, packet))
    public = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    expected = ([] if counterevidence == 'same_condition' else ['温室の苗の移動を引き受ける条件'])
    if counterevidence != 'scoped_budget' and (counterevidence != 'other_person' or not authored_axis):
        expected.append('石膏の模型を買う条件')
    assert [axis['title'] for axis in public['overview']['primary_structures']] == expected
    private = result.artifact.private_evidence()['graph']
    assert private['meaning_review']['node_local_plan']['phase_artifact'] == packet
    if authored_axis and counterevidence == 'other_person':
        assert public['overview']['primary_structures'][0]['criterion'].endswith('手袋の状況で決めています。')
    scoped, _ = service.map_projection_for_plan(public, 'plus')
    assert len(scoped['edges']) == len(expected) + int(scoped_counterexample)
    action_roots = [root for node in private['nodes'] for root in node['evidence_refs'] if root['field_path'] == 'memo_action']
    if scoped_counterexample:
        assert action_roots
        assert 'だけでは' in public['overview']['primary_structures'][0]['criterion']
        assert '受付当番が重なった日には' in public['overview']['primary_structures'][0]['description']
        assert any('受付当番が重なった日には' in edge['label'] for edge in scoped['edges'])
    else:
        assert not action_roots


@pytest.mark.parametrize('source_variant', ['exact', 'different_object', 'different_reason', 'not_performed', 'different_actor'])
def test_v3_reads_the_confirmed_contrast_when_model_scope_is_too_wide(source_variant):
    first = '机で見返せるので、私は作業手順をノートに書いた。'
    second = '作業場所で見返せないので、私は作業手順をノートに書かなかった。'
    case_reading = '机で見返せるので、私は作業手順をノートに書きました。' + second
    if source_variant != 'exact':
        changes = {
            'different_object': ('作業手順を', '進捗を'),
            'different_reason': ('見返せない', '思い出せない'),
            'not_performed': ('書かなかった', '書かないつもりだった'),
            'different_actor': ('私は', '同僚は'),
        }
        before, after = changes[source_variant]
        case_reading = case_reading.removesuffix(second) + second.replace(before, after)
        second = second.replace(before, after)
    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(v3_reading(), decision_factor='見返せるか', heading='見返せるか',
                criterion='作業手順をノートに書くかどうかは、その場で見返せるかどうかを基準に決めます。',
                case_reading=case_reading)
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=[], primary_structures=[axis],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))
    assert core._read_primary_structures(prepared, json.loads(prepared.material_json), nodes, [axis]) == []
    admitted = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    assert packet['primary_structures'] == [axis] and not packet['edges']
    if source_variant != 'exact':
        assert not admitted['overview']['primary_structures'] and not admitted['edges']
        return

    comparison, = admitted['overview']['primary_structures']
    assert comparison['criterion'] == 'この二つの記録では、見返せることが作業手順をノートに書く条件でした。'
    assert comparison['description'] == comparison['criterion'] + (
        '机で見返せるため、作業手順をノートに書きました。作業場所で見返せないため、書きませんでした。')
    assert comparison['node_refs'] == ['n1', 'n2']
    assert '書かなかった' in admitted['edges'][0]['label']


@pytest.mark.parametrize('fault', [None, 'wrong_anchor', 'wrong_factor', 'reversed_choice', 'both_outcomes'])
def test_v3_reads_original_choices_when_model_splits_the_cases(fault):
    first = '机で見返せるので、私は作業手順をノートに書いた。'
    second = '作業場所で見返せないので、私は作業手順をノートに書かなかった。'
    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    comparison = dict(v3_reading(), decision_factor='作業場所の視認性（見返せるか見返せないか）',
                      criterion='確認できる環境がある場合、それを理由にノートに記録する。',
                      case_reading='机という場所で見返せる条件があったため、本人は手順をノートに書いた。')
    peer = dict(scope='in_this_record', anchors=['n2.u1.e1'], decision_factor='作業場所の視認性（見返せない）',
                criterion='確認できない環境ではノートに記録しない。',
                case_reading='作業場所で見返せない条件だったため、本人は手順をノートに書かなかった。',
                heading='ノートに書かない場面')
    if fault == 'wrong_anchor':
        peer['anchors'] = ['n1.u1.e1']
    elif fault == 'wrong_factor':
        peer['decision_factor'] = '作業場所の広さ'
    elif fault == 'reversed_choice':
        peer['case_reading'] = peer['case_reading'].replace('書かなかった', '書いた')
    elif fault == 'both_outcomes':
        peer['case_reading'] += comparison['case_reading']
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=[], primary_structures=[comparison, peer],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))

    admitted = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    axes = admitted['overview']['primary_structures']
    if fault:
        assert axes == [] and admitted['edges'] == []
    else:
        assert len(axes) == len(admitted['edges']) == 1
        assert axes[0]['criterion'] == 'この二つの記録では、見返せることが作業手順をノートに書く条件でした。'
        assert axes[0]['description'].endswith('作業場所で見返せないため、書きませんでした。')


@pytest.mark.parametrize('fault', [None, 'different_condition', 'different_source_actor', 'different_model_actor',
                                   'different_model_object', 'reversed_model_choice', 'unrelated_factor'])
def test_v3_keeps_explicit_ability_and_two_actual_choices_when_model_paraphrases(fault):
    first = '机で照合できるので、私は鍵の番号を手帳に書いた。'
    second = '廊下で照合できないので、私は鍵の番号を手帳に書かなかった。'
    case = ('机という環境では照合が可能だったため、鍵の番号を手帳に書いたが、'
            '廊下では照合ができなかったため、同じ鍵の番号も手帳に書かなかった。')
    factor = '場所の制約（照合可否）'
    if fault == 'different_condition':
        second = second.replace('照合できない', '確認できない')
    elif fault == 'different_source_actor':
        second = second.replace('私は', '同僚は')
    elif fault == 'different_model_actor':
        case = case.replace('ため、鍵', 'ため、同僚が鍵')
    elif fault == 'different_model_object':
        case = case.replace('同じ鍵の番号', '切符の番号')
    elif fault == 'reversed_model_choice':
        case = case.replace('書かなかった', '書いた')
    elif fault == 'unrelated_factor':
        factor = '手帳の大きさ'

    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    axis = dict(v3_reading(), heading='場所による行動の分岐', decision_factor=factor, case_reading=case,
                criterion='照合が可能な環境であれば記録し、不可能であれば記録しない')
    packet = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
                  qualification_review={}, edges=[], primary_structures=[axis],
                  overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))
    admitted = core.semantic_node_local_v4_relations(prepared, plan, bodies, packet)
    axes = admitted['overview']['primary_structures']
    if fault:
        assert axes == [] and admitted['edges'] == []
    else:
        comparison, = axes
        assert comparison['criterion'] == 'この二つの記録では、照合できることが鍵の番号を手帳に書く条件でした。'
        assert comparison['description'].endswith('机で照合できるため、鍵の番号を手帳に書きました。廊下で照合できないため、書きませんでした。')
        assert comparison['node_refs'] == ['n1', 'n2']
        assert admitted['edges'][0]['label'] == (
            '机で照合できる → 私は鍵の番号を手帳に書いた／廊下で照合できない → 私は鍵の番号を手帳に書かなかった')


@pytest.mark.parametrize(('first', 'second', 'role', 'activity'), [
    ('時間内に説明できる範囲を自分で決められたので、勉強会の説明役を引き受けた。',
     '説明する範囲を自分で決められなかったので、勉強会の説明役は断った。', '勉強会の説明役', '説明'),
    ('案内できる範囲を自分で決められたので、展示会の案内係を引き受けました。',
     '案内する範囲を自分で決められなかったので、展示会の案内係は断りました。', '展示会の案内係', '案内'),
])
@pytest.mark.parametrize('fault', [None, 'other_role', 'other_actor', 'reported_reason', 'wish', 'other_activity'])
def test_v3_compares_only_the_opposite_written_decisions_about_the_same_role(first, second, role, activity, fault):
    replacements = {
        'other_role': (role, '講座の受付担当'),
        'other_actor': (role, '同僚が' + role),
        'reported_reason': ('できる範囲', 'できる範囲の説明を聞いたので、受け持つ範囲'),
        'wish': ('ので、', 'と思ったので、'),
        'other_activity': (activity + 'する範囲', '確認する範囲'),
    }
    if fault == 'reported_reason':
        first = first.replace(*replacements[fault])
    elif fault:
        second = second.replace(*replacements[fault])
    prepared, plan, bodies = scenario(first, second, version='karen.v3')
    nodes = core._semantic_v4_join(plan, bodies)
    candidate = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=[],
        overview=dict(node_refs=['n1', 'n2'], title_proposal='', title='2件の記録を振り返って'))
    retained = []
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, candidate, retained_axes=retained)
    if fault:
        assert joined['overview']['primary_structures'] == joined['edges'] == retained == []
        return
    axis, = joined['overview']['primary_structures']
    assert role in axis['criterion'] and activity + 'する範囲' in axis['criterion']
    assert f'{role}を引き受けました。' in axis['description']
    assert f'{role}を断りました。' in axis['description']
    assert [row['node_id'] for row in joined['nodes']] == axis['node_refs'] == ['n1', 'n2']
    assert [entry[1]['anchors'] for entry in retained] == [['n1.u1.e1', 'n2.u1.e1']]
    edge, = joined['edges']
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
    assert (edge['from'], edge['to']) == ('n1', 'n2')
    raw_plan = packet(prepared, [[[(1, first)]], [[(2, second)]]])
    artifact, coverage = _build_role_scope_artifact(prepared, raw_plan, plan, bodies, candidate)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert coverage['mapped_count'] == 2
    _, description = service.map_projection_for_plan(graph, 'plus')
    assert axis['description'] in description


@pytest.mark.parametrize('scenario_kind', [
    'independent', 'unrelated', 'other_person_same_role', 'wish_for_same_role', 'ambiguous_same_role',
    'same_venue', 'different_venues',
    'same_venue_counterexample', 'different_venue_later', 'long_unrenderable_edge',
])
def test_role_scope_adds_an_independent_reading_only_when_other_records_allow_it(scenario_kind):
    first = '自分で準備できたので、私は資料確認を引き受けた。'
    second = '相手が困っていたので、私は資料確認を引き受けた。'
    accepted = '案内できる範囲を自分で決められたので、展示会の案内係を引き受けました。'
    refused = '案内する範囲を自分で決められなかったので、展示会の案内係は断りました。'
    if scenario_kind in ('same_venue', 'different_venues', 'same_venue_counterexample', 'different_venue_later'):
        accepted = '公民館で' + accepted
        refused = ('体育館で' if scenario_kind == 'different_venues' else '公民館で') + refused
    elif scenario_kind == 'long_unrenderable_edge':
        accepted = '市民交流センターで' + accepted.replace('展示会の案内係', '春の市民講座の学習支援案内係')
        refused = '市民交流センターで' + refused.replace('展示会の案内係', '春の市民講座の学習支援案内係')
    notes = [first, second, accepted, refused]
    if scenario_kind in ('same_venue_counterexample', 'different_venue_later'):
        place = '体育館で' if scenario_kind == 'different_venue_later' else '公民館で'
        notes.append(place + '案内できる範囲を自分で決められたけれど、展示会の案内係は断りました。')
    elif scenario_kind == 'unrelated':
        notes.append('帰ってから本棚を片づけました。')
    elif scenario_kind == 'other_person_same_role':
        notes.append('同僚が展示会の案内係を引き受けました。')
    elif scenario_kind == 'wish_for_same_role':
        notes.append('私は展示会の案内係を引き受けたくないと思いました。')
    elif scenario_kind == 'ambiguous_same_role':
        notes.append('展示会の案内係を引き受けたいと思っていたが、結局は展示会の案内係を断った。')
    original_axis = dict(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'],
        decision_factor='引き受ける理由', criterion='同じ資料確認でも、引き受ける理由は場面ごとに違っています。',
        case_reading='自分で準備できたときは資料確認を引き受けました。'
                     '相手が困っていたときも資料確認を引き受け、引き受ける理由が異なっています。',
        heading='同じ手伝いを選んだ二つの場面')
    def build_from_records(records):
        prepared, plan, bodies = scenario(*records, version='karen.v3')
        nodes = core._semantic_v4_join(plan, bodies)
        candidate = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
            qualification_review={}, edges=[], primary_structures=[original_axis],
            overview=dict(node_refs=[node['node_id'] for node in nodes],
                          title_proposal='', title=f'{len(records)}件の記録を振り返って'))
        raw_plan = packet(prepared, [[[(index, note)]] for index, note in enumerate(records, 1)])
        artifact, coverage = _build_role_scope_artifact(prepared, raw_plan, plan, bodies, candidate)
        return prepared, artifact, coverage

    prepared, artifact, coverage = build_from_records(notes)
    assert coverage['mapped_count'] == len(notes)

    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    plus, description = service.map_projection_for_plan(graph, 'plus')
    axes = plus['overview']['primary_structures']
    assert axes[0]['description'] == original_axis['criterion'] + original_axis['case_reading']
    if scenario_kind in ('different_venues', 'same_venue_counterexample', 'different_venue_later', 'long_unrenderable_edge',
                         'ambiguous_same_role'):
        assert len(axes) == 1
        assert all(edge['from_ref'] != 'n3' for edge in plus['edges'])
        if scenario_kind in ('same_venue_counterexample', 'different_venue_later'):
            from cocolon_meaning_experience_engine.cores.analysis import structure_continuity as continuity
            _, previous, _ = build_from_records(notes[:4])
            previous_axes = previous.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures']
            previous_proof = previous.private_evidence()['graph']['meaning_review'][continuity.REVIEW_KEY]
            current = continuity.reconcile_admitted_structure_order(artifact, previous_axes, previous_proof,
                                                                   prepared=prepared)
            assert len(previous_axes) == 2
            if scenario_kind == 'different_venue_later':
                assert current is None
            else:
                assert current.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures'] == (
                    graph['overview']['primary_structures'])
        return

    assert len(axes) == 2
    role_axis = axes[1]
    assert role_axis['title'] == '展示会の案内係を引き受けるかの分かれ目'
    prefix = '公民館で' if scenario_kind == 'same_venue' else ''
    assert f'この二つの記録では、{prefix}案内する範囲を自分で決められるかで、展示会の案内係を引き受けるかが変わりました。' in description
    assert role_axis['node_refs'] == ['n3', 'n4']
    role_edge, = [edge for edge in plus['edges'] if edge['from_ref'] == 'n3']
    assert role_edge['relation_kind'] == 'CONTEXT_CONTRAST' and role_edge['to_ref'] == 'n4'


def _build_role_scope_artifact(prepared, raw_plan, plan, bodies, candidate):
    receipts = []
    for phase, authored in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES,
                               (raw_plan, wire(prepared, plan, bodies), candidate), strict=True):
        messages = core.semantic_node_local_v4_messages(prepared, phase, plan=plan if phase != 'PLAN' else None,
            nodes=bodies if phase == 'RELATIONS' else None)
        raw = json.dumps(authored, ensure_ascii=False, separators=(',', ':'))
        receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
            raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    received = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=receipts)
    return maps.build_semantic_map(prepared, response(prepared, received))


@pytest.mark.parametrize('separate_action_nodes', [False, True])
def test_role_scope_keeps_the_independent_action_fields_from_the_two_live_source_records(separate_action_nodes):
    from analysis_plan_source_choices import paired_node_meanings
    from test_analysis_cumulative import source_snapshot

    memos = ('時間内に説明できる範囲を自分で決められたので、勉強会の説明役を引き受けた。',
             '説明する範囲を自分で決められなかったので、勉強会の説明役は断った。')
    actions = ('最初の章だけ説明した。', '資料の配布だけを手伝った。')
    snapshot = source_snapshot(2, 'plus')
    for member, memo, action, label in zip(snapshot['members'], memos, actions, ('喜び', '平穏'), strict=True):
        member['original'].update(memo=memo, memo_action=action, category=['生活'], emotions=[label],
            emotion_details=[dict(type=label, strength='medium')])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    refs = {field['text']: field['field'] for field in material['fields']}
    if separate_action_nodes:
        groups = [[[(refs[quote], quote)]] for quote in (*memos, *actions)]
    else:
        groups = [[[(refs[action], action)], [(refs[memo], memo)]]
                  for memo, action in zip(memos, actions, strict=True)]
    raw_plan = packet(prepared, groups)
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw_plan)
    sentences = core._semantic_display_sentences(material)
    authored = {}
    for node in plan['nodes']:
        node_id = node['node_id']
        units = {}
        for index, unit in enumerate(node['units'], 1):
            source, = unit['evidence']
            units[f'u{index}'] = dict(evidence_ref=f'{node_id}.u{index}', source_mode='RECORDED',
                fact_parts={core._semantic_fact_part_key(unit['evidence'], 0): source['quote']}, unknowns=[])
        meanings = paired_node_meanings(material['fields'], node['units'], sentences)
        authored[node_id] = dict(units=units, node_kind='STATE_CONTEXT', perspective='SELF',
            title=node['units'][0]['evidence'][0]['quote'], meaning=next(iter(meanings), ''))
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'), nodes=authored,
                  plan_sha256=core.semantic_map_hash(plan))
    nodes = core._semantic_v4_join(plan, bodies)
    candidate = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=[], primary_structures=[],
        overview=dict(node_refs=list(authored), title_proposal='', title='2件の記録を振り返って'))
    retained = []
    joined = core.semantic_node_local_v4_relations(prepared, plan, bodies, candidate, retained_axes=retained)
    observed = [unit['fact'] for node in joined['nodes'] for unit in node['units']]
    assert set(observed) == set(memos + actions)
    axis, = joined['overview']['primary_structures']
    assert axis['node_refs'] == ['n1', 'n2']
    assert all(action not in axis['description'] for action in actions)
    edge, = joined['edges']
    unit = 1 if separate_action_nodes else 2
    assert [edge['from_unit'], edge['to_unit']] == [f'n1.u{unit}', f'n2.u{unit}']
    assert retained[0][1]['anchors'] == [f'n1.u{unit}.e1', f'n2.u{unit}.e1']
    artifact, coverage = _build_role_scope_artifact(prepared, raw_plan, plan, bodies, candidate)
    assert coverage['mapped_count'] == 2
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert all(action in json.dumps(graph['nodes'], ensure_ascii=False) for action in actions)
    diagram, description = service.map_projection_for_plan(graph, 'plus')
    assert axis['description'] in description
    assert diagram['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
