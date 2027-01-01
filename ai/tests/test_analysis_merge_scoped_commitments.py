"""Keep explicit scoped choices through current history synthesis and plan projection."""
import asyncio
from dataclasses import replace
import hashlib
from itertools import combinations
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException

import analysis_cumulative_service as service
import analysis_merge_wire as wire
import analysis_model_source as model_source
import analysis_semantic_map as maps
from analysis_plan_source_choices import WholeMapTitle
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_cumulative import OWNER, source_snapshot
import health_consent_guard as guard
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v24_direct_capacity_recovery import bind_reply, stage_resume_storage


THOUGHTS = ('無理なく対応できる範囲を先に伝えようと思いました。',
            '自分が担当できる部分を先に伝えて分担が決まり、安心しました。')
ACCEPTED = '友人も承諾したので、荷物の片づけだけを引き受けました。'
DIVIDED = '今回は飾りつけまで対応できると伝えて、受付は先輩に頼みました。'

CHOICE_RECORDS = (
    '引き出しに入ったので、私は裁縫箱を選んだ。',
    '引き出しに入らなかったので、私は裁縫箱を選ばなかった。',
    '列の案内を分担できたので、私は募金受付を引き受けた。',
    '列の案内を分担できなかったので、私は募金受付を引き受けなかった。',
    '返金の条件が確認できたので、私は夜行バスの切符を買った。',
    '返金の条件が確認できなかったので、私は夜行バスの切符を買わなかった。',
)


@pytest.mark.parametrize('variation', ['written', 'other-actor', 'wish', 'other-item', 'other-demonstrative', 'other-placement'])
def test_grouped_merge_reads_shelf_height_from_two_completed_choices(variation):
    accepted = '棚に並べられる高さだったので、私は丸い鉢を選びました。'
    refused = '丸い鉢は棚に並べられる高さではなかったので、私はその鉢を選びませんでした。'
    replacements = {
        'other-actor': ('私は', '姉は'),
        'wish': ('選びませんでした', '選びたくありませんでした'),
        'other-item': ('その鉢を', '四角い鉢を'),
        'other-demonstrative': ('その鉢を', 'その箱を'),
        'other-placement': ('棚に', '窓辺に'),
    }
    if variation in replacements:
        refused = refused.replace(*replacements[variation])
    fields = [dict(field=i, record=i, field_path='memo', text=quote, source_role='ORIGINAL_INPUT',
                   fragment_is_complete_field=True)
              for i, quote in enumerate((accepted, refused), 1)]
    nodes = [dict(node_id=f'n{field["field"]}', node_kind='CHOICE_OUTPUT', title=field['text'],
        perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
            evidence=[dict(field=field['field'], quote=field['text'])])]) for field in fields]
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    result = core._v3_read_grouped_merge_choices(prepared, dict(fields=fields, field_manifest=fields), nodes, retained)
    if variation != 'written':
        assert result == retained == []
        return
    axis, = result
    assert axis['title'] == '丸い鉢を選ぶ条件'
    assert '棚に並べられる高さかどうか' in axis['criterion']
    assert '棚に並べられる高さではなかったので、丸い鉢を選びませんでした。' in axis['description']
    assert axis['node_refs'] == ['n1', 'n2']
    _, proof = retained[0]
    assert len(proof['witnessed_grouped_merge_choices']['edges']) == 1


@pytest.mark.parametrize('variation', [
    'written', 'earlier-action', 'earlier-hypothetical', 'earlier-report',
    'other-actor', 'wish', 'unselected', 'contradiction', 'withdrawn', 'hypothetical', 'admitted-axis',
    'admitted-axis-with-edge', 'admitted-axis-unmapped-edge',
])
def test_grouped_merge_keeps_a_completed_action_inside_a_long_original(variation):
    condition = '作業の終わりに別の人が戸締まりを担当できた'
    target = '会場の案内札を貼る係'
    accepted = f'{condition}ので、私は{target}を引き受けました。'
    refused = f'{condition.removesuffix("た")}なかったので、私は{target}を引き受けませんでした。'
    if variation == 'other-actor':
        accepted = accepted.replace('私は', '姉は')
    if variation == 'wish':
        accepted = accepted.replace('引き受けました', '引き受けたいと思いました')
    qualification = {'withdrawn': '先ほど書いたのは誤りでした。',
                     'hypothetical': 'これは実際に起きたことではなく、次回こうしたいと考えた話です。'}
    preceding = {'earlier-action': '午前中は会場で机を並べました。\n',
                 'earlier-hypothetical': '以下は次回に向けた仮定です。\n',
                 'earlier-report': 'これは姉から聞いた話です。\n'}.get(variation, '')
    long_action = preceding + accepted + '\n' + qualification.get(variation, '') + '\nその日の作業に使った材料も記録しておきました。' * 50
    if variation == 'contradiction':
        long_action += f'\n{condition}ので、私は{target}を引き受けませんでした。'
    fields = [dict(field=i, record=i, field_path='memo_action', text=text, source_role='ORIGINAL_INPUT',
                   fragment_is_complete_field=True) for i, text in enumerate((long_action, refused), 1)]
    nodes = [dict(node_id=f'n{i}', node_kind='CHOICE_OUTPUT', title=quote, perspective='SELF',
                  units=[dict(source_mode=mode, unknowns=[], evidence=[dict(field=i, quote=quote)])])
             for i, (quote, mode) in enumerate(((accepted, 'PERSON_JUDGMENT'), (refused, 'RECORDED')), 1)]
    start = len(preceding)
    leaf_roots = [] if variation == 'unselected' else [dict(field=1, quote=accepted, scalar_range=[start, start + len(accepted)])]
    admitted, existing_edges = [], []
    if variation.startswith('admitted-axis'):
        pot_choices = ('棚に置ける高さだったので、私は丸い鉢を選びました。',
                       '丸い鉢は棚に置ける高さではなかったので、私はその鉢を選びませんでした。')
        for i, quote in enumerate(pot_choices, 3):
            fields.append(dict(field=i, record=i, field_path='memo', text=quote,
                               source_role='ORIGINAL_INPUT', fragment_is_complete_field=True))
            nodes.append(dict(node_id=f'n{i}', node_kind='CHOICE_OUTPUT', title=quote, perspective='SELF',
                              units=[dict(source_mode='RECORDED', fact=quote, unknowns=[],
                                          evidence=[dict(field=i, quote=quote)])]))
        criterion = '二つの場面では、棚に置ける高さかどうかで丸い鉢を選ぶかが分かれました。'
        authored = dict(scope='across_records', title='棚に置ける丸い鉢', criterion=criterion,
                        description=criterion + ''.join(pot_choices), node_refs=['n3', 'n4'])
        admitted.append((authored, dict(anchors=['n3.u1.e1', 'n4.u1.e1'], decision_factor='棚に置ける高さ')))
        if variation.endswith('-edge'):
            other_ref = 'n4' if variation == 'admitted-axis-with-edge' else 'n1'
            existing_edges.append(dict(**{'from': 'n3', 'to': other_ref}, from_unit='n3.u1',
                to_unit=f'{other_ref}.u1', relation_kind='SHARED_MEANING', label='丸い鉢を選んだ場面の記録を比べる'))
            if other_ref == 'n1':
                # The original grouped node had a different semantic kind from
                # the exact complete choice recovered from that record.
                nodes[0]['node_kind'] = 'SELF_POSITION'
    material = dict(fields=fields, field_manifest=fields, leaf_source_index=leaf_roots)
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    axes = core._v3_read_grouped_merge_choices(prepared, material, nodes, retained, admitted=admitted,
                                               existing_edges=existing_edges)
    if variation not in {'written', 'earlier-action', 'admitted-axis', 'admitted-axis-with-edge'}:
        assert axes == retained == []
        return

    if admitted:
        assert axes.pop(0) == authored
    axis, = axes
    assert f'{target}を引き受ける条件' == axis['title']
    assert condition + 'かどうか' in axis['criterion']
    assert '戸締まりを担当できなかったので' in axis['description']
    assert f'{target}を引き受けませんでした。' in axis['description']
    group = retained[0][1]['witnessed_grouped_merge_choices']
    assert [w['units'][0]['evidence'][0]['quote'] for w in group['nodes'][:2]] == [accepted, refused]
    edge, = (edge for edge in group['edges'] if {edge['from'], edge['to']} == {'n1', 'n2'})
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST' and len(edge['label']) <= 80
    if existing_edges:
        carried, = [edge for edge in group['edges'] if edge['relation_kind'] == 'SHARED_MEANING']
        assert carried['from'] == 'n3' and carried['to'] == 'n4'
        assert carried['label'] == existing_edges[0]['label']
        assert carried['explanation'] == '\n'.join(pot_choices)
    assert material['fields'][0]['text'] == long_action


@pytest.mark.parametrize(('positive_condition', 'negative_condition', 'opposite_outcome', 'expected'), [
    ('返す時刻を夕方までと決められた', '返す時刻が決まらなかった', False, True),
    ('返す時刻を午後3時までと決められた', '返す時刻が決まらなかった', False, True),
    ('返す時刻を午後3時までと決められた', '返す時刻が決まらなかった', True, False),
    ('返す時刻を午後3時にしたものの予算が余った', '返す時刻を午後3時にしたものの予算が足りなかった', False, False),
    ('返す時刻を夕方までと決められた', '返す場所が決まらなかった', False, False),
    ('返す時刻を夕方までと決められた', '返す時刻が決まらなかった', True, False),
    ('返す時刻を指定されたものの予算が余った', '返す時刻を指定されたものの予算が足りなかった', False, False),
])
def test_merge_can_compare_explicit_choices_bound_to_the_same_written_deadline(
        positive_condition, negative_condition, opposite_outcome, expected):
    quotes = (positive_condition + 'ので、私はフィルムカメラの貸し出しを引き受けました。',
              negative_condition + 'ので、私はフィルムカメラの貸し出しを引き受けませんでした。')
    fields = [dict(field=index, source_role='ORIGINAL_INPUT', field_path=path, text=quote)
              for index, (path, quote) in enumerate(zip(('memo', 'memo_action'), quotes, strict=True), 1)]
    sentences = core._semantic_display_sentences({'fields': fields})
    cases = []
    for field in fields:
        index = field['field']
        target, choice, plain, ending = core._original_complete_choice(field, field['text'], sentences)
        assert target == 'フィルムカメラの貸し出し'
        cases.append((f'n{index}', f'n{index}.u1.e1', field['text'], choice, plain, ending))

    assert core._matching_original_choice_pairs(cases) == ()
    contradictions = [(positive_condition, '引き受けなかった')] if opposite_outcome else []
    pairs = core._matching_original_choice_pairs(cases, godan=True, other_outcomes=contradictions)
    if expected:
        assert pairs == ((*cases, '引き受ける', '返す時刻', '返す時刻が決まったかどうか'),)
        conditions_and_choices = tuple(case[3] for case in cases)
        assert core._v3_choice_contrast_edge(['n1', 'n2'], conditions_and_choices, []) is None
        edge = core._v3_choice_contrast_edge(['n1', 'n2'], conditions_and_choices, [], compact=True)
        assert edge['label'] == '／'.join(f'{condition}→{action}' for condition, action, *_ in conditions_and_choices)
    else:
        assert pairs == ()


@pytest.mark.parametrize('variant', ['recorded', 'other-record', 'fragment', 'wish', 'missing-condition'])
def test_grouped_merge_recovers_a_choice_complete_in_its_own_action_field(variant):
    complete_refusal = '返す時刻が決まらなかったので、私はフィルムカメラの貸し出しを引き受けませんでした。'
    refusal = '私はフィルムカメラの貸し出しを引き受けませんでした。' if variant == 'missing-condition' else complete_refusal
    agreement = '返す時刻を午後3時までと決められたので、私はフィルムカメラの貸し出しを引き受けました。'
    thought = '以前からの知人に週末だけ貸してほしいと頼まれました。'
    fields = [
        dict(field=1, record=3 if variant == 'other-record' else 1, field_path='memo', text=thought),
        dict(field=2, record=1, field_path='memo_action', text=refusal),
        dict(field=3, record=2, field_path='memo', text=agreement),
    ]
    for field in fields:
        field.update(source_role='ORIGINAL_INPUT',
                     fragment_is_complete_field=not (field['field'] == 2 and variant == 'fragment'))
    nodes = [
        dict(node_id='n1', perspective='SELF', units=[dict(
            source_mode='PERSON_WISH' if variant == 'wish' else 'RECORDED', unknowns=[],
            evidence=[dict(field=1, quote=thought), dict(field=2, quote=refusal)])]),
        dict(node_id='n2', perspective='SELF', units=[dict(
            source_mode='RECORDED', unknowns=[], evidence=[dict(field=3, quote=agreement)])]),
    ]
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    result = core._v3_read_grouped_merge_choices(prepared, dict(fields=fields, field_manifest=fields), nodes, retained)
    if variant != 'recorded':
        assert result == retained == []
        return

    axis, = result
    assert axis['scope'] == 'across_records'
    assert set(axis['node_refs']) == {'n1', 'n2'}
    assert '返す時刻が決まったかどうか' in axis['criterion']
    assert '引き受けました' in axis['description'] and '引き受けませんでした' in axis['description']
    group = retained[0][1]['witnessed_grouped_merge_choices']
    assert [node['units'][0]['evidence'][0]['quote'] for node in group['nodes']] == [refusal, agreement]
    edge, = group['edges']
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST'


@pytest.mark.parametrize('variant', [
    'written', 'other-object', 'other-container', 'wish', 'fits-but-refused', 'does-not-fit-but-accepted',
])
def test_grouped_merge_compares_two_choices_linked_to_written_container_fit(variant):
    accepted = '焼き物の教室で、道具箱に入る長さだったので、私は持ち手の長いへらを選びました。'
    refused = '持ち手の長いへらは道具箱に入らなかったので、私はそのへらを選びませんでした。'
    if variant == 'other-object':
        refused = refused.replace('持ち手の長いへらは', '持ち手の短いへらは')
    if variant == 'other-container':
        refused = refused.replace('道具箱', '筆箱')
    if variant == 'wish':
        refused = refused.replace('選びませんでした', '選ばないつもりです')
    quotes = [accepted, refused]
    if variant == 'fits-but-refused':
        quotes.append(accepted.replace('選びました', '選びませんでした'))
    if variant == 'does-not-fit-but-accepted':
        quotes.append(refused.replace('選びませんでした', '選びました'))
    fields = [dict(field=i, record=i, field_path='memo', source_role='ORIGINAL_INPUT', text=quote,
                   fragment_is_complete_field=True) for i, quote in enumerate(quotes, 1)]
    nodes = [dict(node_id=f'n{i}', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
        evidence=[dict(field=i, quote=quote)])]) for i, quote in enumerate(quotes[:2], 1)]
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    result = core._v3_read_grouped_merge_choices(prepared, dict(fields=fields, field_manifest=fields), nodes, retained)
    if variant != 'written':
        assert result == retained == []
        return

    axis, = result
    assert axis['scope'] == 'across_records' and axis['node_refs'] == ['n1', 'n2']
    assert '道具箱に入るかどうか' in axis['criterion']
    assert '焼き物の教室で、道具箱に入る長さだったので' in axis['description']
    assert '持ち手の長いへらを選びませんでした' in axis['description']
    group = retained[0][1]['witnessed_grouped_merge_choices']
    assert [node['units'][0]['evidence'][0]['quote'] for node in group['nodes']] == quotes
    edge, = group['edges']
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
    assert '道具箱に入らなかった' in edge['label']


