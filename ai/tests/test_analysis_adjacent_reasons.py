"""Two adjoining diary sentences need an explicit causal link and the same actor."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_diary_options import _options
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v24_direct_capacity_recovery import bind_reply


TRAVEL = ('朝はラジオを聞いた。駅から自宅までタクシーで帰った。雨が強かったからだ。夜はお茶を飲んだ。',
          '夕方に図書館を出た。駅から自宅まで歩いて帰った。少し運動したかったからだ。家で本を読んだ。')
CONTACT = ('朝は駅まで走った。弟に電話をかけた。すぐに返事がほしかったからだ。夜は音楽を聴いた。',
           '昼はうどんを食べた。弟にメールを送った。写真を見せたかったからだ。夕方は散歩した。')
STUDY = ('昼休みに資料を確認した。静かな場所で集中したかった。だから、図書館で英語を勉強した。夕方にスーパーに寄った。',
         '朝は台所を片づけた。移動時間を省きたかった。だから、自宅で英語を勉強した。夜は友人と食事をした。')


def _prepared(notes):
    snapshot = source_snapshot(len(notes), tier='plus')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='', category=['生活'])
    return maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')


def _saved(notes):
    prepared = _prepared(notes)
    fields = json.loads(prepared.material_json)['fields']
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            raw = packet(prepared, [[[(field['field'], sentence)
                        for sentence in core._semantic_qualification_spans(field['text'])]] for field in fields])
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
            messages = variants['adjacent_reasons']
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('pair,title,actions,reasons', [
    (TRAVEL, '駅から自宅までの帰り方', ['駅から自宅までタクシーで帰った', '駅から自宅まで歩いて帰った'],
     ['雨が強かった', '少し運動したかった']),
    (CONTACT, '弟への連絡方法', ['弟に電話をかけた', '弟にメールを送った'],
     ['すぐに返事がほしかった', '写真を見せたかった']),
    (STUDY, '英語を勉強した場所とその理由', ['図書館で英語を勉強した', '自宅で英語を勉強した'],
     ['静かな場所で集中したかった', '移動時間を省きたかった']),
])
def test_two_sentences_survive_all_three_phases_and_plan_projection(pair, title, actions, reasons):
    assert not _options(pair)
    saved = _saved(pair)
    free, entry = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert reasons[0] in entry and reasons[1] not in entry
    assert all(not node['context'] and node['explanation'] == node['title'] for node in free['nodes'])
    assert title in brief and title in detail
    assert plus['edges'] == premium['edges']
    edge, = plus['edges']
    assert edge['label'] == OPTION_EDGE and edge['explanation'] in brief
    for graph in (plus, premium):
        assert [node['title'] for node in graph['nodes']] == actions
        assert [node['explanation'] for node in graph['nodes']] == [
            ''.join(core._semantic_qualification_spans(memo)[1:3]) for memo in pair]
    assert not any(node['context'] for node in plus['nodes'])
    assert [node['context'] for node in premium['nodes']] == [['選んだ理由', reason] for reason in reasons]
    for memo, action, reason in zip(pair, actions, reasons, strict=True):
        first, _, _, last = core._semantic_qualification_spans(memo)
        assert first not in brief + detail and last not in brief + detail
        assert reason + 'ので、' in brief and f'{action}のは、{reason}からです。' in detail
    assert '返事が来た' not in detail and '集中できた' not in detail
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('pair,title', [
    (('父に電話した。なぜなら、声を聞きたかったからです。', '父にメールを送った。理由は写真を送りたかったからだ。'),
     '父への連絡方法'),
    (('会社まで電車で行きました。雨が降っていたからです。', '運動したかった。そのため、会社まで自転車で行った。'),
     '会社までの行き方'),
    (('兄にメールを送った。写真を送りたかったためだ。', '声を聞きたかったので、兄に電話した。'),
     '兄への連絡方法'),
    (('職場で資料をまとめた。静かだったためです。', '集中したかった。なので家で資料をまとめた。'),
     '資料をまとめた場所とその理由'),
    (('進路について悩んだ。先生に相談した。授業の内容を知りたかったからだ。',
      '進路のことで迷った。気持ちを整理したかった。だから、友人に相談した。'), '進路について相談した相手'),
])
def test_same_topic_can_match_across_word_order_and_formality(pair, title):
    result, = _options(pair, 'adjacent_reasons')
    assert result['visible']['title'] == title
    assert [s[2] for s in result['scenes']] == list(pair)


@pytest.mark.parametrize('bad', [
    '弟に電話をかけた。すぐに返事がほしかった。', 'すぐに返事がほしかった。弟に電話をかけた。',
    '弟に電話をかけた。夕食を食べた。すぐに返事がほしかったからだ。',
    '弟に電話をかけた。映画を観た。すぐに返事がほしかったからだ。映画を観た。',
    '姉が弟に電話をかけた。すぐに返事がほしかったからだ。',
    '弟に電話をかけた。姉がすぐに返事を聞きたかったからだ。',
    '弟に電話をかけなかった。すぐに返事がほしかったからだ。',
    '弟に電話をかけたかった。すぐに返事がほしかったからだ。',
    '弟に電話をかけた。すぐに返事がほしかったからかもしれない。',
    '弟に電話をかけた。たぶんすぐに返事がほしかったからだ。',
    '弟に電話をかけた。きっと疲れていたからだ。',
    '弟に電話をかけた。すぐに返事がほしかったからだと聞いた。',
    '友人の話だ。弟に電話をかけた。すぐに返事がほしかったからだ。',
    '「弟に電話をかけた。すぐに返事がほしかったからだ」と言われた。',
    '弟に電話をかけた。すぐに返事がほしかったからだ。訂正、電話したのは姉だ。',
    '弟に電話をかけた。すぐに返事がほしかったからだ。実際には電話していない。',
    '弟に電話をかけた。すぐに返事がほしかったからだ。声を聞きたかったからだ。',
    '友人に電話をかけた。すぐに返事がほしかったからだ。',
    'すぐに返事がほしかった。だから、弟に電話をかけようと思った。',
    'すぐに返事がほしかった。だから、姉が弟に電話をかけた。',
])
def test_neither_neighbourhood_nor_another_speaker_proves_a_personal_reason(bad):
    assert not _options((bad, CONTACT[1]), 'adjacent_reasons')


@pytest.mark.parametrize('mode', ['separate', 'wish_reason', 'wish_action', 'missing_reason', 'missing_action', 'other', 'unknown'])
def test_separate_citations_distinguish_the_wish_from_the_action(mode):
    prepared = _prepared(CONTACT)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        _, act, cause, _ = core._semantic_qualification_spans(field['text'])
        units = [dict(source_mode='RECORDED', unknowns=[],
                      evidence=[dict(field=field['field'], quote=sentence.rstrip('。'))])
                 for sentence in (act, cause)]
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    first = nodes[0]
    if mode.startswith('wish'):
        first['units'][int(mode == 'wish_reason')]['source_mode'] = 'PERSON_WISH'
    if mode.startswith('missing'):
        first['units'].pop(int(mode == 'missing_reason'))
    if mode == 'other':
        first['perspective'] = 'OBSERVED_INTERACTION'
    if mode == 'unknown':
        first['units'][1]['unknowns'] = [dict(source_field=1, source_quote=CONTACT[0])]
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('adjacent_reasons'))
    options = [entry for entry in entries if entry['connection'] and entry['connection'][1] == OPTION_EDGE]
    assert bool(options) == (mode in ('separate', 'wish_reason'))


def test_interleaved_diaries_use_the_same_evidence_in_text_and_figure():
    saved = _saved((TRAVEL[0], CONTACT[0], TRAVEL[1], CONTACT[1]))
    plus, _ = map_projection_for_plan(saved, 'plus')
    premium, _ = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 2 and plus['edges'] == premium['edges']
    by_id = {node['node_ref']: node['explanation'] for node in premium['nodes']}
    edges = {(by_id[edge['from_ref']], by_id[edge['to_ref']]) for edge in plus['edges']}
    assert edges == {tuple(''.join(core._semantic_qualification_spans(memo)[1:3]) for memo in pair)
                     for pair in (TRAVEL, CONTACT)}


def test_polite_reason_is_retained_verbatim_without_double_sentence_endings():
    pair = ('声を聞きたかったです。だから、父に電話をかけました。',
            '写真を見せたかったです。そのため、父にメールを送りました。')
    saved = _saved(pair)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert [node['explanation'] for node in plus['nodes']] == list(pair)
    assert '声を聞きたかったので、父に電話をかけました。' in brief
    assert '父にメールを送ったのは、写真を見せたかったからです。' in detail
    assert [node['context'][1] for node in premium['nodes']] == ['声を聞きたかった', '写真を見せたかった']


@pytest.mark.parametrize('variation', ['exact', 'missing_action', 'missing_reason', 'unknown', 'partial_wish',
                                      'other_node', 'reversed', 'plan', 'other_actor', 'not_a_desire'])
def test_wish_unit_may_only_repeat_a_complete_separately_recorded_pair(variation):
    notes = TRAVEL if variation == 'not_a_desire' else (
        '午前中に洗濯物を干した。父にメールを送った。地図を送りたかったからだ。夜はスープを作った。',
        '昼はコーヒーを飲んだ。父に電話した。直接声を聞きたかったからだ。午後は庭で花を植えた。')
    prepared = _prepared(notes)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        roots = [dict(field=field['field'], quote=sentence.rstrip('。'))
                 for sentence in core._semantic_qualification_spans(field['text'])]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=roots)
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[unit]))
    recorded = nodes[0]['units'][0]
    wish = dict(source_mode='PERSON_WISH', unknowns=[], evidence=recorded['evidence'][1:3])
    nodes[0]['units'].append(wish)
    if variation == 'missing_action':
        recorded['evidence'].pop(1)
    if variation == 'missing_reason':
        recorded['evidence'].pop(2)
    if variation == 'unknown':
        wish['unknowns'] = [dict(source_field=1, source_quote=notes[0])]
    if variation == 'partial_wish':
        wish['evidence'].pop()
    if variation == 'other_node':
        nodes[0]['units'].pop()
        nodes.append(dict(node_id='n3', perspective='SELF', units=[wish]))
    if variation == 'reversed':
        wish['evidence'].reverse()
    if variation == 'plan':
        recorded['source_mode'] = 'DECIDED_PLAN'
    if variation == 'other_actor':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('adjacent_reasons'))
    options = [entry for entry in entries if entry['connection'] and entry['connection'][1] == OPTION_EDGE]
    assert bool(options) == (variation == 'exact')
