"""The person's reasons follow the corresponding action through both paid projections."""
from copy import deepcopy
from itertools import permutations

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_media import (
    MEDIA_SERIES_EDGE, _read, media_series, structures,
)
from test_analysis_activity_media import _save_topics
from test_analysis_activity_places import _field


SCHEDULE = [
    ('私はスマホに予定を書きました。出先で確認したかったからです。', '', ['仕事']),
    ('ホワイトボードに予定を書きました。同僚にも見てほしかったからです。', '', ['仕事']),
]
READING = [
    ('タブレットで資料を読みました。荷物を軽くしたかったからです。', '', ['学習']),
    ('パソコンで資料を読みました。学校で机が使えたからです。', '', ['学習']),
]
NOTES = [
    ('ノートにメモを書いた。友達にも見てほしかったから。', '', ['趣味']),
    ('スマホにメモを書いた。後で見返したかったから。', '', ['趣味']),
    ('手帳にメモを書いた。後で見返したかったから。', '', ['仕事']),
    ('ノートにメモを書いた。ペンが使えたから。', '', ['仕事']),
]


@pytest.mark.parametrize('reverse', [False, True])
def test_two_sentences_keep_the_persons_aim_and_the_actual_condition(monkeypatch, reverse):
    rows = SCHEDULE + READING
    saved = _save_topics(monkeypatch, rows[::-1] if reverse else rows)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['nodes']) == 4 and len(plus['edges']) == 2
    assert plus['edges'] == premium['edges']
    assert {n['explanation'] for n in premium['nodes']} == {row[0] for row in rows}
    assert all(not n['context'] for n in plus['nodes'])
    assert {n['context'][1] for n in premium['nodes']} == {
        '出先で確認したかった', '同僚にも見てほしかった', '荷物を軽くしたかった', '学校で机が使えた'}
    for text in (brief, detail):
        for word in ('仕事の予定', '学習用の資料', '出先で確認したかった', '同僚にも見てほしかった',
                     '荷物を軽くしたかった', '学校で机が使えた', 'タブレット', 'パソコン'):
            assert word in text
        assert all(w not in text for w in ('同僚が見た', '確認できた', '軽くできた'))
    assert '誰が見るか' in detail and '持ち運び' in detail and brief != detail


@pytest.mark.parametrize('n', [3, 4])
@pytest.mark.parametrize('reverse', [False, True])
def test_same_aim_across_topics_and_same_tool_for_separate_reasons(monkeypatch, n, reverse):
    entries = NOTES[:n]
    if reverse:
        entries = entries[::-1]
    graph = _save_topics(monkeypatch, entries)
    plus, brief = map_projection_for_plan(graph, 'plus')
    premium, detail = map_projection_for_plan(graph, 'premium')
    assert len(plus['nodes']) == n and len(plus['edges']) == n - 1
    assert plus['edges'] == premium['edges']
    assert all(e['label'] == MEDIA_SERIES_EDGE for e in plus['edges'])
    assert all(not node['context'] for node in plus['nodes'])
    assert [node['explanation'] for node in premium['nodes']] == [row[0] for row in entries]
    for node, (text, _, categories) in zip(premium['nodes'], entries, strict=True):
        scene = _read(text)
        assert categories[0] in node['title'] and scene.medium in node['title']
        assert scene.note in node['summary'] and scene.note == node['context'][1]
    assert '趣味のメモはスマホに' in detail and '仕事のメモは手帳に' in detail
    assert brief != detail and '友達が見た' not in detail
    if n == 4:
        assert '仕事ではペンが使えたから' in detail and '趣味では友達にも見てほしかったから' in detail
    changed = deepcopy(graph)
    changed['edges'][0]['explanation'] = changed['edges'][1]['explanation']
    assert map_projection_for_plan(changed, 'premium') == map_projection_for_plan(changed, 'plus')


def _rows(entries):
    return dict(fields=[_field(i, i, row[0], 'memo') for i, row in enumerate(entries, 1)],
                records=[dict(record=i, selected_categories=row[2]) for i, row in enumerate(entries, 1)])


