"""Read a reason stated next to its completed action without inventing a causal link."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import activity_places as places
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
    REVIEW_KEY, reconcile_admitted_structure_order,
)
import test_analysis_consultation_turns as turns
from test_analysis_activity_place_groups import _capture, _save
from test_analysis_activity_places import _entries, _field
from test_emlis_premium_place_map import _stored


DRAFTS = [
    ('会議室で原稿を書きました。同僚と相談しながら書きたかったからです。', '', ['仕事']),
    ('自宅で原稿を書きました。一人で集中したかったからです。', '', ['仕事']),
    ('図書館で原稿を書きました。一人で集中したかったからです。', '', ['趣味']),
    ('自宅で原稿を書きました。図書館が閉まっていたからです。', '', ['趣味']),
    ('カフェで原稿を書きました。自宅が騒がしかったからです。', '', ['趣味', '仕事']),
]

GUITAR = [
    ('スタジオでギターを弾いた。家族に迷惑をかけたくなかったから。', '', ['趣味']),
    ('音楽室でギターを弾いた。先生と確認しながら練習したかったから。', '', ['学習']),
    ('練習室でギターを弾いた。ひとりで練習したかったから。', '', ['学習']),
    ('教室でギターを弾いた。音楽室が閉まっていたから。', '', ['趣味', '学習']),
    ('自宅でギターを弾いた。一人で練習したかったから。', '', ['趣味']),
]


@pytest.mark.parametrize('rows', [DRAFTS, GUITAR, DRAFTS[::-1], GUITAR[::-1],
                                 [(a, m, topics) for m, a, topics in DRAFTS]])
def test_same_purpose_different_places_and_other_reasons_remain_distinct(monkeypatch, rows):
    artifacts = _capture(monkeypatch)
    saved = _save(monkeypatch, rows)
    before = deepcopy(saved)
    assert json.loads(artifacts[0].graph.coverage_json)['mapped_count'] == 5
    for plan in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, plan)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (graph, body)
        assert body == graph['overview']['summary']
        assert len(graph['nodes']) == 4 and len(graph['edges']) == 3
        assert not any(w in body for w in ('練習できた', '集中できた', 'いつも', 'そうしたと書いた'))
        for memo, action, categories in rows:
            scene = places.read(memo + action)
            point, = [n for n in graph['nodes'] if memo + action in n['explanation'].split('\n')]
            for text in (body, point['summary']):
                assert scene.place in text and scene.reason.removesuffix('かった') in text
                assert all(t in text or t == '学習' and '勉強' in text for t in categories)
            if plan == 'premium':
                assert scene.reason in point['context']
            else:
                assert not point['context']
        for edge, left, right in zip(graph['edges'], graph['nodes'][:-1], graph['nodes'][1:], strict=True):
            assert edge['from_ref'] == left['node_ref'] and edge['to_ref'] == right['node_ref']
            for n in (left, right):
                for text in n['explanation'].split('\n'):
                    scene = places.read(text)
                    assert scene.place in edge['explanation']
                    assert scene.reason.removesuffix('かった') in edge['explanation']
        if rows == DRAFTS:
            assert '仕事と趣味に関わる場面' in body
            assert graph['edges'][1]['explanation'] == '一人で集中したかったとき、仕事では自宅で、趣味では図書館で原稿を書きました。'
            if plan == 'premium':
                assert '一人で集中したかったときに原稿を書いた場所は、仕事では自宅、趣味では図書館でした。' in body
                assert '趣味でも自宅を選んだことがありますが、そのときは図書館が閉まっていたからでした。' in body
                assert body.count('一人で集中したかった') == 1
            else:
                assert '仕事の原稿は、同僚と相談しながら書きたかったので、会議室で書きました。' in body
        if rows == GUITAR:
            aim = '一人で練習したかったとき、学習では練習室で、趣味では自宅でギターを弾きました。'
            assert graph['nodes'][2]['summary'] == aim
            assert graph['nodes'][3]['title'] == '教室でギターを弾いた理由'
            for edge in graph['edges'][1:]:
                assert aim in edge['explanation'] and edge['explanation'].count('一人で練習') == 1
            if plan == 'premium':
                assert '一人で練習したかったときにギターを弾いた場所は、趣味では自宅、学習では練習室でした。' in body
    assert before == saved
    for kind, key in [('nodes', 'explanation'), ('edges', 'explanation'), ('nodes', 'title')]:
        changed = deepcopy(saved)
        changed[kind][1][key] += '追記'
        assert map_projection_for_plan(changed, 'plus') == map_projection_for_plan(changed, 'premium')


@pytest.mark.parametrize('rows,index,other', [(DRAFTS, 0, 1), (DRAFTS, 2, 3), (GUITAR, 1, 2), (GUITAR, 4, 0)])
def test_only_the_same_context_can_be_reused(monkeypatch, rows, index, other):
    receive, _, records, _ = _stored(monkeypatch, rows, index)
    seen = receive()
    assert seen and seen['binding']['witness_ids'] == [records[i]['id'] for i in (index, other)]
    for key, value in (('category', ['別']), ('is_secret', True), ('memo', rows[other][0].partition('。')[0])):
        old, records[other][key] = records[other][key], value
        assert not receive() and not receive(binding=seen['binding'])
        records[other][key] = old


@pytest.mark.parametrize('reason', ['一人で集中したかったからです。', '理由は、一人で集中したかったから。',
                                    'なぜなら、一人で集中したかったからだ。', '一人で集中したかったためです。'])
def test_both_sentences_must_come_from_the_same_complete_field(reason):
    action = '私は書斎で日記を書いた。'
    field = _field(1, 1, action + reason)
    roots = [('RECORDED', action), ('RECORDED', reason)]
    assert _entries([field], {1: roots})
    for invalid in (roots[:1], roots[1:], roots + roots, [roots[0], ('RECORDED', reason[:-1])],
                    [(None, action), roots[1]], [('PERSON_WISH', action), roots[1]],
                    [roots[0], ('PERSON_JUDGMENT', reason)]):
        assert not _entries([field], {1: invalid})
    assert not _entries([dict(field, fragment_is_complete_field=False)], {1: roots})
    assert not _entries([_field(1, 1, action), _field(2, 2, reason)])
    assert not _entries([_field(1, 1, action), _field(2, 1, reason, 'memo_action')])


@pytest.mark.parametrize('ending', ['だから、', 'そのため、', 'その理由で'])
def test_explicit_reason_can_also_come_first(ending):
    sentence = 'ひとりで読みたかった。' + ending + '私は図書室で本を読みました。'
    scene = places.read(sentence)
    assert scene.activity == '図書室で本を読んだ' and scene.reason == '一人で読みたかった'


@pytest.mark.parametrize('text', [
    '同僚が自宅で原稿を書きました。一人で集中したかったからです。',
    '自宅で原稿を書きました。同僚が一人で集中したかったからです。',
    '自宅で原稿を書きました。一人で集中したかった。',
    '自宅で原稿を書きました。一人で練習したかったからです。',
    '自宅で原稿を書きました。図書館は休みでした。一人で集中したかったからです。',
    '自宅で原稿を書かなかった。一人で集中したかったからです。',
    '自宅で原稿を書くつもりです。一人で集中したかったからです。',
    '家が騒がしかった。図書館で原稿を書きました。',
    '家が騒がしかった。だから妹が図書館で原稿を書きました。',
    '家が騒がしかった。だから図書館で原稿を書きました。後で訂正しました。',
    '「自宅で原稿を書きました。一人で集中したかったからです」と聞きました。',
])
def test_another_actor_uncertain_action_or_missing_link_is_not_a_cause(text):
    assert not places.read(text)


def test_refresh_must_reprove_every_earlier_sentence(monkeypatch):
    artifacts = _capture(monkeypatch)
    with monkeypatch.context() as legacy:
        legacy.setattr(places, 'has_activity', lambda material: False)
        save = turns._save
        legacy.setattr(turns, '_save', lambda rows, **kwargs: save(rows, reading='original'))
        _save(legacy, DRAFTS)
    _save(monkeypatch, DRAFTS)
    earlier, current = artifacts
    axes = json.loads(earlier.graph.overview_json)['primary_structures']
    proofs = json.loads(earlier.graph.meaning_review_json)[REVIEW_KEY]
    assert len(axes) == 3
    assert json.loads(earlier.graph.coverage_json)['mapped_count'] == 4
    assert reconcile_admitted_structure_order(current, axes, proofs)
    for i in range(len(axes)):
        for key in ('title', 'criterion', 'description'):
            altered = deepcopy(axes)
            altered[i][key] += '他の事情'
            assert not reconcile_admitted_structure_order(current, altered, proofs)
        for key in ('roots', 'records'):
            altered = deepcopy(proofs)
            altered[i][key][0] += '別'
            assert not reconcile_admitted_structure_order(current, axes, altered)
    proofs[0]['contrasts'][0]['different_choices'] = True
    assert not reconcile_admitted_structure_order(current, axes, proofs)


@pytest.mark.parametrize('rows,topic', [(DRAFTS[:2], '仕事'), (DRAFTS[1::-1], '仕事'),
                                       (GUITAR[1:3], '学習')])
def test_the_initial_pair_names_the_setting_without_opening_the_diagram(monkeypatch, rows, topic):
    stored = _save(monkeypatch, rows)
    original = deepcopy(stored)
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(stored, plan)
        edge, = graph['edges']
        assert topic in text and topic in edge['explanation']
        for memo, _, _ in rows:
            scene = places.read(memo)
            for phrase in (scene.reason, scene.place):
                assert phrase in text and phrase in edge['explanation']
    assert stored == original


@pytest.mark.parametrize('rows', [DRAFTS, GUITAR])
def test_growing_a_new_map_keeps_earlier_choices(monkeypatch, rows):
    from itertools import pairwise

    artifacts = _capture(monkeypatch)
    for size in range(2, 6):
        _save(monkeypatch, rows[:size])
    for earlier, current in pairwise(artifacts):
        axes = json.loads(earlier.graph.overview_json)['primary_structures']
        proofs = json.loads(earlier.graph.meaning_review_json)[REVIEW_KEY]
        assert reconcile_admitted_structure_order(current, axes, proofs)
