"""Keep the travel plan, destination, selected setting and each reason together."""
from copy import deepcopy
import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.travel_changes import (
    TRAVEL_EDGE, REASON, read, structures,
)
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_named_contacts import core, maps


_RAIN = '駅まで歩く予定でしたが、雨が降っていたので、バスで行きました。'
_LOAD = '駅まで歩く予定でしたが、荷物が重かったので、タクシーで行きました。'
_LEG = '駅まで歩く予定でしたが、膝が痛かったので、バスで行きました。'
_LATE = '駅まで歩く予定でしたが、時間がなかったので、タクシーで行きました。'
_EXAMPLES = [(_RAIN, '仕事'), (_LOAD, '仕事'), (_LEG, '趣味'), (_LATE, '趣味')]


def _save(monkeypatch, records):
    def prepare(rows):
        snapshot = source_snapshot(len(rows), tier='plus')
        for row, (memo, category) in zip(snapshot['members'], records, strict=True):
            row['original'].update(memo=memo, memo_action='', category=[category], emotions=['平穏'],
                                   emotion_details=[dict(type='平穏', strength='medium')])
        return maps.prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
            recover_witnessed_structures=True)

    monkeypatch.setattr(turns, '_prepare', prepare)
    return turns._save([(text, '') for text, _ in records], reading='travel_changes')


@pytest.mark.parametrize('rows', [_EXAMPLES, _EXAMPLES[::-1], _EXAMPLES[::2] + _EXAMPLES[1::2]])
def test_two_settings_and_four_independent_reasons(monkeypatch, rows):
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    outputs = {}
    for tier in ('plus', 'premium', 'plus'):
        view, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (view, body)
        assert outputs.setdefault(tier, body) == body
        assert len(view['nodes']) == 4 and len(view['edges']) == 2
        assert {node['explanation'] for node in view['nodes']} == {r[0] for r in rows}
        assert '駅まで歩いた' not in body and 'いつも' not in body
        nodes = {node['node_ref']: node for node in view['nodes']}
        for edge in view['edges']:
            assert edge['label'] == TRAVEL_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
            pair = [nodes[edge[key]] for key in ('from_ref', 'to_ref')]
            assert len({dict(rows)[n['explanation']] for n in pair}) == 1
        for axis in view['overview']['primary_structures']:
            for note, setting in rows:
                assert (read(note).reason in axis['description']) == (setting in axis['title'])
        for node in view['nodes']:
            text = node['explanation']
            trip = read(text)
            assert dict(rows)[text] in node['title'] and trip.actual.mode in node['title']
            assert '駅' in node['title'] and trip.reason in node['summary']
            assert node['evidence_badge_count'] == 1
            assert node['context'] == ([REASON, trip.reason] if tier == 'premium' else [])
            assert not any(read(other).reason in str(node) for other, _ in rows if text != other)
    assert saved == original and outputs['plus'] != outputs['premium']


@pytest.mark.parametrize('notes', [[_RAIN, _LEG], [_LOAD, _LATE], [_LOAD, _LEG]])
def test_two_settings_may_share_an_outcome_for_different_reasons(monkeypatch, notes):
    rows = list(zip(notes, ('仕事', '趣味'), strict=True))
    saved = _save(monkeypatch, rows)
    for tier in ('plus', 'premium'):
        view, body = map_projection_for_plan(saved, tier)
        assert len(view['nodes']) == 2 and len(view['edges']) == 1
        assert body.index('仕事') < body.index(read(notes[0]).reason) < body.index('趣味') < body.index(read(notes[1]).reason)
        assert '駅まで歩く予定' in body
        for n, (text, setting) in zip(view['nodes'], rows, strict=True):
            assert setting in n['title'] and read(text).reason in n['summary']


