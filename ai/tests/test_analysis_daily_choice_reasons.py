"""Compare independent accounts without inventing a preference between them."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.daily_alternatives import (
    SAME_ACTION_EDGE, SAME_GROUND_EDGE, choice, comparison,
)
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


WALK = '時間に余裕があったので、図書館まで歩いた。'
REST = '時間に余裕があったので、自宅で横になった。'
DISHES = '洗い物を減らしたかったので、惣菜を買って帰った。'
COOK = '調理する時間がなかったので、惣菜を買って帰った。'


def test_a_common_reason_and_a_common_action_remain_two_separate_comparisons():
    notes = [WALK, REST, DISHES, COOK]
    entries = _recorded_pairs([(s, '') for s in notes], 'daily_reasons')
    assert [e['comparison'] for e in entries] == [True, False]
    assert entries[1]['shared_action']
    saved = _save([(s, '') for s in notes], reading='daily_reasons')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '一方では図書館まで歩きました。もう一方では自宅で横になりました。' in brief
    assert 'どちらも惣菜を買って帰りましたが、理由は異なりました。' in brief
    assert '図書館まで歩いたときも、自宅で横になったときも、時間に余裕があった' in detail
    assert '一方では洗い物を減らしたかったからで、もう一方では調理する時間がなかったからです。' in detail
    assert [e['label'] for e in premium['edges']] == [SAME_GROUND_EDGE, SAME_ACTION_EDGE]
    assert plus['edges'] == premium['edges']
    for tier, graph, body in [('plus', plus, brief), ('premium', premium, detail)]:
        assert [n['title'] for n in graph['nodes']] == [s[:-1] for s in notes]
        assert [n['explanation'] for n in graph['nodes']] == notes
        assert '優先' not in body and 'いつも' not in body
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
    assert not any(n['context'] for n in plus['nodes'])
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', s.split('ので')[0]] for s in notes]
    saved['nodes'][2]['explanation'] = COOK
    stale, _ = map_projection_for_plan(saved, 'premium')
    assert not any(n['context'] for n in stale['nodes'][2:])


@pytest.mark.parametrize('a,b,edge', [
    ('雨が強かったので、バスで帰った。', '雨が強かったので、駅で雨宿りした。', SAME_GROUND_EDGE),
    ('人混みを避けたかったので、一本早い電車に乗った。', '席に座りたかったので、一本早い電車に乗った。', SAME_ACTION_EDGE),
    ('翌朝が早かったので、夜のうちに荷物をまとめた。', '翌朝が早かったので、いつもより早く寝た。', SAME_GROUND_EDGE),
    ('外の空気を吸いたかったので、川沿いを歩いた。', '交通費を節約したかったので、川沿いを歩いた。', SAME_ACTION_EDGE),
    ('帰りの電車が遅れていたので、別の路線で帰った。', '帰りの電車が遅れていたので、駅で電車を待った。', SAME_GROUND_EDGE),
    ('今の気持ちを忘れたくなかったので、手帳に書いた。', '頭の中を整理したかったので、手帳に書いた。', SAME_ACTION_EDGE),
])
def test_repeated_reason_or_action_is_checked_against_each_complete_entry(a, b, edge):
    saved = _save([(text, '') for text in (a, b)], reading='daily_reasons')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert graph['edges'][0]['label'] == edge
        assert [n['title'] for n in graph['nodes']] == [a[:-1], b[:-1]]
        assert [n['explanation'] for n in graph['nodes']] == [a, b]
        assert all(note.split('ので')[0] in text for note in (a, b))


def test_third_account_survives_without_presenting_time_as_the_deciding_factor():
    other = '時間がなかったので、自宅で横になった。'
    notes = [WALK, other, REST]
    saved = _save([(s, '') for s in notes], reading='daily_reasons')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '時間の余裕に違いがありました' not in text
        assert 'その理由は、時間がなかったからです。' in text
        assert {n['explanation'] for n in graph['nodes']} == set(notes)
        assert [e['label'] for e in graph['edges']] == [SAME_GROUND_EDGE]


@pytest.mark.parametrize('other', [
    '時間に余裕があったので、自宅で横になりたかった。', '時間に余裕があったので、友人が自宅で横になった。',
    '時間に余裕があったので、自宅で横になったらしい。', '時間に余裕があった。自宅で横になった。',
    '時間に余裕があったので、夕食を作った。', '時間に余裕があったので、図書館まで歩きました。',
])
def test_an_unrelated_incomplete_or_duplicate_account_does_not_supply_a_branch(other):
    assert comparison([WALK, other]) is None


def test_each_source_has_to_be_fully_recorded():
    fields = {'memo': (dict(field=2, source_role='ORIGINAL_INPUT', text=REST), REST)}
    assert not choice(2, fields, {(2, '時間に余裕があったので')})
    assert not choice(2, fields, {(1, REST[:-1])})
    assert choice(2, fields, {(2, REST[:-1])})
    fields['memo'][0]['fragment_is_complete_field'] = False
    assert not choice(2, fields, {(2, REST[:-1])})
