"""A revised departure belongs to this trip, not to other journeys on the planned route."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.travel_changes import (
    REASON, comparison, read, structures, verified_change,
)
from test_analysis_consultation_turns import _save


_THEATRE = '駅から劇場まで歩く予定だったけど、出発地を職場に変えて、雨が強かったのでバスで行った。'
_LIBRARY = ('私は大学から図書館まで自転車で行く予定でしたが、出発場所を大学から自宅に変更しました。'
            '荷物が重かったので、自宅から図書館まで車で行きました。')
_RETURN = '会社から駅へ歩いて帰るつもりだったが、出発地を学校に変更し、バスで帰った。理由は雪が降っていたからだ。'
_HALL = '駅から会場まで歩く予定だったけど、出発地を家に変更して、時間がなかったので、家から会場までタクシーで行った。'


@pytest.mark.parametrize('note,plan,origin,reason,journey,polite', [
    (_THEATRE, '駅から劇場まで歩く予定', '職場', '雨が強かった', 'バスで行った', 'バスで行きました'),
    (_LIBRARY, '大学から図書館まで自転車で行く予定', '自宅', '荷物が重かった', '自宅から図書館まで車で行った', '自宅から図書館まで車で行きました'),
    (_RETURN, '会社から駅へ歩いて帰るつもり', '学校', '雪が降っていた', 'バスで帰った', 'バスで帰りました'),
    (_HALL, '駅から会場まで歩く予定', '家', '時間がなかった', '家から会場までタクシーで行った', '家から会場までタクシーで行きました'),
])
def test_actual_journey_and_reason_follow_the_revised_start(note, plan, origin, reason, journey, polite):
    saved = _save([(note, '')], reading='travel_changes')
    restored = json.loads(json.dumps(saved))
    axis, = saved['overview']['primary_structures']
    node, = saved['nodes']
    change = verified_change(axis, node)
    assert change.route == origin + 'から' + change.destination
    assert not verified_change(axis, dict(node, title='仕事で出かけたとき、' + node['title']))
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(restored, tier)
        assert map_projection_for_plan(saved, tier) == (graph, body)
        node, = graph['nodes']
        section, = graph['overview']['primary_structures']
        assert not graph['edges'] and section['scope'] == 'in_this_record'
        assert node['explanation'] == note and node['evidence_badge_count'] == 1
        assert all(x in node['title'] for x in (plan, origin, reason, journey))
        assert f'{plan}でしたが、出発地を{origin}に変更しました。' in body
        if tier == 'premium':
            assert node['context'] == [REASON, reason]
            assert body.endswith(f'{journey}のは、{reason}からです。')
        else:
            assert node['context'] == [] and body.endswith(f'{reason}ので、{polite}。')


@pytest.mark.parametrize('note', [
    '友人は' + _HALL,
    _HALL.replace('家から会場', '友人は家から会場'),
    _HALL.replace('家から会場', '学校から会場'),
    _HALL.replace('家から会場', '家から駅'),
    _HALL.replace('出発地を家に変更して、', ''),
    _HALL.replace('行った。', '行ったらしい。'),
    _HALL.replace('行った。', '行く予定だ。'),
    _HALL.replace('家に変更して', '家に変更したかったが'),
    _THEATRE.replace('出発地を職場', '出発地を劇場'),
    _THEATRE.replace('出発地を職場', '出発地を明日駅'),
    _LIBRARY.replace('大学から自宅', '会社から自宅'),
    _LIBRARY.replace('荷物が重かったので', '姉も荷物が重かったので'),
    _RETURN.replace('学校に変更し', '会社に変更し'),
])
def test_different_people_and_unconfirmed_changes_are_not_revisions(note):
    assert not read(note)


def test_do_not_compare_the_revised_trip_with_a_journey_from_the_initial_start():
    old = '駅から劇場まで歩く予定だったけど、時間がなかったのでタクシーで行った。'
    assert not comparison([_THEATRE, old])
    saved = _save([(_THEATRE, ''), (old, '')], reading='travel_changes')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert not graph['edges'] and 'どちらも' not in body
        assert {n['explanation'] for n in graph['nodes']} == {old, _THEATRE}
        for n in graph['nodes']:
            assert ('職場' in n['title']) == (n['explanation'] == _THEATRE)


def test_the_full_change_and_journey_must_both_be_cited():
    field = {'record': 1, 'field': 1, 'text': _LIBRARY, 'field_path': 'memo', 'source_role': 'ORIGINAL_INPUT'}
    first, second = [('RECORDED', t + '。') for t in _LIBRARY[:-1].split('。')]
    for incomplete in ([first], [second], [('DECIDED_PLAN', _LIBRARY)]):
        assert not list(structures({'fields': [field]}, {1: incomplete}, set()))
    assert len(list(structures({'fields': [field]}, {1: [first, second]}, set()))) == 1
