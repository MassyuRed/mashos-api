"""Time, place, and tool comparisons share a category but not an object."""
import json
from copy import deepcopy
from itertools import permutations

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare
from cocolon_meaning_experience_engine.cores.analysis.activity_times import _read
from test_analysis_timing_purposes import _save

_READING = [
    ('落ち着いて読みたくて、', '出勤前に本を読みました。', ['仕事']),
    ('落ち着いて読みたいと思って、', '寝る前に本を読んだ。', ['趣味']),
    ('一人で読みたくて、', '昼休みに本を読んだ。', ['学習']),
]
_MUSIC = [
    ('家族を起こしたくなくて、午後にギターを弾いた。', '', ['趣味']),
    ('家族を起こしたくないと思って、昼休みにギターを弾いた。', '', ['仕事']),
    ('本番に備えたくて、夕方にギターを弾いた。', '', ['趣味']),
    ('本番に備えたくて、朝にギターを弾いた。', '', ['仕事']),
]
_TIMED = [
    ('会議に備えたくて、', '朝食後に資料を読みました。', ['仕事']),
    ('理解を深めたくて、', '帰宅後に資料を読んだ。', ['学習']),
]


@pytest.mark.parametrize('rows', [_READING[:2], _READING, _MUSIC, _MUSIC[::-1]])
def test_different_hours_can_serve_one_aim_in_more_than_one_setting(monkeypatch, rows):
    stored = _save(monkeypatch, rows)
    original = deepcopy(stored)
    scenes = [_read(m + a) for m, a, _ in rows]
    reasons = {scene.note for scene in scenes}
    rendered = {}
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(stored, tier)
        rendered[tier] = body
        assert map_projection_for_plan(json.loads(json.dumps(stored)), tier) == (graph, body)
        assert len(graph['edges']) == len(rows) - 1
        assert all(body.count(reason) == 1 for reason in reasons)
        assert all(w not in body for w in ('いつも', '必ず', '起こしたかった', '落ち着いて読めました'))
        for row, scene, node in zip(rows, scenes, graph['nodes'], strict=True):
            assert node['explanation'] == row[0] + row[1]
            assert row[2][0] in node['title']
            assert all(scene.when in line and scene.note in line for line in (body, node['summary']))
            assert node['context'] == (['行動の理由', scene.note] if tier == 'premium' else [])
        for i, edge in enumerate(graph['edges']):
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i + 1]['node_ref']
            for reason in reasons:
                assert (reason in edge['explanation']) == any(reason == s.note for s in scenes[i:i + 2])
    assert stored == original and rendered['plus'] != rendered['premium']
    assert ('仕事でも趣味でも' in rendered['premium'] or '趣味でも仕事でも' in rendered['premium'])
    stored['edges'][0]['explanation'] += '別の話です。'
    assert map_projection_for_plan(stored, 'plus') == map_projection_for_plan(stored, 'premium')


@pytest.mark.parametrize('rows', [_READING, _MUSIC])
def test_all_orders_require_their_own_time_purpose_and_unambiguous_topic(rows):
    for order in permutations(rows):
        texts = [m + a for m, a, _ in order]
        topics = [t[0] for _, _, t in order]
        assert compare(texts, topics)
        assert not compare(texts, [None, *topics[1:]])
        assert not compare(texts, ['仕事'] * len(texts))
        assert not compare([texts[0], *texts[:-1]], topics)
        assert not compare(['姉が' + texts[0], *texts[1:]], topics)


@pytest.mark.parametrize('groups', [(_READING, _MUSIC), (_READING, _MUSIC, _TIMED)])
def test_distinct_activities_keep_their_own_section_and_links(monkeypatch, groups):
    saved = _save(monkeypatch, [row for group in groups for row in group])
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        sections = graph['overview']['primary_structures']
        assert len(sections) == len(groups)
        nodes = {node['node_ref']: node for node in graph['nodes']}
        for group in groups:
            texts = [m + a for m, a, _ in group]
            axis, = [s for s in sections if s['title'].startswith(_read(texts[0]).plain)]
            refs = axis['node_refs']
            assert axis['description'] in body
            assert [nodes[ref]['explanation'] for ref in refs] == texts
            assert all((e['from_ref'] in refs) == (e['to_ref'] in refs) for e in graph['edges'])


@pytest.mark.parametrize('text', [
    '落ち着いて読みたかったので、出勤前に本を読みました。',
    '出勤前に本を読んだのは、落ち着いて読みたかったからです。',
    '出勤前に本を読みました。理由は、落ち着いて読みたかったからです。',
    '落ち着いて読みたかった。だから出勤前に本を読みました。',
])
def test_the_same_explicit_reason_before_or_after_an_action_is_still_a_wish(text):
    assert _read(text) == _read('落ち着いて読みたくて、出勤前に本を読んだ。')


@pytest.mark.parametrize('text', [
    '出勤前に本を読んだ。落ち着いて読みたかった。',
    '出勤前に手紙を書いた。落ち着いて読みたかったからです。',
    '出勤前に手紙を書いた。理由は、ゆっくり読みたかったからです。',
    '同僚が出勤前に本を読んだ。理由は、落ち着いて読みたかったからです。',
    '出勤前に本を読みたかった。理由は、落ち着いて読みたかったからです。',
    '出勤前に本を読まなかった。理由は、落ち着いて読みたかったからです。',
    '出勤前に本を読んだ。理由は、落ち着いて読みたかったからです。訂正、昼でした。',
])
def test_missing_causality_personal_action_or_object_does_not_form_a_reason(text):
    assert not _read(text)


def test_two_sentences_keep_one_source_and_both_quotations(monkeypatch):
    rows = [('出勤前に本を読みました。理由は、落ち着いて読みたかったからです。', '', ['仕事']),
            ('落ち着いて読みたかった。だから寝る前に本を読みました。', '', ['趣味'])]
    stored = _save(monkeypatch, rows)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(stored, tier)
        assert [n['explanation'] for n in graph['nodes']] == [r[0] for r in rows]
        assert body.count('落ち着いて読みたかった') == 1 and '仕事' in body and '趣味' in body
