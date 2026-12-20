"""A reason stated later in the diary must name the earlier choice unambiguously."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_adjacent_reasons import _prepared
from test_analysis_cumulative import OWNER
from test_analysis_diary_options import _options
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v24_direct_capacity_recovery import bind_reply


CONTACT = ('姉に電話した。そのあと庭の花に水をやった。姉に電話したのは、声を聞きたかったからだ。',
           '姉にメールを送った。夕飯の支度も済ませた。姉にメールを送ったのは、写真を見せたかったからだ。')
TRAVEL = ('駅から職場まで電車で行った。昼にスープを飲んだ。電車で行ったのは、雨が強かったからだ。',
          '駅から職場まで歩いて行った。帰りに封筒を買った。歩いて行ったのは、天気が良かったからだ。')
STUDY = ('自習室で数学を勉強した。帰りにパンを買った。自習室で勉強したのは、静かな場所で集中したかったからだ。',
         '自宅で数学を勉強した。午後に玄関を掃除した。自宅で勉強したのは、移動時間を省きたかったからだ。')
RELATIVE = ('朝は牛乳を飲んだ。叔父にメールを送った。歯医者の予約をした。メールを送ったのは、日程を正確に伝えたかったからだ。',
            '玄関に傘を置いた。叔父に電話をかけた。床を拭いた。電話をかけたのは、すぐに返事がほしかったからだ。')


def _save(notes, *, cited=None):
    prepared = _prepared(notes)
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            raw = packet(prepared, [[[(f['field'], s) for s in core._semantic_qualification_spans(f['text'])
                                      if cited is None or cited(s)]] for f in fields])
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
            messages = variants['restated_reasons']
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('pair,title,reasons', [
    (CONTACT, '姉への連絡方法', ['声を聞きたかった', '写真を見せたかった']),
    (TRAVEL, '駅から職場までの行き方', ['雨が強かった', '天気が良かった']),
    (STUDY, '数学を勉強した場所とその理由', ['静かな場所で集中したかった', '移動時間を省きたかった']),
    (RELATIVE, '叔父への連絡方法', ['日程を正確に伝えたかった', 'すぐに返事がほしかった']),
])
def test_preserve_two_distinct_citations_but_not_the_intervening_event_in_the_figure(pair, title, reasons):
    assert not _options(pair, 'adjacent_reasons')
    reading, = _options(pair, 'restated_reasons')
    saved = _save(pair)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert title in brief and title in detail
    assert reasons[0] in opening and reasons[1] not in opening
    assert all(not n['context'] and n['explanation'] == n['title'] for n in free['nodes'])
    assert plus['edges'] == premium['edges'] and not any(n['context'] for n in plus['nodes'])
    edge, = plus['edges']
    assert edge['label'] == OPTION_EDGE and edge['explanation'] in brief
    for index, (memo, reason, scene) in enumerate(zip(pair, reasons, reading['scenes'], strict=True)):
        action, aside, cause = core._semantic_qualification_spans(memo)[-3:]
        assert scene[0] == (dict(field=index + 1, quote=action), dict(field=index + 1, quote=cause))
        assert aside not in str(plus) + str(premium) + brief + detail
        label = action.removesuffix('。')
        node = premium['nodes'][index]
        assert node['title'] == label and node['context'] == ['選んだ理由', reason]
        assert node['explanation'] == f'{label}のは、{reason}からだ。'
        assert f'{label}のは、{reason}からです。' in detail
        assert reason + 'ので、' in brief
    assert map_projection_for_plan(saved, 'free') == (free, opening)
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('other', [
    '声を聞きたかったからだ。', '電話をしたかったからだ。', '水をやったのは、暑かったからだ。',
    '母に電話したのは、声を聞きたかったからだ。', '電話したのは、姉が声を聞きたかったからだ。',
    '電話したのは、声を聞きたかったからだと聞いた。', '電話したのは、たぶん声を聞きたかったからだ。',
    '姉に電話したのは、声を聞きたかったからかもしれない。',
    '電話したのは、声を聞きたかったからだ。間違いだった。', '姉に電話したのは、声を聞きたかったからだ。実際には電話しなかった。',
    '電話したのは、声を聞きたかったからだ。声を聞きたかったのは母だ。',
    '電話したのは、声を聞きたかったからだ。実はやっていない。', '電話したのは、声を聞きたかったからだ。それは中止した。',
    '電話したのは、声を聞きたかったからだ。電話したのは、すぐに返事がほしかったからだ。',
    '電話したのは、声を聞きたかったからだ。実はやめました。', '電話したのは、声を聞きたかったからだ。ただの創作だ。',
    '電話したのは、声を聞きたかったからだ。そう書いたのはウソだ。', '電話したのは、声を聞きたかったからだ。この部分は誤記だった。',
    '電話したのは、声を聞きたかったからだ。それは彼の発言の引用だ。',
    '姉に電話したのは、声を聞きたかったからだ。事実と違います。',
    '姉に電話したのは、声を聞きたかったからだ。そう思っただけだ。',
    '姉に電話したのは、声を聞きたかったからだ。そうしようと考えただけです。',
    '姉に電話したのは、声を聞きたかったからだ。そうするのはやめます。',
])
def test_the_explanation_cannot_qualify_a_different_action_or_lose_a_correction(other):
    assert not _options(('姉に電話した。庭に水をやった。' + other, CONTACT[1]), 'restated_reasons')


@pytest.mark.parametrize('prefix', [
    '母が姉に電話した。', '姉に電話することにした。', '姉に電話したかった。', '姉に電話できなかった。',
    '姉に電話した。妹にも電話した。', '姉に電話した。弟に電話した。', '姉に電話した。姉に電話した。',
    '姉に電話した。手紙を書いた。姉に電話した。', '友人の話。姉に電話した。', 'これは仮の話だ。姉に電話した。',
    '姉に電話した。叔母から聞いた話。', '電話したのは母だった。姉に電話した。',
])
def test_no_ambiguity_no_plan_or_report_as_an_action(prefix):
    assert not _options((prefix + '傘をたたんだ。電話したのは、声を聞きたかったからだ。', CONTACT[1]),
                        'restated_reasons')


@pytest.mark.parametrize('first,other', [
    ('駅から職場まで電車で行った。実家まで電車で行った。電車で行ったのは、雨が強かったからだ。', TRAVEL[1]),
    ('駅から職場まで電車で行った。昼食をとった。バスで行ったのは、雨が強かったからだ。', TRAVEL[1]),
    ('自習室で数学を勉強した。自習室で英語も勉強した。自習室で勉強したのは、集中したかったからだ。', STUDY[1]),
    ('自習室で数学を勉強した。夕飯を食べた。図書館で勉強したのは、集中したかったからだ。', STUDY[1]),
    ('自習室で数学を勉強した。夕飯を食べた。自習室で英語を勉強したのは、集中したかったからだ。', STUDY[1]),
])
def test_also_check_the_full_route_and_study_subject(first, other):
    assert not _options((first, other), 'restated_reasons')


@pytest.mark.parametrize('mode', [
    'separate', 'uncited', 'unrelated_plan', 'plan_before_uncited', 'uncited_abbreviation',
    'no_action', 'action_plan', 'other', 'unresolved', 'partial', 'uncited_disputed', 'conflicting_reason',
])
def test_the_reason_alone_cannot_stand_in_for_the_action(mode):
    first_note = CONTACT[0]
    if mode in ('unrelated_plan', 'plan_before_uncited'):
        first_note = first_note.replace('そのあと庭の花に水をやった。', '午後から買い物に行くことにした。')
    if mode == 'uncited_abbreviation':
        first_note = first_note.replace('姉に電話したのは', '電話したのは')
    prepared = _prepared((first_note, CONTACT[1]))
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        action, _, cause = core._semantic_qualification_spans(field['text'])
        units = [dict(source_mode='RECORDED', unknowns=[],
                      evidence=[dict(field=field['field'], quote=s)]) for s in (action, cause)]
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    first = nodes[0]
    if mode == 'no_action':
        first['units'].pop(0)
    if mode in ('uncited', 'uncited_abbreviation', 'plan_before_uncited', 'uncited_disputed'):
        first['units'].pop(1)
    if mode in ('unrelated_plan', 'plan_before_uncited'):
        first['units'].append(dict(source_mode='DECIDED_PLAN', unknowns=[],
                                   evidence=[dict(field=1, quote='午後から買い物に行くことにした。')]))
    if mode == 'partial':
        first['units'][1]['evidence'][0]['quote'] = '声を聞きたかった'
    if mode == 'uncited_disputed':
        first['units'].append(dict(source_mode='DECIDED_PLAN', unknowns=[],
                                   evidence=[dict(field=1, quote='姉に電話した。')]))
    if mode == 'conflicting_reason':
        first['units'][1]['source_mode'] = 'DECIDED_PLAN'
    if mode == 'action_plan':
        first['units'][0]['source_mode'] = 'DECIDED_PLAN'
    if mode == 'other':
        first['perspective'] = 'OBSERVED_INTERACTION'
    if mode == 'unresolved':
        first['units'][1]['unknowns'] = [dict(source_field=1, source_quote=CONTACT[0])]
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('restated_reasons'))
    eligible = mode in ('separate', 'uncited', 'unrelated_plan', 'plan_before_uncited')
    options = [e for e in entries if e['connection'] and e['connection'][1] == OPTION_EDGE]
    assert bool(options) == eligible
    if eligible:
        assert options[0]['scenes'][0][0] == (
            dict(field=1, quote='姉に電話した。'), dict(field=1, quote='姉に電話したのは、声を聞きたかったからだ。'))


def test_multiple_decisions_in_a_long_entry_do_not_replace_or_supply_the_stated_reason():
    market = ('朝、近所で開かれる手作り市の案内が届いた。売り場の地図には入口が二つあった。'
              '午前中は混むので、午後から見に行くことにした。販売するのは近くのお店だ。案内を折ってかばんにしまった。'
              '記帳台に鉛筆があった。駅で紙の切符を買った。会場までは思ったより近かった。木の器が並んでいた。'
              'お弁当箱は丸いのと四角いのの二種類だった。あとで大きさを調べてから決めることにした。'
              '向かいには手染めの布が並んでいた。')
    home = ('家を出る前に茶葉を瓶に移した。いつもの急須で入れたお茶は少し濃かった。来週からは時間を短くして蒸らすことにした。'
            '雨が降り出した。向こうの山はうっすらと白く見えた。手袋を探して引き出しを開けた。底に小さな缶があった。'
            '中には旅行で買った絵はがきが何枚か入っていた。机の上にある額に入れる一枚を選んだ。'
            'はがきの隅には小さな船の絵が描かれていた。古いきっぷも一緒にとっておくことにした。')
    aside = ('大きな振り子時計が鳴った。水色のタオルを干していると、雲の隙間から日が差した。'
             '夕飯には、冷蔵庫に残ったきのこを使うことにした。包丁を研いでから野菜を刻んだ。'
             'まな板が少し傾いていたので下に布を一枚敷いた。')
    pair = (market + '姉に電話した。' + aside + '姉に電話したのは、声を聞きたかったからだ。',
            home + '姉にメールを送った。' + aside + '姉にメールを送ったのは、写真を見せたかったからだ。')
    assert all(len(note) > 300 for note in pair)
    assert not _options(pair, 'adjacent_reasons')
    # Neither explanatory sentence appears in PLAN. A separate recorded act
    # must be independently bound before the two complete sentences are used.
    saved = _save(pair, cited=lambda s: s in ('姉に電話した。', '姉にメールを送った。'))
    for tier in ('free', 'plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert all(word not in text + str(graph) for word in ('手作り市', '茶葉', '振り子時計', 'きのこ', 'まな板'))
        assert '声を聞きたかった' in text and ('写真を見せたかった' in text) == (tier != 'free')
    # A competing call outside the cited part still vetoes an ambiguous abbreviation.
    assert not _options((pair[0].replace('姉に電話したのは', '妹に電話した。電話したのは'), pair[1]),
                        'restated_reasons')


@pytest.mark.parametrize('variant', ['full_predicate', 'missing_ending', 'only_subject', 'different_event', 'wish'])
def test_citation_after_the_comma_needs_the_complete_predicate_and_unambiguous_original(variant):
    prepared = _prepared(TRAVEL)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        action, event, reason = core._semantic_qualification_spans(field['text'])
        target, predicate = reason.split('、')
        fragment = {'missing_ending': predicate.removesuffix('からだ。'), 'only_subject': target,
                    'different_event': event}.get(variant, predicate.rstrip('。'))
        units = [dict(source_mode='RECORDED', unknowns=[],
                      evidence=[dict(field=field['field'], quote=s)]) for s in (action, fragment)]
        if variant == 'wish':
            units[1]['source_mode'] = 'PERSON_WISH'
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('restated_reasons'))
    options = [entry for entry in entries if entry['connection'] and entry['connection'][1] == OPTION_EDGE]
    assert bool(options) == (variant == 'full_predicate')


def test_mixed_polite_form_and_directly_named_reason_keep_the_specific_route():
    pair = ('私は職場から家までバスで帰りました。夕方には花を買いました。バスで帰った理由は荷物が重かったからです。',
            '天気が良かったので、職場から家まで歩いて帰りました。')
    axis, = _options(pair, 'restated_reasons')
    assert axis['visible']['description'] == (
        '荷物が重かったので、職場から家までバスで帰りました。天気が良かったので、職場から家まで歩いて帰りました。')
    assert axis['scenes'][0][2] == '職場から家までバスで帰ったのは、荷物が重かったからです。'
    assert not _options((pair[0].replace('バスで帰った理由', '電車で帰った理由'), pair[1]), 'restated_reasons')


@pytest.mark.parametrize('variant', [
    'whole', 'short', 'changed', 'wish', 'missing_before', 'missing_after', 'different_speaker',
    'additional_omission', 'negated', 'different_trip', 'only_predicate', 'unresolved', 'planned',
])
def test_single_gap_between_recorded_passages_requires_a_full_exact_restatement(variant):
    before = '店の閉まる時刻を手帳に書いた。'
    action = '会社から自宅までバスで帰った。'
    after = '家に着くと玄関に宅配の不在票があった。'
    unrelated = '夕食は雑炊に決めた。'
    reason = '会社から自宅までバスで帰ったのは、荷物が重かったからだ。'
    if variant == 'short':
        reason = 'バスで帰ったのは、荷物が重かったからだ。'
    if variant == 'changed':
        reason = reason.replace('自宅', '実家')
    gap = dict(additional_omission='靴を磨いた。', different_speaker='母がバスで帰った。',
               negated='実際には帰らなかった。', different_trip='そのあと駅から自宅まで歩いて帰った。')
    pair = (before + action + gap.get(variant, '') + after + unrelated + reason,
            '会社から自宅まで歩いて帰った。電球を交換した。会社から自宅まで歩いて帰ったのは、少し運動したかったからだ。')
    prepared = _prepared(pair)
    material = json.loads(prepared.material_json)
    quotes = [before, after, unrelated + reason]
    if variant == 'only_predicate':
        quotes[-1] = '荷物が重かったからだ。'
    if variant in ('missing_before', 'missing_after'):
        quotes.remove(before if variant == 'missing_before' else after)
    nodes = []
    for n, citations in enumerate([quotes, core._semantic_qualification_spans(pair[1])], 1):
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=n, quote=q)]) for q in citations]
        nodes.append(dict(node_id=f'n{n}', perspective='SELF', units=units))
    if variant in ('wish', 'planned'):
        nodes[0]['units'][-1]['source_mode'] = 'PERSON_WISH' if variant == 'wish' else 'DECIDED_PLAN'
    if variant == 'unresolved':
        nodes[0]['units'][-1]['unknowns'] = [dict(source_field=1, source_quote=reason)]
    readings = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('restated_reasons'))
    options = [e for e in readings if e['connection'] and e['connection'][1] == OPTION_EDGE]
    assert bool(options) == (variant == 'whole')
    if options:
        assert options[0]['scenes'][0][0] == (dict(field=1, quote=action), dict(field=1, quote=reason))
        assert '雑炊' not in str(options[0]['visible'])