@pytest.mark.parametrize('update', ['uncovered', 'missing-category', 'different-goal', 'duplicate', 'different-plan', 'someone-else'])
def test_incomplete_groups_do_not_supply_two_comparisons(update):
    fields = [dict(record=i, field=i, text=text, field_path='memo', source_role='ORIGINAL_INPUT')
              for i, (text, _) in enumerate(_EXAMPLES, 1)]
    records = [dict(record=i, selected_categories=[topic]) for i, (_, topic) in enumerate(_EXAMPLES, 1)]
    if update == 'missing-category':
        records[2]['selected_categories'] = []
    if update == 'duplicate':
        fields[2]['text'] = fields[3]['text']
    if update == 'different-plan':
        fields[2]['text'] = fields[2]['text'].replace('歩く', '自転車で行く')
    if update == 'different-goal':
        fields[2]['text'] = fields[2]['text'].replace('駅', '会社')
    if update == 'someone-else':
        fields[2]['text'] = '弟は' + fields[2]['text']
    origins = {f['field']: [('RECORDED', f['text'])] for f in fields}
    if update == 'uncovered':
        origins[2] = [('DECIDED_PLAN', fields[1]['text'])]
    rows = list(structures(dict(fields=fields, records=records), origins, set()))
    assert not any(row['connection'] for row in rows)


@pytest.mark.parametrize('update', ['category', 'account', 'heading'])
def test_no_enrichment_after_a_partial_change(monkeypatch, update):
    saved = _save(monkeypatch, _EXAMPLES[::2])
    if update == 'category':
        saved['nodes'][0]['title'] = saved['nodes'][0]['title'].replace('仕事', '趣味')
    if update == 'account':
        saved['nodes'][0]['explanation'] = _LOAD
    if update == 'heading':
        saved['overview']['primary_structures'][0]['title'] = '仕事の外出'
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('actual', ['タクシーで行った', '駅までタクシーに乗って行った', 'バスに乗って駅へ行った'])
def test_reordered_plan_and_spoken_trip_keep_their_sources(monkeypatch, actual):
    rows = [('駅まで自転車で行く予定だったけど、雨が降り出したので、バスで行った。', '仕事'),
            (f'自転車で駅へ行く予定だったけど、荷物が多かったので、{actual}。', '趣味')]
    saved = _save(monkeypatch, rows)
    for plan in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, plan)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (graph, body)
        assert len(graph['edges']) == 1 and len(graph['nodes']) == 2
        assert {n['explanation'] for n in graph['nodes']} == {r[0] for r in rows}
        assert '仕事' in body and '趣味' in body and 'のときは、バスに乗ったのは' not in body
        assert '雨が降り出した' in body and '荷物が多かった' in body


@pytest.mark.parametrize('plan', ['駅へバスで行く', '自転車で図書館へ行く', '自転車で駅へ帰る',
                                  '自転車で駅へ向かう', '自転車で行く'])
def test_different_plans_never_gain_a_link_from_a_shared_mode(plan):
    from cocolon_meaning_experience_engine.cores.analysis.travel_changes import comparison
    assert not comparison(['駅まで自転車で行く予定だったけど、雨が降り出したので、バスに乗って駅へ行った。',
                           f'{plan}予定だったけど、荷物が多かったので、タクシーで駅へ行った。'])


_FROM_STATION = '駅から会場まで歩く予定だったが、荷物が重かったので駅から会場までタクシーで行った。'
_IN_RAIN = '駅から会場まで歩く予定だったけど、雨が降り出したので、バスで行った。'


@pytest.mark.parametrize('other', ['趣味', '仕事'])
@pytest.mark.parametrize('reverse', [False, True])
def test_journey_keeps_both_ends_and_the_two_stated_reasons(monkeypatch, other, reverse):
    rows = [(_FROM_STATION, '仕事'), (_IN_RAIN, other)]
    if reverse:
        rows.reverse()
    saved = _save(monkeypatch, rows)
    for tier in ('plus', 'premium'):
        view, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert len(view['nodes']) == 2 and len(view['edges']) == 1
        assert '駅から会場まで歩く予定' in body and '歩いた' not in body
        for node in view['nodes']:
            note = node['explanation']
            reason, choice = ('荷物が重かった', 'タクシー') if note == _FROM_STATION else ('雨が降り出した', 'バス')
            assert all(word in node['title'] for word in (dict(rows)[note], '駅から会場まで', choice))
            assert reason in node['summary'] and reason in body and choice in body
            assert node['context'] == ([REASON, reason] if tier == 'premium' else [])


@pytest.mark.parametrize('other', ['家から会場まで', '明日駅から会場まで', '会場から駅まで', '駅から駅まで'])
def test_do_not_link_different_or_uncertain_journeys(other):
    assert read(_FROM_STATION.replace('駅から会場までタクシー', other + 'タクシー')) is None
    from cocolon_meaning_experience_engine.cores.analysis.travel_changes import comparison
    assert not comparison([_FROM_STATION, _IN_RAIN.replace('駅から会場まで', other)])
