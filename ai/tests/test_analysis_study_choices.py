"""Check which study choices recur and which change at the same condition."""
import json
from copy import deepcopy
from itertools import permutations

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_media import (
    _read, media_series, saved_series, structures,
)
from test_analysis_activity_media import _save_topics
from test_analysis_activity_places import _field

_DESK = [
    ('机が使えたので、問題集で数学を勉強した。', '', ['学習']),
    ('机が使えなかったので、タブレットで数学を勉強した。', '', ['学習']),
    ('机が使えたから、数学を問題集で勉強しました。', '', ['趣味']),
    ('机が使えなかったから、数学をタブレットで勉強しました。', '', ['趣味']),
]
_TIME = [
    ('時間があったので、', 'ノートで英語を復習した。', ['仕事']),
    ('時間がなかったので、', 'スマホで英語を復習した。', ['仕事']),
    ('時間があったから、', '英語を参考書で復習しました。', ['学習']),
    ('時間がなかったから、', '英語をスマホで復習しました。', ['学習']),
]
_WORDS = [
    ('移動中に復習できるように、タブレットで英単語を勉強した。', '', ['趣味']),
    ('新しい単語を覚えるために、単語帳で英単語を勉強した。', '', ['趣味']),
    ('移動中に復習できるように、英単語をタブレットで勉強しました。', '', ['仕事']),
]
_REVERSED = [
    ('余裕があったので、教科書で漢字を復習した。', '', ['学習']),
    ('余裕がなかったので、ノートで漢字を復習した。', '', ['学習']),
    ('余裕があったので、漢字をノートで復習した。', '', ['趣味']),
    ('余裕がなかったので、漢字を教科書で復習した。', '', ['趣味']),
]


def _series(rows):
    return media_series([m + a for m, a, _ in rows], [t[0] for _, _, t in rows])


_FIXED = [(m.replace('タブレット', '問題集'), a, topics) for m, a, topics in _DESK]
_CASES = [_DESK, _TIME, _WORDS, _REVERSED, _FIXED, _TIME[:3]]


@pytest.mark.parametrize('entries', _CASES)
@pytest.mark.parametrize('reverse', [False, True])
def test_both_plans_retain_conditions_in_the_correct_setting(monkeypatch, entries, reverse):
    rows = entries[::-1] if reverse else entries
    original = _save_topics(monkeypatch, rows)
    saved = deepcopy(original)
    uses = [_read(m + a) for m, a, _ in rows]
    outputs = {}
    for plan in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, plan)
        assert outputs.setdefault(plan, body) == body
        assert (graph, body) == map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert len(graph['nodes']) == len({n['title'] for n in graph['nodes']}) == len(rows)
        assert len(graph['edges']) == len(rows) - 1
        assert not any(phrase in body for phrase in ('いつも', '必ず', '覚えました', '復習できた', '性格'))
        for i, (row, use, node) in enumerate(zip(rows, uses, graph['nodes'], strict=True)):
            assert node['explanation'] == row[0] + row[1]
            assert node['evidence_badge_count'] == 1
            for text in (body, node['summary']):
                assert row[2][0] in text and use.medium in text and use.note in text
            assert node['context'] == ([] if plan == 'plus' else [
                '行動の目的' if use.goal else '選んだ理由', use.note])
        for i, link in enumerate(graph['edges']):
            assert link['from_ref'] == graph['nodes'][i]['node_ref']
            assert link['to_ref'] == graph['nodes'][i + 1]['node_ref']
            for field in ('medium', 'note'):
                values = [getattr(s, field) for s in uses]
                for v in set(values):
                    assert (v in link['explanation']) == (v in values[i:i+2])
    assert outputs['plus'] != outputs['premium']
    assert saved == original
    result = outputs['premium']
    if entries == _TIME:
        assert '時間がなかったときの英語の復習にはスマホ' in result
        assert '仕事ではノート' in result and '学習では参考書' in result
    if entries == _DESK:
        assert '机を使えるかどうか' in result
    if entries == _WORDS:
        assert result.count('新しい単語') == 1
        assert '趣味では、新しい単語を覚えるために単語帳' in result
    assert ('逆になって' in result) == (entries == _REVERSED)
    saved['edges'][0]['explanation'] = '机が使えたので、違う道具を使いました。'
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('entries', _CASES)
def test_reordering_and_serializing_preserve_the_comparison(entries):
    for order in permutations(entries):
        texts = [m + a for m, a, _ in order]
        series = _series(order)
        assert series == saved_series(texts, series['labels'])
        assert series['description'].startswith(series['criterion'])
        assert len(series['description']) > len(series['criterion'])
        assert series['keys'] == [_read(text).medium for text in texts]
        assert ('逆になって' in series['detail']) == (entries == _REVERSED)
        assert ('机を使えるかどうか' in series['detail']) == (entries == _DESK)
        if len(order) == 3:
            assert '使い分けは同じ' not in series['detail']
            assert '共通していた' not in series['description']
        assert not _series([*order[:-1], order[0]])


