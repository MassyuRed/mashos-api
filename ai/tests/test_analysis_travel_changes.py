"""A past plan, the writer's reason for changing it, and an actual journey."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.travel_changes import (
    REASON, TRAVEL_EDGE, comparison, read, structures, verified_change,
)
from test_analysis_consultation_turns import _save


BIKE = '自転車で行くつもりだったけど、雨が降っていたので、バスで駅まで行った。'
TAXI = '私は駅まで歩く予定だったが、荷物が多かったので、タクシーで駅まで行った。'
HOME = '僕はバスで帰るつもりだったけれど、バスが遅れていたので、歩いて帰った。'
LIBRARY = '私は図書館まで電車で行く予定だったけど、電車が止まっていたから、自転車で図書館まで行った。'
RAIN = '私は自転車で職場まで行くつもりだったけど、雨が降っていたので、電車で職場まで行った。'
FLAT = '私は自転車で職場まで行くつもりだったけど、タイヤがパンクしていたので、歩いて職場まで行った。'


@pytest.mark.parametrize('fields,plan,reason,action,polite,extra', [
    ((BIKE, ''), '自転車で行くつもり', '雨が降っていた', 'バスで駅まで行った', 'バスで駅まで行きました', '自転車で出発'),
    (('私はバスで病院に行く予定だったけど、', '荷物が重かったので、タクシーで病院まで行った。'),
     'バスで病院に行く予定', '荷物が重かった', 'タクシーで病院まで行った', 'タクシーで病院まで行きました', 'バスで病院に行った'),
    (('僕は桜木町駅まで歩くつもりだったが、時間が足りなかったので、タクシーで桜木町駅まで行った。', ''),
     '桜木町駅まで歩くつもり', '時間が足りなかった', 'タクシーで桜木町駅まで行った', 'タクシーで桜木町駅まで行きました', '桜木町駅まで歩いた'),
    ((TAXI, ''), '駅まで歩く予定', '荷物が多かった', 'タクシーで駅まで行った', 'タクシーで駅まで行きました', '駅まで歩いた'),
    ((HOME, ''), 'バスで帰るつもり', 'バスが遅れていた', '歩いて帰った', '歩いて帰りました', 'バスで帰った'),
    ((LIBRARY, ''), '図書館まで電車で行く予定', '電車が止まっていた', '自転車で図書館まで行った', '自転車で図書館まで行きました', '図書館まで電車で行った'),
    (('私は会場まで歩いて行くつもりだったが、足が痛かったため、', 'バスで会場まで行きました。'),
     '会場まで歩いて行くつもり', '足が痛かった', 'バスで会場まで行った', 'バスで会場まで行きました', '途中まで歩いた'),
    (('', '車で帰る予定でしたが、雪が降っていたので、電車で帰りました。'),
     '車で帰る予定', '雪が降っていた', '電車で帰った', '電車で帰りました', '、車で帰った'),
    (('わたしは自転車で学校に向かう予定だったけれども、風が強かったので学校まで歩いた。', ''),
     '自転車で学校に向かう予定', '風が強かった', '学校まで歩いた', '学校まで歩きました', '自転車に乗った'),
])
def test_plan_reason_and_actual_trip_survive_reload(fields, plan, reason, action, polite, extra):
    saved = _save([fields], reading='travel_changes')
    stored = json.loads(json.dumps(saved, ensure_ascii=False))
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(stored, tier)
        section, = graph['overview']['primary_structures']
        node, = graph['nodes']
        assert section['scope'] == 'in_this_record' and section['node_refs'] == [node['node_ref']]
        assert node['evidence_badge_count'] == 1 and not graph['edges']
        assert node['explanation'] == ''.join(fields)
        assert node['title'] == f'{plan}だったが、{reason}ので、{action}'
        assert all(term not in str(graph) + body for term in (extra, 'いつも', '傾向', '優先した', '乗り換えた'))
        if tier == 'premium':
            assert node['context'] == [REASON, reason]
            assert node['summary'] == f'{plan}でした。{action}のは、{reason}からです。'
            assert body.endswith(node['summary'])
        else:
            assert body.endswith(f'{plan}でしたが、{polite}。{reason}からです。') and not node['context']
    assert saved == stored


@pytest.mark.parametrize('notes', [(RAIN, FLAT), (FLAT, RAIN)])
def test_two_reasons_explain_two_outcomes_of_the_same_plan(notes):
    saved = _save([(note, '') for note in notes], reading='travel_changes')
    before = deepcopy(saved)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges']
    edge, = plus['edges']
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST' and edge['label'] == TRAVEL_EDGE
    assert [edge['from_ref'], edge['to_ref']] == plus['accessibility_linear_order']
    assert '雨が降っていたので、電車で職場まで行きました。' in brief
    assert 'タイヤがパンクしていたので、歩いて職場まで行きました。' in brief
    assert '電車で職場まで行ったのは、雨が降っていたからです。' in detail
    assert '歩いて職場まで行ったのは、タイヤがパンクしていたからです。' in detail
    for body in (brief, detail):
        assert 'どちらも自転車で職場まで行くつもりでした。' in body
        assert '自転車で職場まで行った' not in body and 'いつも' not in body
    for graph in (plus, premium):
        for note, node in zip(notes, graph['nodes'], strict=True):
            reason, other = ('雨が降っていた', 'パンク') if note == RAIN else ('タイヤがパンクしていた', '雨')
            assert node['explanation'] == note and node['evidence_badge_count'] == 1
            assert '自転車で職場まで行くつもりだったが、' in node['title']
            assert reason in node['title'] and other not in str(node)
            assert node['context'] == ([REASON, reason] if graph is premium else [])
    assert saved == before
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('text', [
    '明日駅まで歩く予定だったが、荷物が多かったので、タクシーで行った。',
    '私は電車で行く予定だったけど、雨が強かったので、明日駅まで車で行った。',
    BIKE.replace('バスで駅', 'バスで昨日駅'), BIKE.replace('バスで駅', 'バスで翌日駅'),
    '弟は' + BIKE, '明日は' + BIKE, '例として、' + BIKE, '「' + BIKE + '」と聞いた。',
    BIKE.replace('バスで', '姉はバスで'), BIKE.replace('バスで', '翌日、バスで'),
    BIKE.replace('行った', '行く予定だ'), BIKE.replace('行った', '行けなかった'),
    BIKE.replace('行った', '行かなかった'), BIKE.replace('行った', '行きたかった'),
    BIKE.replace('行った', '行こうとした'), BIKE.replace('行った', '行ったかもしれない'),
    BIKE.replace('行った', '行ったらしい'), BIKE.replace('行った', '行ったと聞いた'),
    BIKE.replace('だったけど', 'だが'), BIKE.replace('だったけど', 'だったら'),
    BIKE.replace('ので、', '。'), BIKE.replace('ので、', 'ときは、'), BIKE.replace('ので', 'らしいので'),
    BIKE.replace('バスで', '自転車で'), BIKE.replace('行った', '帰った'),
    BIKE + '訂正、実際は自転車だった。', BIKE + '翌日は車で行った。',
    TAXI.replace('タクシーで', '歩いて'), TAXI.replace('タクシーで', '徒歩で'),
    TAXI.replace('駅まで行った', '公園まで行った'), TAXI.replace('荷物が', '友人の荷物が'),
    HOME.replace('帰った', '行った'), HOME.replace('バスが', '電車が'),
    HOME.replace('歩いて', '路線バスで'), LIBRARY.replace('自転車で図書館', '自転車で劇場'),
    '車で行く予定だったが、雨が降っていたので、自家用車で駅まで行った。',
    '電車で行く予定だったけど、雨が降ったら、タクシーで行くつもり。',
])
def test_tentative_different_actors_different_destinations_and_unchanged_methods_are_not_a_change(text):
    assert not read(text)


@pytest.mark.parametrize('other', [
    FLAT.replace('職場', '学校'), FLAT.replace('自転車', '車'), RAIN,
    FLAT.replace('タイヤがパンクしていた', '雨が降っていた'),
    FLAT.replace('私は', '母が'), FLAT.replace('行った', '行きたかった'),
])
def test_a_road_or_weather_word_is_not_enough_to_join_unrelated_accounts(other):
    assert not comparison([RAIN, other])


def _fields():
    return [dict(field=idx, record=1, text=text, source_role='ORIGINAL_INPUT', field_path=path)
            for idx, (path, text) in enumerate([('memo', 'バスで行く予定だったが、荷物が多かったので、'),
                                               ('memo_action', '駅までタクシーで行きました。')], 1)]


def _entries(fields, origins=None, occupied=()):
    return list(structures(dict(fields=fields), origins or {f['field']: [('RECORDED', f['text'])] for f in fields},
                           set(occupied)))


@pytest.mark.parametrize('update', [
    dict(field=1), dict(record=2), dict(source_role='USER_DEEP_INSIGHT_ANSWER'),
    dict(fragment_is_complete_field=False), dict(field_path='memo'),
    dict(text='友人は駅までタクシーで行きました。'), dict(text='翌日は駅までタクシーで行きました。'),
])
def test_original_fields_only_join_within_one_complete_sentence(update):
    fields = _fields()
    assert _entries(fields[::-1]) and not _entries(fields, occupied={1})
    fields[-1].update(update)
    assert not _entries(fields)


@pytest.mark.parametrize('mode', [None, 'PERSON_WISH', 'PERSON_JUDGMENT', 'DECIDED_PLAN'])
def test_each_completed_journey_needs_unambiguous_full_evidence(mode):
    fields = _fields()
    why, action = [f['text'] for f in fields]
    origins = {1: [('RECORDED', why)], 2: [('RECORDED', action)] * 2}
    entry, = _entries(fields, origins)
    roots, _, explanation = entry['scenes'][0]
    assert len(roots) == 2 and explanation == why + action
    assert not _entries(fields, {1: [('RECORDED', why)]})
    assert not _entries(fields, {1: [('RECORDED', why)], 2: [('RECORDED', action[:-2])]})
    assert not _entries(fields, {1: [('RECORDED', why)], 2: [(mode, action)]})
    origins[2].append((mode, action))
    assert not _entries(fields, origins)


def test_replay_requires_the_saved_action_reason_actor_and_heading():
    saved = _save([(BIKE, '')], reading='travel_changes')
    node, = saved['nodes']
    axis, = saved['overview']['primary_structures']
    assert verified_change(axis, node)
    assert not verified_change(axis, dict(node, perspective='OTHER'))
    assert not verified_change(axis, dict(node, evidence_badge_count=0))
    assert not verified_change(axis, dict(node, explanation=HOME))
    assert not verified_change(dict(axis, description='天候とは関係ありません。'), node)


def test_planned_annotation_is_confined_to_the_first_field_and_cannot_confirm_execution():
    fields = _fields()
    plan = fields[0]['text'] = 'バスで行く予定だったが、'
    action = fields[1]['text'] = '荷物が多かったので、駅までタクシーで行きました。'
    assert _entries(fields, {1: [('DECIDED_PLAN', plan)], 2: [('RECORDED', action)]})
    assert not _entries(fields, {1: [('RECORDED', plan)], 2: [('DECIDED_PLAN', action)]})
    assert not _entries(fields, {1: [('PERSON_WISH', plan)], 2: [('RECORDED', action)]})
    fields[0]['text'] = plan + action
    assert not _entries(fields[:1], {1: [('DECIDED_PLAN', plan + action)]})


def test_three_distinct_actual_methods_keep_three_independent_explanations():
    snow = RAIN.replace('雨が降っていた', '雪が降っていた').replace('電車で', 'バスで')
    notes = RAIN, FLAT, snow
    saved = _save([(note, '') for note in notes], reading='travel_changes')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert not graph['edges'] and [n['explanation'] for n in graph['nodes']] == list(notes)
        assert len(graph['overview']['primary_structures']) == 3
        for note, node in zip(notes, graph['nodes'], strict=True):
            reason = note.split('、')[1][:-2]
            assert reason in node['title'] and reason in body
            assert node['context'] == ([REASON, reason] if tier == 'premium' else [])


def test_an_uncited_third_trip_does_not_turn_the_first_two_into_a_comparison():
    third = RAIN.replace('雨が降っていた', '雪が降っていた').replace('電車で', 'バスで')
    fields = [dict(record=i, field=i, text=text, field_path='memo', source_role='ORIGINAL_INPUT')
              for i, text in enumerate((RAIN, FLAT, third), 1)]
    assert not _entries(fields, {1: [('RECORDED', RAIN)], 2: [('RECORDED', FLAT)]})
