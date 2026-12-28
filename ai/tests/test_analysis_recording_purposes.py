"""Practice recordings are evidence of separate aims, not of an audience's reaction."""
import json
from copy import deepcopy
from itertools import permutations

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_media import (
    MEDIA_SERIES_EDGE,
    PURPOSES_EDGE,
    _read,
    comparison,
    media_series,
    structures,
)
from test_analysis_activity_media import _save_topics
from test_analysis_media_explanations import _rows

_AUDIO = [
    ('話す速さを確かめたくて、スマホで練習を録音した。', '', ['仕事']),
    ('先輩にも聞いてほしくて、ICレコーダーで練習を録音した。', '', ['仕事']),
    ('友人にも聞いてほしくて、スマホで練習を録音した。', '', ['趣味']),
    ('音程を確かめたいと思って、ICレコーダーで練習を録音しました。', '', ['趣味']),
]
_VIDEO = [
    ('自分で姿勢を確認するために、', 'タブレットで練習を録画しました。', ['学習']),
    ('先生にも見てほしくて、', 'ビデオカメラで練習を録画しました。', ['学習']),
    ('仲間にも見てもらいたくて、', '練習をタブレットで録画しました。', ['趣味']),
    ('手の動きを確認したかったので、', 'ビデオカメラで練習を録画した。', ['趣味']),
]
_SINGLE_DEVICE = [(text.replace('ICレコーダー', 'スマホ'), action, topics) for text, action, topics in _AUDIO]


@pytest.mark.parametrize('entries', [_AUDIO[:3], _AUDIO, _AUDIO[::2], _VIDEO, _SINGLE_DEVICE])
@pytest.mark.parametrize('reversed_order', [False, True])
def test_actions_stay_with_their_purpose_and_setting(monkeypatch, entries, reversed_order):
    rows = entries[::-1] if reversed_order else entries
    texts = [memo + action for memo, action, _ in rows]
    saved = _save_topics(monkeypatch, rows)
    original = deepcopy(saved)
    outputs = {}
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        assert outputs.setdefault(tier, body) == body
        assert len(graph['edges']) == len(rows) - 1
        assert len({node['title'] for node in graph['nodes']}) == len(rows)
        assert all(word not in body for word in ('意見を聞いた', '聞いてもらえた', '音程が合った', '確認できた', 'いつも'))
        for i, node in enumerate(graph['nodes']):
            use = _read(texts[i])
            assert use.medium in node['title'] and rows[i][2][0] in node['title']
            assert use.note.removesuffix('に') in node['summary']
            assert node['explanation'] == texts[i] and node['evidence_badge_count'] == 1
            assert node['context'] == (['行動の目的', use.note] if tier == 'premium' else [])
        for i, edge in enumerate(graph['edges']):
            assert edge['label'] == (PURPOSES_EDGE if len(rows) == 2 else MEDIA_SERIES_EDGE)
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i+1]['node_ref']
            for j, text in enumerate(texts):
                purpose = _read(text).note[:3]
                assert (purpose in edge['explanation']) == (j in (i, i + 1))
    assert original == saved and outputs['plus'] != outputs['premium']
    assert ('でも、自分で確かめたい' in outputs['premium']) == (len(rows) == 4)
    if len(rows) > 2:
        saved['edges'][0]['explanation'] = saved['edges'][1]['explanation']
        assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('entries', [_AUDIO, _SINGLE_DEVICE])
def test_reordering_cannot_move_a_reason_between_environments(entries):
    for rows in permutations(entries):
        series = media_series([r[0] for r in rows], [r[2][0] for r in rows])
        assert series['description'].startswith(series['criterion'])
        for text in (series['description'], series['detail']):
            for subject in ('話す速さ', '先輩', '友人', '音程'):
                assert subject in text
        assert all(row[2][0] in series['titles'][i] for i, row in enumerate(rows))


@pytest.mark.parametrize('unverified', [
    '話す速さを確かめたくて、先生がスマホで練習を録音した。',
    '友人に聞いてほしくて、スマホで練習を録音するつもりだった。',
    '友人に聞いてほしくて、スマホで練習を録音しなかった。',
    '先生に聞いてほしかった。スマホで練習を録音しました。',
    '先輩の意見を聞きたくて、スマホで練習を録音した。',
    '姿勢を確かめたくて、スマホで練習を録音した。',
    '友人に見てほしくて、スマホで資料を読んだ。',
    '音程を確認するために、スマホで発表の練習を録音した。',
    'スマホで練習を録音した。話す速さを確かめたかったからではない。',
    '友人に見てほしくて、スマホで練習を録画した。訂正、録画していない。',
])
def test_incompatible_or_unresolved_accounts_are_not_evidence(unverified):
    assert not _read(unverified)


def test_no_borrowing_citations_or_categories():
    material = _rows(_AUDIO)
    origins = {field['field']: [('RECORDED', field['text'])] for field in material['fields']}
    assert len(list(structures(material, origins, set()))) == 1
    assert not list(structures(material, origins, {1}))
    assert not list(structures(material, {**origins, 1: [('PERSON_WISH', _AUDIO[0][0])]}, set()))
    material['records'][0]['selected_categories'] = ['仕事', '趣味']
    assert not list(structures(material, origins, set()))
    assert not comparison([_AUDIO[0][0], _AUDIO[0][0].replace('話す速さ', '音程')])