@pytest.mark.parametrize('variant', [
    'written', 'another_item', 'reported_speaker', 'future_choice', 'duplicate_quote',
    'nested_quote', 'different_range', 'fragment', 'unselected', 'competing_complete_choices', 'different_condition',
])
def test_grouped_merge_keeps_an_exact_completed_loan_from_a_long_original(variant):
    quote = '土曜の午後2時までに返せると確かめられたので、私は映写機を貸しました。'
    context = ('上映会の入り口に、雨で濡れた案内を置く机がありました。'
               '会場の座席を整えて開く時間を書きました。金曜は照明が暗く、紙の色を別にしておきました。'
               '入り口から映像を見る場所までは離れていたので、電源の位置は会場係に先に伝えました。'
               '出る前に受付の鍵を所定の場所に戻しました。')
    if variant == 'another_item':
        quote = quote.replace('映写機', '投影幕')
    if variant == 'reported_speaker':
        quote = quote.replace('私は', '母は')
    if variant == 'future_choice':
        quote = quote.replace('貸しました', '貸すつもりです')
    accepted = '返す時刻を夕方までと決められたので、私は映写機の貸し出しを引き受けました。'
    refused = '返す時刻が決まらなかったので、私は映写機の貸し出しを引き受けませんでした。'
    if variant == 'different_condition':
        accepted, refused = (sentence.replace('返す時刻', '渡す時刻') for sentence in (accepted, refused))
    action = quote + context
    if variant == 'duplicate_quote':
        action += quote
    elif variant == 'nested_quote':
        action = '母は「' + quote + '」と話しました。' + context
    elif variant == 'competing_complete_choices':
        action += quote.replace('土曜', '月曜')
    roots = []
    if variant != 'unselected':
        offset = action.index(quote) + (variant == 'different_range')
        roots.append(dict(field=3, quote=quote, scalar_range=[offset, offset + len(quote)]))
    if variant == 'competing_complete_choices':
        second = quote.replace('土曜', '月曜')
        roots.append(dict(field=3, quote=second, scalar_range=[len(action) - len(second), len(action)]))
    fields = [dict(field=i, record=i, field_path='memo_action' if i == 3 else 'memo',
        source_role='ORIGINAL_INPUT', text=text, fragment_is_complete_field=(i != 3 or variant != 'fragment'))
        for i, text in enumerate((accepted, refused, action), 1)]
    nodes = [dict(node_id=f'n{i}', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
        evidence=[dict(field=i, quote=text)])]) for i, text in enumerate((accepted, refused, context), 1)]
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    axis, = core._v3_read_grouped_merge_choices(prepared, dict(fields=fields, field_manifest=fields,
        leaf_source_index=roots), nodes, retained)
    assert axis['scope'] == 'across_records'
    factor = '渡す時刻' if variant == 'different_condition' else '返す時刻'
    assert f'{factor}が決まったかどうか' in axis['criterion']
    group = retained[0][1]['witnessed_grouped_merge_choices']
    _, proof = group['bindings'][0]
    if variant != 'written':
        assert axis['node_refs'] == ['n1', 'n2']
        assert len(group['edges']) == 1 and group['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
        assert 'witnessed_same_choice_pair' not in proof
        return

    assert axis['description'].endswith(f'別の場面では、{quote}')
    assert axis['node_refs'] == ['n1', 'n2', 'n3']
    assert proof['witnessed_original_choice_pairs'] == [['n1.u1.e1', 'n2.u1.e1']]
    assert proof['witnessed_same_choice_pair'] == ['n1.u1.e1', 'n3.u1.e1']
    assert group['nodes'][2]['units'][0]['evidence'] == [dict(field=3, quote=quote)]
    assert [edge['relation_kind'] for edge in group['edges']] == ['CONTEXT_CONTRAST', 'SHARED_MEANING']
    assert group['edges'][1]['explanation'].endswith(quote)


@pytest.mark.parametrize('variant', [
    'written', 'direct_realization', 'unpunctuated_realization', 'denied_realization',
    'other_actor', 'reported_speaker', 'wish', 'plan', 'ordinary_record',
    'partial_field', 'different_condition', 'different_choice_factor', 'competing_reflection',
])
def test_grouped_merge_links_only_own_complete_lending_reflection(variant):
    accepted = '返す時刻を夕方までと決められたので、私は映写機の貸し出しを引き受けました。'
    refused = '返す時刻が決まらなかったので、私は映写機の貸し出しを引き受けませんでした。'
    reflection = '大切な物でも、返す時刻を自分で確認できると、わたしは安心して貸せることに気づいた。'
    if variant == 'direct_realization':
        reflection = reflection.replace('ことに気づいた。', 'と気づきました。')
    elif variant == 'unpunctuated_realization':
        reflection = reflection.removesuffix('。')
    elif variant == 'denied_realization':
        reflection = reflection.replace('ことに気づいた。', 'とは気づきませんでした。')
    elif variant == 'other_actor':
        reflection = reflection.replace('わたしは', '母は')
    elif variant == 'reported_speaker':
        reflection = f'先輩が「{reflection}」と話した。'
    elif variant == 'different_condition':
        reflection = reflection.replace('返す時刻', '返す場所')
    elif variant == 'different_choice_factor':
        accepted, refused = (line.replace('返す時刻', '渡す時刻') for line in (accepted, refused))
    notes = [accepted, refused, reflection]
    if variant == 'competing_reflection':
        notes.append(reflection.replace('安心して', '気持ちよく'))
    fields = [dict(field=i, record=i, field_path='memo', source_role='ORIGINAL_INPUT', text=note,
                   fragment_is_complete_field=i != 3 or variant != 'partial_field')
              for i, note in enumerate(notes, 1)]
    records = [dict(record=i, recorded_at='2026-10-01T22:08:00', selected_emotions=['自己理解'])
               for i in range(3, len(notes) + 1)] if variant != 'ordinary_record' else []
    source_modes = {'wish': 'PERSON_WISH', 'plan': 'DECIDED_PLAN'}
    nodes = [dict(node_id=f'n{i}', perspective='SELF', units=[dict(
        source_mode=source_modes.get(variant, 'RECORDED') if i == 3 else 'RECORDED', unknowns=[],
        evidence=[dict(field=i, quote=note)])]) for i, note in enumerate(notes, 1)]
    prepared = SimpleNamespace(active_source_updates=False, map_correction_sources_json=None,
                               prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    retained = []
    axis, = core._v3_read_grouped_merge_choices(prepared, dict(fields=fields, field_manifest=fields,
        records=records), nodes, retained)
    group = retained[0][1]['witnessed_grouped_merge_choices']
    _, proof = group['bindings'][0]
    assert proof['anchors'] == ['n1.u1.e1', 'n2.u1.e1']
    assert group['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
    if variant not in {'written', 'direct_realization', 'unpunctuated_realization'}:
        assert reflection not in axis['description'] and axis['node_refs'] == ['n1', 'n2']
        assert 'witnessed_grouped_self_report' not in proof and len(group['edges']) == 1
        return

    assert axis['node_refs'] == ['n1', 'n2', 'n3']
    assert f'2026年10月2日の記録では、自己理解として「{reflection.removesuffix("。")}」' in axis['description']
    supported = group['nodes'][2]
    assert supported['node_kind'] == 'SELF_POSITION'
    root = dict(field=3, quote=reflection)
    assert supported['units'] == [dict(evidence=[root], source_mode='PERSON_JUDGMENT', unknowns=[])]
    assert proof['witnessed_grouped_self_report'] == root
    edge = group['edges'][1]
    assert (edge['from'], edge['to'], edge['relation_kind']) == ('n1', 'n3', 'SHARED_MEANING')


@pytest.fixture(autouse=True)
def _map_owner_consent(monkeypatch):
    # Only these tests' synthetic owner may send the recorded model requests.
    import httpx

    async def receipt(name, payload, **kwargs):
        assert name == 'emlis_server_health_consent' and payload == {'p_user_id': OWNER}
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    monkeypatch.setattr(guard, 'sb_post_rpc', receipt)
    token = guard.bind_owner(OWNER, 'test-only', 1)
    try:
        yield
    finally:
        guard.reset_owner(token)


@pytest.fixture
def choice_sql_source(sql_source):
    db, _ = sql_source
    return install_choice_schema(db)


def install_choice_schema(db):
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
        '20261125205000_analysis_premium_structure_relations.sql',
        '20261127080000_analysis_withhold_unaccepted_map.sql',
        '20261128053557_analysis_cumulative_retained_read.sql',
    ):
        sql_script(db, migration)
    return db


@pytest.mark.parametrize(('additional', 'source_mode', 'perspective'), [
    ('姉が展示会の案内係を引き受けました。', 'RECORDED', 'OBSERVED_INTERACTION'),
    ('私は、展示会の案内係を引き受けたいと思いました。', 'PERSON_WISH', 'SELF'),
], ids=['another-person-chose', 'owner-wished'])
def test_plus_saved_role_comparison_keeps_actors_and_wishes_separate(
        choice_sql_source, monkeypatch, additional, source_mode, perspective):
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = (
        '自分で準備できたので、私は資料確認を引き受けた。',
        '相手が困っていたので、私は資料確認を引き受けた。',
        '案内できる範囲を自分で決められたので、展示会の案内係を引き受けました。',
        '案内する範囲を自分で決められなかったので、展示会の案内係は断りました。',
        additional,
    )

    def insert(index):
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=951 + index)), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             notes[index], '', ['生活'], ['平穏'], '[]'])

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    def handle(request):
        body = json.loads(request.content)
        kind, phase, reply = bind_reply(body['messages'])
        assert kind == 'DIRECT'
        if phase == 'NODES' and 'n5' in reply['nodes']:
            node = reply['nodes']['n5']
            node['perspective'] = perspective
            node['node_kind'] = 'SELF_POSITION' if source_mode == 'PERSON_WISH' else 'STATE_CONTEXT'
            node['units']['u1']['source_mode'] = source_mode
        if phase == 'RELATIONS':
            reply['primary_structures'] = [dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
                heading='同じ手伝いを選んだ二つの場面', decision_factor='引き受ける理由',
                criterion='同じ資料確認でも、引き受ける理由は場面ごとに違っています。',
                case_reading='自分で準備できたときは資料確認を引き受けました。'
                             '相手が困っていたときも資料確認を引き受け、引き受ける理由が異なっています。')]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(reply)))]))

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(handle))
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        for index in range(4):
            insert(index)
        initial = view(await service.ensure_map(OWNER, model_source=source))
        axes = initial['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in axes] == [
            '同じ手伝いを選んだ二つの場面', '展示会の案内係を引き受けるかの分かれ目']
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201050947_analysis_unlimited_map_history.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        stage_resume_storage(db)
        sql_script(db, '20261201233408_analysis_disproven_retained_map.sql')
        insert(4)
        fresh = view(await service.ensure_map(OWNER, model_source=source))
        assert fresh['report_id'] != initial['report_id'] and fresh['refreshed']
        assert fresh['meta']['overview']['primary_structures'] == axes
        comparisons = fresh['meta']['edges']
        assert comparisons == initial['meta']['edges'] and len(comparisons) == 2
        for report in (initial, fresh):
            raw = await previous_proof('/rest/v1/analysis_observed_artifacts',
                params={'user_id': 'eq.' + OWNER, 'id': 'eq.' + report['report_id']}, timeout=1)
            _, role_proof = raw.json()[0]['proof']
            assert role_proof['records'] == [str(UUID(int=953)), str(UUID(int=954))]
        current = view(await service.ensure_map(OWNER, ensure=False))
        detail = view(await get_detail(user_id=OWNER, family='self_structure', report_id=fresh['report_id']))['item']
        assert detail['id'] == current['report_id'] == fresh['report_id']
        assert detail['content_text'] == current['content_text'] == fresh['content_text']
        assert detail['content_json']['watashiMap'] == current['meta'] == fresh['meta']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly

    asyncio.run(check())


