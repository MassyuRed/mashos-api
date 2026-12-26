"""Compare places across records without turning circumstances into motives."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import PLACE_EDGE, SETTING_EDGE
from test_analysis_activity_places import _entries, _field
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


STUDY = [('家が騒がしかった。', '図書館で英語を勉強した。'), ('図書館が閉まっていた。', '家で英語を勉強した。')]
READ = [('図書室が混んでいました。', '中庭で本を読みました。'), ('中庭が寒かったです。', '図書室で本を読みました。')]
LUNCH = [('雨が降っていたので、', '食堂でお弁当を食べた。'), ('天気がよかった。', '公園でお弁当を食べた。')]
WRITE = [('静かな場所で集中したかったので、', '図書館でレポートを書いた。'),
         ('同僚と相談しながら進めたかったので、', '職場でレポートを書いた。')]


@pytest.mark.parametrize('rows', [STUDY, READ, READ[::-1]])
def test_actual_place_is_not_the_place_being_described(rows):
    saved = _save(rows, reading='activity_places')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, text)
        edge, = graph['edges']
        assert edge['label'] == SETTING_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
        assert all(word not in text + edge['explanation'] for word in ('理由', 'ので', 'からです', '分かれ目'))
        assert ('もう一方の場所の様子にも触れています' in text) == (tier == 'premium')
        assert '様子を書き留めた場所' not in text
        if tier == 'premium':
            places = [action.split('で')[0] for _, action in rows]
            assert 'と'.join(places) + 'のどちらで' in text
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        for node, (thought, action) in zip(graph['nodes'], rows, strict=True):
            assert node['title'].startswith(action.split('で')[0] + 'で')
            assert node['explanation'] == thought + action
            assert thought[:-1] in node['summary'] and thought[:-1] in text
            assert node['context'] == (['一緒に書いたこと', thought[:-1]] if tier == 'premium' else [])
    saved['nodes'][0]['explanation'] = rows[1][0] + rows[0][1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('rows', [LUNCH, LUNCH[::-1]])
def test_a_reason_is_displayed_only_on_the_branch_where_it_was_stated(rows):
    saved = _save(rows, reading='activity_places')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '雨が降っていたので、食堂でお弁当を食べました。' in brief
    assert '食堂でお弁当を食べたのは、雨が降っていたからです。' in detail
    assert '公園でお弁当を食べた記録には「天気がよかった」とあります。' in detail
    assert not any(n['context'] for n in plus['nodes'])
    assert premium['nodes'][rows.index(LUNCH[0])]['context'] == ['選んだ理由', '雨が降っていた']
    assert premium['nodes'][rows.index(LUNCH[1])]['context'] == ['一緒に書いたこと', '天気がよかった']
    assert '天気がよかったので' not in brief + detail


@pytest.mark.parametrize('rows', [WRITE, WRITE[::-1],
    [('一人で勉強したかったので、', '自宅で数学を勉強した。'),
     ('友達と相談しながら勉強したかったので、', '自習室で数学を勉強した。')]])
def test_wanted_working_conditions_do_not_become_results(rows):
    saved = _save(rows, reading='activity_places')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        edge, = graph['edges']
        assert edge['label'] == PLACE_EDGE
        assert ('どう作業を進めたいか' in body) == (tier == 'premium')
        assert all(word not in body for word in ('集中できた', '相談した。', 'いつも', '必ず'))
        for node, (reason, action) in zip(graph['nodes'], rows, strict=True):
            assert node['title'] == action[:-1] and node['explanation'] == reason + action
            assert reason[:-3] in body and reason[:-3] in node['summary']
            assert node['context'] == (['選んだ理由', reason[:-3]] if tier == 'premium' else [])


def test_model_may_repeat_complete_fields_but_not_leave_out_a_condition_or_action():
    fields = [_field(2*i+j+1, i+1, text, ('memo', 'memo_action')[j])
              for i, row in enumerate(STUDY) for j, text in enumerate(row)]
    origins = {f['field']: [('RECORDED', f['text'][:-1])] for f in fields}
    origins[2] *= 2
    pair, = _entries(fields, origins)
    assert pair['connection'][1] == SETTING_EDGE
    for incorrect in ([], [('RECORDED', '英語を勉強した')], [('PERSON_WISH', STUDY[0][1])],
                      origins[2] + [('DECIDED_PLAN', STUDY[0][1])]):
        assert not _entries(fields, {**origins, 2: incorrect})
    assert not _entries(fields, origins, occupied={1})
    assert not _entries(fields + [_field(5, 3, '雨が降っていた。'), _field(
        6, 3, '食堂で英語を勉強した。', 'memo_action')], origins)


@pytest.mark.parametrize('other', [
    ('図書館が閉まっていた。', '弟が家で英語を勉強した。'),
    ('図書館が閉まっていた。', '家で数学を勉強した。'),
    ('図書館が閉まっていた。', '家で英語を勉強しなかった。'),
    ('図書館が閉まっていた。', '家で英語を勉強したかった。'),
    ('図書館が閉まっていた。', '家で英語を勉強する予定。'),
    ('図書館が閉まっていた。', '家で英語を勉強したらしい。'),
    ('図書館が閉まっていた。', '家で英語を勉強した。訂正、数学だった。'),
    ('図書館が閉まっていたかもしれない。', '家で英語を勉強した。'),
    ('図書館が閉まっていた。家で英語を勉強した。', ''),
    ('もし図書館が閉まっていたら。', '家で英語を勉強した。'),
])
def test_other_actor_other_object_and_unconfirmed_activities_are_not_comparisons(other):
    assert not _recorded_pairs([STUDY[0], other], 'activity_places')


def test_same_setting_can_accompany_different_actions_without_explaining_them():
    rows = [('雨が降っていた', '休憩室でお弁当を食べた'), ('雨が降っていた', '教室でお弁当を食べた')]
    saved = _save(rows, reading='activity_places')
    graph, brief = map_projection_for_plan(saved, 'plus')
    assert 'どちらの記録にも「雨が降っていた」とあります。' in brief
    assert '理由' not in brief
    assert [n['explanation'] for n in graph['nodes']] == ['。'.join(row) for row in rows]


def test_an_unpaired_situation_does_not_erase_an_independent_reason():
    fields = [_field(1, 1, '雨が降っていたので、'), _field(2, 1, '食堂でお弁当を食べた。', 'memo_action'),
              _field(3, 2, '天気がよかった。'), _field(4, 2, '食堂でお弁当を食べた。', 'memo_action')]
    entry, = _entries(fields)
    assert not entry['connection'] and entry['visible']['scope'] == 'in_this_record'
    assert '雨が降っていた' in entry['visible']['description']
    assert '天気がよかった' not in entry['visible']['description']
