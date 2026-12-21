"""Conditioned daily alternatives rely on two complete, independent accounts."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.daily_alternatives import ALTERNATIVE_EDGE, comparison
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


WALK = '体力に余裕があったので、公園まで歩いた。'
REST = '体力が残っていなかったので、家で休んだ。'
COOK = '時間に余裕があったので、夕食を作った。'
BUY = '時間がなかったので、弁当を買った。'
SHOP = '時間に余裕があったので、薬局で日用品を買った。'
ORDER = '時間がなかったので、ネットで日用品を注文した。'


def test_four_records_keep_two_different_kinds_of_choices_and_their_reasons_apart():
    notes = [WALK, REST, COOK, BUY]
    saved = _save([(memo, '') for memo in notes], reading='daily_reasons')
    free, _ = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '体力に余裕があったので、公園まで歩きました。' in brief
    assert '体力が残っていなかったので、家で休みました。' in brief
    assert '時間に余裕があったので、夕食を作りました。' in brief
    assert '時間がなかったので、弁当を買いました。' in brief
    assert '公園まで歩いたのは、体力に余裕があったからです。' in detail
    assert '家で休んだのは、体力が残っていなかったからです。' in detail
    assert '夕食を作ったのは、時間に余裕があったからです。' in detail
    assert '弁当を買ったのは、時間がなかったからです。' in detail
    assert not any(n['context'] for n in free['nodes'] + plus['nodes'])
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 2
    for tier, graph, text in [('plus', plus, brief), ('premium', premium, detail)]:
        assert [axis['title'] for axis in graph['overview']['primary_structures']] == ['体力と過ごし方', '時間と食事の用意']
        assert [n['title'] for n in graph['nodes']] == [s[:-1] for s in notes]
        assert [n['explanation'] for n in graph['nodes']] == notes
        assert all(edge['label'] == ALTERNATIVE_EDGE for edge in graph['edges'])
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, text)
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', s.split('ので')[0]] for s in notes]
    saved['nodes'][0]['explanation'] = COOK
    stale, _ = map_projection_for_plan(saved, 'premium')
    assert not stale['nodes'][0]['context'] and not stale['nodes'][1]['context']


def test_a_purchase_and_order_refer_to_the_same_item_even_in_reverse_order():
    saved = _save([(ORDER, ''), (SHOP, '')], reading='daily_reasons')
    graph, text = map_projection_for_plan(saved, 'premium')
    assert '時間と日用品の買い方' in text
    assert 'ネットで日用品を注文したのは、時間がなかったからです。' in text
    assert '薬局で日用品を買ったのは、時間に余裕があったからです。' in text
    assert [n['explanation'] for n in graph['nodes']] == [ORDER, SHOP]


def test_a_third_choice_under_the_same_condition_cannot_be_hidden_to_force_a_pattern():
    notes = [WALK, REST, '私は体力に余裕があったので、家で休みました。', COOK, BUY]
    pairs = _recorded_pairs([(memo, '') for memo in notes], 'daily_reasons')
    assert [p['visible']['title'] for p in pairs if p['connection'][1] == ALTERNATIVE_EDGE] == ['時間と食事の用意']


@pytest.mark.parametrize('left,right', [
    (WALK, BUY), (REST, COOK), (SHOP, ORDER.replace('日用品', '食材')),
    (WALK, REST.replace('体力', '時間')), (WALK, REST.replace('残っていなかった', 'あった')),
    (WALK, REST.replace('休んだ', '休みたかった')), (WALK, REST.replace('休んだ', '休む予定だった')),
    (WALK, REST.replace('家で', '友人が家で')), (WALK, '妹は' + REST),
    (WALK, REST + 'これは仮定の話だ。'), (WALK, REST.replace('ので、', '。')),
])
def test_unrelated_unstated_and_hypothetical_reasons_cannot_support_the_comparison(left, right):
    assert not comparison([left, right])
    pairs = _recorded_pairs([(left, ''), (right, '')], 'daily_reasons')
    assert not any(p['connection'][1] == ALTERNATIVE_EDGE for p in pairs)