@pytest.mark.parametrize('append_on_retry', [False, True], ids=['same-input', 'appended-input'])
def test_plus_direct_map_retry_resumes_only_the_same_input(choice_sql_source, monkeypatch, append_on_retry):
    import astor_job_queue as queue
    import astor_worker as worker
    from astor_self_structure_report import refresh_myprofile_latest_report
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = (
        '保存場所に空きがあったので、私は録音機を買った。',
        '保存場所に空きがなかったので、私は録音機を買わなかった。',
        '子どもの案内を分担できたので、私は読書会の受付を引き受けた。',
        '子どもの案内を分担できなかったので、私は読書会の受付を断った。',
        '私は、保存場所に空きがあったので、録音機を買わなかった。',
    )

    def insert(index):
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=935 + index)), OWNER, f'2026-11-{index + 10:02d}T01:00:00',
             notes[index], '', ['生活'], ['平穏'], '[]'])

    phases = []
    fail_relations = False

    def handle(request):
        nonlocal fail_relations
        body = json.loads(request.content)
        kind, phase, packet = bind_reply(body['messages'])
        assert kind == 'DIRECT'
        phases.append(phase)
        finish = 'stop'
        if phase == 'RELATIONS':
            if fail_relations:
                fail_relations = False
                if append_on_retry:
                    return httpx.Response(503)
                finish = 'length'
            packet['primary_structures'] = []
        raw = wire.compact_json(packet)
        if finish == 'length':
            raw = raw[:len(raw) // 2]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason=finish, message=dict(role='assistant', content=raw))]))

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    for name, value in (('COCOLON_ANALYSIS_OBSERVED_MODE', 'development'),
                        ('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1'),
                        ('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1'),
                        ('COCOLON_ANALYSIS_MODEL_SOURCE', model_source.SEMANTIC_SELECTOR),
                        ('COCOLON_ANALYSIS_MODEL', model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL),
                        ('COCOLON_ANALYSIS_MODEL_ENDPOINT', 'https://test.invalid/chat/completions'),
                        ('COCOLON_ANALYSIS_MODEL_API_KEY', 'synthetic-only')):
        monkeypatch.setenv(name, value)

    def client(**kwargs):
        assert kwargs.pop('transport') is None
        return httpx.AsyncClient(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(model_source, 'httpx', SimpleNamespace(**dict(vars(httpx), AsyncClient=client)))
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr(worker, '_map_history_retries', {})
    claim = AsyncMock()
    monkeypatch.setattr(worker, 'check_map_job_owner', claim)
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)
    checkpoint = AsyncMock(return_value=None)
    monkeypatch.setattr(worker, 'map_history_checkpoint', checkpoint)

    first = queue._row_to_job(dict(job_key='myprofile_latest_refresh:' + OWNER,
        job_type='myprofile_latest_refresh_v1', user_id=OWNER, attempts=1, max_attempts=8))

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        nonlocal fail_relations
        insert(0)
        insert(1)
        assert (await worker._run_map_job(first, refresh_myprofile_latest_report))['status'] == 'ok'
        month = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert month['meta']['overview']['primary_structures'][0]['title'] == '録音機を買う条件'
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        insert(2)
        insert(3)
        phases.clear()
        fail_relations = True

        with pytest.raises(HTTPException, match='analysis_model_source_unavailable'):
            await worker._run_map_job(first, refresh_myprofile_latest_report)
        assert notify.await_count == 1
        assert phases == ['PLAN', 'NODES', 'RELATIONS']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == month

        if append_on_retry:
            insert(4)
        second = replace(first, attempts=2)
        assert (await worker._run_map_job(second, refresh_myprofile_latest_report))['status'] == 'ok'
        assert phases[3:] == (['PLAN', 'NODES', 'RELATIONS'] if append_on_retry else ['RELATIONS'])
        assert claim.await_count == (0 if append_on_retry else 1)
        assert checkpoint.await_count == int(append_on_retry)
        assert notify.await_count == 2 and not worker._map_history_retries
        current = view(await service.ensure_map(OWNER, ensure=False))
        saved = view(await get_detail(user_id=OWNER, family='self_structure', report_id=current['report_id']))['item']
        assert current['report_id'] == saved['id'] != month['report_id']
        assert current['content_text'] == saved['content_text']
        assert current['meta'] == saved['content_json']['watashiMap']
        assert [axis['title'] for axis in current['meta']['overview']['primary_structures']] == (
            ['読書会の受付を引き受ける条件'] if append_on_retry
            else ['録音機を買う条件', '読書会の受付を引き受ける条件'])
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == month

    asyncio.run(check())


@pytest.mark.parametrize('last_as_judgment', [False, True], ids=['all-recorded', 'last-judgment'])
@pytest.mark.parametrize(('counterexample', 'answer', 'expected_titles', 'relation_style'), [
    ('手袋が使えたので、私は温室の苗の移動を引き受けなかった',
     False, ['石膏の模型を買う条件'], None),
    pytest.param('手袋がありましたので、私は温室の苗の移動を引き受けなかった。',
        False, ['石膏の模型を買う条件'], 'polite_counterexample', id='same-availability-written-politely'),
    ('私は、手袋が使えたので、温室の苗の移動を引き受けなかった。',
     False, ['石膏の模型を買う条件'], None),
    ('手袋が使えたので、姉は温室の苗の移動を引き受けなかった。',
     False, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    ('私は、手袋が使えたので、姉は温室の苗の移動を引き受けなかった。',
     False, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    pytest.param('私は、手袋が共有だったので、温室の苗の移動を引き受けなかった。',
        False, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'third_written_condition',
        id='three-written-conditions-on-the-same-subject'),
    ('私は、練習のときは、手袋が使えたので、温室の苗の移動を引き受けなかった。',
     False, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'scoped', id='scoped-answer-compared'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'two_scoped',
        id='two-scoped-counterexamples-compared'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'two_scoped_rephrasing',
        id='two-scoped-counterexamples-keep-different-refusal-wording'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'third_scope',
        id='third-qualified-refusal-keeps-the-four-shown-scenes'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'third_scope_at_edge_limit',
        id='third-qualified-refusal-at-the-saved-edge-limit'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'extra_answer',
        id='extra-deep-insight-answer-keeps-a-completed-choice'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'extra_wish',
        id='extra-deep-insight-answer-excludes-a-wish'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['石膏の模型を買う条件'], 'third_conflict',
        id='third-unscoped-refusal-still-excludes-the-structure'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'bounded_scope',
        id='one-scoped-counterexample-shown-and-one-omitted'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], 'bounded_scoped_rephrasing',
        id='one-scoped-counterexample-shown-and-rephrased-refusal-omitted'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['石膏の模型を買う条件'], 'bounded_plain',
        id='one-scoped-counterexample-shown-and-unscoped-conflict-omitted'),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        True, ['石膏の模型を買う条件'], 'bounded_plain_rephrasing',
        id='one-scoped-counterexample-shown-and-rephrased-unscoped-conflict-omitted'),
    ('手袋が使えても、受付当番が重なった日は、姉は温室の苗の移動を断った。',
     True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    ('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断りたかった。',
     True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    ('手袋が使えても、受付当番が重なった日は、私は温室の水やりを断った。',
     True, ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件'], None),
    pytest.param('手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
                 True, ['石膏の模型を買う条件'], 'cited_only', id='answer-cited-but-not-compared'),
    pytest.param('予備の台車が使えても、受付当番が重なった日は、私は受付机の移動を断った。',
        True, ['受付机の移動を引き受ける条件', '折り畳み傘立てを買う条件'], 'archived_9b', id='role-real-9b-relations'),
    pytest.param('予備の台車が使えても、受付当番が重なった日は、私は受付机の移動を断った。',
        True, ['受付机の移動を引き受ける条件', '折り畳み傘立てを買う条件'], 'archived_wish', id='role-real-9b-source-mode'),
])
def test_plus_next_map_reconsiders_exact_written_choices_without_changing_saved_month(
        choice_sql_source, monkeypatch, counterexample, answer, expected_titles, last_as_judgment,
        relation_style):
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = ('手袋が使えたので、私は温室の苗の移動を引き受けた。',
             '手袋が破れていたので、私は温室の苗の移動を断った。',
             '棚に空きがあったので、私は石膏の模型を買った',
             '棚に空きがなかったので、私は石膏の模型を買わなかった',
             counterexample, '手袋が使えても、来客対応を頼まれた日には私は温室の苗の移動を断りました。')
    if relation_style == 'polite_counterexample':
        notes = (notes[0].replace('使えた', 'あった'), notes[1].replace('破れていた', 'なかった'), *notes[2:])
    extra_answer = relation_style in ('extra_answer', 'extra_wish')
    edge_limit = relation_style == 'third_scope_at_edge_limit' or extra_answer
    expects_overflow = edge_limit and relation_style != 'extra_wish'
    three_cases = relation_style in ('third_scope', 'third_conflict') or edge_limit
    compare_third_condition = relation_style == 'third_written_condition' and not last_as_judgment
    two_scopes = three_cases or relation_style in ('two_scoped', 'two_scoped_rephrasing')
    third_refusal = '手袋が使えても、通院の時間が早まった日は、私は温室の苗の移動を引き受けなかった。'
    if relation_style == 'extra_wish':
        third_refusal = '手袋が使えても、通院の時間が早まった日は、私は温室の苗の移動を断りたかった。'
    if relation_style == 'third_conflict':
        third_refusal = '手袋が使えたので、私は温室の苗の移動を引き受けなかった。'
    if relation_style in ('two_scoped_rephrasing', 'bounded_scoped_rephrasing'):
        notes = (*notes[:-1], notes[-1].replace('断りました。', '引き受けませんでした。'))
    bounded_scope = relation_style in ('bounded_scope', 'bounded_scoped_rephrasing')
    bounded = bounded_scope or relation_style in ('bounded_plain', 'bounded_plain_rephrasing')
    omitted = notes[-1] if bounded else ''
    if relation_style == 'bounded_plain':
        omitted = '手袋が使えたので、私は温室の苗の移動を断った。'
    elif relation_style == 'bounded_plain_rephrasing':
        omitted = '手袋が使えたので、私は温室の苗の移動を引き受けなかった。'
    if bounded:
        notes = (*notes[:-1], '帰宅して窓を閉めた。')
    initial_titles = ['温室の苗の移動を引き受ける条件', '石膏の模型を買う条件']
    if relation_style in ('archived_9b', 'archived_wish'):
        notes = ('予備の台車が使えたので、私は受付机の移動を引き受けた。',
                 '予備の台車が故障していたので、私は受付机の移動を断った。',
                 '保管棚に空きがあったので、私は折り畳み傘立てを買った。',
                 '保管棚に空きがなかったので、私は折り畳み傘立てを買わなかった。',
                 counterexample)
        initial_titles = expected_titles

    def insert(index):
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=901 + index + (index == 5))), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             notes[index], omitted if index == 5 else '', ['生活'], ['平穏'], '[]'])

    for index in range(4):
        insert(index)

    merge_materials = []
    if bounded:
        original_wire = core.semantic_node_local_v4_wire_messages
        original_merge = core.prepare_semantic_merge

        def force_history(prepared, phase='PLAN', **kwargs):
            messages = original_wire(prepared, phase, **kwargs)
            if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                    and omitted in prepared.material_json):
                return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
            return messages

        def bound_merge(parent, leaves):
            full = original_merge(parent, leaves)
            size = len(core.semantic_map_canonical(full.messages()).encode('utf-8'))
            with monkeypatch.context() as limit:
                limit.setattr(core, 'SEMANTIC_HISTORY_MERGE_MAX_PROMPT_BYTES', size - 1)
                bounded = original_merge(parent, leaves)
            assert len(core.semantic_map_canonical(bounded.messages()).encode('utf-8')) <= size - 1
            assert counterexample in bounded.material_json and omitted not in bounded.material_json
            merge_materials.append(json.loads(bounded.material_json)['omitted_ranges'])
            return bounded

        monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)
        monkeypatch.setattr(core, 'prepare_semantic_merge', bound_merge)

    def handle(request):
        body = json.loads(request.content)
        kind, phase, packet = bind_reply(body['messages'])
        assert bounded or kind == 'DIRECT'
        if bounded and kind in ('DIRECT', 'LEAF') and phase == 'PLAN':
            from analysis_plan_source_choices import restore_view

            shown, _, _ = restore_view(json.loads(body['messages'][1]['content']))
            excluded = {field['field'] for field in shown['fields'] if field['text'] == omitted}
            nodes = [node for node in packet['nodes'] if node['units'][0]['evidence'][0]['field'] not in excluded]
            packet['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(nodes, 1)]
        elif (kind, phase) == ('MERGE', 'NODES') and last_as_judgment:
            codec = wire.response_codec(body['messages'])
            expanded = codec.decode(packet)
            material = json.loads(wire.legacy_messages(body['messages'])[1]['content'])
            target, = (node['node_id'] for node in material['plan']['nodes']
                       if node['units'][0]['evidence'][0]['quote'] == counterexample)
            expanded['nodes'][target]['units']['u1']['source_mode'] = 'PERSON_JUDGMENT'
            packet = codec.encode(expanded)
        elif (kind, phase) == ('MERGE', 'RELATIONS'):
            codec = wire.response_codec(body['messages'])
            expanded = codec.decode(packet)
            expanded['primary_structures'] = [dict(anchors=['n1.u1.e1', 'n2.u1.e1'], scope='across_records',
                heading='温室の苗の移動を引き受ける条件', decision_factor='手袋の状況',
                criterion='温室の苗の移動を引き受けるかは、手袋の状況で決めています。',
                case_reading='手袋が使えたので、温室の苗の移動を引き受けました。手袋が破れていたので、温室の苗の移動を断りました。')]
            packet = codec.encode(expanded)
        elif phase == 'PLAN' and relation_style == 'archived_wish' and len(packet['nodes']) == 5:
            packet['nodes'][4]['units'][0]['evidence'][0]['quote'] = '予備の台車が使えても'
        elif extra_answer and phase == 'NODES' and len(packet['nodes']) == 11:
            material = json.loads(body['messages'][1]['content'])
            target, = (node['node_id'] for node in material['plan']['nodes']
                       if node['units'][0]['evidence'][0]['quote'] == third_refusal)
            node = packet['nodes'][target]
            node['units']['u1']['source_mode'] = 'PERSON_WISH'
            node.update(node_kind='SELF_POSITION', title=third_refusal, meaning='')
        elif (kind, phase) == ('DIRECT', 'NODES') and len(packet['nodes']) == 5:
            node = packet['nodes']['n5']
            if relation_style == 'archived_wish':
                node['units']['u1']['source_mode'] = 'PERSON_WISH'
                node.update(node_kind='SELF_POSITION', title=counterexample,
                            meaning='業務の重なりという別の条件が優先される選択です。')
            elif last_as_judgment:
                node['units']['u1']['source_mode'] = 'PERSON_JUDGMENT'
        elif (kind, phase) == ('DIRECT', 'RELATIONS'):
            packet['primary_structures'] = []
            if edge_limit and len(packet['overview']['node_refs']) == (11 if extra_answer else 10):
                material = json.loads(body['messages'][1]['content'])
                selections = [(node['node_id'], node['units'][0]['evidence'][0]['quote'])
                              for node in material['candidate_nodes']
                              if not extra_answer or node['units'][0]['evidence'][0]['quote'] != third_refusal]
                # The usual four grounded choice edges fill the remaining slots.
                packet['edges'] = [dict(
                    **{'from': left, 'to': right}, from_unit=left + '.u1', to_unit=right + '.u1',
                    from_source=left_quote[:16], to_source=right_quote[:16],
                    relation_kind='SHARED_MEANING', label=f'{left_quote[:9]}／{right_quote[:9]}')
                    for (left, left_quote), (right, right_quote) in list(combinations(selections, 2))[:44]]
            if relation_style == 'cited_only' and len(packet['overview']['node_refs']) == 5:
                packet['primary_structures'] = [dict(anchors=['n1.u1.e1', 'n2.u1.e1', 'n5.u1.e1'],
                    scope='across_records', heading='苗の移動を引き受ける条件', decision_factor='手袋',
                    criterion='温室の苗の移動を引き受けるかは、手袋の状況で決めています。',
                    case_reading='手袋が使えたので、温室の苗の移動を引き受けました。手袋が破れていたので、温室の苗の移動を断りました。')]
            if relation_style in ('archived_9b', 'archived_wish') and len(packet['overview']['node_refs']) == 5:
                # The real RELATIONS proposal pooled two independent groups,
                # and added an unsupported reason to the separate answer axis.
                packet['primary_structures'] = [
                    dict(anchors=['n1.u1.e1', 'n2.u1.e1', 'n3.u1.e1', 'n4.u1.e1'],
                         scope='across_records', decision_factor='物理的制約（台車・棚）の有無',
                         criterion='条件が満たされれば行動し、満たされなければ中止する',
                         case_reading='予備の台車が使えた日（n1）と故障した日（n2）では、受付机の移動をそれぞれ引き受けたか断った。'
                             'また、保管棚に空きがあった日（n3）となかった日（n4）では、折り畳み傘立ての購入をそれぞれ行ったか中止した。',
                         heading='物理的制約による選択と中止'),
                    dict(anchors=['n5.u1.e1'], scope='in_this_record', decision_factor='役割の衝突（当番重なり）',
                         criterion='物理的制約が整っても、他者の役割と衝突する場合は行動しない',
                         case_reading=counterexample.replace('私は', '本人は'), heading='役割の衝突による優先判断'),
                ]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    async def previous_proof(path, *, params, timeout, **options):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        select = params.get('select', '')
        if 'scoped_choice_overflow' in select:
            assert params['source_profile'] == 'eq.cumulative.v1'
            result = db.query(
                "select id::text, user_id::text, source_profile, private_evidence->>'projection_of' as projection_of, "
                "private_evidence#>'{graph,meaning_review}' as review "
                "from public.analysis_observed_artifacts where id=$1 and user_id=$2 and source_profile='cumulative.v1'",
                [params['id'].removeprefix('eq.'), OWNER])
            assert 'code' not in result, result
            for row in result['rows']:
                review = row.pop('review')
                overflow = review.get('scoped_choice_overflow', [])
                for key, index in re.findall(r'(first_overflow|overflow\d+):[^,]+->(\d+)(?:,|$)', select):
                    index = int(index)
                    row[key] = overflow[index] if index < len(overflow) else None
                if 'scoped_choice_branches' in select:
                    row['branches'] = review.get('scoped_choice_branches')
            return httpx.Response(200, json=result['rows'])
        if 'scoped_choice_branches' in params.get('select', ''):
            assert params['source_profile'] == 'eq.cumulative.v1'
            result = db.query(
                "select id::text, user_id::text, source_profile, private_evidence->>'projection_of' as projection_of, "
                "private_evidence#>'{graph,meaning_review,scoped_choice_branches}' as branches "
                "from public.analysis_observed_artifacts where id=$1 and user_id=$2 and source_profile='cumulative.v1'",
                [params['id'].removeprefix('eq.'), OWNER])
            assert 'code' not in result, result
            return httpx.Response(200, json=result['rows'])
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
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        initial = view(await service.ensure_map(OWNER, model_source=source))
        old_axes = initial['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in old_axes] == initial_titles
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        if relation_style == 'third_written_condition':
            sql_script(db, '20261201050947_analysis_unlimited_map_history.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        if relation_style == 'third_written_condition':
            stage_resume_storage(db)
            sql_script(db, '20261201233408_analysis_disproven_retained_map.sql')

        if answer:
            question = str(UUID(int=906))
            assert 'code' not in db.query('''insert into public.deep_insight_questions
                (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
                values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'question-key','text-key')''',
                [question, OWNER, '引き受けるか決めるときは、何を確かめますか？'])
            saved_answer = await service._rpc('deep_insight_answer',
                dict(p_user_id=OWNER, p_question_id=question, p_answer_text=counterexample))
            assert saved_answer['question']['answer_text'] == counterexample
            if two_scopes or bounded:
                insert(5)
            if three_cases:
                four_scenes = view(await service.ensure_map(OWNER, model_source=source))
                assert 'この四つの記録' in four_scenes['content_text']
                if extra_answer:
                    followup = str(UUID(int=908))
                    inserted = db.query('''insert into public.deep_insight_questions
                        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
                        values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date - 1,$4,$5)''',
                        [followup, OWNER, '予定が変わった日は、どんな選択をしましたか？', 'followup-key', 'followup-text'])
                    assert 'code' not in inserted, inserted
                    saved_followup = await service._rpc('deep_insight_answer',
                        dict(p_user_id=OWNER, p_question_id=followup, p_answer_text=third_refusal))
                    assert saved_followup['question']['answer_text'] == third_refusal
                else:
                    added = db.query('''insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',$4,$5,'[]')''',
                                     [str(UUID(int=908)), OWNER, third_refusal, ['生活'], ['平穏']])
                    assert 'code' not in added, added
                if edge_limit:
                    fillers = ('温室の苗の鉢を並べ直し、動線を確かめた。',
                               '翌日は温室の苗を棚に並べ、水やりした。',
                               '移動の準備で苗の札を付け、温室を閉めた。')
                    if extra_answer:
                        fillers = (*fillers, '温室の苗の周りに敷いたシートを交換し、片づけた。')
                    for index, filler in enumerate(fillers, 909):
                        added = db.query("insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',$4,$5,'[]')",
                                         [str(UUID(int=index)), OWNER, filler, ['生活'], ['平穏']])
                        assert 'code' not in added, added
        else:
            insert(4)
        got = view(await service.ensure_map(OWNER, model_source=source))
        assert got['report_id'] != initial['report_id'] and got['refreshed']
        axes = got['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in axes] == expected_titles
        assert axes[-1]['description'] == old_axes[-1]['description']
        edges = got['meta']['edges']
        two_shown = two_scopes and relation_style != 'third_conflict'
        distinct_scope = bounded_scope or two_shown or relation_style in ('scoped', 'archived_9b', 'archived_wish')
        scope_count = int(distinct_scope) + int(two_shown)
        assert ('受付当番' in axes[0]['description']) == distinct_scope
        compared_edges = [edge for edge in edges if edge['relation_kind'] == 'CONTEXT_CONTRAST'] if edge_limit else edges
        assert len(compared_edges) == len(expected_titles) + scope_count + int(compare_third_condition)
        assert all(any({edge['from_ref'], edge['to_ref']} <= set(axis['node_refs']) for edge in edges) for axis in axes)
        if compare_third_condition:
            assert axes[0]['description'] == (
                'この三つの場面では、手袋の状況によって、温室の苗の移動を引き受けるかが分かれました。'
                '手袋が使えたので、温室の苗の移動を引き受けました。'
                '手袋が破れていたので、温室の苗の移動を断りました。'
                '手袋が共有だったので、温室の苗の移動を引き受けませんでした。')
            edge, = (edge for edge in edges if '手袋が共有だった' in edge['label'])
            assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
            assert {edge['from_ref'], edge['to_ref']} <= set(axes[0]['node_refs'])
            proof = await previous_proof('/rest/v1/analysis_observed_artifacts',
                params={'user_id': 'eq.' + OWNER, 'id': 'eq.' + got['report_id']}, timeout=1)
            comparison, _ = proof.json()[0]['proof']
            assert len(comparison['roots']) == 3 and len(comparison['contrasts']) == 2
            assert any(str(UUID(int=905)) in pair['records'] for pair in comparison['contrasts'])
        if distinct_scope:
            assert '使えても、受付当番が重なった日は' in axes[0]['description']
            assert '他者の役割' not in json.dumps(got['meta'], ensure_ascii=False)
            assert '優先される選択' not in json.dumps(got['meta'], ensure_ascii=False)
            role_edge, = (edge for edge in edges if '受付当番' in edge['label'])
            assert role_edge['relation_kind'] == 'CONTEXT_CONTRAST' and '→' not in role_edge['label']
            assert role_edge['to_ref'] in axes[0]['node_refs']
            if scope_count == 2:
                assert 'この四つの記録' in axes[0]['description']
                assert notes[5].replace('には私は', 'には、') in axes[0]['description']
                visitor_edge, = (edge for edge in edges if '来客対応' in edge['label'])
                assert visitor_edge['relation_kind'] == 'CONTEXT_CONTRAST' and '→' not in visitor_edge['label']
                assert visitor_edge['to_ref'] in axes[0]['node_refs']
            previous = await previous_proof('/rest/v1/analysis_observed_artifacts',
                params={'user_id': 'eq.' + OWNER, 'id': 'eq.' + got['report_id']}, timeout=1)
            comparison, _ = previous.json()[0]['proof']
            assert len(comparison['roots']) == 2 + scope_count
            assert len(comparison['contrasts']) == 1 + scope_count
            assert any(question in pair['records'] for pair in comparison['contrasts'])
        if bounded:
            assert merge_materials and all(len(omissions) == 1 for omissions in merge_materials)
        if bounded_scope:
            assert axes[0]['description'].startswith('この三つの記録を比べると、手袋の状況だけでは、')
            assert '来客対応' not in got['content_text']
            assert all('来客対応' not in edge['label'] for edge in edges)
        if three_cases:
            assert got['report_id'] != four_scenes['report_id']
        if relation_style == 'third_scope':
            from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import ADDITIONAL_SCOPES_KEY

            assert got['content_text'] == four_scenes['content_text']
            assert '通院' not in got['content_text'] and all('通院' not in edge['label'] for edge in edges)
            graph, = db.query("select private_evidence->'graph' as value from public.analysis_observed_artifacts "
                'where id=$1 and user_id=$2', [got['report_id'], OWNER])['rows']
            graph = graph['value']
            extra, = graph['meaning_review'][ADDITIONAL_SCOPES_KEY]
            node, = (node for node in graph['nodes'] if str(UUID(int=908)) in node['record_refs'])
            root, = node['evidence_refs']
            assert extra['compared_roots'] == comparison['roots']
            assert extra['additional_roots'] == [root['evidence_id']] and root['evidence_id'] not in comparison['roots']
        if three_cases:
            from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
                SCOPED_CHOICE_BRANCHES_KEY, SCOPED_CHOICE_OVERFLOW_KEY)

            stored, = db.query("select private_evidence->'graph' as graph, safe_projection as projection "
                'from public.analysis_observed_artifacts where id=$1 and user_id=$2', [got['report_id'], OWNER])['rows']
            saved_graph, projection = stored['graph'], stored['projection']
            if relation_style == 'third_scope':
                assert saved_graph['meaning_review'][SCOPED_CHOICE_BRANCHES_KEY] == [{
                    'axis_node_refs': axes[0]['node_refs'], 'from_ref': axes[0]['node_refs'][0], 'to_ref': node['node_ref']}]
                contrast, = (edge for edge in projection['edges'] if edge['to_ref'] == node['node_ref'])
                assert contrast['from_ref'] == axes[0]['node_refs'][0] and contrast['relation_kind'] == 'CONTEXT_CONTRAST'
                assert '通院の時間が早まった日は' in contrast['label'] and '→' not in contrast['label']
            else:
                assert SCOPED_CHOICE_BRANCHES_KEY not in saved_graph['meaning_review']
                assert all('通院' not in edge['label'] for edge in projection['edges'])
            if expects_overflow:
                assert len(projection['edges']) == 48
                assert got['content_text'] == four_scenes['content_text']
                assert '通院' not in got['content_text']
                overflow, = saved_graph['meaning_review'][SCOPED_CHOICE_OVERFLOW_KEY]
                node, = (node for node in projection['nodes'] if node['title'] == overflow['title'])
                assert set(overflow) == {'axis_node_refs', 'from_ref', 'to_ref', 'title', 'label', 'description'}
                assert overflow['axis_node_refs'] == axes[0]['node_refs']
                assert overflow['from_ref'] == axes[0]['node_refs'][0] and overflow['to_ref'] == node['node_ref']
                assert overflow['description'] == third_refusal and '通院の時間が早まった日は' in overflow['label']
                if extra_answer:
                    private_node, = (entry for entry in saved_graph['nodes'] if entry['node_ref'] == node['node_ref'])
                    assert private_node['record_refs'] == [followup]
            else:
                assert SCOPED_CHOICE_OVERFLOW_KEY not in saved_graph['meaning_review']
        current = view(await service.ensure_map(OWNER, ensure=False))
        saved = view(await get_detail(user_id=OWNER, family='self_structure', report_id=got['report_id']))['item']
        assert current['report_id'] == got['report_id'] == saved['id']
        assert current['content_text'] == got['content_text'] == saved['content_text']
        assert current['meta'] == got['meta'] == saved['content_json']['watashiMap']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly
        if three_cases:
            from fastapi import FastAPI
            from api_self_structure_reports import register_self_structure_report_routes

            with_branch = view(await service.ensure_map(OWNER, ensure=False, include_branches=True))
            assert with_branch['report_id'] == got['report_id']
            assert with_branch['content_text'] == got['content_text']
            assert with_branch['meta']['overview'] == got['meta']['overview']
            app = FastAPI()
            monkeypatch.setattr('api_self_structure_reports._require_user_id', AsyncMock(return_value=OWNER))
            register_self_structure_report_routes(app)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test.invalid') as client:
                response = await client.get('/self-structure/reports/' + got['report_id'],
                    headers={'X-Watashi-Map-Renderer': 'semantic.v3'})
                if edge_limit:
                    path = '/self-structure/reports/' + got['report_id']
                    continuation = await client.get(path, headers={
                        'X-Watashi-Map-Renderer': 'semantic.v3', 'X-Watashi-Map-Continuation': 'v1'})
                    assert continuation.status_code == 200, continuation.text
                    assert 'map_has_overflow' not in response.json()
                    expected_flag = {'map_has_overflow': True} if expects_overflow else {}
                    assert continuation.json() == {**response.json(), **expected_flag}
                    page = await client.get(path + '/branches?offset=0')
                    assert page.status_code == 200, page.text
                    assert page.headers['Cache-Control'] == 'private, no-store'
                    assert page.json() == {
                        'status': 'ok', 'report_id': got['report_id'], 'projection_of': projection['projection_of'],
                        'items': [overflow] if expects_overflow else [], 'offset': 0, 'next_offset': None,
                    }
            assert response.status_code == 200, response.text
            assert response.headers['Cache-Control'] == 'private, no-store'
            item = response.json()['item']
            assert item['id'] == got['report_id'] and item['content_text'] == got['content_text']
            assert item['content_json']['watashiMap'] == with_branch['meta']
            branch_edges = [edge for edge in with_branch['meta']['edges'] if '通院' in edge['label']]
            if relation_style == 'third_scope':
                branch, = branch_edges
                assert branch['relation_kind'] == 'CONTEXT_CONTRAST'
                assert branch['from_ref'] in axes[0]['node_refs']
                assert branch['to_ref'] not in {ref for axis in axes for ref in axis['node_refs']}
                added, = [node for node in with_branch['meta']['nodes'] if node['node_ref'] == branch['to_ref']]
                assert '通院の時間が早まった日' in added['title']
                assert len(with_branch['meta']['nodes']) == len(got['meta']['nodes']) + 1
                assert len(with_branch['meta']['edges']) == len(got['meta']['edges']) + 1
            else:
                assert not branch_edges
                assert with_branch['meta'] == got['meta']
            assert view(await service.ensure_map(OWNER, monthly=True, ensure=False, include_branches=True)) == monthly
        assert notify.await_count == 2 + int(three_cases)

    asyncio.run(check())


def test_paid_map_reads_twenty_fifth_scene_without_expanding_twelve_slot_plan(choice_sql_source, monkeypatch):
    from fastapi import FastAPI
    from api_self_structure_reports import register_self_structure_report_routes

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    core_scenes = (
        '手袋が使えたので、私は温室の苗の移動を引き受けた。',
        '手袋が破れていたので、私は温室の苗の移動を断った。',
        '棚に空きがあったので、私は石膏の模型を買った',
        '棚に空きがなかったので、私は石膏の模型を買わなかった',
        '手袋が使えても、受付当番が重なった日は、私は温室の苗の移動を断った。',
        '手袋が使えても、来客対応を頼まれた日は、私は温室の苗の移動を断った。',
    )
    filler = tuple(f'温室で{tool}を棚に戻した。' for tool in ('鉢', '箒', '名札', '支柱', '温度計', '作業着'))
    scopes = ('通院の時間が早まった', '撮影の予定が入った', '電話当番を頼まれた', '授業が延びた',
              '電車が止まった', '休憩が短くなった', '雨が降り始めた', '配達が遅れた', '花壇の当番が延びた',
              '受付の仕事が増えた', '相談の時間が決まった', '閉館が早まった', '買い物が長引いた',
              '会議がずれた', '清掃を頼まれた', '家族を迎えに行った', '荷物が届いた', '引き継ぎが延びた', '交代が遅れた')
    additional = tuple(f'手袋が使えても、{scope}日は、私は温室の苗の移動を断った。' for scope in scopes)
    controls = ('手袋が使えても、通院の時間が変わった日は、姉は温室の苗の移動を断った。',
                '手袋が使えても、職場に早く着いた日は、私は温室の苗の移動を断りたかった。')
    plan_notes = core_scenes + filler
    for index, note in enumerate(plan_notes + additional + controls, 1):
        inserted = db.query('''insert into public.emotions values
            ($1,$2,(now() at time zone 'UTC') - interval '3 days' + $3::integer * interval '1 hour', $4, '', $5, $6, '[]')''',
            [str(UUID(int=2000 + index)), OWNER, index, note, ['生活'], ['平穏']])
        assert 'code' not in inserted, inserted

    staged = []

    def reply(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        if phase == 'PLAN':
            from analysis_plan_source_choices import restore_view

            codec = wire.response_codec(messages) if wire.is_compact(messages) else None
            expanded = codec.decode(packet) if codec else packet
            plain = wire.legacy_messages(messages) if codec else messages
            _, choices, _ = restore_view(json.loads(plain[1]['content']))
            cues = {(field, quote): cue for (field, cue), quote in choices.items()}
            nodes = expanded['nodes'][:12]
            for node, quote in zip(nodes, plan_notes, strict=True):
                root = node['units'][0]['evidence'][0]
                root['quote'] = cues.get((root['field'], quote), quote)
            expanded['nodes'] = [dict(node, node_id=f'n{index}') for index, node in enumerate(nodes, 1)]
            packet = codec.encode(expanded) if codec else expanded
            staged.append((kind, len(nodes)))
        if phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    async def saved_proof(path, *, params, **options):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select id::text, user_id::text, source_profile, private_evidence->>'projection_of' as projection_of, "
            "private_evidence#>'{graph,meaning_review,scoped_choice_additional_items}' as page_items "
            "from public.analysis_observed_artifacts where id=$1 and user_id=$2",
            [params['id'].removeprefix('eq.'), OWNER])
        assert 'code' not in result, result
        for row in result['rows']:
            row['first_item'] = (row['page_items'] or [None])[0]
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(reply))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', saved_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    monkeypatch.setattr('api_self_structure_reports._require_user_id', AsyncMock(return_value=OWNER))
    app = FastAPI()
    register_self_structure_report_routes(app)

    async def check():
        report = await service.ensure_map(OWNER, model_source=source)
        assert staged[-1][1] == 12
        assert report['report_id'], (staged, report)
        path = '/self-structure/reports/' + report['report_id']
        older = {'X-Watashi-Map-Renderer': 'semantic.v3', 'X-Watashi-Map-Continuation': 'v1'}
        extended = {**older, 'X-Watashi-Map-Continuation-Items': 'v1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test.invalid') as client:
            narrow = await client.get(path, headers=older)
            assert narrow.status_code == 200, narrow.text
            assert 'map_has_overflow' not in narrow.json()
            standard = await client.get(path + '/branches', headers=older)
            assert standard.status_code == 200 and standard.json()['items'] == []
            grown = await client.get(path, headers=extended)
            assert grown.status_code == 200, grown.text
            assert grown.json() == {**narrow.json(), 'map_has_overflow': True}
            graph = grown.json()['item']['content_json']['watashiMap']
            items = []
            for offset, next_offset in ((0, 8), (8, 16), (16, None)):
                response = await client.get(path + f'/branches?offset={offset}', headers=extended)
                assert response.status_code == 200 and response.headers['Cache-Control'] == 'private, no-store', response.text
                page = response.json()
                assert page['projection_of'] == graph['projection_of'] and page['report_id'] == report['report_id']
                assert page['next_offset'] == next_offset
                items.extend(page['items'])
            assert len(graph['nodes']) == 6 and len(graph['nodes']) + len(items) == 25
            assert {item['description'] for item in items} == set(additional)
            assert [item['title'] for item in items] == [scope + '日' for scope in scopes]
            assert all(set(item) == {'axis_node_refs', 'from_ref', 'to_ref', 'title', 'label', 'description'}
                       and item['from_ref'] in graph['overview']['primary_structures'][0]['node_refs'] for item in items)
            first, = (row for row in (await saved_proof('/rest/v1/analysis_observed_artifacts', params={
                'user_id': 'eq.' + OWNER, 'id': 'eq.' + report['report_id']})).json())
            assert len({row['evidence']['evidence_id'] for row in first['page_items']}) == 19
            removed = db.query('delete from public.emotions where user_id=$1 and id=$2',
                               [OWNER, first['page_items'][-1]['record_ref']])
            assert 'code' not in removed, removed
            stale = await client.get(path + '/branches?offset=16', headers=extended)
            assert stale.status_code == 404, stale.text

    asyncio.run(check())


@pytest.mark.parametrize('variant', ['written', 'other_actor', 'wish', 'other_premise', 'other_target'])
def test_plus_map_updates_two_independent_choices_from_written_scopes(choice_sql_source, monkeypatch, variant):
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = ('鍵が借りられたので、私は展示台の片づけを引き受けた。',
             '鍵が借りられなかったので、私は展示台の片づけを断った。',
             '試聴機が使えたので、私は卓上の録音機を買った。',
             '試聴機が故障していたので、私は卓上の録音機を買わなかった。')
    assignment = '鍵が借りられても、当直の引き継ぎが延びた日は、私は展示台の片づけを断った。'
    purchase = '試聴機が使えたとしても、手荷物が増えた日は、私は卓上の録音機を買わなかった。'
    if variant != 'written':
        changes = {'other_actor': ('私は', '姉は'), 'wish': ('買わなかった', '買いたくなかった'),
                   'other_premise': ('使えたとしても', '借りられたとしても'),
                   'other_target': ('卓上の録音機を', '携帯ラジオを')}
        purchase = purchase.replace(*changes[variant])

    def insert(index, note):
        result = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=1001 + index)), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             note, '', ['生活'], ['平穏'], '[]'])
        assert 'code' not in result, result

    def reply(request):
        body = json.loads(request.content)
        kind, phase, authored = bind_reply(body['messages'])
        assert kind == 'DIRECT'
        if phase == 'RELATIONS':
            authored['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(authored)))]))

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(reply))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        for index, note in enumerate(notes):
            insert(index, note)
        initial = view(await service.ensure_map(OWNER, model_source=source))
        assert initial['report_id'] and initial['refreshed']
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        question = str(UUID(int=1008))
        result = db.query('''insert into public.deep_insight_questions
            (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
            values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'assignment-key','assignment-text')''',
            [question, OWNER, 'どんな日に引き受け方が変わりますか？'])
        assert 'code' not in result, result
        saved_answer = await service._rpc('deep_insight_answer',
            dict(p_user_id=OWNER, p_question_id=question, p_answer_text=assignment))
        assert saved_answer['question']['answer_text'] == assignment
        insert(4, purchase)

        updated = view(await service.ensure_map(OWNER, model_source=source))
        assert updated['refreshed'] and updated['report_id'] != initial['report_id']
        assignment_axis, purchase_axis = updated['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in (assignment_axis, purchase_axis)] == [
            '展示台の片づけを引き受ける条件', '卓上の録音機を買う条件']
        assert '当直の引き継ぎが延びた日' in assignment_axis['description']
        assert '手荷物' not in assignment_axis['description']
        if variant == 'written':
            assert '試聴機が使えたとしても、手荷物が増えた日は、卓上の録音機を買いませんでした。' in purchase_axis['description']
            assert 'だけでは' in purchase_axis['description']
            assert '当直' not in purchase_axis['description']
        else:
            assert purchase_axis['description'] == initial['meta']['overview']['primary_structures'][1]['description']
        first, second = (set(axis['node_refs']) for axis in (assignment_axis, purchase_axis))
        assert first.isdisjoint(second)
        edges = updated['meta']['edges']
        for edge in edges:
            ends = {edge['from_ref'], edge['to_ref']}
            assert ends <= first or ends <= second
        assert len(edges) == 3 + int(variant == 'written')
        assert any('当直' in edge['label'] for edge in edges)
        assert any('使えたとしても、手荷物が増えた' in edge['label'] for edge in edges) == (variant == 'written')
        current = view(await service.ensure_map(OWNER, ensure=False))
        detail = view(await get_detail(user_id=OWNER, family='self_structure', report_id=updated['report_id']))['item']
        assert updated['report_id'] == current['report_id'] == detail['id']
        assert updated['content_text'] == current['content_text'] == detail['content_text']
        assert updated['meta'] == current['meta'] == detail['content_json']['watashiMap']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly

    asyncio.run(check())


