"""An activity mentioned as timing is not necessarily the subject of the note."""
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

_NOTES = [
    ('仕事帰りに、出先で確認したくてスマホに趣味の予定をメモした。', '', ['仕事', '趣味']),
    ('忘れないように手帳に予定をメモした。', '', ['趣味']),
    ('趣味の集まりのあと、同僚にも見てほしくてホワイトボードに仕事の予定をメモした。', '', ['趣味', '仕事']),
    ('すぐに見返したくてスマホに予定をメモした。', '', ['仕事']),
]
_SHORT = [
    ('予定を忘れないように手帳にメモした。', '', ['仕事']),
    ('予定を見返せるようにスマホにメモした。', '', ['趣味']),
]


@pytest.mark.parametrize('entries', [_NOTES, _NOTES[:3], _NOTES[::2], _SHORT])
@pytest.mark.parametrize('reverse', [False, True])
def test_both_plans_preserve_the_subject_and_the_original_evidence(monkeypatch, entries, reverse):
    rows = entries[::-1] if reverse else entries
    saved = _save_topics(monkeypatch, rows)
    original = deepcopy(saved)
    outputs = {}
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        assert (graph, body) == map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert outputs.setdefault(tier, body) == body
        assert len(graph['edges']) == len(entries) - 1
        assert all(unsupported not in body for unsupported in ('同僚が見た', '忘れなかった', '確認できた', 'いつも'))
        for node, (memo, _, topics) in zip(graph['nodes'], rows, strict=True):
            use = _read(memo)
            assert node['explanation'] == memo and node['evidence_badge_count'] == 1
            for text in (body, node['title'], node['summary']):
                assert topics[-1] + 'の予定' in text and use.medium in text
            assert use.note.removesuffix('かった') in node['summary']
            assert use.note.removesuffix('かった') in body
            assert bool(node['context']) == (tier == 'premium')
            if tier == 'premium' and len(topics) == 2:
                assert memo.partition('、')[0] in node['summary']
        for i, edge in enumerate(graph['edges']):
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i+1]['node_ref']
            for j, (memo, _, _) in enumerate(rows):
                assert (_read(memo).note[:3] in edge['explanation']) == (j in (i, i + 1))
    assert original == saved and outputs['plus'] != outputs['premium']
    if len(entries) == 4:
        assert 'スマホにメモしたのは' in outputs['premium']
        assert '仕事の予定をすぐに見返したかった' in outputs['premium']
        assert '趣味の予定を出先で確認したかった' in outputs['premium']


def test_topic_order_is_not_evidence_and_cannot_override_an_explicit_subject():
    for rows in permutations(_NOTES):
        texts = [r[0] for r in rows]
        topics = [r[2][-1] for r in rows]
        result = media_series(texts, topics)
        assert result == saved_series(texts, result['labels'])
        assert all(topic + 'の予定' in title for topic, title in zip(topics, result['titles'], strict=True))
        labels = list(result['labels'])
        i = texts.index(_NOTES[0][0])
        labels[i] = labels[i].replace('趣味の予定', '仕事の予定')
        assert not saved_series(texts, labels)
    material = _rows(_NOTES)
    sources = {f['field']: [('RECORDED', f['text'])] for f in material['fields']}
    expected, = structures(material, sources, set())
    material['records'][0]['selected_categories'].reverse()
    assert list(structures(material, sources, set())) == [expected]
    assert not list(structures(material, sources, {1}))
    assert not list(structures(material, dict(list(sources.items())[1:]), set()))
    material['records'][0]['selected_categories'] = ['仕事']
    assert not list(structures(material, sources, set()))


@pytest.mark.parametrize('text', [
    '趣味の予定を忘れないように手帳にメモする予定だ。',
    '仕事帰りに、出先で確認したくてスマホに趣味の予定をメモしなかった。',
    '仕事帰りに、友人が出先で確認したくてスマホに趣味の予定をメモした。',
    '趣味と仕事の予定を忘れないように手帳にメモした。',
    '仕事の予定を忘れないように手帳に趣味の予定をメモした。',
    '予定を忘れないように母が手帳にメモした。',
    '予定を忘れないように手帳にメモした。訂正、メモしていない。',
])
def test_no_borrowing_a_setting_actor_or_outcome(text):
    assert not _read(text)


def test_a_timing_phrase_cannot_decide_between_categories(monkeypatch):
    text = '私は仕事帰りに、出先で確認したくてスマホに予定をメモした。'
    entries = [(text, '', ['趣味']), _NOTES[1]]
    saved = _save_topics(monkeypatch, entries)
    graph, _ = map_projection_for_plan(saved, 'premium')
    first = graph['nodes'][0]
    assert first['title'] == '趣味の予定をスマホにメモした'
    assert first['summary'].startswith('仕事帰りに、趣味の予定を')
    material = _rows(entries)
    material['records'][0]['selected_categories'] = ['趣味', '仕事']
    sources = {f['field']: [('RECORDED', f['text'])] for f in material['fields']}
    assert not list(structures(material, sources, set()))
