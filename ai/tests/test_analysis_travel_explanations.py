"""A reason given after a journey is still the writer's reason for that journey."""
import json
from copy import deepcopy

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.travel_changes import (
    REASON,
    read,
    structures,
)
from test_analysis_travel_settings import _save

_ROWS = [
    ('会場まで歩くつもりでしたが、バスで行きました。雨が降り始めたからです。', '仕事'),
    ('会場まで歩くつもりだったけど、タクシーで行った。荷物が多かったからだ。', '仕事'),
    ('会場まで歩くつもりだったが、バスで行った。膝が痛かったからだ。', '趣味'),
    ('会場まで歩くつもりでしたが、タクシーで行きました。時間が足りなかったからです。', '趣味'),
    ('会場まで歩くつもりだったが、電車で行った。理由は風が強かったからだ。', '学習'),
    ('会場まで歩くつもりだったが、バスで行ったのは、雪が降っていたからだ。', '学習'),
]


@pytest.mark.parametrize('count', [2, 3, 4, 5, 6])
@pytest.mark.parametrize('reorder', [False, True])
def test_following_reason_is_kept_with_its_actual_journey(monkeypatch, count, reorder):
    rows = _ROWS[:count]
    if reorder:
        rows = rows[1::2][::-1] + rows[::2]
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    outputs = {}
    for tier in ('plus', 'premium', 'plus'):
        view, body = map_projection_for_plan(saved, tier)
        assert outputs.setdefault(tier, body) == body
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (view, body)
        assert len(view['overview']['primary_structures']) == (count + 1) // 2
        assert len(view['nodes']) == count and len(view['edges']) == count // 2
        assert '会場まで歩いた' not in body and 'いつも' not in body
        assert {n['explanation'] for n in view['nodes']} == {text for text, _ in rows}
        nodes = {n['node_ref']: n for n in view['nodes']}
        for axis in view['overview']['primary_structures']:
            paired = len(axis['node_refs']) == 2
            assert axis['scope'] == ('across_records' if paired else 'in_this_record')
            for ref in axis['node_refs']:
                node = nodes[ref]
                text = node['explanation']
                trip = read(text)
                topic = dict(rows)[text]
                assert topic in axis['title'] and topic in node['title']
                assert trip.reason in axis['description'] and trip.actual.mode in axis['description']
                assert trip.actual.mode in node['title'] and trip.reason in node['summary']
                assert node['context'] == ([REASON, trip.reason] if tier == 'premium' else [])
                assert node['evidence_badge_count'] == 1
        for edge in view['edges']:
            assert len({dict(rows)[nodes[edge[key]]['explanation']] for key in ('from_ref', 'to_ref')}) == 1
    assert saved == original and outputs['plus'] != outputs['premium']


def test_two_different_reasons_for_the_same_action(monkeypatch):
    rows = [(_ROWS[i][0], '仕事') for i in [0, 2]]
    saved = _save(monkeypatch, rows)
    view, body = map_projection_for_plan(saved, 'premium')
    assert '二度ともバスに乗りました' in body and '雨が降り始めた' in body and '膝が痛かった' in body
    assert len({node['title'] for node in view['nodes']}) == 2


@pytest.mark.parametrize('text', [
    '会場まで歩くつもりだったが、バスで行くか迷った。雨が降り始めたからだ。',
    '会場まで歩くつもりだったが、父はバスで行った。雨が降り始めたからだ。',
    '会場まで歩くつもりだったが、駅までバスで行った。雨が降り始めたからだ。',
    '会場まで歩くつもりだったが、バスで行った。雨が降り始めた。',
    '会場まで歩くつもりだったが、バスで行った。雨が降り始めたからではない。',
    '会場まで歩くつもりだったが、バスで行った。雨が降り始めたからかもしれない。',
    '会場まで歩くつもりだったが、バスで行った。雨が降り始めたからだ。訂正、電車だった。',
])
def test_no_other_people_uncertain_outcomes_or_inferred_reasons(text):
    assert not read(text)


def test_individual_recorded_sentences_must_cover_the_whole_account():
    note = _ROWS[0][0]
    fields = [{'record': 1, 'field': 1, 'text': note, 'field_path': 'memo', 'source_role': 'ORIGINAL_INPUT'}]
    material = {'fields': fields, 'records': [{'record': 1, 'selected_categories': ['仕事']}]}
    first, second = [('RECORDED', sentence + '。') for sentence in note.removesuffix('。').split('。')]
    assert len(list(structures(material, {1: [first, second]}, set()))) == 1
    for evidence in [[first], [second], [first, ('DECIDED_PLAN', second[1])], [first, ('RECORDED', '雨')]]:
        assert not list(structures(material, {1: evidence, 2: [second]}, set()))