@pytest.mark.parametrize('variant', ['speaker', 'other_actor', 'no_actor', 'wish'])
def test_plus_map_compares_choices_with_an_explicit_opening_speaker(choice_sql_source, monkeypatch, variant):
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = ('予算が残っていたので、私は木製の額を買った。',
             '予算が残っていなかったので、私は木製の額を買わなかった。',
             '私は、名札がそろったので、作品の受け渡しを引き受けた。')
    refused = '私は、名札が足りなかったので、作品の受け渡しを断った。'
    if variant != 'speaker':
        changes = {'other_actor': ('ので、作品', 'ので、姉は作品'), 'no_actor': ('私は、', ''),
                   'wish': ('断った。', '断りたいと思った。')}
        refused = refused.replace(*changes[variant])

    def insert(index, note):
        result = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=1101 + index)), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             note, '', ['生活'], ['平穏'], '[]'])
        assert 'code' not in result, result

    def reply(request):
        body = json.loads(request.content)
        kind, phase, authored = bind_reply(body['messages'])
        assert kind == 'DIRECT'
        if phase == 'RELATIONS':
            authored['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(authored)))]))

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(reply))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        for index, note in enumerate(notes[:2]):
            insert(index, note)
        initial = view(await service.ensure_map(OWNER, model_source=source))
        assert initial['report_id'] and initial['refreshed']
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        insert(2, notes[2])
        insert(3, refused)

        updated = view(await service.ensure_map(OWNER, model_source=source))
        assert updated['refreshed'] and updated['report_id'] != initial['report_id']
        axes = updated['meta']['overview']['primary_structures']
        assert axes[0] == initial['meta']['overview']['primary_structures'][0]
        edges = updated['meta']['edges']
        if variant == 'speaker':
            assert [axis['title'] for axis in axes] == ['木製の額を買う条件', '作品の受け渡しを引き受ける条件']
            assert '名札の状況' in axes[1]['description']
            assert '名札がそろったので、作品の受け渡しを引き受けました。' in axes[1]['description']
            assert '名札が足りなかったので、作品の受け渡しを断りました。' in axes[1]['description']
            edge, = (edge for edge in edges if {edge['from_ref'], edge['to_ref']} == set(axes[1]['node_refs']))
            assert edge['label'] == ('名札がそろった → 私は作品の受け渡しを引き受けた／'
                                     '名札が足りなかった → 私は作品の受け渡しを断った')
        else:
            assert len(axes) == len(edges) == 1 and '受け渡し' not in updated['content_text']
        current = view(await service.ensure_map(OWNER, ensure=False))
        detail = view(await get_detail(user_id=OWNER, family='self_structure', report_id=updated['report_id']))['item']
        assert updated['report_id'] == current['report_id'] == detail['id']
        assert updated['content_text'] == current['content_text'] == detail['content_text']
        assert updated['meta'] == current['meta'] == detail['content_json']['watashiMap']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly

    asyncio.run(check())


