"""A shared time need not imply a shared purpose."""

import json
from copy import deepcopy
from itertools import permutations

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare
from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
    _read,
    comparison,
    saved_comparison,
)
from test_analysis_timing_purposes import _save

DOCUMENTS = [
    ('内容を把握したくて、', '朝に資料を読みました。', ['仕事']),
    ('予習したくて、', '朝に資料を読んだ。', ['学習']),
    ('発表に備えたくて、', '昼休みに資料を読んだ。', ['仕事']),
    ('理解を深めたくて、', '昼休みに資料を読みました。', ['学習']),
]
MUSIC = [
    ('家族を起こしたくなくて、午後にピアノを弾きました。', '', ['趣味']),
    ('演奏会に備えたくて、午後にピアノを弾いた。', '', ['仕事']),
    ('一人で練習したくて、帰宅後にピアノを弾いた。', '', ['趣味']),
]
READ = [
    ('ゆっくり読みたくて、', '夜に本を読みました。', ['趣味']),
    ('理解を深めたくて、', '夜に本を読みました。', ['学習']),
    ('一人で読みたくて、', '夜に本を読みました。', ['仕事']),
]
WALK = [
    ('朝日を浴びたくて、朝に散歩した。', '', ['趣味']),
    ('体を動かしたくて、朝に散歩した。', '', ['健康']),
]
SHARED = [
    ('理解を深めたくて、', '帰宅後に資料を読みました。', ['学習']),
    ('打ち合わせに備えたくて、', '帰宅後に資料を読んだ。', ['仕事']),
    ('理解を深めたくて、', '朝食後に資料を読んだ。', ['仕事']),
]
_CASES = [DOCUMENTS[:2], MUSIC, READ, DOCUMENTS, WALK, SHARED]


@pytest.mark.parametrize('rows', _CASES)
@pytest.mark.parametrize('reverse', [False, True])
def test_every_reason_stays_with_its_time_and_setting_after_reload(
    monkeypatch, rows, reverse
):
    rows = rows[::-1] if reverse else rows
    saved = _save(monkeypatch, rows)
    old = deepcopy(saved)
    scenes = [_read(m + a) for m, a, _ in rows]
    rendered = []
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert (graph, body) == map_projection_for_plan(saved, tier)
        assert body == graph['overview']['summary']
        rendered.append(body)
        assert len(graph['edges']) == len(rows) - 1
        assert not any(
            w in body
            for w in (
                'いつも',
                '必ず',
                '起こしたかった',
                '予習できた',
                '理解が深まった',
            )
        )
        for scene, (m, a, topics), node in zip(
            scenes, rows, graph['nodes'], strict=True
        ):
            assert node['explanation'] == m + a
            assert topics[0] in node['title'] and scene.when in node['title']
            assert node['context'] == (
                ['行動の理由', scene.note] if tier == 'premium' else []
            )
            for line in (body, node['summary']):
                assert scene.note in line and scene.when in line
                assert ('勉強' if topics[0] == '学習' else topics[0]) in line
        for i, edge in enumerate(graph['edges']):
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i + 1]['node_ref']
            for scene in scenes:
                assert (scene.note in edge['explanation']) == any(
                    s.note == scene.note for s in scenes[i : i + 2]
                )
        if tier == 'premium' and rows in (SHARED, SHARED[::-1]):
            assert body.count('理解を深めたかった') == 1 and 'でも同じです' in body
    assert old == saved and rendered[0] != rendered[1]
    saved['nodes'][0]['title'] = saved['nodes'][1]['title']
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(
        saved, 'premium'
    )


@pytest.mark.parametrize('rows', _CASES)
def test_every_permutation_compares_only_different_explicit_settings(rows):
    reader = comparison if len(rows) == 2 else compare
    for order in permutations(rows):
        texts = [m + a for m, a, _ in order]
        topics = [t[0] for _, _, t in order]
        assert reader(texts, topics)
        assert not reader(texts, ['仕事'] * len(rows))
        assert not reader(texts, [None, *topics[1:]])
        assert not reader(['後輩が' + texts[0], *texts[1:]], topics)
        assert not reader([texts[0], *texts[:-1]], topics)


@pytest.mark.parametrize(
    'other',
    [
        '内容を把握したくて、朝に資料を読んだ。',
        '予習したくて、朝に資料を読む予定です。',
        '予習したくて、朝に資料を読まなかった。',
        '予習したくて、朝に資料を読んだ。訂正、夜でした。',
        '予習したくて、朝に本を読んだ。',
        '朝は時間があった。朝に資料を読んだ。',
    ],
)
def test_category_is_never_the_reason_for_a_second_reading(other):
    rows = [''.join(DOCUMENTS[0][:2]), other]
    assert not comparison(rows, ('仕事', '学習'))
    assert not saved_comparison(
        rows,
        [
            '仕事では朝に資料を読んだ（内容を把握したかった）',
            '学習では朝に資料を読んだ（予習したかった）',
        ],
    )
