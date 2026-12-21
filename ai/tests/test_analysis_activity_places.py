"""Keep the place named in a reason distinct from the place of the actual activity."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import (
    PLACE_EDGE, comparison, read, structures, verified_place,
)
from test_analysis_consultation_turns import _save

CAFE = '私は喫茶店が混んでいたので、公園のベンチで本を読んだ。'
STUDY = '僕が自習室で勉強したのは、家では集中できなかったからだ。'
LUNCH = '私は風が強かったため、食堂でお弁当を食べた。'
PIANO = '私は静かな場所で練習したかったので、音楽室でピアノを弾いた。'
INSIDE = '私は中庭が寒かったので、図書室で本を読んだ。'
OUTSIDE = '私は図書室が混んでいたので、中庭で本を読んだ。'


@pytest.mark.parametrize('fields,why,act,polite,extra', [
    (('', '雨が降っていたので、職場の休憩室でおにぎりを食べた。'),
     '雨が降っていた', '職場の休憩室でおにぎりを食べた', '職場の休憩室でおにぎりを食べました', '雨宿り'),
    (('', '家で音を出せなかったので、スタジオでギターを弾いた。'),
     '家で音を出せなかった', 'スタジオでギターを弾いた', 'スタジオでギターを弾きました', '家族に言われた'),
    ((CAFE, ''), '喫茶店が混んでいた', '公園のベンチで本を読んだ', '公園のベンチで本を読みました', '喫茶店に入れなかった'),
    ((STUDY, ''), '家では集中できなかった', '自習室で勉強した', '自習室で勉強しました', '集中できた'),
    ((LUNCH, ''), '風が強かった', '食堂でお弁当を食べた', '食堂でお弁当を食べました', '風を避けたかった'),
    ((PIANO, ''), '静かな場所で練習したかった', '音楽室でピアノを弾いた', '音楽室でピアノを弾きました', '音楽室は静か'),
    (('わたしは学校の図書室が寒かったので、家で教科書を読んだ。', ''),
     '学校の図書室が寒かった', '家で教科書を読んだ', '家で教科書を読みました', '帰った'),
    (('家では集中できなかったので、', '私は図書館で英語を勉強した。'),
     '家では集中できなかった', '図書館で英語を勉強した', '図書館で英語を勉強しました', '集中できた'),
    (('近所に迷惑をかけたくなかったため、', '学校の音楽室でギターを弾きました。'),
     '近所に迷惑をかけたくなかった', '学校の音楽室でギターを弾いた', '学校の音楽室でギターを弾きました', '迷惑をかけたので'),
    (('室内が暑かったから、僕はテラスで日記を書きました。', ''),
     '室内が暑かった', 'テラスで日記を書いた', 'テラスで日記を書きました', '涼しかった'),
])
def test_observed_activity_remains_bound_to_its_location_and_reason(fields, why, act, polite, extra):
    saved = _save((fields,), reading='activity_places')
    stored = json.loads(json.dumps(saved))
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(stored, tier)
        section, = graph['overview']['primary_structures']
        node, = graph['nodes']
        assert section['scope'] == 'in_this_record' and section['node_refs'] == [node['node_ref']]
        assert node['evidence_badge_count'] == 1 and not graph['edges']
        assert node['explanation'] == ''.join(fields)
        assert node['title'] == f'{why}ので、{act}'
        assert all(word not in body + node['summary'] for word in (extra, 'いつも', '傾向', '私は', '僕が'))
        if tier == 'premium':
            assert node['context'] == ['選んだ理由', why]
            assert node['summary'] == f'{act}のは、{why}からです。' and body.endswith(node['summary'])
        else:
            assert body.endswith(f'{polite}。{why}からです。') and not node['context']
    assert stored == saved


@pytest.mark.parametrize('notes', [(INSIDE, OUTSIDE), (OUTSIDE, INSIDE)])
def test_swapping_locations_does_not_swap_the_explanations(notes):
    saved = _save([(note, '') for note in notes], reading='activity_places')
    original = deepcopy(saved)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    assert '図書室で本を読んだのは、中庭が寒かったからです。' in brief
    assert '中庭で本を読んだのは、図書室が混んでいたからです。' in brief
    assert '中庭が寒かったので、図書室で本を読みました。' in detail
    assert '図書室が混んでいたので、中庭で本を読みました。' in detail
    for graph in (plus, premium):
        edge, = graph['edges']
        assert edge['label'] == PLACE_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        for note, node in zip(notes, graph['nodes'], strict=True):
            expected = note.removeprefix('私は').removesuffix('。')
            why, act = expected.split('ので、')
            assert node['title'] == expected and node['explanation'] == note
            if graph is premium:
                assert node['context'] == ['選んだ理由', why]
                assert node['summary'] == f'{act}のは、{why}からです。'
            else:
                assert not node['context']
    assert saved == original
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('why,also', [
    ('中庭が寒かった', '中庭は寒かった'), ('家で集中できなかった', '自宅では集中できなかった'),
    ('公園のベンチが混んでいた', '公園のベンチは混んでいた'),
])
def test_same_reason_at_two_places_preserves_both_wordings(why, also):
    notes = (f'{why}ので、図書館で本を読んだ。', f'{also}ので、食堂で本を読んだ。')
    saved = _save([(note, '') for note in notes], reading='activity_places')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert 'どちらも、' + why + 'からです。' in brief
    assert why + 'ことが理由でした。' in detail
    assert [n['context'][1] for n in premium['nodes']] == [why, also]
    assert [n['explanation'] for n in plus['nodes']] == list(notes)


def test_distinct_reasons_can_explain_the_same_choice_of_place():
    other = OUTSIDE.replace('図書室が混んでいたので、中庭', '食堂が混んでいたので、図書室')
    saved = _save([(INSIDE, ''), (other, '')], reading='activity_places')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert 'どちらの場面でも図書室で本を読みました。' in brief
    assert '中庭が寒かったので、図書室で本を読みました。' in detail
    assert '食堂が混んでいたので、図書室で本を読みました。' in detail
    assert len(plus['edges']) == len(premium['edges']) == 1


@pytest.mark.parametrize('other', [
    OUTSIDE.replace('本', '雑誌'), PIANO, LUNCH, STUDY,
])
def test_different_activities_or_objects_stay_independent(other):
    assert not comparison([INSIDE, other])
    saved = _save([(INSIDE, ''), (other, '')], reading='activity_places')
    graph, _ = map_projection_for_plan(saved, 'premium')
    assert not graph['edges'] and [n['explanation'] for n in graph['nodes']] == [INSIDE, other]


@pytest.mark.parametrize('text', [
    CAFE.replace('私は', 'いとこは'), CAFE.replace('公園の', '弟が公園の'), CAFE.replace('読んだ', '読んだらしい'),
    CAFE.replace('読んだ', '読まなかった'), CAFE.replace('読んだ', '読みたかった'),
    CAFE.replace('読んだ', '読もうとした'), CAFE.replace('読んだ', '読む予定だ'),
    CAFE.replace('ので、', '。'), CAFE.replace('ので、', 'ときに、'), CAFE.replace('ので、', 'ので、翌日は'),
    'もし' + CAFE, '例として、' + CAFE, '「' + CAFE + '」と聞いた。', CAFE + '訂正、読んでいません。',
    STUDY.replace('僕が', '監督が'), STUDY.replace('からだ', 'かもしれないからだ'),
    STUDY.replace('勉強した', '勉強する'), STUDY.replace('できなかった', 'できなかったと聞いた'),
    LUNCH.replace('食堂で', '明日は食堂で'), LUNCH.replace('食堂で', '友人と食堂で'),
    PIANO.replace('私は', '私は姉が'), PIANO.replace('弾いた', '弾くつもりだった'),
    PIANO.replace('練習したかった', '練習したがっていた'), PIANO + 'その後は弾かなかった。',
])
def test_another_actor_or_nonactual_or_incomplete_report_is_not_a_scene(text):
    assert not read(text)


def test_location_aliases_and_repeated_evidence_do_not_make_two_distinct_locations():
    at_home = '寒さを避けたかったので、家で本を読んだ。'
    at_my_home = '暑さを避けたかったので、自宅で本を読んだ。'
    assert not comparison([at_home, at_my_home])
    assert not comparison([at_home, at_home])
    assert not comparison([at_home, at_home.replace('家で', '自宅で')])


def _field(number, record, text, path='memo'):
    return dict(field=number, record=record, field_path=path, source_role='ORIGINAL_INPUT', text=text)


def _entries(fields, origins=None, occupied=()):
    records = [dict(record=i) for i in {f['record'] for f in fields}]
    origins = origins or {f['field']: [('RECORDED', f['text'])] for f in fields}
    return list(structures(dict(fields=fields, records=records), origins, set(occupied)))


@pytest.mark.parametrize('mode', [None, 'PERSON_WISH', 'PERSON_JUDGMENT', 'DECIDED_PLAN'])
def test_the_fact_of_an_activity_cannot_be_supplied_by_a_personal_wish_or_plan(mode):
    field = _field(1, 1, PIANO)
    assert not _entries([field], {1: [(mode, PIANO)]})
    assert not _entries([field], {1: [('RECORDED', PIANO), (mode, PIANO)]})


@pytest.mark.parametrize('update', [dict(field=1), dict(record=2), dict(source_role='USER_DEEP_INSIGHT_ANSWER'),
                                    dict(fragment_is_complete_field=False), dict(field_path='memo')])
def test_a_split_sentence_requires_two_complete_fields_in_the_same_record(update):
    why, act = '静かな場所で練習したかったので、', '音楽室でピアノを弾いた。'
    fields = [_field(1, 1, why), _field(2, 1, act, 'memo_action')]
    entry, = _entries(fields[::-1])
    assert entry['scenes'][0][0] == [dict(field=1, quote=why), dict(field=2, quote=act)]
    assert not _entries(fields, {1: [('RECORDED', why)]})
    assert not _entries(fields, {1: [('RECORDED', why)], 2: [('RECORDED', act[:-1])]})
    assert not _entries(fields, occupied={1})
    fields[-1].update(update)
    assert not _entries(fields)


def test_unselected_third_occurrence_cannot_be_ignored_to_create_a_pair():
    fields = [_field(1, 1, INSIDE), _field(2, 2, OUTSIDE), _field(3, 3, CAFE)]
    assert not _entries(fields, {1: [('RECORDED', INSIDE)], 2: [('RECORDED', OUTSIDE)]})


def test_saved_location_must_still_match_the_title_and_complete_proof():
    saved = _save(((CAFE, ''),), reading='activity_places')
    axis, = saved['overview']['primary_structures']
    node, = saved['nodes']
    assert verified_place(axis, node)
    assert not verified_place(axis, dict(node, perspective='OTHER'))
    assert not verified_place(axis, dict(node, explanation=INSIDE))
    assert not verified_place(axis, dict(node, evidence_badge_count=0))
    assert not verified_place(dict(axis, description='別の理由でした。'), node)


@pytest.mark.parametrize('reverse', [False, True])
def test_three_distinct_locations_keep_their_own_reasons_without_picking_a_pair(reverse):
    notes = ['私は図書館が閉まっていたので、家で雑誌を読んだ。',
             '私は家が騒がしかったので、喫茶店で雑誌を読んだ。',
             '私は喫茶店が満席だったので、公園で雑誌を読んだ。']
    if reverse:
        notes.reverse()
    saved = _save([(note, '') for note in notes], reading='activity_places')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert not graph['edges'] and len(graph['nodes']) == 3
        axes = graph['overview']['primary_structures']
        for note, axis, node in zip(notes, axes, graph['nodes'], strict=True):
            why, act = note.removeprefix('私は').removesuffix('。').split('ので、')
            assert axis['title'] == f'{act}理由' and axis['scope'] == 'in_this_record'
            assert axis['node_refs'] == [node['node_ref']] and node['explanation'] == note
            assert node['title'] == f'{why}ので、{act}' and node['evidence_badge_count'] == 1
            if tier == 'premium':
                assert node['context'] == ['選んだ理由', why]
                assert f'{act}のは、{why}からです。' in body
            else:
                assert f'{act[:-2]}みました。{why}からです。' in body


def test_aliases_or_a_fourth_record_cannot_form_three_distinct_locations():
    home = '家が静かだったので、家で本を読んだ。'
    fields = [_field(1, 1, INSIDE), _field(2, 2, home)]
    assert not _entries(fields + [_field(3, 3, home.replace('家で', '自宅で'))])
    assert not _entries(fields + [_field(3, 3, CAFE), _field(4, 4, OUTSIDE)])