@pytest.mark.parametrize('variant', [
    'authored', 'fallback', 'past_reason', 'future_purpose', 'wrong_object', 'other_actor',
    'same_condition', 'same_condition_polite', 'counterexample_polite', 'different_condition_polite', 'split_reason',
    'arrival_same_positive', 'arrival_same_negative', 'arrival_opposite', 'arrival_counterexample', 'arrival_timing',
    'pickup_same_positive', 'pickup_same_negative', 'pickup_opposite', 'pickup_different_status',
    'availability_same_positive', 'availability_same_negative', 'availability_opposite',
    'availability_counterexample', 'availability_timing', 'deadline_same_positive', 'deadline_opposite',
    'remaining_same_positive', 'remaining_same_negative', 'remaining_opposite', 'remaining_amount',
    'voucher_same_positive', 'voucher_same_negative', 'voucher_opposite', 'voucher_partial',
    'reason_after_choice', 'reason_after_other_actor', 'reason_after_hypothetical', 'reason_after_same_status',
])
def test_plus_map_preserves_conditions_explicitly_written_with_the_action(choice_sql_source, monkeypatch, variant):
    from analysis_plan_source_choices import restore_view
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    first = '交換部品があったので、私は手回し時計を買った。'
    second = '交換部品がなかったので、私は手回し時計を買わなかった。'
    condition_variants = {
        'arrival_same_positive': ('届いた', '届きました'),
        'arrival_same_negative': ('届かなかった', '届きませんでした'),
        'arrival_opposite': ('届いた', '届きませんでした'),
        'arrival_counterexample': ('届いた', '届きませんでした'),
        'arrival_timing': ('届いた', '遅れて届きました'),
        'pickup_same_positive': ('店頭受取の対象だった', '店頭受取の対象でした'),
        'pickup_same_negative': ('店頭受取の対象ではなかった', '店頭受取の対象ではありませんでした'),
        'pickup_opposite': ('店頭受取の対象だった', '店頭受取の対象ではありませんでした'),
        'pickup_different_status': ('店頭受取の対象だった', '取り寄せ商品でした'),
        'availability_same_positive': ('空いた', '空きました'),
        'availability_same_negative': ('空かなかった', '空きませんでした'),
        'availability_opposite': ('空いた', '空きませんでした'),
        'availability_counterexample': ('空いた', '空きませんでした'),
        'availability_timing': ('空いた', 'ようやく空きました'),
        'deadline_same_positive': ('間に合った', '間に合いました'),
        'deadline_opposite': ('間に合った', '間に合いませんでした'),
        'remaining_same_positive': ('残っていた', '残っていました'),
        'remaining_same_negative': ('残っていなかった', '残っていませんでした'),
        'remaining_opposite': ('残っていた', '残っていませんでした'),
        'remaining_amount': ('残っていた', '多めに残っていました'),
        'voucher_same_positive': ('使えた', '使えました'),
        'voucher_same_negative': ('使えなかった', '使えませんでした'),
        'voucher_opposite': ('使えた', '使えませんでした'),
        'voucher_partial': ('予備分まで使えた', '本券だけ使えました'),
    }
    subject = {'availability': '会場', 'deadline': '応募', 'remaining': '予算', 'voucher': '引換券'}.get(
        variant.partition('_')[0], '交換部品')
    item = {'交換部品': '手回し時計', '予算': '木製の照明'}.get(subject, '入場券')
    trailing_reason = variant.startswith('reason_after_')
    thought = ''
    if variant == 'other_actor':
        second = second.replace('私は', '姉は')
    elif variant == 'same_condition':
        second = second.replace('交換部品がなかった', '交換部品があった')
    elif variant == 'same_condition_polite':
        second = second.replace('交換部品がなかった', '交換部品がありました')
    elif variant == 'different_condition_polite':
        second = second.replace('交換部品がなかった', '交換部品がありませんでした')
    elif variant == 'split_reason':
        thought, second = '交換部品がなかった。', '私は手回し時計を買わなかった。'
    elif variant == 'past_reason':
        first, second = (line.replace('ので、', 'ため、') for line in (first, second))
    elif variant == 'future_purpose':
        first = '交換部品があるか確かめるため、私は手回し時計を買った。'
    elif variant in condition_variants:
        first_condition, second_condition = condition_variants[variant]
        first = f'{subject}が{first_condition}ので、私は{item}を買った。'
        second = f'{subject}が{second_condition}ので、私は{item}を買わなかった。'
    elif trailing_reason:
        first = '私は手回し時計を買いました。交換部品が店頭受取の対象だったからです。'
        second = '私は手回し時計を買いませんでした。交換部品が店頭受取の対象ではなかったからです。'
        if variant == 'reason_after_other_actor':
            second = second.replace('私は', '姉は')
        elif variant == 'reason_after_hypothetical':
            second = second.replace('交換部品', '仮に交換部品')
        elif variant == 'reason_after_same_status':
            second = second.replace('対象ではなかった', '対象でした')
    records = [('', first), (thought, second)]
    if variant == 'counterexample_polite':
        records.append(('', '交換部品がありましたので、私は手回し時計を買わなかった。'))
    elif variant == 'arrival_counterexample':
        records.append(('', '交換部品が届きましたので、私は手回し時計を買わなかった。'))
    elif variant == 'availability_counterexample':
        records.append(('', '会場が空きましたので、私は入場券を買わなかった。'))
    for index, (memo, action) in enumerate(records, 1):
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=900 + index)), OWNER, f'2026-11-{index + 10}T01:00:00',
             memo, action, ['生活'], ['平穏'], '[]'])

    phases = []

    def handle(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        assert kind == 'DIRECT'
        phases.append(phase)
        if phase == 'PLAN' and thought:
            fields, _, _ = restore_view(json.loads(messages[1]['content']))
            chosen = [node for node, field in zip(packet['nodes'], fields['fields'], strict=True)
                      if field['field_path'] == 'memo_action']
            packet['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(chosen, 1)]
        elif phase == 'RELATIONS':
            packet['primary_structures'] = [] if variant in (
                'fallback', 'past_reason', 'same_condition_polite', 'counterexample_polite', 'different_condition_polite',
            ) or variant in condition_variants or trailing_reason else [dict(
                scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'],
                heading='時計を選ぶときの交換部品', decision_factor='交換部品',
                criterion='この二つの場面では、交換部品があるかどうかで手回し時計を買うかを選んでいます。',
                case_reading='交換部品があるときは手回し時計を買いました。'
                             '交換部品がないときは手回し時計を買いませんでした。')]
            if variant == 'wrong_object':
                proposed, = packet['primary_structures']
                proposed['case_reading'] = proposed['case_reading'].replace('手回し時計を買いました', '工具を買いました')
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(handle))
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)

    async def generate_and_read():
        def render(reply):
            return service.map_response_for_renderer(reply, 'semantic.v3')

        fresh = render(await service.ensure_map(OWNER, model_source=source))
        assert phases == ['PLAN', 'NODES', 'RELATIONS']
        if variant not in ('authored', 'fallback', 'past_reason', 'wrong_object', 'different_condition_polite',
                           'arrival_opposite', 'arrival_timing', 'pickup_opposite', 'pickup_different_status',
                           'availability_opposite', 'availability_timing', 'availability_counterexample', 'deadline_opposite',
                           'remaining_opposite', 'remaining_amount', 'voucher_opposite', 'voucher_partial',
                           'reason_after_choice', 'future_purpose'):
            assert fresh['reason'] == service.NO_ACCEPTED_MAP_STRUCTURE, fresh.get('content_text')
            assert fresh['report_id'] is None and notify.await_count == 0
            assert db.query('select count(*) from public.analysis_observed_artifacts')['rows'][0]['count'] == 0
            return
        latest = render(await service.ensure_map(OWNER, ensure=False))
        monthly = render(await service.ensure_map(OWNER, ensure=False, monthly=True))
        rid = fresh['report_id']
        assert rid
        detail = render(await get_detail(user_id=OWNER, family='self_structure', report_id=rid))['item']
        assert rid == latest['report_id'] == monthly['report_id'] == detail['id']
        assert fresh['content_text'] == latest['content_text'] == monthly['content_text'] == detail['content_text']
        assert fresh['meta'] == latest['meta'] == monthly['meta'] == detail['content_json']['watashiMap']
        assert notify.await_count == 1 and phases == ['PLAN', 'NODES', 'RELATIONS']
        (axis,) = fresh['meta']['overview']['primary_structures']
        if variant == 'availability_counterexample':
            # An open venue doesn't predict a purchase. The two completed
            # non-purchases can still be compared on their stated grounds.
            edge, = fresh['meta']['edges']
            assert axis['title'] == '入場券を買わなかった二つの場面'
            assert '買ったとき' not in fresh['content_text'] and 'によって' not in fresh['content_text']
            assert edge['label'] == '同じ選択に至った二つの理由'
            assert edge['explanation'] == '「入場券を買わなかった」という点は、二つの記録に共通しています。'
            assert {n['explanation'] for n in fresh['meta']['nodes']} == {
                '会場が空きませんでしたので、入場券を買わなかった。',
                '会場が空きましたので、入場券を買わなかった。'}
            return
        if variant == 'future_purpose':
            # A written purpose and the completed purchase are evidence.
            # Whether the parts were available in that scene is still open.
            (edge,) = fresh['meta']['edges']
            assert edge['relation_kind'] == 'CONTEXT_CONTRAST' and axis['scope'] == 'across_records'
            assert '交換部品があるか確かめるため、手回し時計を買った' in axis['description']
            assert '交換部品がなかったため、手回し時計を買わなかった' in axis['description']
            for text in (fresh['content_text'], edge['label'], edge['explanation']):
                assert '交換部品があった' not in text and '交換部品があるとき' not in text
            return
        assert subject in axis['description'] and f'{item}を買いませんでした' in axis['description']
        assert '工具' not in axis['description']
        (edge,) = fresh['meta']['edges']
        assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
        condition = '交換部品がありませんでした' if variant == 'different_condition_polite' else '交換部品がなかった'
        if variant in condition_variants:
            first_condition, second_condition = condition_variants[variant]
            condition = f'{subject}が{second_condition}'
            assert f'{subject}が{first_condition}' in edge['label']
            assert condition in axis['description']
        if variant == 'arrival_opposite':
            assert '交換部品が届いたかどうか' in fresh['content_text']
        if variant in ('availability_opposite', 'deadline_opposite', 'remaining_opposite', 'voucher_opposite'):
            assert f'{subject}が{first_condition}かどうか' in fresh['content_text']
        if variant in ('pickup_opposite', 'reason_after_choice'):
            assert '交換部品が店頭受取の対象だったかどうか' in fresh['content_text']
        if variant == 'reason_after_choice':
            condition = '交換部品が店頭受取の対象ではなかった'
        assert condition in edge['label']

    asyncio.run(generate_and_read())


