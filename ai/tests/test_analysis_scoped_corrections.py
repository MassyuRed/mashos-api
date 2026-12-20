"""A correction to one decision must not rewrite a neighboring one."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.scoped_corrections import SCOPED_EDGE, comparison, scoped_choice
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


_PLACE = ('私は野鳥観察会の集合場所を北門に決めた。始発で行けるので、集合時刻は七時に決めた。'
          '集合場所を訂正、東門に決めた。集合場所を再訂正、目印があるので、正門に決めた。')
_TIME = ('私は野鳥観察会の集合時刻を六時に決めた。集合時刻を訂正、七時に決めた。'
         '駅から近いので、集合場所は南門に決めた。集合時刻を再訂正、全員が集まれるので、八時に決めた。')
_NOTES = ((_PLACE, ''), (_TIME, ''))
_MODE = 'scoped_corrections'


def test_secondary_decision_and_both_reasons_survive_replay_across_plans():
    previous = _recorded_pairs(_NOTES, 'repeated_corrections')
    assert not any(e['connection'][1] == SCOPED_EDGE for e in previous)
    saved = _save(_NOTES, reading=_MODE)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '野鳥観察会の集合場所と集合時刻' in opening
    assert '一つ目の記録では集合場所、二つ目では集合時刻' in opening
    assert brief.startswith(opening) and detail.startswith(opening) and '目印がある' not in opening
    assert '集合場所の記載を「北門」から「東門」に訂正し、さらに「正門」と書き直しました。' in brief
    assert '集合時刻の記載を「六時」から「七時」に訂正し、さらに「八時」と書き直しました。' in detail
    assert '始発で行けるので、集合時刻は七時に決めました。' in brief
    assert '駅から近いので、集合場所は南門に決めました。' in brief
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == [
        '集合場所は正門に訂正、集合時刻は七時', '集合時刻は八時に訂正、集合場所は南門']
    assert all(not n['context'] for n in free['nodes'] + plus['nodes'])
    assert [n['explanation'] for n in plus['nodes']] == [_PLACE, _TIME]
    assert [n['summary'] for n in premium['nodes']] == [
        '集合場所を正門に決めたのは、目印があるから。集合時刻を七時に決めたのは、始発で行けるから。',
        '集合時刻を八時に決めたのは、全員が集まれるから。集合場所を南門に決めたのは、駅から近いから。']
    for node in premium['nodes']:
        assert all(s + 'です。' in detail for s in node['context'][1].split('。'))
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == SCOPED_EDGE
    assert '決め直した' not in brief + detail and '書き間違い' not in brief + detail
    reread = json.loads(json.dumps(saved))
    assert map_projection_for_plan(reread, 'plus') == (plus, brief)
    assert map_projection_for_plan(reread, 'premium') == (premium, detail)
    reread['nodes'][0]['explanation'] = _PLACE.replace('七時', '十時')
    assert map_projection_for_plan(reread, 'premium') == map_projection_for_plan(reread, 'plus')


def test_same_scope_with_three_choices_keeps_a_return_to_the_initial_value_and_drops_superseded_reason():
    one = ('私は写生会の会場を中庭に決めた。移動手段は電車にした。'
           '会場を訂正。雨が降ったので、講堂に決めた。集合時刻は九時に決めた。再訂正。会場は中庭に決めた。')
    two = ('私は写生会の会場を広場に決めた。移動手段はバスにした。集合時刻は正午にした。'
           '訂正、会場は庭園に決めた。再訂正、会場はホールに決めた。会場を再々訂正、教室に決めた。')
    entries = _recorded_pairs(((one, ''), (two, '')), _MODE)
    assert any(e['connection'][1] == SCOPED_EDGE for e in entries)
    result = comparison([one, two])
    assert '繰り返し訂正したのは会場だけです' in result['criterion']
    assert result['labels'] == ['会場は中庭に訂正、移動手段は電車、集合時刻は九時',
                                '会場は教室に訂正、移動手段はバス、集合時刻は正午']
    assert '「中庭」から「講堂」に訂正し、さらに「中庭」' in result['detail']
    assert '「ホール」、「教室」の順に' in result['detail']
    assert '雨が降った' not in str(result)
    assert all(context[0] == '訂正の経緯' for context in result['contexts'])


def test_explanation_from_the_more_complete_record_keeps_its_own_source():
    earlier = _PLACE.replace('目印があるので、', '')
    saved = _save(((earlier, ''), *_NOTES), reading=_MODE)
    graph, text = map_projection_for_plan(saved, 'premium')
    assert [n['explanation'] for n in graph['nodes']] == [_PLACE, _TIME]
    assert '目印があるから' in text and '始発で行けるから' in text


def _select(text, quotes, *, role='ORIGINAL_INPUT', fragment=False, extra=()):
    field = dict(field=1, text=text, source_role=role, fragment_is_complete_field=not fragment)
    citations = [('RECORDED', q) for q in quotes] + list(extra)
    return scoped_choice(1, {'memo': (field, text)}, {1: citations})


@pytest.mark.parametrize('role', ['ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER'])
def test_duplicated_citation_cannot_cover_missing_decisions_or_an_unconfirmed_boundary(role):
    parts = [x + '。' for x in _TIME.split('。')[:-1]]
    assert _select(_TIME, parts * 2, role=role).roots == (dict(field=1, quote=_TIME),)
    for index in range(len(parts)):
        assert not _select(_TIME, parts[:index] + parts[index + 1:] + [parts[(index + 1) % 4]], role=role)
    assert not _select(_TIME, parts, role=role, fragment=True)
    assert not _select(_TIME, parts, role=role, extra=[('PERSON_WISH', parts[1])])
    assert not _select(_TIME, parts, role=role, extra=[(None, parts[2])])


def test_repeated_marker_is_readable_only_with_the_target_and_each_value():
    text = ('私は撮影会の会場を公園に決めた。私は集合時刻を九時に決めた。会場を訂正。私は広場に決めた。'
            '会場を訂正。雨が降ったので、私はホールに決めた。')
    selected = [s + '。' for s in text.split('。')[:-1] if s != '会場を訂正']
    assert _select(text, selected)
    assert not _select(text, selected[:-1])
    assert not _select(text.replace('会場を訂正。', '訂正。'), selected)


@pytest.mark.parametrize('before,after', [
    ('野鳥観察会', '交流会'),
    ('始発で行けるので、', '母は始発で行けるので、'),
    ('集合時刻は七時', '別の会の集合時刻は七時'),
    ('集合時刻は七時', '集合時刻はホール'),
    ('集合場所を訂正、', '集合時刻を訂正、'),
    ('集合場所を訂正、', '訂正、'),
    ('集合場所を再訂正、', '再訂正、'),
    ('集合場所を再訂正、', '集合場所を再々訂正、'),
    ('集合場所を再訂正、', '集合時刻を再訂正、'),
    ('集合場所を再訂正、', '別の会の集合場所を再訂正、'),
    ('東門に決めた。', '集合時刻を八時に決めた。'),
    ('正門に決めた。', '七時に決めた。'),
    ('正門に決めた。', '母は正門に決めた。'),
    ('正門に決めた。', '正門に決めたい。'),
    ('正門に決めた。', '正門に決めたと聞いた。'),
    ('正門に決めた。', '正門に決めた。再訂正。'),
    ('正門に決めた。', '正門に決めた。実際にはまだ決めていない。'),
    ('正門に決めた。', '正門に決めた。集合時刻を訂正、九時に決めた。'),
    ('目印があるので、', 'たぶん目印があるので、'),
])
def test_unresolved_scope_change_of_speaker_or_disputed_value_does_not_make_a_comparison(before, after):
    assert not comparison([_PLACE.replace(before, after), _TIME])


def test_reordering_unchanged_items_does_not_create_a_contrast():
    first = '私は写生会の会場を中庭に決めた。'
    last = '会場を訂正。講堂に決めた。再訂正。会場は中庭に決めた。'
    route, time = '移動手段は電車にした。', '集合時刻は九時に決めた。'
    left, right = first + route + time + last, first + time + route + last
    assert not comparison([left, right])
    assert comparison([left, right.replace('九時', '十時')])
