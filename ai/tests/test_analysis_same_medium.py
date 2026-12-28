"""The same note can be for the writer or for other people."""
import json
from copy import deepcopy
from itertools import permutations

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_media import (
    _read,
    media_series,
    saved_series,
    structures,
)
from test_analysis_activity_media import _save_topics
from test_analysis_media_explanations import _rows

_SCHEDULE = [
    ('仕事の予定を忘れないようにスマホにメモした。', '', ['仕事']),
    ('同僚に見てほしくてスマホに仕事の予定をメモした。', '', ['仕事']),
    ('外出先で確認したくてスマホに趣味の予定をメモした。', '', ['趣味']),
    ('家族にも読んでもらうためにスマホに趣味の予定をメモした。', '', ['趣味']),
]
_SPLIT = [
    ('仕事の予定を忘れないように、', 'スマホにメモしておいた', ['仕事']),
    ('趣味の予定を家族にも見てほしいから、', 'スマホにメモした', ['趣味']),
]
_RECORDING = [
    ('発音をチェックしたいので', 'スマホで音読を録音しておきました', ['学習']),
    ('先生にも聞いてほしいので', 'スマホで音読を録音した', ['趣味']),
]
_READERS = [
    ('出先で確認したいからスマホに予定をメモした', '', ['仕事']),
    ('同僚にも見てほしいからホワイトボードに予定をメモした', '', ['仕事']),
]


@pytest.mark.parametrize('rows', [_SCHEDULE[:2], _SCHEDULE[:3], _SCHEDULE[1:], _SCHEDULE, _SPLIT, _RECORDING, _READERS])
@pytest.mark.parametrize('reverse', [False, True])
def test_map_keeps_every_purpose_with_its_own_record_and_topic(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    stored = _save_topics(monkeypatch, rows)
    original = deepcopy(stored)
    bodies = {}
    uses = [_read(memo + action) for memo, action, _ in rows]
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(stored, tier)
        assert (graph, body) == map_projection_for_plan(json.loads(json.dumps(stored)), tier)
        assert len(graph['edges']) == len(rows) - 1
        assert len({n['title'] for n in graph['nodes']}) == len(rows)
        assert all(w not in body for w in ('聞いてくれた', '確認できました', '家族が読んだ', '忘れなかった', 'いつも'))
        bodies[tier] = body
        for n, (memo, action, topics), use in zip(graph['nodes'], rows, uses, strict=True):
            assert n['explanation'] == memo + action
            assert bool(n['context']) == (tier == 'premium')
            for part in (n['summary'], body):
                assert topics[0] in part and use.medium in part and use.note[:3] in part
        for i, edge in enumerate(graph['edges']):
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i+1]['node_ref']
            for j, use in enumerate(uses):
                assert (use.note[:3] in edge['explanation']) == (j in (i, i + 1))
        if len(rows) == 4:
            assert ('人に向けて残すときも' in body) == (tier == 'premium')
    assert stored == original and bodies['plus'] != bodies['premium']
    stored['nodes'][0]['explanation'] = stored['nodes'][1]['explanation']
    assert map_projection_for_plan(stored, 'premium') == map_projection_for_plan(stored, 'plus')


def test_category_order_cannot_manufacture_an_audience():
    for order in permutations(_SCHEDULE):
        texts, topics = [r[0] for r in order], [r[2][0] for r in order]
        result = media_series(texts, topics)
        assert result == saved_series(texts, result['labels'])
        assert all(word in result['detail'] for word in ('忘れない', '外出先', '同僚', '家族'))
        assert not media_series(texts, ['仕事'] * len(texts))
        assert not media_series(texts[:3] + texts[:1], topics[:3] + topics[:1])
    material = _rows(_SCHEDULE)
    roots = {f['field']: [('RECORDED', f['text'])] for f in material['fields']}
    assert len(list(structures(material, roots, set()))) == 1
    assert not list(structures(material, roots, {3}))
    assert not list(structures(material, dict(list(roots.items())[1:]), set()))
    material['records'][1]['selected_categories'] = ['趣味']
    assert not list(structures(material, roots, set()))


@pytest.mark.parametrize('text', [
    '友達が出先で確認したいから、スマホに予定をメモした。',
    '出先で確認したいから、妹がスマホに予定をメモした。',
    '出先で確認したいから、スマホに予定をメモしておきたい。',
    '出先で確認したいから、スマホに予定をメモしておかなかった。',
    '出先で確認したいから、スマホに予定をメモしておいたと聞いた。',
    '出先で確認したいから、スマホに予定をメモしておいた。訂正、書かなかった。',
    '発音をチェックしたいので、スマホで音読を録画しておいた。',
    '家族にも見てほしいので、スマホに予定をメモしておいたかもしれない。',
])
def test_no_personal_action_without_the_complete_original(text):
    assert not _read(text)