@pytest.mark.parametrize('variant', ['recorded', 'other_actor', 'wish', 'different_premise'])
def test_plus_history_keeps_a_written_past_contrast_in_one_of_three_structures(choice_sql_source, monkeypatch, variant):
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    notes = ('予算が残っていたので、私は木の筆立てを買った。',
             '予算が残っていなかったので、私は木の筆立てを買わなかった。',
             '荷物が収まったので、私は布の通園袋を選んだ。',
             '荷物が収まらなかったので、私は布の通園袋を選ばなかった。',
             '試着室が使えたので、私は雨靴を買った。',
             '試着室が閉鎖されていたので、私は雨靴を買わなかった。')
    contrast = '試着室が使えたけれど、持ち帰る荷物が増えた日は、私は雨靴を買わなかった。'
    if variant != 'recorded':
        changes = {'other_actor': ('私は', '兄は'), 'wish': ('買わなかった', '買いたくなかった'),
                   'different_premise': ('使えたけれど', '広く見えたけれど')}
        contrast = contrast.replace(*changes[variant])

    def insert(index, note):
        result = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=1201 + index)), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             note, '', ['生活'], ['平穏'], '[]'])
        assert 'code' not in result, result

    original_wire = core.semantic_node_local_v4_wire_messages

    def force_history(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:') and contrast in prepared.material_json):
            return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
        return messages

    seen = []

    def reply(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, authored = bind_reply(messages)
        seen.append((kind, phase))
        if (kind, phase) == ('DIRECT', 'RELATIONS'):
            authored['primary_structures'] = []
        if (kind, phase) == ('MERGE', 'RELATIONS'):
            codec = wire.response_codec(messages)
            expanded = codec.decode(authored)
            expanded['primary_structures'] = []
            authored = codec.encode(expanded)
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(authored)))]))

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(reply))
    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        for index, note in enumerate(notes):
            insert(index, note)
        initial = view(await service.ensure_map(OWNER, model_source=source))
        old_axes = initial['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in old_axes] == ['木の筆立てを買う条件', '布の通園袋を選ぶ条件', '雨靴を買う条件']
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        insert(6, contrast)

        seen.clear()
        updated = view(await service.ensure_map(OWNER, model_source=source))
        assert updated['refreshed'] and updated['report_id'] != initial['report_id']
        assert seen.count(('LEAF', 'PLAN')) == 2 and seen[-1] == ('MERGE', 'RELATIONS')
        axes = updated['meta']['overview']['primary_structures']
        assert axes[:2] == old_axes[:2] and len(axes) == 3
        edges = updated['meta']['edges']
        if variant == 'recorded':
            assert axes[2]['description'].startswith('この三つの記録を比べると、試着室の状況だけでは、')
            assert '試着室が使えたけれど、持ち帰る荷物が増えた日は、雨靴を買いませんでした。' in axes[2]['description']
            assert len(axes[2]['node_refs']) == 3 and len(edges) == 4
            edge, = (edge for edge in edges if '荷物が増えた日' in edge['label'])
            assert '試着室が使えたけれど' in edge['label'] and edge['relation_kind'] == 'CONTEXT_CONTRAST'
            assert {edge['from_ref'], edge['to_ref']} <= set(axes[2]['node_refs'])
        else:
            assert axes[2] == old_axes[2] and len(edges) == 3
        current = view(await service.ensure_map(OWNER, ensure=False))
        detail = view(await get_detail(user_id=OWNER, family='self_structure', report_id=updated['report_id']))['item']
        assert updated['report_id'] == current['report_id'] == detail['id']
        assert updated['content_text'] == current['content_text'] == detail['content_text']
        assert updated['meta'] == current['meta'] == detail['content_json']['watashiMap']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly

    asyncio.run(check())


@pytest.mark.parametrize('variant', ['recorded', 'other_actor', 'other_target', 'wish'])
def test_plus_bounded_merge_recovers_an_original_choice_for_a_shown_scope(choice_sql_source, monkeypatch, variant):
    from analysis_plan_source_choices import restore_view
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    stable = ('予算が足りたので、私は陶器の鉢を買った。',
              '予算が足りなかったので、私は陶器の鉢を買わなかった。',
              '文字が収まったので、私は見開きの案内図を選んだ。',
              '文字が収まらなかったので、私は見開きの案内図を選ばなかった。')
    accepted = '工具が使えたので、私は腕時計の調整を引き受けた。'
    refused = '工具が故障していたので、私は腕時計の調整を断った。'
    scoped = '工具が使えても、返却の時刻が早まった日は、私は腕時計の調整を断った。'
    separate_action = '玄関で靴を乾かした。'
    spare = '午後に届いた今月の会報を玄関横の低い本棚のいちばん下にある透明なファイルへしまった。'
    if variant != 'recorded':
        changes = {'other_actor': ('私は', '弟は'), 'other_target': ('腕時計の調整', '壁掛け時計の修理'),
                   'wish': ('断った。', '断りたいと思った。')}
        refused = refused.replace(*changes[variant])

    def insert(index, note, action=''):
        result = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [str(UUID(int=1301 + index)), OWNER, f'2026-11-{index + 11:02d}T01:00:00',
             note, action, ['生活'], ['平穏'], '[]'])
        assert 'code' not in result, result

    original_wire = core.semantic_node_local_v4_wire_messages
    original_merge = core.prepare_semantic_merge
    merge_inputs, phases = [], []

    def force_history(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:') and refused in prepared.material_json):
            return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
        return messages

    def bound_merge(parent, leaves):
        full = original_merge(parent, leaves)
        size = len(core.semantic_map_canonical(full.messages()).encode('utf-8'))
        with monkeypatch.context() as limit:
            limit.setattr(core, 'SEMANTIC_HISTORY_MERGE_MAX_PROMPT_BYTES', size - 1)
            bounded = original_merge(parent, leaves)
        assert len(core.semantic_map_canonical(bounded.messages()).encode('utf-8')) <= size - 1
        merge_inputs.append({field['text'] for field in json.loads(bounded.material_json)['fields']})
        return bounded

    def reply(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, authored = bind_reply(messages)
        phases.append((kind, phase))
        codec = wire.response_codec(messages)
        expanded = codec.decode(authored) if codec else authored
        if phase == 'PLAN':
            material, _, _ = restore_view(json.loads(wire.legacy_messages(messages)[1]['content'] if codec
                                                      else messages[1]['content']))
            visible = {field['text'] for field in material['fields']}
            skipped = {spare, separate_action if kind == 'MERGE' and refused in visible else refused}
            excluded = {field['field'] for field in material['fields'] if field['text'] in skipped}
            nodes = [node for node in expanded['nodes'] if node['units'][0]['evidence'][0]['field'] not in excluded]
            expanded['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(nodes, 1)]
        elif phase == 'RELATIONS' and kind != 'LEAF':
            expanded['primary_structures'] = []
        authored = codec.encode(expanded) if codec else expanded
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(authored)))]))

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(reply))
    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)
    monkeypatch.setattr(core, 'prepare_semantic_merge', bound_merge)
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def view(report):
        return service.map_response_for_renderer(report, 'semantic.v3')

    async def check():
        for index, note in enumerate(stable):
            insert(index, note)
        initial = view(await service.ensure_map(OWNER, model_source=source))
        old_axes = initial['meta']['overview']['primary_structures']
        assert [axis['title'] for axis in old_axes] == ['陶器の鉢を買う条件', '見開きの案内図を選ぶ条件']
        monthly = view(await service.ensure_map(OWNER, monthly=True, ensure=False))
        assert monthly['report_id'] == initial['report_id']
        sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
        sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
        insert(4, accepted, spare)
        insert(5, refused, separate_action)
        question = str(UUID(int=1310))
        result = db.query('''insert into public.deep_insight_questions
            (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
            values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'clock-key','clock-text')''',
            [question, OWNER, 'どんな日に引き受け方が変わりますか？'])
        assert 'code' not in result, result
        answer = await service._rpc('deep_insight_answer',
            dict(p_user_id=OWNER, p_question_id=question, p_answer_text=scoped))
        assert answer['question']['answer_text'] == scoped

        updated = view(await service.ensure_map(OWNER, model_source=source))
        assert updated['refreshed'] and updated['report_id'] != initial['report_id']
        assert phases.count(('LEAF', 'PLAN')) == 2 and phases[-1] == ('MERGE', 'RELATIONS')
        axes = updated['meta']['overview']['primary_structures']
        assert axes[:2] == old_axes and len(axes) == 2 + int(variant == 'recorded')
        assert merge_inputs and all({accepted, scoped} <= fields and spare not in fields for fields in merge_inputs)
        assert all((refused in fields) == (variant == 'recorded') for fields in merge_inputs)
        if variant == 'recorded':
            assert axes[2]['title'] == '腕時計の調整を引き受ける条件'
            assert '工具が故障していたので、腕時計の調整を断りました。' in axes[2]['description']
            assert '工具が使えても、返却の時刻が早まった日は、腕時計の調整を断りました。' in axes[2]['description']
            assert 'この三つの記録' in axes[2]['description'] and 'だけでは' in axes[2]['description']
            related = [edge for edge in updated['meta']['edges']
                       if {edge['from_ref'], edge['to_ref']} <= set(axes[2]['node_refs'])]
            assert len(related) == 2
            assert any('工具が故障していた' in edge['label'] for edge in related)
            assert any('返却の時刻が早まった' in edge['label'] for edge in related)
        current = view(await service.ensure_map(OWNER, ensure=False))
        detail = view(await get_detail(user_id=OWNER, family='self_structure', report_id=updated['report_id']))['item']
        assert updated['report_id'] == current['report_id'] == detail['id']
        assert updated['content_text'] == current['content_text'] == detail['content_text']
        assert updated['meta'] == current['meta'] == detail['content_json']['watashiMap']
        assert view(await service.ensure_map(OWNER, monthly=True, ensure=False)) == monthly

    asyncio.run(check())


@pytest.mark.parametrize('variant', ['all', 'other_actor', 'authored', 'authored_other_actor', 'grouped',
                                    'grouped_partial',
                                    'grouped_other_actor', 'grouped_tied_fourth', 'grouped_stronger_fourth',
                                    'grouped_same_condition', 'authored_judgments', 'authored_judgments_other_actor'])