@pytest.mark.parametrize('entries', [_DESK, _WORDS, _TIME])
def test_each_comparison_requires_the_whole_record_and_one_unambiguous_topic(entries):
    records, fields = [], []
    for i, (thought, action, topics) in enumerate(entries, 1):
        records.append(dict(record=i, selected_categories=topics))
        fields.append(_field(len(fields) + 1, i, thought))
        if action:
            fields.append(_field(len(fields) + 1, i, action, 'memo_action'))
    raw = dict(records=records, fields=fields)
    origins = {field['field']: [('RECORDED', field['text'])] for field in fields}
    assert len(list(structures(raw, origins, set()))) == 1
    for field in fields:
        for replacement in ([], [('RECORDED', field['text'][:2])], [('PERSON_WISH', field['text'])]):
            altered = dict(origins)
            altered[field['field']] = replacement
            assert not list(structures(raw, altered, set()))
    assert not list(structures(raw, origins, {1}))
    for invalid in ([], ['仕事', '趣味'], ['仕事', '学習'], ['その他']):
        records[0]['selected_categories'] = invalid
        assert not list(structures(raw, origins, set()))


@pytest.mark.parametrize('text', [
    '机が使えなかったので、母がタブレットで数学を勉強した。',
    '机が使えなかったので、タブレットで数学を勉強したい。',
    '机が使えなかったので、タブレットで数学を勉強しなかった。',
    '机が使えなかったので、タブレットで数学を復習した。',
    '机が使えなかったので、タブレットで国語を勉強した。',
    '机が使えなかった。タブレットで数学を勉強した。',
    '机が使えたので、タブレットで数学を勉強した。',
    '読書が好きなので、タブレットで数学を勉強した。',
    '時間がなかったので、タブレットで数学を勉強した。',
    '机が使えなかったので、タブレットで数学を勉強した。実はやめた。',
])
def test_do_not_force_a_choice_out_of_a_mismatched_aim_or_subject(text):
    assert not _series([_DESK[0], (text, '', ['学習']), *_DESK[2:]])


@pytest.mark.parametrize('groups', [(_DESK, _WORDS), (_DESK, _WORDS, _TIME)])
def test_shared_devices_in_separate_activities_do_not_move_evidence_between_graphs(monkeypatch, groups):
    rows = [row for group in groups for row in group]
    stored = _save_topics(monkeypatch, rows)
    for plan in ('plus', 'premium'):
        graph, body = map_projection_for_plan(stored, plan)
        sections = graph['overview']['primary_structures']
        assert len(sections) == len(groups)
        assert len(graph['edges']) == len(rows) - len(groups)
        assert len(graph['nodes']) == len(rows)
        nodes = {node['node_ref']: node for node in graph['nodes']}
        for group in groups:
            series = _series(group)
            section, = [axis for axis in sections if axis['title'] == series['title']]
            assert series['detail' if plan == 'premium' else 'description'] in body
            refs = section['node_refs']
            assert [nodes[ref]['explanation'] for ref in refs] == [m + a for m, a, _ in group]
            assert all((e['from_ref'] in refs) == (e['to_ref'] in refs) for e in graph['edges'])
