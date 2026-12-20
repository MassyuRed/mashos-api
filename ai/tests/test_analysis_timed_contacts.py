"""Keep separate reasons when one person was contacted several times."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.timed_contacts import CONTACT_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_v24_direct_capacity_recovery import bind_reply


PAIRS = [
('朝、祖母に電話した。夜、祖母に電話した。朝、祖母に電話したのは、病院の場所を確認したかったからだ。夜、祖母に電話したのは、検査の結果を聞きたかったからだ。',
 '昼、祖母に電話した。昼、祖母に電話したのは、帰りの時刻を知らせたかったからだ。'),
('午前中に父に電話をかけた。午後に父にメールを送った。午後に父にメールを送ったのは、地図を添えたかったからだ。午前中に父に電話をかけたのは、迎えの時間を決めたかったからだ。',
 '夕方に父にメールを送った。夕方に父にメールを送ったのは、注文番号を残したかったからだ。')]

PHONE, MIXED = [tuple((s, '') for s in pair) for pair in PAIRS]
SIBLING = (('朝は、出発時刻を確認したかったので、姉に電話した。', ''),
           ('夜は、進み具合を聞きたかったので、姉に電話した。', ''))
SEPARATE = (('一度目に妹に電話したのは、声を聞きたかったからだ。二度目に妹に電話したのは、終電の時間を聞きたかったからだ。',
             '一度目に妹に電話した。二度目に妹に電話した。'),
            ('三度目に妹に電話したのは、忘れ物を届けたかったからだ。', '三度目に妹に電話した。'))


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
            assert next(iter(variants)) == 'timed_contacts'
            messages = variants['timed_contacts']
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('records, title, labels, reasons', [
    (PHONE, '祖母に電話した理由', ['朝、祖母に電話した／夜、祖母に電話した', '昼、祖母に電話した'],
     ['朝は病院の場所を確認したかった。夜は検査の結果を聞きたかった', '昼は帰りの時刻を知らせたかった']),
    (MIXED, '父に連絡した理由', ['午前中、父に電話をかけた／午後、父にメールを送った', '夕方、父にメールを送った'],
     ['午前中は迎えの時間を決めたかった。午後は地図を添えたかった', '夕方は注文番号を残したかった']),
    (SIBLING, '姉に電話した理由', ['朝、姉に電話した', '夜、姉に電話した'],
     ['朝は出発時刻を確認したかった', '夜は進み具合を聞きたかった']),
    (SEPARATE, '妹に電話した理由', ['一度目、妹に電話した／二度目、妹に電話した', '三度目、妹に電話した'],
     ['一度目は声を聞きたかった。二度目は終電の時間を聞きたかった', '三度目は忘れ物を届けたかった']),
])
def test_views_preserve_each_stated_purpose_in_action_order(records, title, labels, reasons):
    saved = _save(records)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert all(text.splitlines()[0] == title for text in (opening, brief, detail))
    assert all(not n['context'] and n['explanation'] == n['title'] for n in free['nodes'])
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == labels
    assert all(not n['context'] for n in plus['nodes'])
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', reason] for reason in reasons]
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == CONTACT_EDGE
    for label, reason, node in zip(labels, reasons, premium['nodes'], strict=True):
        for act, intent in zip(label.split('／'), reason.split('。'), strict=True):
            when, why = intent.split('は', 1)
            assert act.startswith(when + '、')
            if reason == reasons[1] and '／' in labels[0]:
                assert f"別の記録では、{why.removesuffix('たかった')}たくて、{when}に" in detail
            else:
                assert f'{act}のは、{why}からです。' in detail
            assert f'{act}のは、{why}からだ。' in node['explanation']
            assert why in brief
    if records == PHONE:
        assert '電話で祖母に確認したいことも、自分から伝えたいこともありました。' in detail
    else:
        assert '自分から伝えたいこともありました' not in detail
    assert reasons[1].split('は', 1)[1] not in opening
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)


@pytest.mark.parametrize('note', [
    '夜、姉に電話した。夜、姉に電話した。夜、姉に電話したのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。昼、姉に電話した。姉に電話したのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。夜、母に電話したのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。夜、姉にメールを送ったのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。昼、姉に電話したのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話したのは、電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。夜、姉に電話したのは、たぶん電車の時刻を聞きたかったからだ。',
    '夜、姉に電話した。夜、姉に電話したのは、母が電車の時刻を聞きたかったからだ。',
    '夜、電車の時刻を聞きたかったので、姉に電話した。実際にかけたのは友人だ。',
    '夜、電車の時刻を聞きたかったので、姉に電話した。やはり電話しなかった。',
    '「夜、電車の時刻を聞きたかったので、姉に電話した。」と聞いた。',
    '夜、電車の時刻を聞きたかったので、姉に電話したい。',
    '夜道を確認したかったので、姉に電話した。',
    '夜、姉に電話した。夜、姉に電話したのは、電車の時刻を聞きたかったからだ。夜に姉に電話した。',
    '夜、姉に電話した。夜、姉に電話したのは、電車の時刻を聞きたかったからだ。夜、姉に電話した理由は、声を聞きたかったからだ。',
    '夜、到着を知らなかったので、姉に電話した。',
    '夜、到着を知らせたかったので、兄に電話した。',
])
def test_no_ambiguous_inferred_or_retracted_timed_purpose(note):
    assert not _recorded_pairs((SIBLING[0], (note, '')), 'timed_contacts')


@pytest.mark.parametrize('mode', ['RECORDED', 'PERSON_WISH', 'DECIDED_PLAN', 'missing', 'partial', 'other', 'unknown'])
def test_only_a_complete_recorded_account_can_supply_missing_action_citations(mode):
    prepared = _prepare(PHONE)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        text = field['text']
        if field['record'] == 1:
            text = text.split('。', 2)[2]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=field['field'], quote=text)])
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[unit]))
    first = nodes[0]['units'][0]
    if mode == 'missing':
        nodes.pop(0)
    elif mode == 'partial':
        first['evidence'][0]['quote'] = '朝、祖母に電話したのは'
    elif mode == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'unknown':
        first['unknowns'] = [dict(source_field=1, source_quote='朝、祖母に電話したのは')]
    else:
        first['source_mode'] = mode
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('timed_contacts'))
    assert bool([e for e in entries if e['connection'] and e['connection'][1] == CONTACT_EDGE]) == (mode == 'RECORDED')


@pytest.mark.parametrize('when,other', [('', ''), ('夜、', '朝、')])
def test_distinct_methods_can_identify_contacts_even_without_distinct_times(when, other):
    notes = (
        (f'{when}兄に電話した。{when}兄にメールを送った。{when}兄にメールを送ったのは、明細を残したかったからだ。'
         f'{when}兄に電話したのは、修理代を確認したかったからだ。', ''),
        (f'{other}兄に手紙を送った。{other}兄に手紙を送ったのは、お礼を伝えたかったからだ。', ''))
    saved = _save(notes)
    _, brief = map_projection_for_plan(saved, 'plus')
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert '修理代を確認したかったので、兄に電話しました。' in brief
    assert '明細を残したかったので、兄にメールを送りました。' in brief
    assert '兄に電話したのは、修理代を確認したかったからです。' in detail
    assert '兄にメールを送ったのは、明細を残したかったからです。' in detail
    prefix = '夜の' if when else ''
    assert graph['nodes'][0]['context'][1] == f'{prefix}電話は修理代を確認したかった。{prefix}メールは明細を残したかった'
    assert '自分から伝えたいこともありました' not in detail
    for extra in ('兄に電話した。', '夜、兄に電話した。', '母に手紙を送った。'):
        assert not _recorded_pairs(((extra + notes[0][0], ''), notes[1]), 'timed_contacts')


def test_hour_and_period_are_preserved_even_when_both_calls_are_in_the_afternoon():
    records = (('午後2時に妻に電話した。午後4時に妻に電話した。午後2時に妻に電話したのは、迎えの時間を決めたかったからだ。'
                '午後4時に妻に電話したのは、鍵の場所を確認したかったからだ。', ''),
               ('夜に妻に電話した。夜に妻に電話したのは、到着を知らせたかったからだ。', ''))
    graph, text = map_projection_for_plan(_save(records), 'premium')
    assert graph['nodes'][0]['title'] == '午後2時、妻に電話した／午後4時、妻に電話した'
    assert '午後2時、妻に電話したのは、迎えの時間を決めたかったからです。' in text
    assert '午後4時、妻に電話したのは、鍵の場所を確認したかったからです。' in text
    assert '到着を知らせたくて、夜に妻へ電話しました。' in text