def test_plus_history_merge_preserves_complete_choice_contrasts_on_read(choice_sql_source, monkeypatch, variant):
    from fastapi import FastAPI
    import api_self_structure as latest
    import api_self_structure_reports as reports

    db = choice_sql_source
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    other_actor = variant.endswith('other_actor')
    has_authored_axis = variant.startswith('authored')
    same_condition = variant == 'grouped_same_condition'
    authored_judgments = variant.startswith('authored_judgments')
    growing_history = same_condition or authored_judgments
    choices = CHOICE_RECORDS
    if same_condition:
        choices = (*choices[:3], choices[3].replace('分担できなかったので', '分担できたので'), *choices[4:])
    elif authored_judgments:
        choices = choices[-2:] + choices[:-2]
    fourth = (
        '予算が足りたので、私は琥珀の箱を買った。',
        '予算が足りなかったので、私は琥珀の箱を買わなかった。',
        '棚に収まったので、私は琥珀の箱を買った。',
        '棚に収まらなかったので、私は琥珀の箱を買わなかった。',
    )
    if variant == 'grouped_tied_fourth':
        fourth = fourth[:2]
    elif variant != 'grouped_stronger_fourth':
        fourth = ()
    originals = source_snapshot(len(choices) + len(fourth))['members']

    def insert_choices(notes, start):
        for index, memo in enumerate(notes, start):
            original = originals[index]['original']
            if other_actor and memo == CHOICE_RECORDS[3]:
                memo = memo.replace('私は', '姉は')
            assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                [original['id'], OWNER, f'2026-11-{index + 11:02d}T01:00:00', memo, '', original['category'],
                 original['emotions'], '[]'])

    start_count = 2 if growing_history else len(choices)
    insert_choices(choices[:start_count], 0)

    original_wire = core.semantic_node_local_v4_wire_messages

    def force_history(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:')):
            return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
        return messages

    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)
    seen = []
    authored_heading = '夜行バスの返金の条件'

    def handle(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        seen.append((kind, phase))
        if (kind, phase) == ('MERGE', 'NODES') and (variant.startswith('grouped') or authored_judgments):
            codec = wire.response_codec(messages)
            canonical = codec.decode(packet)
            # A model may read a definite written decision as a judgement.
            for node in canonical['nodes'].values():
                if variant == 'grouped_partial' and node['title'] in CHOICE_RECORDS[:2]:
                    continue
                for unit in node['units'].values():
                    unit['source_mode'] = 'PERSON_JUDGMENT'
            packet = codec.encode(canonical)
        if (kind, phase) == ('MERGE', 'RELATIONS'):
            material = json.loads(wire.legacy_messages(messages)[1]['content'])
            roots = {root['quote']: f"{node['node_id']}.u{i}.e{j}"
                for node in material['candidate_nodes'] for i, unit in enumerate(node['units'], 1)
                for j, root in enumerate(unit['evidence'], 1)}
            if same_condition and choices[-1] not in roots:
                assert set(roots) == set(choices[:2])
                packet['primary_structures'] = []
            else:
                expected_roots = [note for note in choices if not other_actor or note != CHOICE_RECORDS[3]]
                if authored_judgments and choices[2] not in roots:
                    expected_roots = choices[:2]
                assert set(roots) >= set(expected_roots)
                packet['primary_structures'] = [dict(scope='across_records',
                    heading=authored_heading, decision_factor='返金の条件',
                    criterion=('返金の条件を確認できたかで、切符を買うかを選んでいます。'
                               if has_authored_axis else 'どの場面でも予定を優先します。'),
                    case_reading='返金の条件が確認できたので、私は夜行バスの切符を買いました。'
                                 '返金の条件が確認できなかったので、私は夜行バスの切符を買いませんでした。',
                    anchors=[roots[record] for record in CHOICE_RECORDS[-2:]])]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setattr(latest, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(reports, '_require_user_id', AsyncMock(return_value=OWNER))
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    app = FastAPI()
    latest.register_self_structure_routes(app)
    reports.register_self_structure_report_routes(app)

    async def read_normal():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic') as client:
            headers = {'Authorization': 'Bearer synthetic', 'X-Watashi-Map-Renderer': 'semantic.v3'}
            response = await client.get('/self-structure/latest?ensure=true', headers=headers)
            assert response.status_code == 200, response.text
            generated = response.json()
            assert generated['report_id'], generated
            count = len(seen)
            latest_saved = await client.get('/self-structure/latest?ensure=false', headers=headers)
            assert latest_saved.status_code == 200, latest_saved.text
            detail = await client.get('/self-structure/reports/' + generated['report_id'], headers=headers)
            assert detail.status_code == 200, detail.text
            saved = detail.json()['item']
            assert latest_saved.json()['content_text'] == saved['content_text'] == generated['content_text']
            assert latest_saved.json()['meta'] == saved['content_json']['watashiMap'] == generated['meta']
            assert len(seen) == count and not latest_saved.json()['refreshed']
            if fourth or growing_history:
                assert notify.await_count == 1
                insert_choices(choices[start_count:] if growing_history else fourth, start_count)
                updated = await client.get('/self-structure/latest?ensure=true&force=true', headers=headers)
                assert updated.status_code == 200, updated.text
                refreshed = updated.json()
                old_axes = generated['meta']['overview']['primary_structures']
                axes = refreshed['meta']['overview']['primary_structures']
                if same_condition:
                    assert [axis['title'] for axis in axes] == ['裁縫箱を選ぶ条件', '夜行バスの切符を買う条件']
                    assert axes[0] == old_axes[0]
                    assert '募金受付' not in refreshed['content_text']
                    assert all('募金受付' not in edge['label'] for edge in refreshed['meta']['edges'])
                    assert refreshed['map_context']['mapped_count'] == 4
                    assert refreshed['report_id'] != generated['report_id'] and notify.await_count == 2
                elif authored_judgments:
                    assert [axis['title'] for axis in old_axes] == [authored_heading]
                    titles = [authored_heading, '裁縫箱を選ぶ条件']
                    if not other_actor:
                        titles.append('募金受付を引き受ける条件')
                    assert [axis['title'] for axis in axes] == titles
                    assert axes[0]['description'] == old_axes[0]['description']
                    assert ('募金受付' in refreshed['content_text']) is not other_actor
                    assert refreshed['report_id'] != generated['report_id'] and notify.await_count == 2
                else:
                    assert [axis['title'] for axis in axes[:2]] == [axis['title'] for axis in old_axes[:2]]
                if len(fourth) == 4:
                    assert axes[-1]['title'] == '琥珀の箱を買う条件'
                    assert len(axes[-1]['node_refs']) == 4
                    assert '棚に収まった' in axes[-1]['description'] and '予算が足りなかった' in axes[-1]['description']
                    refs = set(axes[-1]['node_refs'])
                    edges = [edge for edge in refreshed['meta']['edges'] if {edge['from_ref'], edge['to_ref']} <= refs]
                    assert len(edges) == 2
                    for condition in ('予算が足りた', '棚に収まった'):
                        assert any(condition in edge['label'] and '買わなかった' in edge['label'] for edge in edges)
                    assert old_axes[-1]['description'] not in refreshed['content_text']
                    assert refreshed['map_context']['mapped_count'] == 8
                    assert refreshed['report_id'] != generated['report_id'] and notify.await_count == 2
                elif fourth:
                    assert axes == old_axes and '琥珀の箱' not in refreshed['content_text']
                    assert refreshed['map_context']['mapped_count'] == 6

                count = len(seen)
                saved_current = await client.get('/self-structure/latest?ensure=false', headers=headers)
                assert saved_current.status_code == 200, saved_current.text
                assert saved_current.json()['report_id'] == refreshed['report_id']
                assert saved_current.json()['meta'] == refreshed['meta']
                assert saved_current.json()['content_text'] == refreshed['content_text']
                assert saved['snapshot_month']
                archived = await client.get('/self-structure/reports/' + generated['report_id'],
                                            params={'month': saved['snapshot_month']}, headers=headers)
                assert archived.status_code == 200 and archived.json()['item'] == saved
                selected_graph, = db.query(
                    "select private_evidence->'graph' as graph from public.analysis_observed_artifacts where id=$1",
                    [refreshed['report_id']])['rows']
                assert len(selected_graph['graph']['nodes']) == refreshed['map_context']['mapped_count']
                assert sum('琥珀の箱' in node['title'] for node in selected_graph['graph']['nodes']) == (
                    len(fourth) if len(fourth) == 4 else 0)
                assert len(seen) == count
                if growing_history:
                    assert notify.await_count == 2
                    return refreshed
            return generated

    payload = asyncio.run(read_normal())
    assert seen[-3:] == [('MERGE', phase) for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES]
    assert payload['map_context']['source_count'] == 6
    assert payload['map_context']['mapped_count'] == (4 if variant == 'grouped_other_actor' or same_condition else 6)
    graph = payload['meta']
    axes = graph['overview']['primary_structures']
    expected = ['裁縫箱を選ぶ条件', '募金受付を引き受ける条件', '夜行バスの切符を買う条件']
    if other_actor or same_condition:
        expected.remove('募金受付を引き受ける条件')
    if has_authored_axis:
        expected[-1] = authored_heading
        authored, = [axis for axis in axes if axis['title'] == authored_heading]
        assert authored['description'].startswith('返金の条件を確認できたかで、切符を買うかを選んでいます。')
    assert sorted(axis['title'] for axis in axes) == sorted(expected)
    assert 'どの場面でも予定を優先します' not in payload['content_text']
    for axis in axes:
        assert len(axis['node_refs']) == 2
        assert any({edge['from_ref'], edge['to_ref']} == set(axis['node_refs']) for edge in graph['edges'])
    if not fourth and not growing_history:
        assert len(db.query('select id from public.analysis_observed_artifacts where user_id=$1', [OWNER])['rows']) == 1
    report, = db.query('select private_evidence from public.analysis_observed_artifacts where user_id=$1 and id=$2',
                       [OWNER, payload['report_id']])['rows']
    review = report['private_evidence']['graph']['meaning_review']
    if has_authored_axis:
        witnesses = [proof for proof in review[REVIEW_KEY] if proof.get('choice_group')]
        assert len(witnesses) == len(expected) - 1
        assert all(len(proof['roots']) == 2 and len(proof['contrasts']) == 1 for proof in witnesses)
    else:
        assert len(review.get('original_choice_group_roots', [])) == len(expected)


@pytest.mark.parametrize(('repeat', 'commit_fault'), [
    pytest.param(False, None, id='two_distinct_conditions'),
    pytest.param(True, None, id='same_condition_repeated'),
    pytest.param('self_subject', None, id='same_condition_self_subject_spelling'),
    pytest.param('conjunction', None, id='same_condition_causal_conjunction'),
    pytest.param(False, 'lost_ack', id='committed_map_ack_lost'),
    pytest.param(False, 'not_committed', id='map_commit_never_completed'),
])
def test_plus_history_merge_enriches_the_existing_choice_with_another_proven_comparison(
        choice_sql_source, monkeypatch, repeat, commit_fault):
    from fastapi import FastAPI, HTTPException
    import api_self_structure as latest
    import api_self_structure_reports as reports
    from astor_self_structure_report import refresh_myprofile_latest_report

    db = choice_sql_source
    notes = (
        '風が静まったので、私はカヌーの体験券を買った。',
        '風が静まらなかったので、私はカヌーの体験券を買わなかった。',
        '案内が届いたので、私はカヌーの体験券を買った。',
        '案内が届かなかったので、私はカヌーの体験券を買わなかった。',
        '棚に置けたので、私は布地の見本を選んだ。',
        '棚に置けなかったので、私は布地の見本を選ばなかった。',
    )
    target, first_condition = 'カヌーの体験券', '風が静ま'
    authored_heading = '風の状態とカヌー'
    if repeat:
        notes = (
            '入口の時刻が決まったので、私は見学券を買った。',
            '入口の時刻が決まらなかったので、私は見学券を買わなかった。',
            '渡し船が出たので、私は見学券を買った。',
            '渡し船が出なかったので、私は見学券を買わなかった。',
            notes[4], notes[5],
            '入口の時刻が決まったので、私は見学券を買いました。',
        )
        if repeat == 'self_subject':
            notes = (*notes[:-1], notes[-1].replace('私は', 'わたしは、'))
        elif repeat == 'conjunction':
            notes = (*notes[:-1], notes[-1].replace('ので、', 'から、'))
        target, first_condition = '見学券', '入口の時刻が決ま'
        authored_heading = '入口の時刻と見学券'
    members = source_snapshot(len(notes) + 1)['members']
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])

    def insert_notes(start, end):
        for index in range(start, end):
            original = members[index]['original']
            response = db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                [original['id'], OWNER, f'2026-11-1{index}T01:00:00', notes[index], '',
                 ['趣味'] if index < 4 else ['生活'], original['emotions'], '[]'])
            assert 'code' not in response, response

    insert_notes(0, 2)
    original_wire = core.semantic_node_local_v4_wire_messages

    def force_history(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:')):
            return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
        return messages

    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)
    seen = []

    def handle(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        seen.append((kind, phase))
        if (kind, phase) == ('MERGE', 'RELATIONS'):
            material = json.loads(wire.legacy_messages(messages)[1]['content'])
            roots = {root['quote']: f"{node['node_id']}.u{i}.e{j}"
                for node in material['candidate_nodes'] for i, unit in enumerate(node['units'], 1)
                for j, root in enumerate(unit['evidence'], 1)}
            case_reading = notes[0].replace('買った。', '買いました。') + notes[1].replace(
                '買わなかった。', '買いませんでした。')
            packet['primary_structures'] = [dict(scope='across_records', heading=authored_heading,
                decision_factor=first_condition,
                criterion=f'{first_condition}ったかで、{target}を買うかを選んでいます。',
                case_reading=case_reading, anchors=[roots[note] for note in notes[:2]])]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(packet)))]))

    proof_failure = None
    simulate_commit_fault = False
    candidate_ids = []
    sql_rpc = service._rpc

    async def commit_with_fault(name, payload):
        if name != 'analysis_cumulative_commit' or 'p_artifact_id' not in payload:
            return await sql_rpc(name, payload)
        candidate_ids.append(str(UUID(payload['p_artifact_id'][9:])))
        if simulate_commit_fault and commit_fault == 'not_committed':
            raise HTTPException(503, 'analysis_storage_unavailable')
        result = await sql_rpc(name, payload)
        if simulate_commit_fault and commit_fault == 'lost_ack':
            raise HTTPException(503, 'analysis_storage_unavailable')
        return result

    monkeypatch.setattr(service, '_rpc', commit_with_fault)

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        if proof_failure == 'offline':
            raise httpx.ConnectError('synthetic predecessor proof outage')
        if proof_failure == 'malformed':
            return httpx.Response(200, json=[{'proof': [{}]}])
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
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)
    monkeypatch.setattr(latest, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(reports, '_require_user_id', AsyncMock(return_value=OWNER))
    app = FastAPI()
    latest.register_self_structure_routes(app)
    reports.register_self_structure_report_routes(app)

    async def read_normal():
        nonlocal proof_failure, simulate_commit_fault
        headers = {'Authorization': 'Bearer synthetic', 'X-Watashi-Map-Renderer': 'semantic.v3'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic',
                                     headers=headers) as client:
            async def get(path):
                response = await client.get(path)
                assert response.status_code == 200, response.text
                return response.json()

            previous = await get('/self-structure/latest?ensure=true')
            axis, = previous['meta']['overview']['primary_structures']
            assert axis['title'] == authored_heading and len(axis['node_refs']) == 2
            assert notify.await_count == 1
            insert_notes(2, len(notes))
            if repeat:
                updated = await get('/self-structure/latest?ensure=true&force=true')
                assert updated['refreshed']
            else:
                for proof_failure, detail in (
                    ('offline', 'analysis_saved_source_unavailable'),
                    ('malformed', 'analysis_saved_artifact_invalid'),
                ):
                    with pytest.raises(HTTPException) as failure:
                        await refresh_myprofile_latest_report(user_id=OWNER, force=True)
                    assert (failure.value.status_code, failure.value.detail) == (503, detail)
                    assert db.query('select id from public.analysis_observed_artifacts')['rows'] == [
                        {'id': previous['report_id']}]
                    retained = await get('/self-structure/latest?ensure=false')
                    assert retained['reason'] == service.PREVIOUS_MAP_RETAINED
                    assert retained['report_id'] == previous['report_id']
                    assert retained['content_text'] == previous['content_text'] and retained['meta'] == previous['meta']
                    assert notify.await_count == 1
                proof_failure = None
                simulate_commit_fault = commit_fault is not None
                if commit_fault == 'not_committed':
                    with pytest.raises(HTTPException) as failure:
                        await refresh_myprofile_latest_report(user_id=OWNER, force=True)
                    assert (failure.value.status_code, failure.value.detail) == (503, 'analysis_storage_unavailable')
                    assert db.query('select id from public.analysis_observed_artifacts')['rows'] == [
                        {'id': previous['report_id']}]
                    assert (await get('/self-structure/latest?ensure=false'))['report_id'] == previous['report_id']
                    assert len(candidate_ids) == 2 and notify.await_count == 1
                    simulate_commit_fault = False
                outcome = await refresh_myprofile_latest_report(user_id=OWNER, force=True)
                simulate_commit_fault = False
                assert outcome['status'] == 'ok'
                updated = await get('/self-structure/latest?ensure=false')
                assert updated['report_id'] == candidate_ids[-1]
                assert len(candidate_ids) == (3 if commit_fault == 'not_committed' else 2)
                assert notify.await_args.kwargs['data']['report_id'] == updated['report_id']
            assert updated['report_id'] != previous['report_id']
            assert seen[-3:] == [('MERGE', phase) for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES]
            original, separate = updated['meta']['overview']['primary_structures']
            assert len(original['node_refs']) == 4
            assert all(note.partition('ので')[0] in original['description'] for note in notes[:4])
            assert '布地の見本' in separate['description']
            for reading, count in ((original, 2), (separate, 1)):
                refs = set(reading['node_refs'])
                assert sum({edge['from_ref'], edge['to_ref']} <= refs for edge in updated['meta']['edges']) == count

            calls = len(seen)
            saved = await get('/self-structure/latest?ensure=false')
            if commit_fault == 'lost_ack':
                # The archived report predates month-start capture. Reopening
                # the current report must work once the current RPC is installed.
                sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
                sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
                reused = await get('/self-structure/latest?ensure=true')
                assert reused['report_id'] == saved['report_id'] and not reused['refreshed']
            detail = (await get('/self-structure/reports/' + updated['report_id']))['item']
            archived = (await get('/self-structure/reports/' + previous['report_id']))['item']
            assert saved['content_text'] == detail['content_text'] == updated['content_text']
            assert saved['meta'] == detail['content_json']['watashiMap'] == updated['meta']
            assert archived['content_json']['watashiMap'] == previous['meta']
            assert len(seen) == calls and notify.await_count == 2

            # This ordinary entry changes the live source guard while the latest
            # saved map is still readable and has no monthly capture of its own.
            extra = members[-1]['original']
            assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                [extra['id'], OWNER, '2026-11-28T01:00:00', '博物館の窓から雨が止むのを見た。', '',
                 ['生活'], extra['emotions'], '[]'])
            retained = await get('/self-structure/latest?ensure=false')
            assert retained['report_id'] == updated['report_id']
            assert retained['reason'] == service.PREVIOUS_MAP_RETAINED
            detail_path = '/self-structure/reports/' + updated['report_id']
            detail = (await get(detail_path))['item']
            assert detail['content_text'] == retained['content_text'] == updated['content_text']
            assert detail['content_json']['watashiMap'] == retained['meta'] == updated['meta']
            assert detail['snapshot_month'] is None
            assert (await client.get(detail_path + '?month=' + archived['snapshot_month'])).status_code == 404
            assert (await get('/self-structure/reports/' + previous['report_id']))['item'] == archived
            assert 'code' not in db.query("update public.profiles set subscription_tier='free' where id=$1", [OWNER])
            assert (await client.get(detail_path)).status_code == 403
            assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
            assert (await get(detail_path))['item'] == detail
            assert len(seen) == calls and notify.await_count == 2

    asyncio.run(read_normal())