def _citations(entries):
    return {i: [('RECORDED', q + '。') for q in text.removesuffix('。').split('。')]
            for i, (text, _, _) in enumerate(entries, 1)}


@pytest.mark.parametrize('text', [
    '母はスマホに予定を書いた。急いでいたから。',
    'スマホに予定を書きたい。出先で確認したかったからです。',
    'スマホに予定を書いた。出先で確認したかった。',
    'スマホに予定を書いた。母が見返したかったから。',
    'スマホに予定を書いた。今週の支出を把握したかったから。',
    'スマホに予定を書いた。荷物を軽くしたかったから。',
    'スマホに予定を書いた。学校でスマホが使えなかったから。',
    'スマホに予定を書いた。急いでいたから。冗談です。',
    '毎日スマホに予定を書いたと思う。急いでいたから。',
])
def test_neither_an_aim_nor_a_neighbouring_sentence_proves_an_action_or_motive(text):
    assert not _read(text)


@pytest.mark.parametrize('text', [
    'スマホに予定を書きました。理由は、出先で確認したかったからです。',
    '僕はスマホに予定を書いた。なぜなら出先で確認したかったからだ。',
    '出先で確認したかった。だから、僕はスマホに予定を書いた。',
    'スマホに予定を書いた。出先で確認したかったためだ。',
])
def test_explicit_causal_link_can_run_in_either_direction_within_the_original(text):
    scene = _read(text)
    assert scene.explained and scene.action == 'スマホに予定を書いた' and scene.note == '出先で確認したかった'
    assert not _read(text, same_field=False)


def test_never_borrow_across_fields_topics_people_or_records():
    data, roots = _rows(NOTES), _citations(NOTES)
    assert len(list(structures(data, roots, set()))) == 1
    assert not list(structures(data, roots, {1}))
    for bad in [[], roots[1][1:], roots[1][:1], roots[2], [(None, roots[1][0][1]), roots[1][1]],
                [roots[1][0], ('PERSON_WISH', roots[1][1][1])]]:
        assert not list(structures(data, {**roots, 1: bad}, set()))
    for category in [[], ['仕事', '趣味'], ['不明']]:
        changed = deepcopy(data)
        changed['records'][0]['selected_categories'] = category
        assert not list(structures(changed, roots, set()))
    # There is no full stop in either field. A synthetic separator
    # between the two must not be used to invent an explicit reason.
    split = _rows(SCHEDULE)
    split['fields'][0]['text'] = '出先で確認したかった'
    split['fields'].append(_field(3, 1, 'だから、スマホに予定を書きました。', 'memo_action'))
    assert not list(structures(split, {f['field']: [('RECORDED', f['text'])] for f in split['fields']}, set()))


def test_duplicate_pending_quote_is_only_a_request_for_review_and_never_a_second_record():
    from cocolon_meaning_experience_engine.cores.analysis.activity_media import preview

    data, roots = _rows(NOTES), _citations(NOTES)
    citations = [dict(field=1, quote=quote) for _, quote in roots[1]]
    reviewed = dict(source_mode='RECORDED', evidence=citations, unknowns=[])
    pending = dict(reviewed, unknowns=[dict(source_field=1, source_quote=citations[0]['quote'])])
    node = dict(perspective='SELF', units=[pending, reviewed])
    assert preview(data, [node]) == [dict(node, units=[reviewed, reviewed])]
    for changed in [dict(node, perspective='OTHER'), dict(node, units=[pending]),
                    dict(node, units=[pending, dict(reviewed, source_mode='PERSON_WISH')])]:
        assert preview(data, [changed]) == [changed]
    blocked = [(None, text) for _, text in roots[1]]
    assert not list(structures(data, {**roots, 1: blocked + roots[1]}, set(), nodes=[node]))
    saved, = structures(data, {**roots, 1: roots[1] * 2}, set())
    assert len(saved['scenes']) == len(NOTES)


