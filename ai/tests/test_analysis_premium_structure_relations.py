"""Exact receipt admission, persistence and plan reads for actual structure relations."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
import pytest

import analysis_cumulative_service as service
from analysis_plan_source_choices import WholeMapTitle
import analysis_semantic_map as maps
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from report_artifact_read_service import get_detail
from test_analysis_cumulative import OWNER, source_snapshot
from test_emlis_two_preparations import consent as consent  # noqa: PLC0414
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v13_separate_record_titles import wire


COEXISTENCE = ('私は、提出期限と手伝いの時間を両立できると判断して、資料確認を選び、'
               '実際に提出期限と手伝いの時間を両立できました。')
PRIORITY = ('私は、手伝いの時間より提出期限を優先して、取引先への連絡を断る方法を選び、'
            '実際に手伝いの時間を確保できませんでした。')
SEPARATE_PRIORITY = PRIORITY.replace('を選び、実際に', 'を選びました。')
SEPARATE_COEXISTENCE = COEXISTENCE.replace('を選び、実際に', 'を選びました。')
REVERSE = '私は、提出期限より手伝いの時間を優先して、取引先への連絡を選びました。'
FACTOR_FIRST = '私は提出期限を手伝いの時間より優先し、後日の連絡にしました。'
REVERSE_FACTOR_FIRST = '私は、手伝いの時間を提出期限より優先して、午後の連絡にした。'
FACTOR_FIRST_OUTCOME = FACTOR_FIRST + '実際に手伝いの時間を確保できませんでした。'
OTHER_CHOSE = '私は提出期限を手伝いの時間より優先し、相手が後日の連絡を選びました。'
OTHER_CHOSE_AFTER_PRIORITY = PRIORITY.replace('取引先への連絡を断る方法', '妹は短い案')
OTHER_CHOSE_AFTER_COEXISTENCE = COEXISTENCE.replace('資料確認', '担当者は短い案')
UNRELATED = '提出期限を確認し、手伝いの時間に伝票を見ました。'
ADDED_RESULT = '資料の確認が期限内に終わりました。'
NOTES = ('提出期限に余裕があったので、私は資料の確認を引き受けた。',
         '提出期限に間に合わないので、私は取引先への連絡を断った。',
         '手伝いの時間が取れたので、私は見積もりを引き受けた。',
         '手伝いの時間が取れなかったので、私は会議への同席を断った。')


def _snapshot(action):
    snapshot = source_snapshot(5)
    for member, note in zip(snapshot['members'], (*NOTES, ''), strict=True):
        member['original'].update(memo=note, memo_action='' if note else action)
    return snapshot


def _artifact(action, snapshot=None, *, authored_axes=True, recover_witnessed_structures=False,
              separate_outcome=False, cite_outcome=True, proposed_axes=None, cited_passages=None, proposed_edges=None):
    snapshot = _snapshot(action) if snapshot is None else snapshot
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
        recover_witnessed_structures=recover_witnessed_structures)
    material = json.loads(prepared.material_json)
    by_text = {field['text']: field['field'] for field in material['fields']}
    plan = dict(schema_version=core._semantic_v4_schema('PLAN'), nodes=[])
    bodies = dict(schema_version=core._semantic_v4_schema('NODES'), nodes={})
    by_root = []
    quotes = [row['original']['memo'] or row['original']['memo_action'] for row in snapshot['members']]
    # Extra evidence fields from EIUS are not new records.
    quotes.extend(field['text'] for field in material['fields'] if field['source_role'] == 'USER_ANALYSIS_MAP_CORRECTION')
    for i, quote in enumerate(quotes, 1):
        node_id = f'n{i}'
        title = (cited_passages or {}).get(quote, quote)
        row = [(by_text[quote], title)]
        if quote == action and separate_outcome:
            sentences = [sentence + '。' for sentence in quote.removesuffix('。').split('。')]
            title = sentences[0]
            row = [(by_text[quote], sentence) for sentence in (sentences if cite_outcome else sentences[:1])]
        by_root.append([row])
        evidence = [dict(field=field, quote=text) for field, text in row]
        plan['nodes'].append(dict(node_id=node_id, units=[dict(evidence=evidence)]))
        unit = dict(evidence_ref=node_id + '.u1', source_mode='RECORDED', unknowns=[],
                    fact_parts={core._semantic_fact_part_key(evidence, index): source
                                for index, (_, source) in enumerate(row)})
        meaning = ADDED_RESULT if i == 1 and not authored_axes else ''
        kind = 'SELF_POSITION' if i > len(snapshot['members']) else 'CHOICE_OUTPUT'
        bodies['nodes'][node_id] = dict(units={'u1': unit}, node_kind=kind,
                                        perspective='SELF', title=title, meaning=meaning)
    bodies['plan_sha256'] = core.semantic_map_hash(plan)
    nodes = core._semantic_v4_join(plan, bodies)
    axes = [dict(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'], heading='提出との兼ね合い',
                 decision_factor='提出期限', criterion='手伝いを引き受ける際は、提出期限を守れるかを考えています。',
                 case_reading='「提出期限に余裕があった」ときは資料の確認を引き受けました。'
                              '「提出期限に間に合わない」ときは取引先への連絡を断りました。'),
            dict(scope='across_records', anchors=['n3.u1.e1', 'n4.u1.e1'], heading='手を貸せる時間',
                 decision_factor='手伝いの時間', criterion='引き受けるかは、手伝いの時間を取れるかで決めています。',
                 case_reading='「手伝いの時間が取れた」ときは見積もりを引き受けました。'
                              '「手伝いの時間が取れなかった」ときは会議への同席を断りました。')]
    if proposed_axes is not None:
        axes = proposed_axes
    relations = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(nodes),
        qualification_review={}, edges=proposed_edges or [], primary_structures=axes if authored_axes else [],
        overview=dict(title=WholeMapTitle(material, nodes).neutral, title_proposal='',
                      node_refs=[node['node_id'] for node in nodes]))
    receipts = []
    phases = (packet(prepared, by_root), wire(prepared, plan, bodies), relations)
    for phase, value in zip(core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES, phases, strict=True):
        messages = core.semantic_node_local_v4_messages(prepared, phase,
            plan=plan if phase != 'PLAN' else None, nodes=bodies if phase == 'RELATIONS' else None)
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        receipts.append(dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
            raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100))
    receipt = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=receipts)
    artifact, coverage = maps.build_semantic_map(prepared, response(prepared, receipt))
    return artifact, coverage, snapshot


@pytest.mark.parametrize('action, kind, preferred, other, outcome', [
    (COEXISTENCE, 'COEXISTENCE', 0, 1, '提出期限と手伝いの時間を両立できました'),
    (PRIORITY, 'PRIORITY', 0, 1, '手伝いの時間を確保できませんでした'),
    (PRIORITY.replace('取引先への連絡を断る方法', '相手が提示した案'),
     'PRIORITY', 0, 1, '手伝いの時間を確保できませんでした'),
    (COEXISTENCE.replace('資料確認', '同僚が書いた案'),
     'COEXISTENCE', 0, 1, '提出期限と手伝いの時間を両立できました'),
    (COEXISTENCE.replace('資料確認', '今回は二人がけの席'),
     'COEXISTENCE', 0, 1, '提出期限と手伝いの時間を両立できました'),
    (OTHER_CHOSE_AFTER_PRIORITY, None, None, None, None),
    (OTHER_CHOSE_AFTER_COEXISTENCE, None, None, None, None),
    (PRIORITY.replace('取引先への連絡を断る方法', '同僚が取引先への連絡'), None, None, None, None),
    (PRIORITY.replace('取引先への連絡を断る方法', '今回は妹は短い案'), None, None, None, None),
    (PRIORITY.replace('取引先への連絡を断る方法', '相手は提示した案'), None, None, None, None),
    (REVERSE, 'PRIORITY', 1, 0, None),
    (FACTOR_FIRST, 'PRIORITY', 0, 1, None),
    (FACTOR_FIRST.replace('後日の連絡', '相手が提示した案'), 'PRIORITY', 0, 1, None),
    (FACTOR_FIRST.replace('後日の連絡', '友だちが提案した翌朝便'), 'PRIORITY', 0, 1, None),
    (FACTOR_FIRST.replace('後日の連絡', '友だちが翌朝便'), None, None, None, None),
    (FACTOR_FIRST.replace('後日の連絡', 'ともだちが翌朝便'), None, None, None, None),
    (FACTOR_FIRST.replace('にしました', 'を選びました'), 'PRIORITY', 0, 1, None),
    (REVERSE_FACTOR_FIRST, 'PRIORITY', 1, 0, None),
    (FACTOR_FIRST.replace('にしました', 'にして、実際に手伝いの時間を確保できませんでした'),
     'PRIORITY', 0, 1, '手伝いの時間を確保できませんでした'),
    (FACTOR_FIRST.replace('にしました', 'にしようと思いました'), None, None, None, None),
    (FACTOR_FIRST.replace('優先し、', '優先せず、'), None, None, None, None),
    (FACTOR_FIRST.replace('私は', '相手は'), None, None, None, None),
    (FACTOR_FIRST.replace('後日の連絡', '相手が後日の連絡'), None, None, None, None),
    (OTHER_CHOSE, None, None, None, None),
    (UNRELATED, None, None, None, None),
])
def test_private_review_uses_both_admitted_axes_and_exact_actual_choice(action, kind, preferred, other, outcome):
    artifact, _, snapshot = _artifact(action)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert len(graph['overview']['primary_structures']) == 2
    assert 'structure_relations' not in graph['overview']
    assert action not in graph['overview']['primary_structures'][0]['description']
    private = artifact.private_evidence()
    review = private['graph']['meaning_review'].get('structure_relations')
    if kind is None:
        assert review is None
        return
    assert review['views'] == [dict(kind=kind, first_index=preferred, second_index=other, description=action)]
    witness, = review['witnesses']
    original = snapshot['members'][-1]['original']
    for key in ('settlement', 'first_factor', 'second_factor', 'selected_option'):
        span = witness[key]
        assert span['record_ref'] == original['id'] and span['field'] == 'memo_action'
        assert action[span['start']:span['end']] == span['quote']
    factors = ('提出期限', '手伝いの時間')
    assert witness['first_factor']['quote'] == factors[preferred]
    assert witness['second_factor']['quote'] == factors[other]
    assert (witness['confirmed_outcome'] or {}).get('quote') == outcome
    assert len({witness[key]['record_ref'] for key in ('settlement', 'first_grounding', 'second_grounding')}) == 3


@pytest.mark.parametrize('action,expected_kind,outcome', [
    (SEPARATE_PRIORITY, 'PRIORITY', '手伝いの時間を確保できませんでした'),
    (FACTOR_FIRST_OUTCOME, 'PRIORITY', '手伝いの時間を確保できませんでした'),
    (FACTOR_FIRST_OUTCOME.replace('手伝いの時間を確保できませんでした。', '手伝いの時間を確保できません。'), None, None),
    (SEPARATE_COEXISTENCE, 'COEXISTENCE', '提出期限と手伝いの時間を両立できました'),
    (OTHER_CHOSE_AFTER_PRIORITY.replace('を選び、実際に', 'を選びました。'), None, None),
    (OTHER_CHOSE_AFTER_COEXISTENCE.replace('を選び、実際に', 'を選びました。'), None, None),
    (SEPARATE_PRIORITY.replace('。手伝いの時間', '。実際に手伝いの時間', 1),
     'PRIORITY', '手伝いの時間を確保できませんでした'),
    (SEPARATE_COEXISTENCE.replace('両立できました。', '両立できると思いました。'), None, None),
    (SEPARATE_COEXISTENCE.replace('両立できました。', '両立できませんでした。'), None, None),
    (SEPARATE_COEXISTENCE.replace('と手伝いの時間を両立できました。', 'と印刷費を両立できました。'), None, None),
    (SEPARATE_PRIORITY.replace('手伝いの時間を確保できませんでした。', '提出期限を確保できませんでした。'), None, None),
])
def test_premium_recovers_separately_recorded_choice_and_outcome(action, expected_kind, outcome):
    artifact, _, _ = _artifact(action, separate_outcome=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert len(graph['overview']['primary_structures']) == 2
    review = artifact.private_evidence()['graph']['meaning_review'].get('structure_relations')
    if expected_kind is None:
        assert review is None
        return
    assert review['views'] == [dict(kind=expected_kind, first_index=0, second_index=1, description=action)]
    witness, = review['witnesses']
    assert witness['settlement']['quote'] == action
    confirmed = witness['confirmed_outcome']
    assert action[confirmed['start']:confirmed['end']] == confirmed['quote'] == outcome
    assert confirmed['start'] > action.index('。') and confirmed['field'] == 'memo_action'


@pytest.mark.parametrize('action', [SEPARATE_COEXISTENCE, FACTOR_FIRST_OUTCOME])
def test_premium_does_not_pair_an_outcome_outside_the_admitted_quotes(action):
    artifact, _, _ = _artifact(action, separate_outcome=True, cite_outcome=False)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert len(graph['overview']['primary_structures']) == 2
    assert 'structure_relations' not in artifact.private_evidence()['graph']['meaning_review']


@pytest.mark.parametrize('action, expected', [
    (COEXISTENCE, ('COEXISTENCE', 0, 1)),
    (PRIORITY, ('PRIORITY', 0, 1)),
    (REVERSE, ('PRIORITY', 1, 0)),
    (FACTOR_FIRST, ('PRIORITY', 0, 1)),
    (OTHER_CHOSE, None),
    (OTHER_CHOSE_AFTER_PRIORITY, None),
    (UNRELATED, None),
])
def test_missing_authored_axes_can_use_two_distinct_complete_choice_comparisons(action, expected):
    gated, _, _ = _artifact(action, authored_axes=False)
    assert gated.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures'] == []
    artifact, _, _ = _artifact(action, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    axes = graph['overview']['primary_structures']
    review = artifact.private_evidence()['graph']['meaning_review']
    roots = review.get('original_choice_contrast_roots')
    relation = review.get('structure_relations')
    if expected is None:
        assert axes == graph['edges'] == []
        assert roots is relation is None
        return
    assert roots == [['n1.u1.e1', 'n2.u1.e1'], ['n3.u1.e1', 'n4.u1.e1']]
    assert [axis['title'] for axis in axes] == ['提出期限', '手伝いの時間']
    assert [axis['node_refs'] for axis in axes] == [['n1', 'n2'], ['n3', 'n4']]
    assert NOTES[0] in graph['nodes'][0]['explanation']
    assert ADDED_RESULT not in graph['nodes'][0]['explanation']
    raw_nodes = json.loads(review['node_local_plan']['phase_artifact']['phases'][1]['raw'])
    assert raw_nodes['nodes']['n1']['meaning'] == ADDED_RESULT
    assert '提出期限に間に合わないので、取引先への連絡を断りました。' in axes[0]['description']
    assert '手伝いの時間が取れなかったので、会議への同席を断りました。' in axes[1]['description']
    assert all(action not in axis['description'] for axis in axes)
    assert [(edge['from_ref'], edge['to_ref']) for edge in graph['edges']] == [('n1', 'n2'), ('n3', 'n4')]
    assert '提出期限に間に合わない → 私は取引先への連絡を断った' in graph['edges'][0]['label']
    kind, first, second = expected
    assert relation['views'] == [dict(kind=kind, first_index=first, second_index=second, description=action)]
    assert (relation['witnesses'][0]['confirmed_outcome'] is None) is (action in (REVERSE, FACTOR_FIRST))


@pytest.mark.parametrize('authored', [True, False])
@pytest.mark.parametrize('choice, kind', [
    ('見本帳の翌朝配送にしました。', 'PRIORITY'),
    ('見本帳の翌朝配送にしたいです。', None),
    ('妹は見本帳の翌朝配送にしました。', None),
])
def test_choice_written_in_thought_keeps_the_same_reading_as_in_action(authored, choice, kind):
    text = '私は提出期限を手伝いの時間より優先し、' + choice
    action_map, _, _ = _artifact(text, authored_axes=authored, recover_witnessed_structures=True)
    snapshot = _snapshot(text)
    snapshot['members'][-1]['original'].update(memo=text, memo_action='')
    thought_map, _, _ = _artifact(text, snapshot, authored_axes=authored, recover_witnessed_structures=True)
    def axes(artifact):
        return artifact.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures']

    assert axes(thought_map) == axes(action_map)
    review = thought_map.private_evidence()['graph']['meaning_review'].get('structure_relations')
    if kind is None:
        assert review is None
    else:
        assert len(axes(thought_map)) == 2
        assert review['views'] == [dict(kind=kind, first_index=0, second_index=1, description=text)]
        witness, = review['witnesses']
        for key in ('settlement', 'first_factor', 'second_factor', 'selected_option'):
            span = witness[key]
            assert span['field'] == 'memo' and span['quote'] == text[span['start']:span['end']]


def _as_answer(member, text, question):
    member['original'].update(memo=text, memo_action='', emotions=[], category=[])
    member['deep_insight'] = dict(user_id=OWNER, lane='theme', theme='暮らし',
        question_text=question, issued_on=member['original']['created_at'][:10])


@pytest.mark.parametrize('noun, shared', [('その箱', False), ('それ', False), ('木の道具箱', True)])
def test_unresolved_objects_in_separate_answers_do_not_merge_or_erase_an_independent_structure(noun, shared):
    notes = (f'内側に布を敷けたので、私は{noun}を選んだ。', f'内側に布を敷けなかったので、私は{noun}を選ばなかった。',
             '代役がいたので、私は子ども劇の案内を引き受けた。', '代役がいなかったので、私は子ども劇の案内を断った。', '紙に日付を書いた。')
    snapshot = _snapshot(notes[-1])
    questions = ('版木箱を選んだとき、何を確かめましたか？', '菓子箱を買うとき、何を確かめましたか？')
    for index, (member, note) in enumerate(zip(snapshot['members'], notes, strict=True)):
        member['original'].update(memo=note, memo_action='', created_at=f'2026-10-0{index+1}T02:00:00+00:00')
        if index < len(questions):
            _as_answer(member, note, questions[index])
    artifact, _, _ = _artifact(notes[-1], snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    titles = [axis['title'] for axis in graph['overview']['primary_structures']]
    assert titles == ([noun + 'を選ぶ条件'] if shared else []) + ['子ども劇の案内を引き受ける条件']
    assert {(edge['from_ref'], edge['to_ref']) for edge in graph['edges']} == (
        {('n1', 'n2'), ('n3', 'n4')} if shared else {('n3', 'n4')})
    assert all(note in node['explanation'] for note, node in zip(notes, graph['nodes'], strict=True))


@pytest.mark.parametrize('objects, subject, admitted', [
    (('その箱', 'その箱'), '同じ箱', False),
    (('その箱', 'その箱'), 'その箱', False),
    (('それ', 'それ'), '同じ箱', False),
    (('それ', 'それ'), 'それ', False),
    (('版木箱', '菓子箱'), '同じ箱', False),
    (('木の道具箱', '木の道具箱'), '同じ箱', True),
    (('その箱', 'その箱'), '', True),
])
def test_authored_answer_comparison_binds_object_identity_only_when_it_is_claimed(objects, subject, admitted):
    notes = (f'内側に布を敷けたので、私は{objects[0]}を選んだ。', f'内側に布を敷けなかったので、私は{objects[1]}を選ばなかった。')
    snapshot = _snapshot('日付を書いた。')
    questions = ('版木箱について何を確かめましたか？', '菓子箱について何を確かめましたか？')
    for member, note, question in zip(snapshot['members'][:2], notes, questions, strict=True):
        _as_answer(member, note, question)
    axis = dict(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'], decision_factor='内側に布',
                criterion=(f'{subject}を選ぶかどうかは、内側に布を敷けるかで決めています。' if subject else
                           'どちらの場面でも、内側に布を敷けるかを考えています。'),
                case_reading=(f'「内側に布を敷けた」ときは{objects[0]}を選びました。'
                              f'「内側に布を敷けなかった」ときは{objects[1]}を選びませんでした。'),
                heading='箱選びで考えること')
    artifact, _, _ = _artifact('日付を書いた。', snapshot, proposed_axes=[axis], recover_witnessed_structures=True)
    displayed = artifact.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures']
    assert (axis['criterion'] in [row['criterion'] for row in displayed]) is admitted


@pytest.mark.parametrize('authored', [True, False])
@pytest.mark.parametrize('question, option, admitted', [
    ('その日どの進め方を選びましたか？', '輪転機の翌朝便にしました', True),
    ('その日どの進め方を選びましたか？', '輪転機の翌朝便にしたいです', False),
    ('その日どの進め方を選びましたか？', 'わたしの妹が輪転機の翌朝便を選びました', False),
    ('その日どの進め方を選びましたか？', 'わたしの妹が提案した翌朝便を選びました', True),
    ('架空の場面では何を選びましたか？', '輪転機の翌朝便にしました', False),
    ('別の日はどの便を選んだのですか？', '輪転機の翌朝便にしたいです', False),
    ('来週はどの便を選ぶのですか？', '輪転機の翌朝便にしました', False),
    ('あの案はどなたのですか？', '輪転機の翌朝便にしました', False),
    ('架空の場面ならどの便を選んだのでしょうか？', '輪転機の翌朝便にしました', False),
    ('「輪転機の翌朝便に決めた」と書いていましたが、そのとき、何が決め手になりましたか？', '輪転機の翌朝便にしました', True),
    ('「輪転機の翌朝便を選んだ」と書いていましたが、どんな理由からですか？', '輪転機の翌朝便にしました', True),
    ('「輪転機の翌朝便を選んだ」と書いていましたが、その理由は何ですか？', '輪転機の翌朝便にしました', True),
    ('「輪転機の翌朝便への変更を辞退した」と書いていましたが、どんな事情で辞退しましたか？', '活字の夕方便にしました', True),
    ('「印刷機の購入を見送った」と書いていましたが、どんな事情で見送りましたか？', '印刷機のレンタルにしました', True),
    ('「印刷機を買わなかった」と書いていましたが、そのとき、どんな事情で買わなかったのですか？', '印刷機のレンタルにしました', True),
    ('「印刷機を買えなかった」と書いていましたが、そのとき、どんな事情で買えなかったのですか？', '印刷機のレンタルにしました', False),
    ('「家族を駅で見送った」と書いていましたが、どうしましたか？', '活字の夕方便にしました', False),
    ('「輪転機の翌朝便を選んだ」と書いていましたが、そうした理由は何ですか？', '活字の夕方便にしました', True),
    ('「輪転機の翌朝便を選びませんでした」と書いていましたが、そのとき、どんな事情で選ばなかったのですか？', '活字の夕方便にしました', True),
    ('「輪転機の翌朝便を選ばなかった」と書いていましたが、そのとき、どんな事情で選ばなかったのですか？', '活字の夕方便にしたいです', False),
    ('「輪転機の翌朝便を選べなかった」と書いていましたが、そのとき、どんな事情で選べなかったのですか？', '活字の夕方便にしました', False),
    ('「輪転機の翌朝便を選んだ」と書いていましたが、その理由は何ですか？', '活字の夕方便にしたいです', False),
    ('「輪転機の翌朝便に決めた」と書いていましたが、そのとき、何が決め手になりましたか？', '輪転機の翌朝便にしたいです', False),
    ('「輪転機の翌朝便に決めた」と書いていましたが、もし別の日なら何を選びましたか？', '輪転機の翌朝便にしました', False),
    ('「架空の場面では翌朝便に決めた」と書いていましたが、そのとき、何が決め手になりましたか？', '輪転機の翌朝便にしました', False),
    ('「輪転機の翌朝便を選びたい」と書いていましたが、どんな理由からですか？', '輪転機の翌朝便にしました', False),
    ('「輪転機の翌朝便に決めた」という例で、何が決め手になりましたか？', '輪転機の翌朝便にしました', False),
])
def test_priority_uses_a_completed_retrospective_answer_with_its_own_grounding(authored, question, option, admitted):
    action = '私は提出期限を手伝いの時間より優先し、' + option + '。'
    snapshot = _snapshot(action)
    _as_answer(snapshot['members'][-1], action, question)
    artifact, _, _ = _artifact(action, snapshot, authored_axes=authored, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    review = artifact.private_evidence()['graph']['meaning_review'].get('structure_relations')
    if not admitted:
        assert review is None
        return
    assert len(graph['overview']['primary_structures']) == 2
    assert review['views'] == [dict(kind='PRIORITY', first_index=0, second_index=1, description=action)]
    witness, = review['witnesses']
    assert witness['settlement']['record_ref'] == snapshot['members'][-1]['original']['id']
    assert witness['settlement']['field'] == 'memo' and witness['settlement']['quote'] == action
    assert len({witness[key]['record_ref'] for key in ('settlement', 'first_grounding', 'second_grounding')}) == 3
    assert question not in str(review)


@pytest.mark.parametrize('question, expected', [
    ('その日の選択をどう決めましたか？', True),
    ('もしよければ、その日の選択をどう決めましたか？', True),
    ('作業を引き受けようとしたら、実際には何が起きましたか？', True),
    ('架空の場面では何を選びましたか？', False),
    ('もし同じように頼まれたら、どうしたいですか？', False),
    ('「もし手袋が使えなかったら断る」と書いていましたが、その場合はどうしますか？', False),
    ('「前回は苗の移動を断った」と書いていましたが、次も同じ状況だったらどうしますか？', False),
])
def test_map_uses_an_actual_choice_instead_of_a_hypothetical_reflection(question, expected):
    notes = ('手袋が使えたので、私は温室の苗の移動を引き受けた。',
             '手袋が破れていたので、私は温室の苗の移動を断った。')
    snapshot = source_snapshot(3, tier='plus')
    snapshot['members'][0]['original'].update(memo=notes[0], memo_action='')
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    _as_answer(snapshot['members'][1], notes[1], question)
    artifact, _, _ = _artifact(notes[1], snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert bool(graph['overview']['primary_structures']) is expected
    assert bool(graph['edges']) is expected
    assert notes[1] in graph['nodes'][1]['explanation']


@pytest.mark.parametrize('lane,question', [
    ('theme', '人から頼み事を受けたとき、引き受けるかどうかの決め手になるのは、どんなことですか？'),
    ('records', '「温室の苗の移動を断った」と書いていましたが、その理由は何ですか？'),
])
def test_both_lanes_use_the_actual_answer_and_never_borrow_an_action_from_the_question(lane, question):
    original = '手袋が使えたので、私は温室の苗の移動を引き受けた。'
    for reply, complete in [('手袋が破れていたので、私は温室の苗の移動を断った。', True),
                            ('手袋が破れていました。', False)]:
        snapshot = source_snapshot(3, tier='plus' if lane == 'theme' else 'premium')
        snapshot['members'][0]['original'].update(memo=original, memo_action='')
        snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
        row = snapshot['members'][1]
        _as_answer(row, reply, question)
        row['deep_insight'].update(lane=lane, theme='人間関係' if lane == 'theme' else None)
        artifact, _, _ = _artifact(reply, snapshot, authored_axes=False, recover_witnessed_structures=True)
        graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
        assert bool(graph['overview']['primary_structures']) is complete
        assert bool(graph['edges']) is complete
        assert reply in graph['nodes'][1]['explanation'] and question not in str(graph)
        if complete:
            assert graph['edges'][0]['explanation'] == original + '\n' + reply
            assert '手袋が破れていたので、温室の苗の移動を断りました。' in graph['overview']['primary_structures'][0]['description']


@pytest.mark.parametrize('lane,question,actual', [
    ('theme', '人から頼み事を受けたとき、引き受けるかどうかの決め手になるのは、どんなことですか？', True),
    ('records', '「古本市の店番を断った」と書いていましたが、断る決め手になったのは何でしたか？', True),
    ('theme', '来年の古本市に参加するとしたら、どんな役割を選びますか？', False),
    ('theme', '来年の古本市に参加するとしたらどんな役割を選びますか？', False),
    ('records', '「古本市の店番を断った」と書いていましたが、今度も同じ条件ならどうしますか？', False),
    ('records', '「古本市の店番を断った」と書いていましたが、店番を引き受けるとすれば何を確かめますか？', False),
    ('records', '「古本市の店番を断った」と書いていましたが、引き受けようとしたら何が起きたのですか？', True),
    ('theme', '何年か先に昔の仲間と集まることを想像したとき、集まる場所は、何を大切にして選びたいですか？', False),
    ('records', '「今は古本市より、勉強を優先している」と書いていましたが、今、古本市を選ぶとしたら、どんなときですか？', False),
    ('records', '「返却を先に済ませた」と書いていましたが、同じような場面で、自分の仕事を先にするのはどんなときですか？', False),
    ('theme', 'その日の予定が急に変わったとき、全部はできないとしたら、その日のうちに済ませることをどう選びますか？', False),
    ('theme', '続けたいことについて誰かの力を借りるか考えるとき、もし頼んだら、続けていることにどんな変化があると、頼んでよかったと思いますか？', False),
    ('records', '「店番を断った」と書いていましたが、もし別の日を選んだら、どうしますか？', False),
    ('records', '「古本市の店番を引き受けなかった」と書いていましたが、そのとき、どんな事情で引き受けなかったのですか？', True),
])
def test_new_answer_comparison_distinguishes_recorded_choices_from_imagined_alternatives(lane, question, actual):
    previous = '交通費が出たので、私は古本市の店番を引き受けた。'
    answer = '交通費が出なかったので、私は古本市の店番を断った。'
    snapshot = source_snapshot(3, tier='plus' if lane == 'theme' else 'premium')
    snapshot['members'][0]['original'].update(memo=previous, memo_action='')
    snapshot['members'][2]['original'].update(memo='窓を開けた。', memo_action='')
    row = snapshot['members'][1]
    _as_answer(row, answer, question)
    row['deep_insight'].update(lane=lane, theme='人間関係' if lane == 'theme' else None)
    artifact, _, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert answer in graph['nodes'][1]['explanation'] and question not in str(graph)
    assert bool(graph['overview']['primary_structures']) is actual
    assert bool(graph['edges']) is actual
    if actual:
        assert '交通費が出たかどうか' in graph['overview']['primary_structures'][0]['description']
        assert graph['edges'][0]['explanation'] == previous + '\n' + answer


@pytest.mark.parametrize('after', [
    '実際には便を選んでいません。',
    '次は、先ほど選んだという説明を撤回したいです。',
    '次は、輪転機の翌朝便にしたいと姉が言いました。',
])
def test_reflection_relation_keeps_the_limit_of_a_qualified_choice(after):
    choice = '私は手伝いの時間を提出期限より優先して、活字の夕方便にしました。' + after
    snapshot = _snapshot(choice)
    _as_answer(snapshot['members'][-1], choice, '別の日はどの便を選びましたか？')
    artifact, _, _ = _artifact(choice, snapshot)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert len(graph['overview']['primary_structures']) == 2
    assert 'structure_relations' not in artifact.private_evidence()['graph']['meaning_review']


LACQUER_CASES = ('乾燥時間に余裕があったので、私は漆器の追加注文を引き受けた。',
                 '乾燥時間に余裕がなかったので、私は棚板の再塗装を断った。',
                 '搬入期限に間に合ったので、私は朝市の器渡しを引き受けた。',
                 '搬入期限に間に合わなかったので、私は木地の引き取りを断った。')
MORNING_DELIVERY = ('私は、乾燥時間と搬入期限を両立できると判断して、台車での午前搬入を選び、'
                    '実際に乾燥時間と搬入期限を両立できました。')
EVENING_DELIVERY = '私は乾燥時間も搬入期限も守れると考えて、川沿いの夕方便を選びました。実際にどちらも守れました。'
DELIVERY_APPRAISAL = '当時はこの選択に納得していましたが、今は帰りの積み下ろしが負担です。'


@pytest.mark.parametrize('later, admitted, cite_all', [
    (EVENING_DELIVERY, True, True),
    (EVENING_DELIVERY + DELIVERY_APPRAISAL, True, True),
    (EVENING_DELIVERY + '振り返った今の私には川沿いの夜道が気がかりです。', True, True),
    (EVENING_DELIVERY + DELIVERY_APPRAISAL, False, False),
    (EVENING_DELIVERY.replace('どちらも守れました', 'どちらも守れそうです') + DELIVERY_APPRAISAL, False, True),
    (EVENING_DELIVERY.replace('どちらも守れました', '搬入期限しか守れませんでした'), False, True),
    (EVENING_DELIVERY.replace('川沿いの夕方便を選びました', '妹が川沿いの夕方便を選びました'), False, True),
    (EVENING_DELIVERY + DELIVERY_APPRAISAL.replace('今は', '今は妹にとって'), False, True),
    (EVENING_DELIVERY + DELIVERY_APPRAISAL.replace('負担です', '負担になりそうです'), False, True),
])
def test_accumulating_coexistence_keeps_the_original_figures_and_only_cited_actual_results(later, admitted, cite_all):
    snapshot = source_snapshot(6)
    for index, (member, note) in enumerate(zip(snapshot['members'], (*LACQUER_CASES, MORNING_DELIVERY, later), strict=True)):
        member['original'].update(memo=note if index < 4 else '', memo_action='' if index < 4 else note)
    artifact, _, _ = _artifact(later, snapshot, authored_axes=False, recover_witnessed_structures=True,
                               separate_outcome=True, cite_outcome=cite_all)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert [axis['title'] for axis in graph['overview']['primary_structures']] == ['乾燥時間', '搬入期限']
    assert {(edge['from_ref'], edge['to_ref']) for edge in graph['edges']} == {('n1', 'n2'), ('n3', 'n4')}
    review = artifact.private_evidence()['graph']['meaning_review']['structure_relations']
    assert [view['description'] for view in review['views']] == ([later] if admitted else []) + [MORNING_DELIVERY]
    assert all((view['kind'], view['first_index'], view['second_index']) == ('COEXISTENCE', 0, 1)
               for view in review['views'])
    witness = review['witnesses'][0]
    if admitted:
        result = witness['confirmed_outcome']
        assert later[result['start']:result['end']] == result['quote'] == 'どちらも守れました'
    if admitted and later.count('。') == 3:
        appraisal = witness['recorded_appraisal']
        assert appraisal['record_ref'] == snapshot['members'][-1]['original']['id']
        assert later[appraisal['start']:appraisal['end']] == appraisal['quote'] == later.removeprefix(EVENING_DELIVERY)
    else:
        assert 'recorded_appraisal' not in witness


def test_explicit_settlement_without_independent_acceptance_and_refusal_is_not_enough():
    snapshot = _snapshot(PRIORITY)
    snapshot['members'][3]['original']['memo'] = '手伝いの時間が取れなかったので、私は会議への同席を引き受けた。'
    artifact, _, _ = _artifact(PRIORITY, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert graph['overview']['primary_structures'] == graph['edges'] == []
    assert 'structure_relations' not in artifact.private_evidence()['graph']['meaning_review']


def test_source_comparison_keeps_the_written_negative_and_retains_qualification_checks():
    exact = '印刷費の節約にならないので、私は冊子の増刷を断った。'
    confirmed = dict(field=1, text=exact)
    assert core._bound_choice(confirmed, exact, {1: (exact,)}) is None
    admitted = core._bound_choice(confirmed, exact, {1: (exact,)}, allow_written_negative=True)
    assert admitted[:2] == ('印刷費の節約にならない', '私は冊子の増刷を断った')
    for text in ('もし' + exact, exact + 'これは仮定です。'):
        qualified = dict(field=1, text=text)
        assert core._bound_choice(qualified, text, {1: (text,)}, allow_written_negative=True) is None
        assert core._bound_choice(qualified, exact, {1: (exact,)}, allow_written_negative=True) is None


def test_saved_premium_relation_is_not_reflected_in_lower_plans_or_legacy_renderers(monkeypatch):
    monkeypatch.setenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING', 'karen.v3')
    artifact, coverage, _ = _artifact(COEXISTENCE)
    rid = str(UUID(artifact.artifact_id[9:]))
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()
    relation, = private['graph']['meaning_review']['structure_relations']['views']
    row = dict(id=rid, report_type='latest', report_mode='standard', source_profile='cumulative.v1',
               title='わたしマップ', period_start='2025-01-01', period_end='2026-11-01', generated_at='2026-11-01',
               snapshot_month=None, captured_at=None, content_text=service._projection_text(graph),
               content_json=dict(watashiMap=graph, report_mode='standard', map_context=coverage))
    month = datetime.now(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    tier = 'premium'
    corrupt = None

    async def rpc(name, params):
        assert name == 'analysis_cumulative_read' and params['p_user_id'] == OWNER
        item = deepcopy(row)
        if params['p_history'] or params['p_month']:
            item.update(report_type='monthly', snapshot_month=month)
        if tier == 'premium' or corrupt == 'down-tier':
            item['content_json']['structure_relations'] = [dict(relation)]
            if corrupt == 'extra-private-field':
                item['content_json']['structure_relations'][0]['record_ref'] = 'private-source-ref'
        return dict(items=[item], subscription_tier=tier, matched=True,
                    history_limit={'free': 2, 'plus': 12, 'premium': None}[tier])

    monkeypatch.setattr(service, '_rpc', rpc)
    monkeypatch.setattr('analysis_observed_service.observed_enabled', lambda: True)

    def latest(capability='v1', monthly=False, renderer='semantic.v3'):
        payload = asyncio.run(service.ensure_map(OWNER, ensure=False, monthly=monthly, paid_only=True))
        return service.map_response_for_renderer(payload, renderer, capability)

    def detail(capability='v1', renderer='semantic.v3'):
        payload = asyncio.run(get_detail(user_id=OWNER, family='self_structure', report_id=rid, month=month))
        return service.map_response_for_renderer(payload, renderer, capability)['item']

    paid = latest()
    assert paid['report_id'] == latest(monthly=True)['report_id'] == detail()['id'] == rid
    assert paid['meta'] == latest(monthly=True)['meta'] == detail()['content_json']['watashiMap']
    assert paid['meta']['overview']['structure_relations'] == [relation]
    assert paid['content_text'].endswith(COEXISTENCE) and detail()['content_text'] == paid['content_text']
    assert paid['meta']['overview']['summary'] == paid['content_text']
    assert paid['meta']['overview']['summary'].count(COEXISTENCE) == 1
    assert 'structure_relations' not in detail()['content_json']
    assert 'structure_relations' not in latest(None)['meta']['overview']
    assert COEXISTENCE not in latest(None)['content_text'] and COEXISTENCE not in latest(renderer=None)['content_text']
    assert COEXISTENCE not in detail(None)['content_text']

    corrupt = 'extra-private-field'
    assert latest() == latest(None)
    corrupt = None
    tier = 'plus'
    assert latest()['report_id'] == rid
    assert 'structure_relations' not in json.dumps(latest(monthly=True))
    assert COEXISTENCE not in detail()['content_text']
    tier = 'free'
    assert not latest()['has_visible_content'] and not latest(monthly=True)['has_visible_content']
    with pytest.raises(HTTPException, match=service.WATASHI_MAP_PAID_PLAN_REQUIRED):
        detail()
    tier = 'plus'
    corrupt = 'down-tier'
    with pytest.raises(HTTPException, match='analysis_saved_artifact_invalid'):
        latest()

    corrupt = None
    tier = 'premium'
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    basic_premium = latest()
    assert basic_premium['report_id'] == rid
    assert 'structure_relations' not in json.dumps(basic_premium)
    assert basic_premium['meta']['overview']['primary_structures'] == paid['meta']['overview']['primary_structures']
    assert COEXISTENCE not in detail()['content_text']
    tier = 'plus'
    assert basic_premium['meta'] == latest()['meta']

    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    assert latest()['meta'] == basic_premium['meta']
    tier = 'premium'
    assert latest()['meta'] == latest(monthly=True)['meta'] == detail()['content_json']['watashiMap'] == paid['meta']
    assert latest()['content_text'] == detail()['content_text'] == paid['content_text']
    assert latest(None) == basic_premium
    assert basic_premium['meta']['overview']['summary'] == basic_premium['content_text']
    for renderer in ('semantic.v1', 'semantic.v2'):
        older = latest(None, renderer=renderer)
        assert older['content_text'] == latest(None, monthly=True, renderer=renderer)['content_text'] == paid['content_text']
        assert older['meta']['nodes'] == paid['meta']['nodes']
        assert older['meta']['overview'] == dict(title=paid['meta']['overview']['title'], summary=older['content_text'])
        assert detail(None, renderer)['content_json']['watashiMap'] == older['meta']
        tier = 'plus'
        assert COEXISTENCE not in latest(None, renderer=renderer)['content_text']
        tier = 'premium'
    monkeypatch.delenv('COCOLON_ANALYSIS_PRIMARY_STRUCTURE_READING')
    monkeypatch.delenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT')
    assert latest() == basic_premium
    assert COEXISTENCE not in latest(None, renderer='semantic.v1')['content_text']


@pytest.fixture
def saved_map_source(sql_source):
    db, rpc = sql_source
    for migration in (
        '20261107071033_analysis_semantic_map_wire.sql',
        '20261114032520_analysis_interpretation_correction_sources.sql',
        '20261114120000_analysis_if_route_artifacts.sql',
        '20261114123000_analysis_emlis_material_handoff.sql',
        '20261114132000_analysis_map_interpretation_corrections.sql',
        '20261114133000_analysis_map_correction_handoff.sql',
        '20261121132000_deep_insight_questions.sql',
        '20261121133000_analysis_deep_insight_answer_handoff.sql',
        '20261121134000_deep_insight_grounded_questions.sql',
        '20261122145000_deep_insight_effective_emlis_corrections.sql',
        '20261125184500_analysis_scoped_map_correction.sql',
        '20261125191500_analysis_plan_independent_map_identity.sql',
    ):
        sql_script(db, migration)
    other = str(UUID(int=2))
    for owner in (OWNER, other):
        assert 'code' not in db.query('insert into auth.users values ($1)', [owner])
        assert 'code' not in db.query("insert into public.profiles values ($1,'free')", [owner])
    originals = [item['original'] for item in _snapshot(COEXISTENCE)['members']]
    for source in originals:
        response_row = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [source['id'], OWNER, source['created_at'], source['memo'], source['memo_action'],
             source['category'], source['emotions'], json.dumps(source['emotion_details'])])
        assert 'code' not in response_row
    snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    return db, rpc, other, originals, snapshot


@pytest.mark.parametrize('answer,actual', [
    ('先月、実際に会場が遠かったので、私は朗読会の司会を断った。', True),
    ('先月、実際に私は、会場が遠かったので、朗読会の司会を断った。', True),
    ('先週は、会場が遠かったので、私は朗読会の司会を断った。', True),
    ('先月、私は朗読会の司会を断りました。会場が遠かったからです。', True),
    ('昨日私は朗読会の司会を断った。会場が遠かったからです。', True),
    ('昨日は、会場が遠かったので、私は朗読会の司会を断った。来月は引き受けたいです。', True),
    ('先週は、会場が遠かったので、妹は朗読会の司会を断った。', False),
    ('先週は、会場が遠かったので、私は朗読会の司会を断ろうと思った。', False),
    ('先月、私は朗読会の司会を断ったつもりです。会場が遠かったからです。', False),
    ('来月、私は朗読会の司会を断った。会場が遠かったからです。', False),
    ('実際には、会場が遠かったので、僕は、朗読会の司会を断った。', True),
    ('実際には、会場が遠かったので、自分は朗読会の司会を断った。', True),
    ('実際に私は、会場が遠かったので、後輩が朗読会の司会を断った。', False),
    ('実際に私は、来月は会場が遠いので、朗読会の司会を断った。', False),
    ('実際には会場が遠かったので、私は朗読会の司会を断った。次は参加したいです。', True),
    ('実体験ですが、会場が遠かったので、私は朗読会の司会を断った。', True),
    ('実際にあったことですが、会場が遠かったので、私は朗読会の司会を断った。', True),
    ('実際の経験を挙げると、私は、会場が遠かったので、朗読会の司会を断った。', True),
    ('実際の話ですが、会場が遠かったので、妹は朗読会の司会を断った。', False),
    ('実体験ですが、会場が遠かったので、私は朗読会の司会を断りたくなった。', False),
    ('実際にあったことですが、会場が遠かったので、私は朗読会の司会を断ればよかった。', False),
    ('実体験ですが、私は朗読会の司会を断りました。会場が遠かったからです。', True),
    ('実際には、私は朗読会の司会を断った。その理由は、会場が遠かったためです。', True),
    ('私の実体験では、わたしは朗読会の司会を断った。理由は会場が遠かったからです。', True),
    ('先週のことですが、私は朗読会の司会を断った。会場が遠かったからです。', True),
    ('先月の話だけど、会場が遠かったので、私は朗読会の司会を断った。', True),
    ('この前、私は朗読会の司会を断った。会場が遠かったからです。', True),
    ('先日の話ですが、妹は朗読会の司会を断った。会場が遠かったからです。', False),
    ('先日のことですが、私は朗読会の司会を断りたかった。会場が遠かったからです。', False),
    ('先週の話ですが、私は朗読会の司会を断った。妹の話では会場が遠かったからです。', False),
    ('来週の話ですが、私は朗読会の司会を断った。会場が遠かったからです。', False),
    ('このあいだ、私は朗読会の司会を断った。会場が遠かったからかもしれません。', False),
    ('実際には、妹は朗読会の司会を断った。会場が遠かったからです。', False),
    ('実際には、私は朗読会の司会を断りたかった。会場が遠かったからです。', False),
    ('実際には、私は朗読会の司会を断った。たぶん会場が遠かったからです。', False),
    ('実際には、私は朗読会の司会を断った。前の話を訂正します。', False),
    ('私は朗読会の司会を断った。会場が遠かったからです。', False),
    ('会場が遠かったので、私は朗読会の司会を断った。', False),
    ('実際には、会場が遠かったので、妹は朗読会の司会を断った。', False),
    ('実際には、会場が遠かったので、私は朗読会の司会を断りたいです。', False),
    ('実際には、会場が遠かったので、私は朗読会の司会を断った。前の話は訂正します。', False),
    ('実際には、会場が遠かったので、私は朗読会の司会を断った。実はこれは想像です。', False),
    ('実際には、会場が遠かったので、私は朗読会の司会を断った。次はこの説明を撤回したいです。', False),
])
def test_imagined_question_only_allows_an_explicit_self_report_of_a_past_choice(answer, actual):
    snapshot = source_snapshot(3, tier='plus')
    snapshot['members'][0]['original'].update(memo='会場が近かったので、私は朗読会の司会を引き受けた。', memo_action='')
    snapshot['members'][2]['original'].update(memo='窓を開けた。', memo_action='')
    _as_answer(snapshot['members'][1], answer, '司会を頼まれたとしたら、何を基準に決めますか？')
    artifact, _, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert bool(graph['overview']['primary_structures']) is actual
    assert bool(graph['edges']) is actual
    if actual:
        assert '会場が遠かったので、朗読会の司会を断りました。' in graph['overview']['primary_structures'][0]['description']
    assert graph['nodes'][1]['explanation'] == answer


@pytest.mark.parametrize('lane,question,actual', [
    ('theme', '町の行事に協力するとしたら、何を基準に役割を選びますか？',
     '実際には、日程に余裕がなかったので、私は朝市の受付を断った。'),
    ('records', '「朝市の受付を引き受けた」と書いていましたが、次も同じ状況だったらどうしますか？',
     '実際には、日程に余裕がなかったので、私は朝市の受付を断った。'),
    ('theme', '予定を全部はこなせないとしたら、どの予定を優先しますか？',
     '先月、実際に私は、日程に余裕がなかったので、朝市の受付を断った。'),
    ('records', '「朝市の受付を引き受けた」と書いていましたが、もし別の日を選んだら、どうしますか？',
     '実際に私は、日程に余裕がなかったので、朝市の受付を断った。'),
])
def test_actual_experience_inside_a_hypothetical_answer_keeps_the_wish_and_original_evidence(
        saved_map_source, monkeypatch, lane, question, actual):
    db, rpc, _, originals, _ = saved_map_source
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    tier, theme = ('plus', '人間関係') if lane == 'theme' else ('premium', None)
    first = '日程に余裕があったので、私は朝市の受付を引き受けた。'
    wish = '次は引き受けたいです。'
    answer = actual + wish if lane == 'theme' else wish + actual
    assert 'code' not in db.query('delete from public.emotions where user_id=$1 and id not in ($2,$3)',
                                  [OWNER, originals[0]['id'], originals[1]['id']])
    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', [first, originals[0]['id']])
    assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    qid = str(UUID(int=873))
    issued = db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
        values ($1,$2,$3,$4,$5,(now() at time zone 'Asia/Tokyo')::date,now(),'example-question','example-text')''',
        [qid, OWNER, lane, theme, question])
    assert 'code' not in issued, issued

    async def save_and_read():
        saved = await rpc('deep_insight_answer', dict(p_user_id=OWNER, p_question_id=qid, p_answer_text=answer))
        assert saved['question']['answer_text'] == answer
        snapshot = await rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER))
        artifact, coverage, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True)
        graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
        axis, = graph['overview']['primary_structures']
        edge, = graph['edges']
        assert '日程に余裕がなかったので、朝市の受付を断りました。' in axis['description']
        assert edge['label'] == '日程に余裕があった → 私は朝市の受付を引き受けた／日程に余裕がなかった → 私は朝市の受付を断った'
        assert wish not in axis['description'] and question not in str(graph)
        private = artifact.private_evidence()
        recorded, = [row for row in private['graph']['nodes'] if row['record_refs'] == [qid]]
        assert recorded['explanation'] == answer
        proof, = recorded['evidence_refs']
        assert proof['literal_sha256'] == hashlib.sha256(answer.encode()).hexdigest()
        private.update(coverage=coverage, source_record_refs=[row['original']['id'] for row in snapshot['members']])
        text = artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text']
        rid = await rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
            p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph, p_text=text,
            p_start=snapshot['period_start'], p_end=snapshot['period_end']))
        current, = (await service.read_maps(OWNER, limit=1))['items']
        detail, = (await service.read_maps(OWNER, report_id=rid, limit=1))['items']
        assert current['id'] == detail['id'] == rid
        assert current['content_json']['watashiMap'] == detail['content_json']['watashiMap'] == graph
        assert current['content_text'] == detail['content_text'] == text

    asyncio.run(save_and_read())


@pytest.mark.parametrize('ending,cited,expected', [
    ('次は引き受けたいです。', 2, True),
    ('次回は引き受けたくないです。', 2, True),
    ('次は引き受けたいです。', 1, False),
    ('次は引き受けたいです。', 3, False),
    ('実は想像の話です。', 2, False),
    ('前の話を訂正します。', 2, False),
    ('次は前の説明を撤回したいです。', 2, False),
    ('今度は引き受けました。', 2, False),
])
def test_experience_before_a_wish_requires_both_complete_sentences_and_an_unqualified_answer(
        ending, cited, expected):
    snapshot = source_snapshot(3, tier='plus')
    snapshot['members'][0]['original'].update(memo='会場が近かったので、私は朗読会の司会を引き受けた。', memo_action='')
    snapshot['members'][2]['original'].update(memo='窓を開けた。', memo_action='')
    action, reason = '実際には、私は朗読会の司会を断った。', '会場が遠かったからです。'
    answer = action + reason + ending
    passage = {1: action, 2: action + reason, 3: reason + ending}[cited]
    _as_answer(snapshot['members'][1], answer, '司会を頼まれたとしたら、何を基準に決めますか？')
    artifact, _, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True,
                               cited_passages={answer: passage})
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert bool(graph['overview']['primary_structures']) is expected
    assert bool(graph['edges']) is expected
    if expected:
        assert ending not in str(graph)
        assert '会場が遠かったので、朗読会の司会を断りました。' in graph['overview']['primary_structures'][0]['description']


@pytest.mark.parametrize('question,prefix,selected,expected', [
    ('当番を引き受けるかどうか、何を重視しますか？', '', 'whole', True),
    ('当番を引き受けるかどうか、何を重視しますか？', '', 'event', True),
    ('当番を引き受けるかどうか、何を重視しますか？', '', 'wish', False),
    ('「朗読会の司会を断った」と書いていましたが、断る決め手になったのは何でしたか？', '', 'event', True),
    ('もし同じ役割を頼まれたら、何を重視しますか？', '', 'event', False),
    ('もし同じ役割を頼まれたら、何を重視しますか？', '先月、', 'event', True),
    ('架空の場面でどんな役割を選びましたか？', '先月、', 'event', False),
])
def test_a_future_wish_does_not_hide_or_replace_a_past_choice(question, prefix, selected, expected):
    snapshot = source_snapshot(3, tier='premium')
    snapshot['members'][0]['original'].update(memo='会場が近かったので、私は朗読会の司会を引き受けた。', memo_action='')
    snapshot['members'][2]['original'].update(memo='窓を開けた。', memo_action='')
    event, wish = prefix + '会場が遠かったので、私は朗読会の司会を断った。', '来月は司会を引き受けたいです。'
    answer = event + wish
    member = snapshot['members'][1]
    _as_answer(member, answer, question)
    if question.startswith('「'):
        member['deep_insight'].update(lane='records', theme=None)
    passage = {'whole': answer, 'event': event, 'wish': wish}[selected]
    artifact, _, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True,
                               cited_passages={answer: passage})
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert bool(graph['overview']['primary_structures']) is expected
    assert bool(graph['edges']) is expected
    if expected:
        assert wish not in graph['overview']['primary_structures'][0]['description']
        assert '会場が遠かった → 私は朗読会の司会を断った' in graph['edges'][0]['label']
        assert wish not in graph['edges'][0]['label']


@pytest.mark.parametrize('theme,scene,prior,theme_body,quote,record_body,first,second,factor,label', [
    ('仕事・学び', 'shift', '引き受けるとしたら、何時間くらいまでなら無理がないですか？',
     '何時間くらいまで無理なく働けそうですか？', '夜間の当番を断ってよかった', 'どんな点で、よかったと感じましたか？',
     '実体験ですが、勤務が三時間以内だったので、私は夜間の当番を引き受けた。次は日中の当番を引き受けたいです。',
     '実際にあったことですが、勤務が三時間以内ではなかったので、私は夜間の当番を断った。',
     '勤務が三時間以内だったかどうか',
     '勤務が三時間以内だった → 私は夜間の当番を引き受けた／勤務が三時間以内ではなかった → 私は夜間の当番を断った'),
    ('日々の過ごし方', 'shopping', '買うとしたら、予算をいくらまで超えてもいいと思いますか？',
     'もともとの予算にいくらまでなら上乗せできそうですか？', '木の本棚を買わなかった',
     'そのとき、どんな事情で買わなかったのですか？',
     '実際には、私は木の本棚を買った。予算に余裕があったからです。',
     '実体験ですが、私は木の本棚を買わなかった。その理由は、予算に余裕がなかったからです。',
     '予算に余裕があったかどうか',
     '予算に余裕があった → 私は木の本棚を買った／予算に余裕がなかった → 私は木の本棚を買わなかった'),
    ('日々の過ごし方', 'shopping', '買うとしたら、予算をいくらまで超えてもいいと思いますか？',
     'もともとの予算にいくらまでなら上乗せできそうですか？', '木の本棚を買わなかった',
     'そのとき、どんな事情で買わなかったのですか？',
     '実際には、私は木の本棚を買った。予算に余裕があったからです。次は小さな棚を買いたいです。',
     '実体験ですが、私は木の本棚を買わなかった。その理由は、予算に余裕がなかったからです。次は木の本棚を買いたいです。',
     '予算に余裕があったかどうか',
     '予算に余裕があった → 私は木の本棚を買った／予算に余裕がなかった → 私は木の本棚を買わなかった'),
    ('人間関係', 'favors', '頼まれたことのうち、どこまでなら自分で引き受けられますか？',
     '人から頼み事を受けたとき、どこまでなら自分で無理なく引き受けられそうですか？', '町内会の受付をその場で引き受けた',
     'その場で引き受けたとき、何が決め手になりましたか？',
     '私は町内会の受付を断った。時間に余裕がなかったからです。次は受付を引き受けたいです。',
     '時間に余裕があったので、私は町内会の受付を引き受けた。来月も引き受けたいです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は町内会の受付を引き受けた／時間に余裕がなかった → 私は町内会の受付を断った'),
    ('仕事・学び', 'shift', '引き受けるとしたら、何時間くらいまでなら無理がないですか？',
     '何時間くらいまで無理なく働けそうですか？', '土曜の当番をすぐに断った',
     'すぐに断ったとき、何が決め手になりましたか？',
     '先月、私は土曜の当番を引き受けた。勤務が半日だったからです。',
     '先週は、勤務が半日ではなかったので、私は土曜の当番を断った。',
     '勤務が半日だったかどうか',
     '勤務が半日だった → 私は土曜の当番を引き受けた／勤務が半日ではなかった → 私は土曜の当番を断った'),
    ('人間関係', 'favors', '頼まれたことのうち、どこまでなら自分で引き受けられますか？',
     '人から頼み事を受けたとき、どこまでなら自分で無理なく引き受けられそうですか？', '陶芸教室の受付を引き受けられなかった',
     'そのとき、どんな事情で引き受けられなかったのですか？',
     '先週のことですが、時間に余裕があったので、私は陶芸教室の受付を引き受けた。',
     'この前、私は陶芸教室の受付を断った。時間に余裕がなかったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は陶芸教室の受付を引き受けた／時間に余裕がなかった → 私は陶芸教室の受付を断った'),
    ('自分の価値観', 'fairness', '事情に合わせるとしたら、どこまで対応を変えても公平だと思いますか？',
     '一人ひとりへの対応に、どこまで違いがあっても公平だと思いますか？', '家事当番の交代を引き受けたいと思っていた',
     'そうしたいと思ったきっかけは何でしたか？',
     'この前、私は家事当番の交代を断った。時間に余裕がなかったからです。',
     '先月、時間に余裕があったので、私は家事当番の交代を引き受けた。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は家事当番の交代を引き受けた／時間に余裕がなかった → 私は家事当番の交代を断った'),
    ('日々の過ごし方', 'move', 'ほかの用事に無理が出ないように、一回に何分くらいまで体を動かしますか？',
     'ほかの用事に響かない範囲で、一回に何分くらいまで時間を取れそうですか？', '水泳教室には参加したくありませんでした',
     'そう感じたのは、どんな理由からですか？',
     '先月、時間に余裕があったので、私は水泳教室に参加した。',
     'この前、私は水泳教室に参加しなかった。時間に余裕がなかったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は水泳教室に参加した／時間に余裕がなかった → 私は水泳教室に参加しなかった'),
    ('これからのこと', 'community', 'ひと月に何回くらいまでなら、無理なく参加できそうですか？',
     '月に何回くらいまでなら、無理なく参加できそうですか？', '読書会に申し込んだ',
     '申し込んだのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は読書会に申し込まなかった。',
     '私は読書会に申し込んだ。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は読書会に申し込んだ／時間に余裕がなかった → 私は読書会に申し込まなかった'),
    ('これからのこと', 'community', 'ひと月に何回くらいまでなら、無理なく参加できそうですか？',
     '月に何回くらいまでなら、無理なく参加できそうですか？', '発表会に応募できなかった',
     'そのとき、どんな事情で応募できなかったのですか？',
     '先月、時間に余裕があったので、私は発表会に応募した。',
     'この前、私は発表会に応募しなかった。時間に余裕がなかったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は発表会に応募した／時間に余裕がなかった → 私は発表会に応募しなかった'),
    ('日々の過ごし方', 'move', 'ほかの用事に無理が出ないように、一回に何分くらいまで体を動かしますか？',
     'ほかの用事に響かない範囲で、一回に何分くらいまで時間を取れそうですか？', '水泳教室を予約した',
     '予約したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は水泳教室を予約しなかった。',
     '私は水泳教室を予約した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は水泳教室を予約した／時間に余裕がなかった → 私は水泳教室を予約しなかった'),
    ('これからのこと', 'learning_goal', '学ぶ項目はいくつまでなら一度に取りかかれますか？',
     '一度に学び始める内容は、いくつまでなら無理がなさそうですか？', '写真講座を受講した',
     '受講したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は写真講座を受講しなかった。',
     '私は写真講座を受講した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は写真講座を受講した／時間に余裕がなかった → 私は写真講座を受講しなかった'),
    ('これからのこと', 'learning_goal', '学ぶ項目はいくつまでなら一度に取りかかれますか？',
     '一度に学び始める内容は、いくつまでなら無理がなさそうですか？', '資格試験を受験した',
     '受験したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は資格試験を受験しなかった。',
     '私は資格試験を受験した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は資格試験を受験した／時間に余裕がなかった → 私は資格試験を受験しなかった'),
    ('これからのこと', 'learning_goal', '学ぶ項目はいくつまでなら一度に取りかかれますか？',
     '一度に学び始める内容は、いくつまでなら無理がなさそうですか？', '休みを申請した',
     '申請したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は休みを申請しなかった。',
     '私は休みを申請した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は休みを申請した／時間に余裕がなかった → 私は休みを申請しなかった'),
    ('仕事・学び', 'deadlines', '一つの作業をどこで区切って次に移るか、何を目安に決めますか？',
     '一つの作業をいったん区切って次に移る目安は何ですか？', '報告書を提出した',
     '提出したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は報告書を提出しなかった。',
     '私は報告書を提出した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は報告書を提出した／時間に余裕がなかった → 私は報告書を提出しなかった'),
    ('仕事・学び', 'critique', 'まだ仕上がっていない部分は、どこまで見せられそうですか？',
     'まだ仕上がっていない部分は、どこまで見せられそうですか？', '会議資料を共有した',
     '共有したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は会議資料を共有しなかった。',
     '私は会議資料を共有した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は会議資料を共有した／時間に余裕がなかった → 私は会議資料を共有しなかった'),
    ('日々の過ごし方', 'messages', 'くつろぐ時間のうち、返信にどれくらいまで時間を使えそうですか？',
     '返信に使える時間は、長くて何分くらいですか？', '友人に返信した',
     '返信したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は友人に返信しなかった。',
     '私は友人に返信した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は友人に返信した／時間に余裕がなかった → 私は友人に返信しなかった'),
    ('人間関係', 'reconnect', '返事が来ず、もう一度連絡するとしたら、最初の連絡からどれくらい待ちますか？',
     '返事がなく、もう一度連絡するなら、最初の連絡からどれくらい待ちますか？', '同僚に連絡した',
     '連絡したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は同僚に連絡しなかった。',
     '私は同僚に連絡した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は同僚に連絡した／時間に余裕がなかった → 私は同僚に連絡しなかった'),
    ('人間関係', 'asking_help', 'どんなことを手がかりに決めますか？',
     '誰かに頼ろうと思う決め手は何ですか？', '上司に相談した',
     '相談したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は上司に相談しなかった。',
     '私は上司に相談した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は上司に相談した／時間に余裕がなかった → 私は上司に相談しなかった'),
    ('仕事・学び', 'question', '分からない箇所に気づいたら、その場でまず何をしますか？',
     '疑問を解くために、その場でまず何をしますか？', '先生に質問した',
     '質問したのは、どんな理由からですか？',
     '先月、時間に余裕がなかったので、私は先生に質問しなかった。',
     '私は先生に質問した。時間に余裕があったからです。',
     '時間に余裕があったかどうか',
     '時間に余裕があった → 私は先生に質問した／時間に余裕がなかった → 私は先生に質問しなかった'),
], ids=['shift', 'shopping', 'shopping_with_wish', 'without_intro', 'past_dates', 'past_introductions',
        'wanted_swap', 'class_participation', 'book_group_registration', 'concert_application',
        'class_booking', 'course_taken', 'exam_taken', 'leave_request', 'report_submission', 'document_sharing',
        'recipient_reply', 'recipient_contact', 'recipient_consult', 'recipient_question'])
def test_two_generated_questions_supply_the_two_choices_in_one_saved_map(
        saved_map_source, monkeypatch, theme, scene, prior, theme_body, quote, record_body, first, second, factor, label):
    from test_deep_insight_question_generation import ask, run, select_theme_angle, theme_run

    db, rpc, _, originals, _ = saved_map_source
    for migration in ('20261121185000_deep_insight_theme_cooldown.sql',
                      '20261121190000_deep_insight_theme_candidate_context.sql',
                      '20261125205000_analysis_premium_structure_relations.sql'):
        sql_script(db, migration)
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    assert 'code' not in db.query('delete from public.emotions where user_id=$1 and id not in ($2,$3)',
                                  [OWNER, originals[0]['id'], originals[1]['id']])
    for row, memo in zip(originals[:2], ('窓を開けた。', quote + '。')):
        assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', [memo, row['id']])
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])

    def call(name, **payload):
        return asyncio.run(rpc(name, dict(p_user_id=OWNER, **payload)))

    day = call('deep_insight_state')['day']
    answers = {}
    for lane, answer in [('theme', first), ('records', second)]:
        if lane == 'theme':
            context = call('deep_insight_theme_candidate_context', p_theme=theme)
            angle = {'asking_help': 'priority', 'question': 'first_action'}.get(scene, 'boundary')
            result, _ = theme_run(theme, prior, questions=context['material']['questions'],
                                  choose_theme=select_theme_angle(scene, angle))
            assert theme_body in result.candidate.text
        else:
            context = call('deep_insight_candidate_context')
            result, _ = run(context['material'], ask(quote=quote), 'そうしたのはなぜですか？')
            assert record_body in result.candidate.text
        candidate = result.candidate
        issued = call('deep_insight_issue_grounded', p_day=day, p_lane=lane,
                      p_theme=theme if lane == 'theme' else None, p_question_text=candidate.text,
                      p_question_key=candidate.question_key, p_text_key=candidate.text_key,
                      p_material_guard=context['guard'], p_grounding_receipt=candidate.receipt)
        assert issued['status'] == 'issued'
        qid = issued['question']['id']
        saved = call('deep_insight_answer', p_question_id=qid, p_answer_text=answer)
        assert saved['question']['answer_text'] == answer
        answers[qid] = candidate.text, answer

    snapshot = call('analysis_cumulative_source_snapshot')
    passages = {answer: answer.partition('次は')[0].partition('来月も')[0] for _, answer in answers.values()
                if answer.count('。') == 3 or '来月も' in answer}
    artifact, coverage, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True,
                                      cited_passages=passages)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = graph['overview']['primary_structures']
    edge, = graph['edges']
    assert factor in axis['description']
    assert edge['label'] == label
    assert '次は' not in axis['description']
    private = artifact.private_evidence()
    for qid, (question, answer) in answers.items():
        node, = [row for row in private['graph']['nodes'] if row['record_refs'] == [qid]]
        evidence = passages.get(answer, answer)
        assert node['explanation'] == evidence and question not in str(graph)
        assert node['evidence_refs'][0]['literal_sha256'] == hashlib.sha256(evidence.encode()).hexdigest()
    private.update(coverage=coverage, source_record_refs=[row['original']['id'] for row in snapshot['members']])
    text = artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    actions = {
        '読書会に申し込んだ': '読書会に申し込む', '発表会に応募できなかった': '発表会に応募する',
        '報告書を提出した': '報告書を提出する', '会議資料を共有した': '会議資料を共有する',
        '友人に返信した': '友人に返信する', '同僚に連絡した': '同僚に連絡する',
        '上司に相談した': '上司に相談する', '先生に質問した': '先生に質問する',
        '資格試験を受験した': '資格試験を受験する', '休みを申請した': '休みを申請する',
        '水泳教室を予約した': '水泳教室を予約する', '写真講座を受講した': '写真講座を受講する',
    }
    if event := actions.get(quote):
        assert event in text and event in axis['title']
        assert '参加した' not in text + str(graph) and '参加しなかった' not in text + str(graph)
    rid = call('analysis_cumulative_commit', p_guard=snapshot['guard'], p_artifact_id=artifact.artifact_id,
               p_private_evidence=private, p_projection=graph, p_text=text,
               p_start=snapshot['period_start'], p_end=snapshot['period_end'])
    current, = asyncio.run(service.read_maps(OWNER, limit=1))['items']
    assert current['id'] == rid and current['content_json']['watashiMap'] == graph and current['content_text'] == text
    reread = call('analysis_cumulative_source_snapshot')
    for member in reread['members']:
        original = member['original']
        if original['id'] in answers:
            assert original['memo'] == answers[original['id']][1]
    if passages:
        assert '次は' not in str(graph) and '次は' not in text
        assert '来月も' not in str(graph) and '来月も' not in text


@pytest.mark.parametrize('other', [
    '私は水泳教室に参加しなかった。',  # Attendance is not registration.
    '私は水泳教室に応募しなかった。',  # The writer used another verb.
    '私は水泳教室に申し込めなかった。',
    '私は水泳教室に申し込まないつもりだった。',
    '妹は水泳教室に申し込まなかった。',
    '私は書道教室に申し込まなかった。',
])
def test_registration_and_participation_are_not_the_same_choice(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は水泳教室に申し込んだ。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '新しい集まりに参加するとしたら、何を大切にしますか？')
    record = snapshot['members'][1]
    _as_answer(record, second, '「水泳教室に申し込まなかった」と書いていましたが、そのとき、どんな事情で申し込まなかったのですか？')
    record['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('other', [
    '私は写真講座を受講しなかった。',
    '私は写真講座に申し込まなかった。',
    '私は写真講座を予約できなかった。',
    '私は写真講座を予約しないつもりだった。',
    '姉は写真講座を予約しなかった。',
    '私は書道講座を予約しなかった。',
])
def test_booking_does_not_prove_attendance_or_the_reverse(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は写真講座を予約した。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '新しいことを学ぶとき、何を大切にしますか？')
    row = snapshot['members'][1]
    _as_answer(row, second, '「写真講座を予約した」と書いていましたが、予約したのは、どんな理由からですか？')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('other', [
    '私は資格試験を受験できなかった。', '私は資格試験に申し込まなかった。',
    '私は資格試験に合格しなかった。', '私は資格試験を受験しないつもりだった。',
    '妹は資格試験を受験しなかった。', '私は入学試験を受験しなかった。',
])
def test_exam_outcome_or_intent_does_not_prove_the_choice_to_take_it(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は資格試験を受験した。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '新しいことを学ぶとき、何を大切にしますか？')
    row = snapshot['members'][1]
    _as_answer(row, second, '「資格試験を受験した」と書いていましたが、受験したのは、どんな理由からですか？')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('other', [
    '私は報告書を提出できなかった。', '私は報告書を共有しなかった。',
    '私は報告書を送らなかった。', '私は報告書を提出しないつもりだった。',
    '同僚は報告書を提出しなかった。', '私は企画書を提出しなかった。',
])
def test_document_choice_needs_the_same_action_and_object(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は報告書を提出した。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '仕事を進めるとき、何を大切にしますか？')
    row = snapshot['members'][1]
    _as_answer(row, second, '「報告書を提出した」と書いていましたが、提出したのは、どんな理由からですか？')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('other', [
    '私は友人に返信できなかった。', '私は友人に連絡しなかった。',
    '私は友人に返信しようと思っていた。', '私は友人に返信しないつもりだった。',
    '友人が私に返信しなかった。', '私は同僚に返信しなかった。',
])
def test_recipient_contrast_requires_actual_reply(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は友人に返信した。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '返事をするとき、何を大切にしますか？')
    row = snapshot['members'][1]
    _as_answer(row, second, '「友人に返信した」と書いていましたが、返信したのは、どんな理由からですか？')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('other', [
    '私は上司に相談できなかった。', '私は上司に質問しなかった。', '私は上司に報告しなかった。',
    '私は上司に相談しようと思っていた。', '私は上司に相談しないつもりだった。',
    '上司が私に相談しなかった。', '私は同僚に相談しなかった。', '私は上司から相談を受けなかった。',
])
def test_consultation_requires_the_same_action_and_recipient(other):
    snapshot = source_snapshot(4, tier='premium')
    first = '先月、時間に余裕があったので、私は上司に相談した。'
    second = f'この前、{other}時間に余裕がなかったからです。'
    _as_answer(snapshot['members'][0], first, '誰かに頼ろうと思う決め手は何ですか？')
    row = snapshot['members'][1]
    _as_answer(row, second, '「上司に相談した」と書いていましたが、相談したのは、どんな理由からですか？')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert not graph['overview']['primary_structures'] and not graph['edges']


@pytest.mark.parametrize('target,verb,question', [
    ('上司', '相談', '相談したのは、どんな理由からですか？'),
    ('先生', '質問', '質問したのは、どんな理由からですか？'),
    ('友人', '返事', '返事をしたのは、どんな理由からですか？'),
    ('先輩', '報告', '報告したのは、どんな理由からですか？'),
    ('友人', '返信', '返信したのは、どんな理由からですか？'),
])
def test_recipient_choice_retains_written_particles_in_the_figure(target, verb, question):
    snapshot = source_snapshot(4, tier='premium')
    first = f'先月、時間に余裕がなかったので、私は{target}に{verb}をしなかった。'
    second = f'私は{target}に{verb}した。時間に余裕があったからです。'
    _as_answer(snapshot['members'][0], first, '人と連絡を取るとき、何を大切にしますか？')
    row = snapshot['members'][1]
    _as_answer(row, second, f'「{target}に{verb}をした」と書いていましたが、{question}')
    row['deep_insight'].update(lane='records', theme=None)
    snapshot['members'][2]['original'].update(memo='帰宅して窓を閉めた。', memo_action='')
    snapshot['members'][3]['original'].update(memo='窓辺の花に水をやった。', memo_action='')
    artifact, _, _ = _artifact(second, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = graph['overview']['primary_structures']
    edge, = graph['edges']
    assert f'{target}に{verb}する' in axis['title']
    assert edge['label'] == (f'時間に余裕があった → 私は{target}に{verb}した／'
                             f'時間に余裕がなかった → 私は{target}に{verb}をしなかった')


def test_rollout_keeps_valid_text_without_a_figure_and_does_not_replace_it_with_raw_records(saved_map_source, monkeypatch):
    import analysis_model_source as sources
    from unittest.mock import AsyncMock

    db, _, _, _, snapshot = saved_map_source
    first, coverage, _ = _artifact(COEXISTENCE, snapshot)
    # A previously stored analysis can have valid text and no saved figure.
    first = replace(first, graph=replace(first.graph, edges_json='[]'))
    second, _, _ = _artifact(COEXISTENCE, snapshot, authored_axes=False)
    proposed = first.safe_projection(authenticated_owner_scope=OWNER)
    assert service.map_projection_for_plan(proposed, 'free')[0]['nodes'] == []
    assert proposed['overview']['primary_structures']

    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    acquired = AsyncMock(side_effect=((first, coverage), (second, coverage)))
    monkeypatch.setattr(service, '_semantic_history_map', acquired)
    notify = AsyncMock()
    monkeypatch.setattr(service, '_queue_map_update_notification', notify)
    source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/v1/chat/completions',
        model=sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    initial = asyncio.run(service.ensure_map(OWNER, force=True, model_source=source))
    reread = asyncio.run(service.ensure_map(OWNER, force=True, model_source=source))
    assert initial['refreshed'] and not reread['refreshed']
    assert initial['report_id'] == reread['report_id']
    assert initial['meta'] == reread['meta']
    assert initial['meta']['nodes'] == []
    assert initial['meta']['overview']['primary_structures']
    assert reread['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert reread['refresh_status'] == 'failed'
    assert service.map_response_for_renderer(reread, 'semantic.v1')['map_plan_scoped']
    assert all(axis['criterion'] in reread['content_text'] for axis in proposed['overview']['primary_structures'])
    assert db.query('select count(*)::integer as total from public.analysis_observed_artifacts')['rows'] == [{'total': 1}]
    assert db.query('select count(*)::integer as total from public.analysis_cumulative_months')['rows'] == [{'total': 1}]
    assert acquired.await_count == 2
    notify.assert_awaited_once()


@pytest.mark.parametrize('legacy', [False, True, 'copied-self-report'])
def test_saved_map_eligibility_is_shared_by_history_detail_if_deep_insight_and_push(saved_map_source, monkeypatch, legacy, consent):
    consent(OWNER)
    import httpx
    from unittest.mock import AsyncMock
    import analysis_model_source as sources
    import astor_worker as worker

    db, rpc, other, originals, snapshot = saved_map_source
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot, authored_axes=False)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    graph['overview'].pop('primary_structures')
    graph['overview']['summary'] = ('二つの場面で、続けられる条件を見比べています。' if legacy is True else
                                    '1月4日の記録：棚の寸法を測った。\n2月5日の記録：部品を探した。\n箱にしまった。')
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[row['id'] for row in originals])
    if legacy is True:
        private['graph']['meaning_review']['node_local_plan']['plan']['overview'].pop('primary_structures')
    elif legacy == 'copied-self-report':
        criterion = '「地図を先に開く時間を大切にしたい」と記しています。'
        graph['overview']['primary_structures'] = [dict(scope='self_report', title='地図を開くとき',
            criterion=criterion, description=criterion + '11月8日に残した自己理解です。', node_refs=['n1'])]
        private['graph']['meaning_review']['original_explicit_self_report_roots'] = [['n1.u1.e1']]
    candidate = dict(p_user_id=OWNER, p_guard=snapshot['guard'], p_artifact_id=artifact.artifact_id,
                     p_private_evidence=private, p_projection=graph, p_text=service._projection_text(graph),
                     p_start=snapshot['period_start'], p_end=snapshot['period_end'])
    rid = asyncio.run(rpc('analysis_cumulative_commit', candidate))
    month = db.query('select snapshot_month::text as month from public.analysis_cumulative_months')['rows'][0]['month']
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    sql_script(db, '20261127080000_analysis_withhold_unaccepted_map.sql')
    sql_script(db, '20261128053557_analysis_cumulative_retained_read.sql')
    sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
    for function in (
        'analysis_cumulative_has_accepted_reading(jsonb,jsonb)',
        'analysis_cumulative_current_id(uuid,text)',
        'analysis_cumulative_commit(uuid,text,text,jsonb,jsonb,text,timestamptz,timestamptz,uuid,boolean)',
        'analysis_cumulative_read(uuid,uuid,boolean,integer,integer,date,boolean)',
        'analysis_cumulative_retained_read(uuid,boolean,boolean)',
        'analysis_if_base_context(uuid,text)',
    ):
        acl = db.query("select has_function_privilege('anon',$1,'execute') anon, "
            "has_function_privilege('authenticated',$1,'execute') authenticated, "
            "has_function_privilege('service_role',$1,'execute') service_role", ['public.' + function])
        assert acl['rows'] == [dict(anon=False, authenticated=False, service_role=True)]

    async def get(path, *, params, **_kwargs):
        if path == '/rest/v1/analysis_observed_artifacts':
            from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
            assert params['user_id'] == 'eq.' + OWNER
            saved = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
                             'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                             [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
            return httpx.Response(200, json=saved['rows'])
        assert path == '/rest/v1/astor_jobs'
        return httpx.Response(200, json=[dict(status='done', job_type='myprofile_latest_refresh_v1')])

    monkeypatch.setattr('supabase_client.sb_get', get)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    latest = asyncio.run(service.ensure_map(OWNER, ensure=False))
    monthly = asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False))
    status = asyncio.run(service.map_status(OWNER))
    material = asyncio.run(rpc('deep_insight_material', dict(p_user_id=OWNER)))
    assert not asyncio.run(service.read_maps(other, report_id=rid))['items']
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
    if legacy is True:
        assert latest['report_id'] == monthly['report_id'] == rid
        assert status['has_visible_content']
        assert material['map']['id'] == rid
        plan = asyncio.run(rpc('analysis_if_base_context', dict(p_user_id=OWNER, p_base_ref=artifact.reference)))
        assert plan['base_projection'] == graph
        assert [row['id'] for row in asyncio.run(service.map_history(OWNER))['items']] == [rid]
        return

    assert not latest['has_visible_content'] and latest['report_id'] is None and latest['meta'] is None
    assert latest['reason'] == monthly['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert status['refresh_status'] == latest['refresh_status'] == 'failed'
    assert not status['has_visible_content'] and material['map'] is None
    assert not asyncio.run(service.read_maps(OWNER, report_id=rid))['items']
    assert not asyncio.run(service.map_history(OWNER))['items']
    assert asyncio.run(service.read_maps(OWNER, limit=1, metadata_only=True))['withheld'] is True
    with pytest.raises(HTTPException, match='analysis_report_unavailable'):
        asyncio.run(get_detail(user_id=OWNER, family='self_structure', report_id=rid, month=month))
    with pytest.raises(HTTPException, match='analysis_report_unavailable'):
        asyncio.run(service.map_evidence(OWNER, rid, 'n1', month=month))
    with pytest.raises(HTTPException, match='P0002'):
        asyncio.run(rpc('analysis_if_base_context', dict(p_user_id=OWNER, p_base_ref=artifact.reference)))
    with pytest.raises(HTTPException, match='22023'):
        asyncio.run(rpc('analysis_cumulative_commit', dict(candidate, p_force=True)))

    tokens, sender, enqueue = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, '_fetch_push_tokens_for_users', tokens)
    monkeypatch.setattr(worker, '_send_fcm_push', sender)
    stale = asyncio.run(worker._handle_send_fcm_push_v1(user_id=OWNER,
        payload=dict(recipient_mode='user_ids', recipient_user_ids=[OWNER], actor_user_id=OWNER,
            title='Emlis', body='わたしマップが更新されました', event_type='watashi_map_updated',
            data=dict(type='watashi_map_updated', target='watashi_map', user_id=OWNER,
                      report_id=rid, version_key=artifact.reference))))
    assert stale['status'] == 'skipped_stale_map_notification'
    tokens.assert_not_awaited()
    sender.assert_not_awaited()
    monkeypatch.setattr('astor_job_queue.enqueue_job', enqueue)
    assert asyncio.run(service.request_map_refresh(OWNER)) == 'failed'
    enqueue.assert_not_awaited()

    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    accepted, good_coverage, _ = _artifact(COEXISTENCE, snapshot)
    next_accepted, _, _ = _artifact(COEXISTENCE, snapshot)
    read_provider = AsyncMock(side_effect=[(artifact, coverage), (accepted, good_coverage), (next_accepted, good_coverage)])
    monkeypatch.setattr(service, '_semantic_history_map', read_provider)
    notify = AsyncMock()
    monkeypatch.setattr(service, '_queue_map_update_notification', notify)
    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/v1/chat/completions',
        model=sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    with monkeypatch.context() as read_only:
        tracked_rpc = AsyncMock(wraps=rpc)
        read_only.setattr(service, '_rpc', tracked_rpc)
        history_visit = asyncio.run(service.ensure_map(OWNER, monthly=True, model_source=model))
        assert history_visit['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
        assert [call.args[0] for call in tracked_rpc.await_args_list] == ['analysis_cumulative_read'] * 2
        read_provider.assert_not_awaited()
        notify.assert_not_awaited()
    declined = asyncio.run(service.ensure_map(OWNER, model_source=model))
    assert declined['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert not declined['refreshed'] and not declined['has_visible_content']
    notify.assert_not_awaited()
    recovered = asyncio.run(service.ensure_map(OWNER, model_source=model))
    assert recovered['refreshed'] and recovered['report_id'] != rid
    notify.assert_awaited_once()
    retained = asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False))
    assert retained['report_id'] == recovered['report_id'] and retained['snapshot_month'] == month
    next_report = asyncio.run(service.ensure_map(OWNER, force=True, model_source=model))
    assert next_report['refreshed'] and next_report['report_id'] != retained['report_id']
    assert asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False)) == retained
    assert db.query('select count(*)::integer as total from public.analysis_cumulative_months')['rows'] == [{'total': 1}]
    assert db.query('select count(*)::integer as total from public.analysis_observed_artifacts')['rows'] == [{'total': 3}]
    assert not asyncio.run(service.read_maps(OWNER, report_id=rid))['items']
    for historical_id, months_ago in ((rid, '1 month'), (next_report['report_id'], '2 months')):
        assert 'code' not in db.query('insert into public.analysis_cumulative_months(user_id,snapshot_month,artifact_id) '
            'values ($1,($2::date-$3::interval)::date,$4)', [OWNER, month, months_ago, historical_id])
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    history = asyncio.run(service.map_history(OWNER, limit=1))
    assert [row['id'] for row in history['items']] == [retained['report_id']]
    assert history['has_more'] and history['next_offset'] == 1
    assert [row['id'] for row in asyncio.run(service.map_history(OWNER, limit=1, offset=1))['items']] == [
        next_report['report_id']]

    assert 'code' not in db.query('update public.emotions set memo_action=$1 where id=$2',
                                  ['以前と別の行動をとった。', originals[0]['id']])
    assert not asyncio.run(service.ensure_map(OWNER, ensure=False))['has_visible_content']
    assert asyncio.run(rpc('deep_insight_material', dict(p_user_id=OWNER)))['map'] is None
    after_edit = asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False))
    assert (after_edit['report_id'], after_edit['captured_at']) == (retained['report_id'], retained['captured_at'])
    assert after_edit['map_subscription_tier'] == 'plus'
    assert 'code' not in db.query("update public.profiles set subscription_tier='free' where id=$1", [OWNER])
    assert not asyncio.run(service.map_history(OWNER))['items']
    assert not asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False, paid_only=True))['has_visible_content']


@pytest.mark.parametrize('queue_status,last_error,expected,will_enqueue', [
    ('failed', service.NO_ACCEPTED_MAP_STRUCTURE, 'failed', False),
    ('failed', 'analysis_model_source_unavailable', 'queued', True),
    ('queued', service.NO_ACCEPTED_MAP_STRUCTURE, 'queued', False),
    ('running', service.NO_ACCEPTED_MAP_STRUCTURE, 'running', False),
])
def test_only_terminal_empty_map_failure_stops_automatic_requeue(monkeypatch, queue_status, last_error, expected, will_enqueue):
    import httpx
    from unittest.mock import AsyncMock

    response = httpx.Response(200, json=[dict(status=queue_status, last_error=last_error,
                                              job_type='myprofile_latest_refresh_v1')])
    get = AsyncMock(return_value=response)
    enqueue = AsyncMock()
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value={'items': [], 'subscription_tier': 'plus'}))
    monkeypatch.setattr('supabase_client.sb_get', get)
    monkeypatch.setattr('astor_job_queue.enqueue_job', enqueue)

    assert asyncio.run(service.request_map_refresh(OWNER)) == expected
    assert bool(enqueue.await_count) == will_enqueue
    assert get.await_args.kwargs['params']['select'] == 'status,job_type,last_error,shortfall:payload->>analysis_shortfall_v1,started_at,finished_at'


@pytest.mark.parametrize(('action', 'kind', 'field'), [
    (COEXISTENCE, 'COEXISTENCE', 'memo_action'),
    (SEPARATE_COEXISTENCE, 'COEXISTENCE', 'memo_action'),
    (EVENING_DELIVERY.replace('乾燥時間', '提出期限').replace('搬入期限', '手伝いの時間') + DELIVERY_APPRAISAL,
     'COEXISTENCE', 'memo_action'),
    (FACTOR_FIRST, 'PRIORITY', 'memo_action'),
    (FACTOR_FIRST_OUTCOME, 'PRIORITY', 'memo_action'),
    (FACTOR_FIRST_OUTCOME.replace('後日の連絡', '見本帳の翌朝配送'), 'PRIORITY', 'memo'),
    (FACTOR_FIRST_OUTCOME.replace('後日の連絡', '輪転機の翌朝便'), 'PRIORITY', 'answer'),
    (OTHER_CHOSE, None, 'memo_action'),
    (OTHER_CHOSE_AFTER_PRIORITY, None, 'memo_action'),
    (OTHER_CHOSE_AFTER_COEXISTENCE, None, 'memo_action'),
])
def test_real_sql_commits_private_proof_and_rereads_one_saved_id_at_each_tier(saved_map_source, monkeypatch,
                                                                             action, kind, field):
    db, rpc, other, originals, snapshot = saved_map_source
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    if field == 'answer':
        question_id = str(UUID(int=838))
        assert 'code' not in db.query('delete from public.emotions where id=$1', [originals[-1]['id']])
        assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
        issued = db.query('''insert into public.deep_insight_questions
            (id,user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
            values ($1,$2,'theme','暮らし',$3,(now() at time zone 'Asia/Tokyo')::date,now(),'ink','ink-choice')''',
            [question_id, OWNER, 'その日どの進め方を選びましたか？'])
        assert 'code' not in issued, issued
        saved = asyncio.run(rpc('deep_insight_answer', dict(p_user_id=OWNER, p_question_id=question_id, p_answer_text=action)))
        assert saved['question']['answer_text'] == action
        snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    elif action != COEXISTENCE or field == 'memo':
        memo, memo_action = (action, '') if field == 'memo' else ('', action)
        assert 'code' not in db.query('update public.emotions set memo=$1,memo_action=$2 where id=$3',
                                      [memo, memo_action, originals[-1]['id']])
        snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    artifact, coverage, _ = _artifact(action, snapshot, separate_outcome=action.count('。') >= 2)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[row['original']['id'] for row in snapshot['members']])
    rid = asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph,
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        p_start=snapshot['period_start'], p_end=snapshot['period_end'])))
    expected = [dict(kind=kind, first_index=0, second_index=1, description=action)] if kind else None
    review = private['graph']['meaning_review'].get('structure_relations')
    assert (review or {}).get('views') == expected
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')

    for tier in ('free', 'plus', 'premium', 'plus', 'free', 'premium'):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
        current, = asyncio.run(service.read_maps(OWNER, limit=1))['items']
        history, = asyncio.run(service.read_maps(OWNER, history=True))['items']
        detail, = asyncio.run(service.read_maps(OWNER, report_id=rid, month=history['snapshot_month']))['items']
        for row in (current, history, detail):
            assert row['id'] == rid
            assert row['content_json']['watashiMap'] == graph
            assert row['content_json'].get('structure_relations') == (expected if tier == 'premium' else None)
            assert 'confirmed_outcome' not in json.dumps(row)
        summary, = asyncio.run(service.read_maps(OWNER, history=True, metadata_only=True))['items']
        assert summary['id'] == rid and 'content_json' not in summary
        rendered = service.map_response_for_renderer(asyncio.run(service.ensure_map(OWNER, ensure=False)), 'semantic.v3', 'v1')
        assert rendered['report_id'] == rid
        assert (action in rendered['content_text']) is (tier == 'premium' and expected is not None)
        assert rendered['meta']['overview'].get('structure_relations') == (expected if tier == 'premium' else None)
    assert not asyncio.run(service.read_maps(other, report_id=rid))['items']

    changed = db.query("update public.analysis_observed_artifacts set private_evidence="
        "jsonb_set(private_evidence,'{projection_of}','\"unrelated-artifact\"') where id=$1", [rid])
    assert changed['code'] == '55000'
    still_saved, = asyncio.run(service.read_maps(OWNER, limit=1))['items']
    assert still_saved['id'] == rid and still_saved['content_json'].get('structure_relations') == expected


@pytest.mark.parametrize('followup', ['', '次は、紙の見本も先に届けたいです。'], ids=['choice-only', 'with-future-wish'])
@pytest.mark.parametrize('later_question', [
    '別の日はどの便を選びましたか？',
    '別の日はどの便を選んだのですか？',
    '別の日はどの便を選んだのでしょうか？',
    '「活字の夕方便に決めました」と書いていましたが、そのとき、何が決め手になりましたか？',
    '「活字の夕方便を選んだ」と書いていましたが、その理由は何ですか？',
    '「活字の翌朝便への変更を辞退した」と書いていましたが、どんな事情で辞退しましたか？',
    '「活字の夕方便にすることにした」と書いていましたが、そう決めたのは、どんな理由からですか？',
], ids=['polite-past', 'explanatory-past', 'reflective-past', 'cited-choice', 'cited-simple', 'cited-declined', 'cited-reason'])
def test_repeated_reflection_answers_keep_each_supported_priority_choice(
        saved_map_source, monkeypatch, followup, later_question):
    db, rpc, _, originals, _ = saved_map_source
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    assert 'code' not in db.query('delete from public.emotions where id=$1', [originals[-1]['id']])
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')

    answers = (
        '私は提出期限を手伝いの時間より優先し、輪転機の翌朝便にしました。',
        '私は手伝いの時間を提出期限より優先して、活字の夕方便にしました。',
    )
    questions = ('その日どの進め方を選びましたか？', later_question)

    async def save_and_read():
        ids = []
        expected = []
        for index, (choice, question) in enumerate(zip(answers, questions, strict=True)):
            answer = choice + (followup if index == 1 else '')
            question_id = str(UUID(int=842 + index))
            issued = db.query('''insert into public.deep_insight_questions
                (id,user_id,lane,question_text,issued_on,issued_at,question_key,text_key)
                values ($1,$2,'records',$3,(now() at time zone 'Asia/Tokyo')::date-$6::integer,
                    now()-make_interval(days=>$6::integer),$4,$5)''',
                [question_id, OWNER, question, f'priority-question-{index}', f'priority-text-{index}', 2 - index])
            assert 'code' not in issued, issued
            saved = await rpc('deep_insight_answer', dict(p_user_id=OWNER, p_question_id=question_id, p_answer_text=answer))
            assert saved['question']['answer_text'] == answer
            expected.insert(0, dict(kind='PRIORITY', first_index=index, second_index=1-index, description=choice))
            snapshot = await rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER))

            artifact, coverage, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True)
            graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
            assert [axis['title'] for axis in graph['overview']['primary_structures']] == ['提出期限', '手伝いの時間']
            assert len(graph['edges']) == 2
            private = artifact.private_evidence()
            review = private['graph']['meaning_review']['structure_relations']
            assert review['views'] == expected
            assert review['witnesses'][0]['settlement']['record_ref'] == question_id
            witness = review['witnesses'][0]['settlement']
            assert witness['quote'] == choice and answer[witness['start']:witness['end']] == choice
            assert snapshot['members'][-1]['original']['memo'] == answer
            private.update(coverage=coverage, source_record_refs=[row['original']['id'] for row in snapshot['members']])
            rid = await rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
                p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph,
                p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
                p_start=snapshot['period_start'], p_end=snapshot['period_end']))
            ids.append(rid)

            current, = (await service.read_maps(OWNER, limit=1))['items']
            detail, = (await service.read_maps(OWNER, report_id=rid, limit=1))['items']
            assert current['id'] == detail['id'] == rid
            assert current['content_json']['watashiMap'] == detail['content_json']['watashiMap'] == graph
            assert current['content_json']['structure_relations'] == detail['content_json']['structure_relations'] == expected

        assert ids[0] != ids[1]
        monthly, = (await service.read_maps(OWNER, history=True, limit=1))['items']
        assert monthly['id'] == ids[0]
        assert monthly['content_json']['structure_relations'] == [expected[-1]]
        assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
        current, = (await service.read_maps(OWNER, limit=1))['items']
        assert current['id'] == ids[1]
        assert 'structure_relations' not in current['content_json']
        assert [axis['title'] for axis in current['content_json']['watashiMap']['overview']['primary_structures']] == [
            '提出期限', '手伝いの時間']

    asyncio.run(save_and_read())


@pytest.mark.parametrize('status_code', [503, 504, 403, 409])
def test_retained_rpc_unavailable_does_not_replace_the_current_read_result(monkeypatch, status_code):
    from unittest.mock import AsyncMock

    current = dict(items=[], subscription_tier='plus', matched=False, history_limit=12, withheld=True)

    async def rpc(name, _):
        if name == 'analysis_cumulative_retained_read':
            raise HTTPException(status_code, 'retained_read_unavailable')
        assert name == 'analysis_cumulative_read'
        return current

    monkeypatch.setattr(service, '_rpc', rpc)
    monkeypatch.setattr(service, 'map_refresh_status', AsyncMock(return_value=service.NO_ACCEPTED_MAP_STRUCTURE))
    for get in (lambda: service.ensure_map(OWNER, ensure=False), lambda: service.map_status(OWNER)):
        if status_code >= 500:
            result = asyncio.run(get())
            assert not result['has_visible_content']
            assert result['skip_reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
            assert result['refresh_status'] == 'failed'
        else:
            with pytest.raises(HTTPException) as error:
                asyncio.run(get())
            assert error.value.status_code == status_code


def test_previous_map_survives_an_append_only_while_its_sources_are_unchanged(saved_map_source, monkeypatch):
    from unittest.mock import AsyncMock

    import analysis_model_source as sources
    import api_self_structure as routes
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from test_analysis_saved_period import with_answer

    db, rpc, other, originals, snapshot = saved_map_source
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    sql_script(db, '20261127080000_analysis_withhold_unaccepted_map.sql')
    sql_script(db, '20261128053557_analysis_cumulative_retained_read.sql')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    original = originals[0]
    assert 'code' not in db.query('update public.emotions set emotion_details=$1 where id=$2',
        [json.dumps([dict(type=original['emotions'][0], strength='medium')]), original['id']])
    snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))

    def commit(selected_snapshot):
        artifact, coverage, _ = _artifact(COEXISTENCE, selected_snapshot)
        private = artifact.private_evidence()
        private.update(coverage=coverage,
            source_record_refs=[member['original']['id'] for member in selected_snapshot['members']])
        rid = asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=selected_snapshot['guard'],
            p_artifact_id=artifact.artifact_id, p_private_evidence=private,
            p_projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
            p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
            p_start=selected_snapshot['period_start'], p_end=selected_snapshot['period_end'])))
        return artifact, rid

    artifact, rid = commit(snapshot)
    assert not asyncio.run(service.read_maps(OWNER, retained=True))['items']

    app = FastAPI()
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setattr(routes, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(service, 'map_refresh_status', AsyncMock(return_value='running'))
    acquire = AsyncMock(side_effect=AssertionError('saved GET acquired a model'))
    enqueue = AsyncMock(side_effect=AssertionError('saved GET queued a refresh'))
    notify = AsyncMock(side_effect=AssertionError('saved GET queued a notification'))
    monkeypatch.setattr(sources, 'application_analysis_model_source', acquire)
    monkeypatch.setattr(service, 'request_map_refresh', enqueue)
    monkeypatch.setattr(service, '_queue_map_update_notification', notify)
    routes.register_self_structure_routes(app)
    client = TestClient(app, headers={'Authorization': 'Bearer fake',
        'X-Watashi-Map-Renderer': 'semantic.v3', 'X-Watashi-Map-Structure-Relations': 'v1'})

    def set_tier(tier):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])

    capability = {'X-Watashi-Map-Retained-Read': 'v1'}

    def latest(headers=None, unavailable=False):
        response = client.get('/self-structure/latest?ensure=false&background=true',
                              headers=capability if headers is None else headers)
        assert response.status_code == (403 if unavailable else 200), response.text
        assert response.headers['cache-control'] == 'private, no-store'
        return response.json()

    def status(headers=None):
        response = client.get('/self-structure/latest/status', headers=capability if headers is None else headers)
        assert response.status_code == 200, response.text
        assert response.headers['cache-control'] == 'private, no-store'
        return response.json()

    assert latest(unavailable=True)['detail'] == service.WATASHI_MAP_PAID_PLAN_REQUIRED
    assert not status()['has_visible_content']
    saved_views = {}
    for tier in ('plus', 'premium'):
        set_tier(tier)
        saved_views[tier] = latest()
        assert saved_views[tier]['report_id'] == rid
        assert saved_views[tier]['reason'] == 'up_to_date'

    extra = str(UUID(int=300))
    assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
        [extra, OWNER, '2026-11-16T12:30:00', '帰宅した。', '', ['日常'], ['平穏'], '[]'])
    assert not asyncio.run(service.read_maps(OWNER, limit=1))['items']
    assert not asyncio.run(service.read_maps(other, retained=True))['items']
    assert db.query('select public.analysis_cumulative_retained_read($1)', [OWNER], 'authenticated')['code'] == '42501'
    with pytest.raises(HTTPException, match='P0002'):
        asyncio.run(rpc('analysis_if_base_context', dict(p_user_id=OWNER, p_base_ref=artifact.reference)))

    for tier in ('premium', 'plus', 'premium'):
        set_tier(tier)
        retained = latest()
        assert retained == dict(saved_views[tier], reason=service.PREVIOUS_MAP_RETAINED)
        assert (COEXISTENCE in retained['content_text']) is (tier == 'premium')
        assert ('structure_relations' in retained['meta']['overview']) is (tier == 'premium')
        expected_status = dict(status='ok', version_key=retained['meta']['projection_of'],
            generated_at=retained['generated_at'], saved_report_mode='standard', has_visible_content=True,
            skip_reason=service.PREVIOUS_MAP_RETAINED, refresh_status='running', map_subscription_tier=tier)
        assert status() == expected_status
        if tier == 'premium':
            for headers in ({}, {'X-Watashi-Map-Retained-Read': 'v2'}):
                assert not latest(headers)['has_visible_content']
                assert status(headers) == dict(expected_status, version_key=None, generated_at=None,
                    saved_report_mode=None, has_visible_content=False, skip_reason='analysis_saved_map_unavailable')
        else:
            assert latest({}) == retained
            assert status({}) == expected_status

    service.map_refresh_status.return_value = service.NO_ACCEPTED_MAP_STRUCTURE
    assert latest()['refresh_status'] is None
    assert latest()['reason'] == service.PREVIOUS_MAP_RETAINED and latest()['report_id'] == rid
    assert status()['refresh_status'] is None and status()['version_key'] == artifact.reference
    service.map_refresh_status.return_value = 'failed'
    assert latest()['refresh_status'] == status()['refresh_status'] == 'failed'
    service.map_refresh_status.return_value = service.NO_ACCEPTED_MAP_STRUCTURE
    acquire.assert_not_awaited()
    enqueue.assert_not_awaited()
    notify.assert_not_awaited()
    assert db.query('select count(*)::int as total from public.analysis_observed_artifacts')['rows'] == [{'total': 1}]
    assert db.query('select count(*)::int as total from public.analysis_cumulative_months')['rows'] == [{'total': 1}]

    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', ['編集した本文です。', original['id']])
    assert not latest()['has_visible_content']
    assert latest()['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    empty_status = status()
    assert not empty_status['has_visible_content']
    assert empty_status['refresh_status'] == 'failed'
    assert empty_status['skip_reason'] == service.NO_ACCEPTED_MAP_STRUCTURE
    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', [original['memo'], original['id']])
    assert latest()['report_id'] == rid

    new_snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    new_artifact, new_rid = commit(new_snapshot)
    assert new_rid != rid
    assert not asyncio.run(service.read_maps(OWNER, retained=True))['items']
    for headers in ({}, capability):
        assert latest(headers)['report_id'] == new_rid
        assert latest(headers)['reason'] == 'up_to_date'
        assert status(headers)['version_key'] == new_artifact.reference
        assert status(headers)['skip_reason'] is None

    set_tier('plus')
    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', ['帰宅して読書した。', extra])
    assert latest()['report_id'] == rid
    assert status()['version_key'] == artifact.reference
    assert not latest({})['has_visible_content']
    assert not status({})['has_visible_content']
    assert 'code' not in db.query('''insert into public.analysis_cumulative_months
        (user_id, snapshot_month, artifact_id)
        select user_id, (snapshot_month + month_offset.value * interval '1 month')::date, $2
        from public.analysis_cumulative_months
        cross join (values (1), (2)) as month_offset(value)
        where user_id=$1 and artifact_id=$3''', [OWNER, new_rid, rid])
    set_tier('free')
    assert all(row['id'] != rid for row in asyncio.run(service.read_maps(OWNER, history=True))['items'])
    assert latest(unavailable=True)['detail'] == service.WATASHI_MAP_PAID_PLAN_REQUIRED
    assert not status()['has_visible_content']
    set_tier('plus')
    assert latest()['report_id'] == rid
    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2', ['帰宅した。', extra])

    member = with_answer(snapshot['members'][0], '今回は書き添えます。')
    thread = member['thread']
    assert 'code' not in db.query('''insert into public.emlis_input_threads
        (id,user_id,original_emotion_id,revision,state,issued_count,source_snapshot,data)
        values ($1,$2,$3,$4,'COMPLETED',$5,$6,$7)''',
        [thread['id'], OWNER, original['id'], thread['revision'], thread['issued_count'],
         json.dumps(thread['source_snapshot']), json.dumps(thread['data'])])
    for seq, event in enumerate(member['events'][:2], 1):
        assert 'code' not in db.query('''insert into public.emlis_thread_events
            (id,thread_id,seq,kind,round_index,question_id,payload) values ($1,$2,$3,$4,$5,$6,$7)''',
            [event['id'], thread['id'], seq, event['kind'], event['round_index'],
             event['question_id'], json.dumps(event['payload'])])
    assert not latest()['has_visible_content']
    assert 'code' not in db.query('delete from public.emotions where id=$1', [original['id']])
    assert not asyncio.run(service.read_maps(OWNER, retained=True))['items']
    assert not latest()['has_visible_content']


def test_monthly_history_pages_past_twelve_for_paid_owners_and_keeps_free_access_closed(saved_map_source):
    db, rpc, other, originals, snapshot = saved_map_source
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[row['id'] for row in originals])
    report_id = asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=private,
        p_projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        p_start=snapshot['period_start'], p_end=snapshot['period_end'])))
    assert 'code' not in db.query("""insert into public.analysis_cumulative_months(user_id,snapshot_month,artifact_id)
        select $1, (date '2025-01-01' + month_number * interval '1 month')::date, $2
        from generate_series(0,14) as months(month_number)""", [OWNER, report_id])
    for migration in (
        '20261125205000_analysis_premium_structure_relations.sql',
        '20261127080000_analysis_withhold_unaccepted_map.sql',
        '20261128053557_analysis_cumulative_retained_read.sql',
        '20261201050947_analysis_unlimited_map_history.sql',
    ):
        sql_script(db, migration)

    for tier in ('plus', 'premium'):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
        first = asyncio.run(service.map_history(OWNER, limit=12))
        assert first['has_more'] and first['next_offset'] == 12
        second = asyncio.run(service.map_history(OWNER, limit=12, offset=12))
        assert [row['snapshot_month'] for row in second['items']][-1] == '2025-01-01'
        assert not second['has_more'] and second['next_offset'] is None
        oldest = asyncio.run(service.read_maps(OWNER, report_id=report_id, month='2025-01-01', limit=1))
        assert oldest['history_limit'] is None and oldest['items'][0]['id'] == report_id
        assert asyncio.run(service.read_maps(OWNER, retained=True))['history_limit'] is None
    assert 'code' not in db.query("update public.profiles set subscription_tier='free' where id=$1", [OWNER])
    assert asyncio.run(service.map_history(OWNER))['items'] == []
    assert asyncio.run(service.map_history(other))['items'] == []
    assert db.query('select public.analysis_cumulative_read($1)', [OWNER], 'authenticated')['code'] == '42501'


@pytest.mark.parametrize('route', ['monthly_read', 'first_new_commit', 'no_pre_boundary_map'])
def test_month_boundary_keeps_the_accepted_pre_boundary_map(saved_map_source, monkeypatch, route):
    db, rpc, other, originals, snapshot = saved_map_source
    for migration in (
        '20261127080000_analysis_withhold_unaccepted_map.sql',
        '20261129123200_analysis_withhold_copied_self_report.sql',
        '20261201061302_analysis_capture_saved_map_month.sql',
    ):
        sql_script(db, migration)
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    assert db.query('select public.analysis_cumulative_capture_saved_month($1)', [OWNER], 'authenticated')['code'] == '42501'
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[row['id'] for row in originals])
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    original_id = str(UUID(artifact.artifact_id[9:]))
    text = service._projection_text(graph)
    boundary = "date_trunc('month',statement_timestamp() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo'"

    def saved(owner, identifier, seconds_before, *, declined=False):
        version = 'artifact:' + UUID(identifier).hex
        projection = deepcopy(graph)
        projection['projection_of'] = version + '@1'
        if declined:
            projection['overview']['primary_structures'] = []
        evidence = dict(private, projection_of=version + '@1')
        assert 'code' not in db.query(f'''insert into public.analysis_observed_artifacts
            (id,artifact_id,artifact_version,user_id,report_type,report_mode,access_tier,period_start,period_end,
             generated_at,source_guard,private_evidence,safe_projection,content_text,source_profile)
            values($1,$2,1,$3,'latest','standard','plus',({boundary})-interval '1 month',
              ({boundary})-interval '5 seconds',({boundary})-$4*interval '1 second',$5,$6,$7,$8,'cumulative.v1')''',
            [identifier, version, owner, seconds_before, 'analysis-db-cumulative-v1:' + UUID(identifier).hex * 2,
             json.dumps(evidence), json.dumps(projection), text])

    if route != 'no_pre_boundary_map':
        saved(OWNER, original_id, 3)
    saved(OWNER, str(UUID(int=115)), 2, declined=True)
    saved(other, str(UUID(int=116)), 3)
    assert asyncio.run(service.capture_saved_monthly_map(other))['has_visible_content'] is False
    if route == 'monthly_read':
        # A new source changes the current cohort but cannot affect the month-boundary artifact.
        assert 'code' not in db.query('update public.emotions set memo=memo || $2 where id=$1',
            [originals[0]['id'], '今は別の選択をしました。'])
        saved(OWNER, str(UUID(int=117)), -1)
        async def saved_rpc(name, payload):
            assert name in {'analysis_cumulative_read', 'analysis_cumulative_capture_saved_month'}
            if name == 'analysis_cumulative_read':
                assert payload['p_history'] and payload['p_month']
            return await rpc(name, payload)
        with monkeypatch.context() as scoped:
            scoped.setattr(service, '_rpc', saved_rpc)
            scoped.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
            result = asyncio.run(service.capture_saved_monthly_map(OWNER))
        assert result['report_id'] == original_id and result['history_saved']
    else:
        # An ordinary generation that wins the race with the scheduled job
        # keeps the prior artifact before its normal pruning step.
        current_id = str(UUID(int=118))
        version = 'artifact:' + UUID(current_id).hex
        current = asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
            p_artifact_id=version, p_private_evidence=dict(private, projection_of=version + '@1'),
            p_projection=dict(graph, projection_of=version + '@1'), p_text=text,
            p_start=snapshot['period_start'], p_end=snapshot['period_end'])))
        assert current == current_id
        current_rows = asyncio.run(service.read_maps(OWNER, report_id=current_id))['items']
        assert [item['id'] for item in current_rows] == [current_id]
        assert current_rows[0]['snapshot_month'] is None
        calls = []

        async def traced_rpc(name, payload):
            calls.append(name)
            return await rpc(name, payload)

        with monkeypatch.context() as scoped:
            scoped.setattr(service, '_rpc', traced_rpc)
            scoped.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
            reused = asyncio.run(service.ensure_map(OWNER, paid_only=True))
        assert reused['report_id'] == current_id and not reused['refreshed']
        assert calls == ['analysis_cumulative_read', 'analysis_cumulative_capture_saved_month',
                         'analysis_cumulative_read']

    history = asyncio.run(service.map_history(OWNER))['items']
    if route == 'no_pre_boundary_map':
        assert history == []
        assert asyncio.run(rpc('analysis_cumulative_capture_saved_month', {'p_user_id': OWNER})) == 0
        assert db.query('select artifact_id from public.analysis_cumulative_months')['rows'] == []
        return
    assert [item['id'] for item in history] == [original_id]
    month, = db.query('select artifact_id,captured_at from public.analysis_cumulative_months')['rows']
    assert month['artifact_id'] == original_id
    assert asyncio.run(rpc('analysis_cumulative_capture_saved_month', {})) == 0
    assert db.query('select artifact_id,captured_at from public.analysis_cumulative_months')['rows'] == [month]
    assert 'code' not in db.query('delete from public.emotions where id=$1', [originals[0]['id']])
    assert db.query('select artifact_id from public.analysis_cumulative_months')['rows'] == []


def test_saved_map_and_completion_notification_commit_together(saved_map_source, monkeypatch):
    from unittest.mock import AsyncMock
    import fcm_push_queue as push_queue

    db, rpc, _, originals, snapshot = saved_map_source
    assert 'code' not in db.query('''create table public.astor_jobs (
        job_key text primary key, job_type text, user_id uuid, payload jsonb, priority integer, run_after timestamptz,
        max_attempts integer, constraint synthetic_queue_offline check (false))''')
    sql_script(db, '20261127080000_analysis_withhold_unaccepted_map.sql')
    sql_script(db, '20261128071418_analysis_cumulative_completion_push.sql')
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[source['id'] for source in originals])
    body = dict(p_user_id=OWNER, p_guard=snapshot['guard'], p_artifact_id=artifact.artifact_id,
        p_private_evidence=private, p_projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        p_start=snapshot['period_start'], p_end=snapshot['period_end'])
    with pytest.raises(HTTPException, match='23514'):
        asyncio.run(rpc('analysis_cumulative_commit', body))
    assert not asyncio.run(service.read_maps(OWNER, limit=1))['items']
    assert not db.query('select * from public.astor_jobs')['rows']

    assert 'code' not in db.query('alter table public.astor_jobs drop constraint synthetic_queue_offline')
    rejected = deepcopy(body)
    rejected['p_projection']['overview']['primary_structures'] = []
    with pytest.raises(HTTPException, match='22023'):
        asyncio.run(rpc('analysis_cumulative_commit', rejected))
    assert not db.query('select * from public.astor_jobs')['rows']

    rid = asyncio.run(rpc('analysis_cumulative_commit', body))
    row, = asyncio.run(service.read_maps(OWNER, limit=1))['items']
    assert row['id'] == rid
    old_writer = AsyncMock(return_value=False)
    monkeypatch.setattr(push_queue, '_insert_push_job_once', old_writer)
    asyncio.run(service._queue_map_update_notification(OWNER, row))
    job, = db.query('select job_key,job_type,user_id,payload,priority from public.astor_jobs')['rows']
    assert (job['job_key'], job['job_type'], job['user_id'], job['priority']) == (
        old_writer.await_args.kwargs['job_key'], 'send_fcm_push_v1', OWNER, 60)
    assert job['payload']['data'] == old_writer.await_args.kwargs['payload']['data']
    assert job['payload']['recipient_user_ids'] == [OWNER]
    assert originals[0]['memo'] not in json.dumps(job, ensure_ascii=False)
    assert asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER,
        p_guard=snapshot['guard'], p_existing_id=rid))) == rid
    assert len(db.query('select job_key from public.astor_jobs')['rows']) == 1


@pytest.mark.parametrize('captured', [True, False], ids=['captured', 'current-only'])
@pytest.mark.parametrize('counter_source', ['new-record', 'new-answer', 'new-record-reason-last', 'hypothetical-then-record'])
@pytest.mark.parametrize('answer', [
    None,
    '手袋が破れていたので、私は温室の苗の移動を断った。',
    '私は温室の苗の移動を断った。手袋が破れていたからです。',
], ids=['original-record', 'answer-reason-first', 'answer-choice-first'])
def test_last_counterexample_marks_only_current_read_for_the_same_sources(
        choice_sql_source, monkeypatch, captured, answer, counter_source, consent):
    consent(OWNER)
    from unittest.mock import AsyncMock

    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import analysis_merge_wire as wire
    import analysis_model_source as model_source
    import api_self_structure as routes
    import api_self_structure_reports as reports
    from astor_self_structure_report import AnalysisMapContentUnavailable, refresh_myprofile_latest_report
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
    from test_analysis_v24_direct_capacity_recovery import bind_reply, stage_resume_storage

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = (
        '手袋が使えたので、私は温室の苗の移動を引き受けた。',
        '手袋が破れていたので、私は温室の苗の移動を断った。',
        '手袋が使えたので、私は温室の苗の移動を断った。',
    )

    def insert(index, text):
        ref = str(UUID(int=991 + index))
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [ref, OWNER, f'2026-11-{index + 11:02d}T01:00:00', text, '', ['生活'], ['平穏'], '[]'])
        return ref

    def save_answer(index, body, question=None):
        question_id = str(UUID(int=991 + index))
        issued = db.query('''insert into public.deep_insight_questions
            (id,user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
            values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date-$6::integer,
                now()-make_interval(days=>$6::integer),$4,$5)''',
            [question_id, OWNER, question or ('苗の移動を引き受けるか決めたとき、何を確かめましたか？' if index == 1
             else '苗の移動を断った場面で何を考えましたか？'), f'theme-key-{index}', f'theme-text-{index}', index if question else 3 - index])
        assert 'code' not in issued, issued
        saved_answer = asyncio.run(service._rpc('deep_insight_answer',
            dict(p_user_id=OWNER, p_question_id=question_id, p_answer_text=body)))
        assert saved_answer['question']['answer_text'] == body
        return question_id

    original_refs = [insert(0, notes[0]), insert(1, notes[1]) if answer is None else save_answer(1, answer)]

    offline = False
    def handle(request):
        if offline:
            return httpx.Response(503)
        body = json.loads(request.content)
        kind, phase, packet = bind_reply(body['messages'])
        assert kind == 'DIRECT'
        if phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    queue_result = {'status': 'failed', 'job_type': 'myprofile_latest_refresh_v1', 'last_error': None}

    async def sb_get(path, *, params, timeout):
        if path == '/rest/v1/astor_jobs':
            return httpx.Response(200, json=[queue_result])
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr('supabase_client.sb_get', sb_get)
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)

    def apply_month_capture():
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201050947_analysis_unlimited_map_history.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')

    if not captured:
        # A first map made after the month boundary belongs only to current.
        apply_month_capture()
    initial = asyncio.run(service.ensure_map(OWNER, model_source=source))
    assert [axis['title'] for axis in initial['meta']['overview']['primary_structures']] == ['温室の苗の移動を引き受ける条件']
    private = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
        'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
        [REVIEW_KEY, initial['report_id'], OWNER])
    prior_proof, = private['rows'][0]['proof']
    comparison, = prior_proof['contrasts']
    assert comparison['different_choices'] and set(comparison['records']) == set(original_refs)
    month = asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False))
    assert month['report_id'] == (initial['report_id'] if captured else None)
    if captured:
        apply_month_capture()
    stage_resume_storage(db)
    sql_script(db, '20261201233408_analysis_disproven_retained_map.sql')
    sql_script(db, '20261204142649_analysis_retained_disproven_paid_plans.sql')

    app = FastAPI()
    monkeypatch.setattr(routes, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(reports, '_require_user_id', AsyncMock(return_value=OWNER))
    routes.register_self_structure_routes(app)
    reports.register_self_structure_report_routes(app)
    client = TestClient(app, headers={'Authorization': 'Bearer fake', 'X-Watashi-Map-Renderer': 'semantic.v3',
                                      'X-Watashi-Map-Retained-Read': 'v1'})
    detail_url = '/self-structure/reports/' + initial['report_id']
    public = service.map_response_for_renderer(initial, 'semantic.v3')

    def assert_detail(*, monthly=False):
        response = client.get(detail_url, params={'month': month['snapshot_month']} if monthly else None)
        assert response.status_code == 200, response.text
        assert response.headers['cache-control'] == 'private, no-store'
        item = response.json()['item']
        assert item['id'] == initial['report_id'] and item['content_text'] == public['content_text']
        assert item['content_json']['watashiMap'] == public['meta']
        assert item['snapshot_month'] == (month['snapshot_month'] if monthly else None)

    def assert_current(visible):
        for url in ('/self-structure/latest?ensure=false', '/self-structure/latest?ensure=false&background=true',
                    '/self-structure/latest/status'):
            response = client.get(url)
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload['has_visible_content'] is visible
            if not visible:
                assert payload['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
                if not url.endswith('/status'):
                    assert payload['reason'] == 'insufficient_input'
                    assert payload['report_id'] is payload['content_text'] is payload['meta'] is None
            elif not url.endswith('/status'):
                assert payload['reason'] == service.PREVIOUS_MAP_RETAINED
                assert payload['report_id'] == initial['report_id']
                assert payload['content_text'] == initial['content_text']

    unrelated = insert(2, '帰宅して窓を閉めた。')
    offline = True
    with pytest.raises(HTTPException, match='analysis_model_source_unavailable'):
        asyncio.run(refresh_myprofile_latest_report(user_id=OWNER, trigger='emotion_submit'))
    offline = False
    queue_result['last_error'] = 'analysis_model_source_unavailable'
    assert_current(True)
    assert_detail(monthly=captured)

    counteranswer = counter_source == 'new-answer'
    contrary_text = ('私は温室の苗の移動を断りました。手袋が使えたからです。'
                     if counter_source != 'new-record' else notes[2])
    prior_id = initial['report_id']
    if counter_source == 'hypothetical-then-record':
        imagined_text = '手袋が使えたので、私は温室の苗の移動を断った。'
        imagined = save_answer(5, imagined_text, '架空の場面では何を選びましたか？')
        retained = asyncio.run(service.ensure_map(OWNER, model_source=source))
        prior_id = retained['report_id']
        assert prior_id and retained['has_visible_content']
        criteria = lambda payload: [axis['description'] for axis in payload['meta']['overview']['primary_structures']]
        assert criteria(retained) == criteria(initial)
        assert not db.query('select source_refs from analysis_history_internal.disproven_retained_map')['rows']
        stored, = db.query('select answer_text from public.deep_insight_questions where user_id=$1 and id=$2',
                           [OWNER, imagined])['rows']
        assert stored['answer_text'] == imagined_text
        current = client.get('/self-structure/latest?ensure=false').json()
        assert current['report_id'] == prior_id and criteria(current) == criteria(initial)
        if captured:
            assert_detail(monthly=True)
    sql_script(db, '20261212084000_analysis_paid_comparison_continuity.sql')
    if captured:
        # Build on Plus and invalidate the same proof after a plan change.
        assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
    count_before_counter = notify.await_count
    contrary = save_answer(3, contrary_text) if counteranswer else insert(3, contrary_text)
    assert not asyncio.run(service.read_maps(OWNER, limit=1))['items']
    with pytest.raises(AnalysisMapContentUnavailable, match=service.NO_ACCEPTED_MAP_STRUCTURE):
        asyncio.run(refresh_myprofile_latest_report(user_id=OWNER, trigger='emotion_submit'))
    assert_current(False)
    marker, = db.query('select source_refs,prior_id from analysis_history_internal.disproven_retained_map')['rows']
    assert marker['prior_id'] == prior_id
    assert set(marker['source_refs']) == set(original_refs) | {contrary}
    assert notify.await_count == count_before_counter
    assert not asyncio.run(service.read_maps(OWNER, limit=1))['items']
    if captured:
        assert asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False)) == dict(month, map_subscription_tier='premium')
        assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    assert asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False)) == month
    if answer is None and counter_source == 'new-record':
        assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
        retained = asyncio.run(service.read_maps(
            OWNER, retained=True, retained_latest_only=True, metadata_only=True))
        assert retained['subscription_tier'] == 'premium' and retained['prior_disproven']
        assert retained['items'][0]['id'] == initial['report_id']
        assert_current(False)
        if captured:
            assert_detail(monthly=True)
        assert notify.await_count == count_before_counter
        assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    if counter_source == 'hypothetical-then-record':
        return
    for status, error in [('failed', service.NO_ACCEPTED_MAP_STRUCTURE),
                          ('failed', 'analysis_model_source_unavailable'), ('queued', None)]:
        queue_result.update(status=status, last_error=error)
        assert_current(False)

    if captured:
        assert_detail(monthly=True)
    else:
        old_detail = client.get(detail_url)
        assert old_detail.status_code == 404, old_detail.text
        assert old_detail.json() == {'detail': 'analysis_report_unavailable'}

    enqueue = AsyncMock(return_value='queued')
    monkeypatch.setattr(service, 'request_map_refresh', enqueue)
    response = client.get('/self-structure/latest?ensure=true&background=true')
    assert response.status_code == 200
    assert response.json()['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
    enqueue.assert_not_awaited()
    response = client.get('/self-structure/latest?ensure=true&background=true&force=true')
    assert response.status_code == 200
    enqueue.assert_awaited_once_with(OWNER, force=True, trigger='manual')

    original_guard = asyncio.run(service._rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))['guard']
    insert(4, '帰宅して買った本を読んだ。')
    assert_current(False)
    assert 'code' not in db.query('update public.emotions set memo=$1 where id=$2',
                                 ['帰宅して窓を開けた。', unrelated])
    assert_current(False)
    stale = [OWNER, original_guard, marker['prior_id'], json.dumps(marker['source_refs'])]
    sql = 'select public.analysis_cumulative_mark_prior_disproven($1,$2,$3,$4) as recorded'
    assert db.query(sql, stale, 'service_role')['rows'] == [{'recorded': False}]
    assert db.query(sql, stale, 'authenticated')['code'] == '42501'

    edit_contrary = ('update public.deep_insight_questions set answer_text=$1 where id=$2' if counteranswer
                     else 'update public.emotions set memo=$1 where id=$2')
    assert 'code' not in db.query(edit_contrary, ['次は温室の苗の移動を断りたい。', contrary])
    assert_current(True)
    assert_detail(monthly=captured)
    assert asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False)) == month

    assert 'code' not in db.query(edit_contrary, [contrary_text, contrary])
    assert_current(False)
    insert(5, '棚に空きがあったので、私は石膏の模型を買った。')
    insert(6, '棚に空きがなかったので、私は石膏の模型を買わなかった。')
    latest = asyncio.run(service.ensure_map(OWNER, model_source=source))
    assert latest['report_id'] != initial['report_id']
    assert [axis['title'] for axis in latest['meta']['overview']['primary_structures']] == ['石膏の模型を買う条件']
    assert asyncio.run(service.ensure_map(OWNER, ensure=False))['report_id'] == latest['report_id']
    assert asyncio.run(service.map_status(OWNER))['version_key'] == latest['meta']['projection_of']
    assert asyncio.run(service.ensure_map(OWNER, monthly=True, ensure=False)) == month
    assert notify.await_count == 2


@pytest.mark.parametrize('use_counterexample', ['omit', 'cite-only', 'compare'])
def test_last_counterexample_rejects_a_fresh_author_repeating_the_old_proof(monkeypatch, use_counterexample):
    from dataclasses import dataclass

    from cocolon_meaning_experience_engine.cores.analysis import structure_continuity as continuity

    @dataclass(frozen=True)
    class Graph:
        overview_json: str
        meaning_review_json: str
        nodes_json: str
        edges_json: str = '[]'
        grouped_choice_candidates_json: str = '[]'

    @dataclass(frozen=True)
    class Artifact:
        graph: Graph

    axis = {'scope': 'across_records', 'title': '引き受ける条件', 'criterion': '条件で選び方が分かれました。',
            'description': '条件で選び方が分かれました。ある日は引き受け、別の日は断りました。',
            'node_refs': ['n1', 'n2']}
    proof = {'factor': '同じ条件', 'roots': ['before-a', 'before-b'], 'records': ['a', 'b'],
             'choice_group': '同じ対象', 'contrasts': [
                 {'records': ['a', 'b'], 'roots': ['before-a', 'before-b'], 'different_choices': True}]}
    cited = use_counterexample != 'omit'
    fresh = (dict(proof, roots=['before-a', 'before-b', 'ending-c'], records=['a', 'b', 'new-opposite'])
             if cited else proof)
    authored = dict(axis, node_refs=['n1', 'n2', 'n3']) if cited else axis
    if use_counterexample == 'compare':
        fresh['contrasts'] = [*proof['contrasts'],
            {'records': ['a', 'new-opposite'], 'roots': ['before-a', 'ending-c'], 'different_choices': True}]
        authored['description'] += '前と同じ条件でも、別の役割が重なった日は断りました。'
    artifact = Artifact(Graph(json.dumps({'primary_structures': [authored]}),
        json.dumps({continuity.REVIEW_KEY: [fresh]}), json.dumps([{'node_ref': f'n{i}'} for i in range(1, 4)])))
    monkeypatch.setattr(continuity, '_choice_counterevidence',
                        lambda prepared, previous, omitted, scopes: ({0: {'new-opposite': {None}}}, {}))
    result = continuity.reconcile_admitted_structure_order(artifact, [axis], [proof], prepared=object())
    if use_counterexample == 'compare':
        assert json.loads(result.graph.overview_json)['primary_structures'] == [authored]
    else:
        assert result == continuity.DisprovenPriorStructures(('a', 'b', 'new-opposite'))
