"""Distinguish reasons from accompanying circumstances across a shopping trip."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.daily_alternatives import (
    ALTERNATIVE_EDGE, CAPACITY_EDGE, choice,
)
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


SHOP = ('時間に余裕があった。', 'スーパーに寄って、食材を買った。')
ORDER = ('時間がなかった。', 'ネットで食材を注文した。')
COOK = ('時間があったので、', '家で夕食を作った。')
BUY = ('時間が足りなかった。', 'コンビニに寄ってお弁当を買った。')


@pytest.mark.parametrize('records', [
    [SHOP, ORDER],
    [('時間に余裕がありました。', '仕事帰りにスーパーに立ち寄って、食材を買いました。'),
     ('時間がありませんでした。', '通販で食材を注文しました。')],
    [('時間があった。', '家で夕食を作った。'),
     ('時間がなかった。', 'コンビニに寄ってお弁当を買って帰った。')],
])
def test_store_visit_and_purchase_keep_their_order_without_a_causal_claim(records):
    saved = _save(records, reading='daily_context')
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, plan)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (graph, text)
        assert [node['explanation'] for node in graph['nodes']] == [m + a for m, a in records]
        assert [edge['label'] for edge in graph['edges']] == [CAPACITY_EDGE]
        assert '寄って' in text and '寄って' in graph['edges'][0]['explanation']
        assert all(word not in text for word in ('ので', '理由', 'からです', '分かれ目'))
        if plan == 'premium':
            assert [n['context'] for n in graph['nodes']] == [['一緒に書いたこと', m[:-1]] for m, _ in records]


@pytest.mark.parametrize('records', [[COOK, BUY], [BUY, COOK]])
def test_only_the_writer_explained_choice_is_displayed_as_a_reason(records):
    saved = _save(records, reading='daily_context')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(json.loads(json.dumps(saved)), 'premium')
    assert '時間があったので、家で夕食を作りました。' in brief
    assert '家で夕食を作ったのは、時間があったからです。' in detail
    assert 'コンビニに寄ってお弁当を買った記録には「時間が足りなかった」とあります。' in detail
    assert '時間が足りなかったので' not in brief + detail
    assert not any(n['context'] for n in plus['nodes'])
    assert premium['nodes'][records.index(COOK)]['context'] == ['選んだ理由', '時間があった']
    assert premium['nodes'][records.index(BUY)]['context'] == ['一緒に書いたこと', '時間が足りなかった']
    assert [n['explanation'] for n in premium['nodes']] == [m + a for m, a in records]
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_two_explicit_reasons_survive_reopening_with_the_complete_actions():
    records = [COOK, ('時間がなかったので、', BUY[1])]
    saved = _save(records, reading='daily_reasons')
    for plan in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert [e['label'] for e in graph['edges']] == [ALTERNATIVE_EDGE]
        assert '時間の余裕が食事をどう用意するかに関わっていました' in body
        assert [n['title'] for n in graph['nodes']] == [m + a[:-1] for m, a in records]
        assert [n['explanation'] for n in graph['nodes']] == [m + a for m, a in records]
        if plan == 'premium':
            assert 'コンビニに寄ってお弁当を買ったのは、時間がなかったからです。' in body


def test_separate_citations_must_cover_the_entire_action_in_the_same_field():
    fields = {path: (dict(field=i, source_role='ORIGINAL_INPUT', text=text), text)
              for i, (path, text) in enumerate(zip(('memo', 'memo_action'), SHOP), 1)}
    thought, visit, item = (1, SHOP[0][:-1]), (2, 'スーパーに寄って'), (2, '食材を買った')
    assert choice(1, fields, {thought, visit, item})
    for citations in ({thought, visit}, {thought, item}, {thought, visit, (3, item[1])}, {thought, visit, (2, '買った')}):
        assert not choice(1, fields, citations)


@pytest.mark.parametrize('action', [
    '弟がスーパーに寄って、食材を買った。', 'スーパーに寄って、弟が食材を買った。',
    'スーパーに寄って、食材を買いたかった。', 'スーパーに寄って、食材を買っていない。',
    'スーパーに寄って、食材を買った。訂正、洗剤を買った。', 'スーパーに寄って、日用品を買った。',
    'スーパーに寄って、食材を買う予定だった。', 'スーパーに寄って、食材を買ったらしい。',
])
def test_incomplete_different_or_third_party_actions_are_not_a_match(action):
    assert not _recorded_pairs([(SHOP[0], action), ORDER], 'daily_context')


def test_a_competing_account_blocks_the_simple_contrast():
    assert not _recorded_pairs([SHOP, ORDER, (ORDER[0], '近所の店に寄って食材を買った。')], 'daily_context')
    assert not _recorded_pairs([COOK, BUY, ('時間があった。', BUY[1])], 'daily_context')


def test_mixed_pair_survives_an_unrelated_entry_but_not_a_counterexample():
    other = ('時間があった。', '公園まで歩いた。')
    pairs = _recorded_pairs([COOK, other, BUY], 'daily_context')
    assert [pair['connection'][1] for pair in pairs] == [CAPACITY_EDGE]
    assert not _recorded_pairs([COOK, other, BUY, ('時間があった。', BUY[1])], 'daily_context')