def test_every_link_compares_its_real_endpoints_regardless_of_order():
    for rows in permutations(NOTES):
        result = media_series([r[0] for r in rows], [r[2][0] for r in rows])
        assert result and len(result['captions']) == 3
        for i, line in enumerate(result['captions']):
            for text, _, topics in rows[i:i+2]:
                use = _read(text)
                assert topics[0] in line and use.medium in line and use.note in line


def test_series_updates_keep_the_original_choices_and_require_the_complete_earlier_evidence(monkeypatch):
    import json
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
        REVIEW_KEY, reconcile_admitted_structure_order,
    )
    from test_analysis_named_contacts import maps

    artifacts = []
    build = maps.build_semantic_map

    def capture(*args, **kwargs):
        artifact, coverage = build(*args, **kwargs)
        artifacts.append(artifact)
        return artifact, coverage

    monkeypatch.setattr(maps, 'build_semantic_map', capture)
    for n in (2, 3, 4):
        _save_topics(monkeypatch, NOTES[:n])
    for old, current in zip(artifacts, artifacts[1:]):
        axes = json.loads(old.graph.overview_json)['primary_structures']
        proof = json.loads(old.graph.meaning_review_json)[REVIEW_KEY]
        assert reconcile_admitted_structure_order(current, axes, proof)
        altered = deepcopy(proof)
        altered[0]['roots'][0] = 'analysis-evidence:unrelated'
        assert not reconcile_admitted_structure_order(current, axes, altered)
    contrasts = json.loads(artifacts[-1].graph.meaning_review_json)[REVIEW_KEY][0]['contrasts']
    assert len(contrasts) == 6 and sum(c['different_choices'] for c in contrasts) == 5


@pytest.mark.parametrize('varied', [False, True])
def test_a_thought_and_completed_act_can_also_span_two_fields(monkeypatch, varied):
    rows = [('友達にも見てほしかったので、', 'ノートにメモを書いた。', ['趣味']),
            ('後で見返したかったので、', 'スマホにメモを書いた。', ['趣味']),
            ('後で見返したかったので、', '手帳にメモを書いた。', ['仕事'])]
    if varied:
        rows[1] = NOTES[1]
    graph = _save_topics(monkeypatch, rows)
    premium, text = map_projection_for_plan(graph, 'premium')
    assert all(s in text for s in ('趣味のメモはスマホに', '仕事のメモは手帳に', '友達にも見てほしかった'))
    assert all(n['context'] for n in premium['nodes'])
    assert len(premium['edges']) == 2


@pytest.mark.parametrize('replacement', [
    'スマートフォンにメモを書いた。ペンが使えたから。',
    'スマホのメモアプリにメモを書いた。ペンが使えたから。',
    'ノートにメモを書いた。友達にも見てほしかったから。',
    '手帳にメモを書いた。ペンが使えたから。',
    'ノートに予定を書いた。ペンが使えたから。',
    'ノートにメモを書いた。ペンが使えた。',
])
def test_an_alias_unrelated_event_or_duplicated_choice_cannot_supply_the_fourth_comparison(replacement):
    texts = [r[0] for r in NOTES[:3]] + [replacement]
    assert not media_series(texts, [r[2][0] for r in NOTES])


def test_exact_coverage_never_discards_a_fifth_note_or_invents_a_missing_category():
    rows = NOTES + [('付箋にメモを書いた。目が疲れていたから。', '', ['学習'])]
    assert not list(structures(_rows(rows), _citations(rows), set()))
    data = _rows(NOTES)
    data['records'][0]['selected_categories'] = ['仕事', '趣味']
    assert not list(structures(data, _citations(NOTES), set()))


def test_tampering_with_any_saved_scene_cannot_rebuild_the_paid_details(monkeypatch):
    saved = _save_topics(monkeypatch, NOTES)
    for collection, field in [('nodes', 'explanation'), ('nodes', 'title'), ('nodes', 'summary'), ('edges', 'label')]:
        changed = deepcopy(saved)
        changed[collection][1][field] += '別の話'
        assert map_projection_for_plan(changed, 'premium') == map_projection_for_plan(changed, 'plus')