def test_item_correction_keeps_an_independent_original_choice_visible(choice_sql_source, monkeypatch):
    from fastapi import FastAPI
    import api_self_structure as latest
    import api_self_structure_reports as reports

    db = choice_sql_source
    notes = (
        '棚に置けたので、私は広口ポットを選んだ。',
        '棚に置けなかったので、私は広口ポットを選ばなかった。',
        '時間が確認できたので、私は案内板の設置を引き受けた。',
        '時間が確認できなかったので、私は案内板の設置を引き受けなかった。',
    )
    explanation = '選んだのは店員です。私は広口ポットを選んでいません。'
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    members = source_snapshot(len(notes))['members']
    for index, (member, note) in enumerate(zip(members, notes, strict=True)):
        original = member['original']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [original['id'], OWNER, f'2026-11-1{index}T01:00:00', note, '', original['category'],
             original['emotions'], '[]'])
    acquired = []

    original_wire = core.semantic_node_local_v4_wire_messages

    def force_history(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (phase == 'NODES' and type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:')):
            return [*messages, dict(role='user', content='x' * model_source.SEMANTIC_MAX_PROMPT_BYTES)]
        return messages

    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', force_history)

    def handle(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, raw = bind_reply(messages)
        acquired.append((kind, phase))
        if (kind, phase) == ('MERGE', 'RELATIONS'):
            # The model selected each full original and the correction, but
            # did not formulate a comparison of the unaffected pair.
            raw['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=wire.compact_json(raw)))]))

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(model_source, 'application_analysis_model_source', lambda: source)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    notify, queued = AsyncMock(), AsyncMock(return_value='queued')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)
    monkeypatch.setattr(service, 'request_map_refresh', queued)

    async def effective_tier(name, payload, *, timeout):
        assert name == 'subscription_effective_tier' and payload == {'p_user_id': OWNER}
        # This fixture has a profile-only Plus assignment, with no store entitlements.
        profile, = db.query('select subscription_tier from public.profiles where id=$1', [OWNER])['rows']
        return httpx.Response(200, json=profile['subscription_tier'],
                              request=httpx.Request('POST', 'https://test.invalid/rest/v1/rpc/' + name))

    monkeypatch.setattr('subscription_store.sb_post_rpc', effective_tier)
    monkeypatch.setattr('analysis_observed_service._rpc', service._rpc)
    monkeypatch.setattr(latest, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(reports, '_require_user_id', AsyncMock(return_value=OWNER))
    app = FastAPI()
    latest.register_self_structure_routes(app)
    reports.register_self_structure_report_routes(app)

    async def check_maps():
        headers = {'Authorization': 'Bearer synthetic', 'X-Watashi-Map-Renderer': 'semantic.v3'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic',
                                     headers=headers) as client:
            async def get(path):
                response = await client.get(path)
                assert response.status_code == 200, response.text
                return response.json()

            previous = await get('/self-structure/latest?ensure=true')
            assert previous['meta'], (previous, acquired)
            assert len(previous['meta']['overview']['primary_structures']) == 2
            assert notify.await_count == 1
            target = next(node for node in previous['meta']['nodes'] if node['title'] == notes[0])
            response = await client.post('/self-structure/map-corrections', json=dict(
                artifact_ref=previous['meta']['projection_of'], kind='node', ref=target['node_ref'],
                field='title', target_text=notes[0], explanation=explanation,
                idempotency_key='pot-choice-by-other-person'))
            assert response.status_code == 200 and response.json()['source_state'] == 'ACTIVE', response.text
            assert queued.await_count == 1
            snapshot = db.query('select public.analysis_cumulative_source_snapshot($1) as snapshot', [OWNER]
                )['rows'][0]['snapshot']
            saved_correction, = snapshot['map_corrections']
            assert [row['record_ref'] for row in saved_correction['target_context']['cohort']] == [
                members[0]['original']['id']]
            updated = await get('/self-structure/latest?ensure=true&force=true')
            assert updated['report_id'] and updated['report_id'] != previous['report_id'], (updated, acquired)
            axis, = updated['meta']['overview']['primary_structures']
            assert '時間が確認できなかった' in axis['description'] and '時間が確認できた' in axis['description']
            assert '広口ポット' not in updated['content_text']
            refs = set(axis['node_refs'])
            assert len(refs) == 2
            assert any({edge['from_ref'], edge['to_ref']} == refs for edge in updated['meta']['edges'])

            calls = len(acquired)
            saved = await get('/self-structure/latest?ensure=false')
            detail = (await get('/self-structure/reports/' + updated['report_id']))['item']
            archived = (await get('/self-structure/reports/' + previous['report_id']))['item']
            assert saved['report_id'] == updated['report_id']
            assert saved['content_text'] == detail['content_text'] == updated['content_text']
            assert saved['meta'] == detail['content_json']['watashiMap'] == updated['meta']
            assert archived['content_text'] == previous['content_text']
            assert archived['content_json']['watashiMap'] == previous['meta']
            assert len(acquired) == calls and notify.await_count == 2

    asyncio.run(check_maps())


def receipt(phase, messages, packet):
    raw = wire.compact_json(packet)
    result = dict(phase=phase, messages_sha256=core.semantic_map_hash(messages), raw=raw,
                  raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop', completion_tokens=100)
    if wire.is_compact(messages):
        result['logical_messages_sha256'] = core.semantic_map_hash(wire.legacy_messages(messages))
    return result


def _merge_snapshot(snapshot):
    parent = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    leaves = []
    for member in parent.frozen.members:
        leaf = core.prepare_semantic_leaf(parent, (member.saved_record_ref,))
        phases, plan, nodes = [], None, None
        for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
            messages = core.semantic_node_local_v4_wire_messages(leaf, phase, plan=plan, nodes=nodes)
            _, _, authored = bind_reply(messages)
            phases.append(receipt(phase, messages, authored))
            if phase == 'PLAN':
                plan = core.admit_semantic_node_local_v4_plan_response(leaf, authored)
            elif phase == 'NODES':
                nodes = core.admit_semantic_node_local_v4_nodes_response(leaf, plan, authored)
        leaves.append((leaf, response(leaf, dict(schema_version=core.semantic_node_local_v4_artifact_schema(leaf),
                                                phases=phases))))
    return core.prepare_semantic_merge(parent, tuple(leaves))


@pytest.fixture(scope='module')
def merged_history():
    snapshot = source_snapshot(2, tier='premium')
    for member, thought, action in zip(snapshot['members'], THOUGHTS, (ACCEPTED, DIVIDED), strict=True):
        member['original'].update(memo=thought, memo_action=action)
    return _merge_snapshot(snapshot)


def merge_artifact(stage, *, source_reading, primary_structures=(), choice_groups=True):
    material = json.loads(stage.material_json)
    raw_plan = packet(stage, [[[(f['field'], f['text'])] for f in material['fields'] if f['record'] == i]
                              for i in dict.fromkeys(field['record'] for field in material['fields'])])
    plan = core.admit_semantic_node_local_v4_plan_response(stage, raw_plan, merge_anchors=True,
        merge_action_sources=True, context_sources=True, distinct_context_sources=True,
        speaker_context_sources=True, attributed_context_sources=True)
    plan_messages = core.semantic_node_local_v4_wire_messages(stage, 'PLAN', merge_source_reading=source_reading)
    node_messages = core.semantic_node_local_v4_wire_messages(stage, 'NODES', plan=plan, merge_source_reading=source_reading)
    _, _, physical_nodes = bind_reply(node_messages)
    raw_nodes = wire.response_codec(node_messages).decode(physical_nodes)
    nodes = core.admit_semantic_node_local_v4_nodes_response(stage, plan, raw_nodes, bound_titles=True, ordered_titles=True)
    joined = core._semantic_v4_join(plan, nodes)
    raw_rel = dict(schema_version=core._semantic_v4_schema('RELATIONS'), nodes_sha256=core.semantic_map_hash(joined),
        qualification_review={}, edges=[], primary_structures=list(primary_structures),
        overview=dict(node_refs=list(nodes['nodes']), title_proposal='', title=WholeMapTitle(material, joined).neutral))
    rel_messages = core.semantic_node_local_v4_wire_messages(stage, 'RELATIONS', plan=plan, nodes=nodes,
        merge_source_reading=source_reading, merge_choice_groups=choice_groups)
    return dict(schema_version=core.semantic_node_local_v4_artifact_schema(stage), merge_wire_version=wire.JUDGMENT_VERSION,
        phases=[receipt('PLAN', plan_messages, wire.response_codec(plan_messages).encode(raw_plan)),
                receipt('NODES', node_messages, physical_nodes),
                receipt('RELATIONS', rel_messages, wire.response_codec(rel_messages).encode(raw_rel))])


def test_history_merge_keeps_self_understanding_with_the_already_recovered_choice():
    reflection = '大切な物でも、返す時刻を自分で確認できると、わたしは安心して貸せると気づきました。'
    notes = ('返す時刻を夕方までと決められたので、私は映写機の貸し出しを引き受けました。',
             '返す時刻が決まらなかったので、私は映写機の貸し出しを引き受けませんでした。',
             reflection)
    snapshot = source_snapshot(len(notes), tier='plus')
    for member, note in zip(snapshot['members'], notes, strict=True):
        member['original'].update(memo=note, memo_action='')
    snapshot['members'][-1]['original']['emotions'] = ['自己理解']
    stage = _merge_snapshot(snapshot)
    artifact = merge_artifact(stage, source_reading=True)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    public = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    graph, description = service.map_projection_for_plan(public, 'plus')
    axis, = graph['overview']['primary_structures']
    assert len(axis['node_refs']) == 3
    assert reflection.removesuffix('。') in description
    assert {edge['relation_kind'] for edge in graph['edges']} == {'CONTEXT_CONTRAST', 'SHARED_MEANING'}
    insight, = [node for node in graph['nodes'] if node['node_kind'] == 'SELF_POSITION']
    assert reflection.removesuffix('。') in insight['explanation']


def test_current_history_merge_recovers_a_grounded_comparison_without_changing_old_receipts(merged_history):
    stage = merged_history
    historical = merge_artifact(stage, source_reading=False)
    assert core.assemble_semantic_node_local_v4(stage, historical)['overview']['primary_structures'] == []
    artifact = merge_artifact(stage, source_reading=True)
    prior_v10 = merge_artifact(stage, source_reading=True, choice_groups=False)
    assert prior_v10['phases'][:2] == artifact['phases'][:2]
    assert prior_v10['phases'][-1]['messages_sha256'] != artifact['phases'][-1]['messages_sha256']
    assert core.assemble_semantic_node_local_v4(stage, prior_v10) == core.assemble_semantic_node_local_v4(stage, artifact)
    retained = []
    joined = core.assemble_semantic_node_local_v4(stage, artifact, retained_axes=retained)
    reading, = joined['overview']['primary_structures']
    assert reading['scope'] == 'across_records'
    assert reading['node_refs'] == ['n1', 'n2']
    assert [[root['field'] for root in evidence] for evidence, _, _ in
            retained[0][1]['witnessed_scoped_commitment']] == [[1, 2], [3, 4]]
    assert '荷物の片づけだけ' in reading['description'] and '受付は先輩に頼みました' in reading['description']

    result = core.build_semantic_stage(stage, response(stage, artifact))
    assert result.coverage['mapped_count'] == 2
    public = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    private_review = result.artifact.private_evidence()['graph']['meaning_review']
    assert [len(roots) for roots in private_review['original_scoped_commitment_roots']] == [2, 2]
    assert 'original_scoped_commitment_roots' not in json.dumps(public)
    for tier in ('free', 'plus', 'premium'):
        graph, description = service.map_projection_for_plan(public, tier)
        assert len(graph['overview']['primary_structures']) == 1
        assert len(graph['nodes']) == 3 and len(graph['edges']) == 2
        assert all(edge['from_ref'] == 'n1' and edge['relation_kind'] == 'CRITERION_EXPRESSION'
                   for edge in graph['edges'])
        assert not any(text in json.dumps(graph, ensure_ascii=False) for text in (*THOUGHTS, ACCEPTED, DIVIDED))
        assert reading['criterion'] in description
        assert ('受付は先輩に頼みました' in description) == (tier != 'free')


@pytest.mark.parametrize('anchors', [['n1.u1.e1', 'n1.u1.e1'], ['n1.u1.e1', 'n99.u1.e1']])
def test_unbound_merge_candidate_can_recover_only_the_existing_witnessed_comparison(merged_history, anchors):
    stage = merged_history
    proposal = dict(scope='across_records', heading='いつも全てを引き受ける', decision_factor='引き受け方',
                    criterion='誰に頼まれても全部引き受けます。', case_reading='どの場面でも全てを担当しました。',
                    anchors=anchors)
    artifact = merge_artifact(stage, source_reading=True, primary_structures=[proposal])
    requests = []

    def generate(request):
        saved = artifact['phases'][len(requests)]
        body = json.loads(request.content)
        requests.append(saved['phase'])
        assert core.semantic_map_hash(body['messages']) == saved['messages_sha256']
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=saved['raw']))]))

    source = model_source.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model_source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=stage.prompt_version, transport=httpx.MockTransport(generate))
    model_reply = asyncio.run(source(stage, per_phase=True))
    assert requests == ['PLAN', 'NODES', 'RELATIONS']
    result = core.build_semantic_stage(stage, model_reply).artifact
    control = core.build_semantic_stage(stage, response(stage, merge_artifact(stage, source_reading=True))).artifact
    public = result.safe_projection(authenticated_owner_scope=OWNER)
    expected = control.safe_projection(authenticated_owner_scope=OWNER)
    assert {key: value for key, value in public.items() if key != 'projection_of'} == {
        key: value for key, value in expected.items() if key != 'projection_of'}
    text = result.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    assert text == control.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    assert proposal['criterion'] not in text
    private_review = result.private_evidence()['graph']['meaning_review']
    assert [len(roots) for roots in private_review['original_scoped_commitment_roots']] == [2, 2]
    assert private_review['node_local_plan']['phase_artifact']['phases'][-1] == artifact['phases'][-1]


@pytest.mark.parametrize('change', [{'anchors': ['n1.u1.e1', {'ref': 'n2.u1.e1'}]},
                                    {'anchors': ['n1.u1.e1', 'not_a_source_ref']},
                                    {'scope': 'unsupported'}, {'criterion': ['malformed']}])
def test_merge_primary_structure_malformed_proposals_are_not_silently_accepted(merged_history, change):
    stage = merged_history
    proposal = dict(scope='across_records', heading='引き受け方', decision_factor='範囲',
                    criterion='範囲を見ます。', case_reading='二つの場面で引き受けました。',
                    anchors=['n1.u1.e1', 'n1.u1.e1'])
    artifact = merge_artifact(stage, source_reading=True, primary_structures=[dict(proposal, **change)])
    with pytest.raises(core.AnalysisSemanticMapError, match='analysis_primary_structure_unbound'):
        core.assemble_semantic_node_local_v4(stage, artifact)


def test_scoped_recovery_does_not_force_replace_an_existing_same_source_map(monkeypatch, merged_history):
    stage = merged_history
    result = core.build_semantic_stage(stage, response(stage, merge_artifact(stage, source_reading=True)))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    initial = json.loads(stage.parent.source_snapshot_json)
    prior_id = str(UUID(int=991))
    old = dict(id=prior_id, period_start=initial['period_start'], period_end=initial['period_end'],
        generated_at=initial['period_end'], title='わたしマップ', snapshot_month=None, captured_at=None,
        content_text=result.artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        content_json=dict(watashiMap=projection, map_context=result.coverage))
    read = AsyncMock(return_value=dict(items=[old], subscription_tier='premium'))
    commit = AsyncMock(side_effect=[initial, prior_id])

    async def prior_proof(path, *, params, timeout):
        from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
        assert path == '/rest/v1/analysis_observed_artifacts'
        assert params['id'] == 'eq.' + prior_id and params['user_id'] == 'eq.' + OWNER
        proof = result.artifact.private_evidence()['graph']['meaning_review'].get(REVIEW_KEY)
        return httpx.Response(200, json=[{'proof': proof}])

    monkeypatch.setattr('supabase_client.sb_get', prior_proof)
    monkeypatch.setattr(service, 'read_maps', read)
    monkeypatch.setattr(service, '_rpc', commit)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    monkeypatch.setattr(service, '_v24_history_uses_per_phase', AsyncMock(return_value=False))
    monkeypatch.setattr(service, '_semantic_history_map', AsyncMock(return_value=(result.artifact, result.coverage)))
    monkeypatch.setattr(model_source, 'is_semantic_analysis_model_source', lambda _: True)
    monkeypatch.setattr(model_source, 'analysis_model_prompt_version', lambda _: stage.prompt_version)
    monkeypatch.setattr(model_source, 'analysis_model_primary_structure_reading', lambda _: 'karen.v3')
    monkeypatch.setattr(model_source, 'require_current_analysis_model_source', lambda _: None)
    recovered = asyncio.run(service._ensure_map(OWNER, force=True, model_source=object()))
    assert recovered['report_id'] == prior_id and not recovered['refreshed']
    operation, args = commit.await_args.args
    assert operation == 'analysis_cumulative_commit' and args['p_force'] is False


@pytest.mark.parametrize('reason', ['not_shown', 'other_actor', 'draft', 'withdrawn', 'wish',
                                    'observed_interaction', 'same_source_twice'])
def test_history_recovery_scopes_the_result_to_the_one_verified_scene(merged_history, reason):
    stage = merged_history
    material = json.loads(stage.material_json)
    fields = {field['field']: field for field in material['fields']}
    nodes = [dict(node_id=f'n{i}', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
        evidence=[dict(field=f['field'], quote=f['text']) for f in fields.values() if f['record'] == i])]) for i in (1, 2)]
    view = core._semantic_v4_view(stage)
    second_action = nodes[1]['units'][0]['evidence'][1]
    number = second_action['field']
    if reason == 'not_shown':
        second_action['quote'] = second_action['quote'].removesuffix('。')
        fields[number]['text'] = second_action['quote']
    elif reason == 'observed_interaction':
        nodes[1]['perspective'] = 'OBSERVED_INTERACTION'
    else:
        action = {'other_actor': DIVIDED.replace('今回は', '先輩が'), 'draft': '例として書きました。' + DIVIDED,
                  'withdrawn': DIVIDED + '最終的には引き受けなかった。', 'same_source_twice': ACCEPTED,
                  'wish': DIVIDED.replace('頼みました。', '頼もうと思いました。')}[reason]
        fields[number]['text'] = action
        second_action['quote'] = DIVIDED if reason in ('draft', 'withdrawn') else action
        view = replace(view, fields=tuple((n, action if n == number else text, ref, base)
                                          for n, text, ref, base in view.fields))
    reading, = core._v3_read_witnessed_scoped_commitments(view, material, nodes, None)
    assert reading['scope'] == 'in_this_record' and reading['node_refs'] == ['n1']


def test_history_comparison_can_use_a_shown_original_omitted_from_model_plan(merged_history):
    stage = merged_history
    material = json.loads(stage.material_json)
    fields = {(field['record'], field['field_path']): field for field in material['fields']}
    kept = (fields[1, 'memo_action'], fields[2, 'memo'])
    nodes = [dict(node_id=f'n{i}', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
        evidence=[dict(field=field['field'], quote=field['text'][:-1])])])
        for i, field in enumerate(kept, 1)]
    retained = []
    reading, = core._v3_read_witnessed_scoped_commitments(stage, material, nodes, retained)
    assert reading['scope'] == 'across_records'
    assert [[root['quote'] for root in evidence] for evidence, _, _ in
            retained[0][1]['witnessed_scoped_commitment']] == [[THOUGHTS[0], ACCEPTED], [THOUGHTS[1], DIVIDED]]
