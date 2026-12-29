"""Do not assign the recording date to the activity or its reason."""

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

SHOP = [
    ('平日は、混雑を避けたくて、', '朝に買い物をしました。', ['生活']),
    ('休日は、夕食の準備に間に合わせたくて、', '夕方に買い物をした。', ['生活']),
]
WASH = [
    ('出勤する日は、帰宅後の家事を減らしたくて、朝に洗濯した。', '', ['生活']),
    (
        '在宅勤務の日は、日が出ているうちに乾かしたくて、昼休みに洗濯した。',
        '',
        ['生活'],
    ),
    ('休みの日は、家族を起こしたくなくて、午後に洗濯した。', '', ['生活']),
]
WALK = [
    ('夏は、暑さを避けたくて、朝に散歩した。', '', ['健康']),
    ('冬は、日差しを浴びたくて、朝に散歩しました。', '', ['健康']),
]
DINNER = [
    ('家族と一緒に食べたくて、', '夕方に夕食を作った。', ['生活']),
    ('帰ってすぐに食べたくて、', '朝に夕食を作りました。', ['生活']),
]
WALK2 = [
    ('晴れた日は、外の空気を吸いたくて、', '朝に散歩した。', ['趣味']),
    ('曇りの日は、体を動かしたくて、', '昼休みに散歩しました。', ['健康']),
    ('雨の日は、気持ちを切り替えたくて、', '帰宅後に散歩した。', ['健康']),
]
_CASES = [SHOP, WASH, WALK, DINNER, WALK2]


@pytest.mark.parametrize('rows', _CASES)
@pytest.mark.parametrize('reverse', [False, True])
def test_days_and_goals_survive_the_two_figures_and_their_exact_quotes(
    rows, reverse, monkeypatch
):
    rows = rows[::-1] if reverse else rows
    saved = _save(monkeypatch, rows)
    earlier = deepcopy(saved)
    rendered = []
    scenes = [_read(m + a) for m, a, t in rows]
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert (graph, body) == map_projection_for_plan(saved, tier)
        assert body == graph['overview']['summary']
        assert len(graph['edges']) == len(rows) - 1
        assert not any(
            w in body
            for w in (
                '起こしたかった',
                'いつも',
                '必ず',
                '乾きました',
                '毎週',
                '記録されています',
            )
        )
        rendered.append(body)
        for scene, node, (m, a, t) in zip(scenes, graph['nodes'], rows, strict=True):
            assert node['explanation'] == m + a and t[0] in node['title']
            assert node['context'] == (
                ['行動の理由', scene.note] if tier == 'premium' else []
            )
            for word in (scene.day, scene.when):
                assert (
                    word in node['title'] and word in body and word in node['summary']
                )
            assert scene.note in body and scene.note in node['summary']
        for i, edge in enumerate(graph['edges']):
            assert edge['from_ref'] == graph['nodes'][i]['node_ref']
            assert edge['to_ref'] == graph['nodes'][i + 1]['node_ref']
            for j, s in enumerate(scenes):
                assert (s.note in edge['explanation']) == (j in (i, i + 1))
        if rows[0][2] != rows[-1][2]:
            assert all(t[0] in body for m, a, t in rows)
    assert earlier == saved and rendered[0] != rendered[1]
    saved['nodes'][0]['title'] = saved['nodes'][1]['title']
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(
        saved, 'premium'
    )


def test_clocks_dont_merge_the_writers_seasons_or_imply_a_health_result(monkeypatch):
    saved = _save(monkeypatch, WALK)
    graph, body = map_projection_for_plan(saved, 'premium')
    assert (
        '夏も冬も、散歩したのは朝でした。夏は暑さを避けたかったからで、冬は日差しを浴びたかったからです。'
        in body
    )
    assert [n['context'][1] for n in graph['nodes']] == [
        '暑さを避けたかった',
        '日差しを浴びたかった',
    ]


@pytest.mark.parametrize('rows', [WASH, WALK2])
def test_other_order_and_incomplete_series(rows):
    for order in permutations(rows):
        texts = [m + a for m, a, t in order]
        topics = [t[0] for m, a, t in order]
        assert compare(texts, topics)
        assert not compare([texts[0], texts[0], texts[2]], topics)
        assert not compare([texts[0].split('、', 1)[1], *texts[1:]], topics)
        assert not compare(['弟が' + texts[0], *texts[1:]], topics)


@pytest.mark.parametrize(
    'other',
    [
        '冬は、暑さを避けたくて、夕方に散歩した。',
        '夏は、日差しを浴びたくて、夕方に散歩した。',
        '冬は、日差しを浴びたくて、母が朝に散歩した。',
        '冬は、日差しを浴びたくて、朝に散歩したかった。',
        '冬は、日差しを浴びたくて、朝に洗濯した。',
        '冬は、日差しを浴びたくて、朝に散歩しなかった。',
        '冬は、日差しを浴びたくて、朝に散歩した。訂正、夕方でした。',
        '日差しを浴びたくて、朝に散歩した。',
        '昨日は、日差しを浴びたくて、朝に散歩した。',
    ],
)
def test_do_not_invent_the_activity_or_calendar_date(other):
    texts = [WALK[0][0], other]
    assert not comparison(texts, ('健康', '健康'))
    assert not saved_comparison(texts, ['夏の朝に散歩した', '冬の朝に散歩した'])
