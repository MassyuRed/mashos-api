"""One method can serve several purposes, even in a single setting."""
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
from test_analysis_media_explanations import _rows

_SPEECH = [
    ('自分で話す速さを確かめたくて、スマホで発表の練習を録音した。', '', ['仕事']),
    ('声の大きさを確認するために、スマホで発表の練習を録音した。', '', ['仕事']),
    ('先輩にも聞いてほしくて、スマホで発表の練習を録音した。', '', ['仕事']),
]
_BOARD = [
    ('仕事の連絡事項を忘れないように、ホワイトボードにメモした。', '', ['仕事']),
    ('友人にも読んでほしくて、ホワイトボードに趣味の連絡事項をメモした。', '', ['趣味']),
    ('帰ってから見返せるように、ホワイトボードに学習の連絡事項をメモした。', '', ['学習']),
]
_MOVES = [
    ('自分で目線をチェックするために、', 'タブレットでダンスの練習を録画した。', ['趣味']),
    ('先生にも見てもらうために、', 'タブレットでダンスの練習を録画した。', ['趣味']),
    ('後で姿勢を確かめたくて、', 'タブレットでダンスの練習を録画した。', ['趣味']),
    ('仲間に見てほしいので、', 'タブレットでダンスの練習を録画した。', ['趣味']),
]
_HANDOUTS = [
    ('持ち物を忘れないように、手帳にメモした。', '', ['学習']),
    ('出先で確認したくて、手帳に持ち物をメモした。', '', ['学習']),
    ('家族にも見てもらうために、手帳に持ち物をメモした。', '', ['学習']),
]
_CASES = (_SPEECH, _BOARD, _MOVES, _HANDOUTS)


def _series(rows):
    return media_series([m + a for m, a, _ in rows], [topics[0] for _, _, topics in rows])


@pytest.mark.parametrize('rows', _CASES)
@pytest.mark.parametrize('reverse', [False, True])
def test_method_stays_with_each_reason_in_both_plans(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    series = _series(rows)
    assert series
    saved = _save_topics(monkeypatch, rows)
    original = deepcopy(saved)
    output = {}
    for plan in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, plan)
        assert output.setdefault(plan, body) == body
        assert (graph, body) == map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert len({n['title'] for n in graph['nodes']}) == len(rows)
        assert len(graph['edges']) == len(rows) - 1
        assert not any(s in body for s in ('いつも', '確認できました', '聞いてくれました', '読んでくれました',
                                           '見てもらえました', '忘れませんでした', 'よりも優先'))
        for i, (node, (memo, action, topics)) in enumerate(zip(graph['nodes'], rows, strict=True)):
            use = _read(memo + action)
            assert node['explanation'] == memo + action and node['evidence_badge_count'] == 1
            assert bool(node['context']) == (plan == 'premium')
            reason = use.note[:3]
            for s in (body, node['summary']):
                assert use.medium in s and topics[0] in s and reason in s
            for k, link in enumerate(graph['edges']):
                assert (reason in link['explanation']) == (k in (i - 1, i))
                assert link['from_ref'] == graph['nodes'][k]['node_ref']
                assert link['to_ref'] == graph['nodes'][k + 1]['node_ref']
    assert saved == original and output['plus'] != output['premium']
    if rows in (_BOARD, _BOARD[::-1]):
        assert output['premium'].split('\n', 1)[1].count('ホワイトボード') == 1
        assert all(part in output['premium'] for part in (
            '仕事では忘れないように', '学習では帰ってから見返せるように',
            'ご自身のために', '趣味では友人にも読んでほしい'))
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('rows', _CASES)
def test_reordering_keeps_each_original_and_does_not_conjure_new_evidence(rows):
    for ordered in permutations(rows):
        series = _series(ordered)
        assert series and saved_series([m + a for m, a, _ in ordered], series['labels']) == series
        for text in (series['description'], series['detail'], *series['captions']):
            assert not any(phrase in text for phrase in ('同じ方法', 'ときにも', '残していました'))
        if rows in (_SPEECH, _MOVES, _HANDOUTS):
            last = series['detail'].rstrip('。').split('。')[-1]
            use = _read(rows[0][0] + rows[0][1])
            assert use.medium in last and use.polite in last
        assert not _series([*ordered[:2], ordered[0]])
    raw = _rows(rows)
    for i, (_, action, _) in enumerate(rows, 1):
        if action:
            raw['fields'].append(_field(len(raw['fields']) + 1, i, action, 'memo_action'))
    sources = {v['field']: [('RECORDED', v['text'])] for v in raw['fields']}
    assert len(list(structures(raw, sources, set()))) == 1
    assert not list(structures(raw, sources, {2}))
    assert not list(structures(raw, dict(list(sources.items())[1:]), set()))
    raw['records'][0]['selected_categories'] = ['仕事', '趣味'] if rows != _BOARD else ['趣味']
    assert not list(structures(raw, sources, set()))


@pytest.mark.parametrize('changed', [
    '話すスピードを確認するために、スマホで発表の練習を録音した。',
    '先輩に聞いてもらうために、スマホで発表の練習を録音した。',
    'みんなにも聞いてほしくて、スマホで発表の練習を録音した。',
    '声の大きさを確認するために、友人がスマホで発表の練習を録音した。',
    '声の大きさを確認するために、スマホで発表の練習を録音するつもりだった。',
    '声の大きさを確認するために、スマホで発表の練習を録音しなかった。',
    '声の大きさを確認するために、スマホで音読を録音した。',
])
def test_a_renamed_purpose_or_a_different_action_is_not_a_third_reason(changed):
    assert not _series([_SPEECH[0], (changed, '', ['仕事']), _SPEECH[2]])
