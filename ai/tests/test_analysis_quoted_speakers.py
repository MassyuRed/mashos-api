"""Keep a quoted first person with the labelled speaker, including a change of speaker."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, preview
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


PLACE = (
    '集合場所の相談で「母：私は駅がいい。父：私は公園がいい」と二人が話した。雨を避けたかったので、私は図書館を選んだ。',
    '集合場所の相談で「父：私は駅がいい。母：私は図書館がいい」と二人が話した。移動を減らしたかったので、私は駅を選んだ。',
)
LUNCH = (
    '昼食の相談で、姉「私は寿司がいい」兄「私はカレーがいい」。時間を節約したかったので、私は弁当を選んだ。',
    '昼食の相談で、兄「私は弁当がいい」姉「私は寿司がいい」。体を温めたかったので、私は定食を選んだ。',
)
ROOM = (
    '展示場所の相談で「先輩：会議室がいい。後輩：中庭がいい。私：中庭を使うと決めた」',
    '展示場所の相談で「先輩：会議室がいい。私：玄関を使うと決めた。後輩：中庭がいい」',
)
QUESTION = (
    '出発日の相談で『兄「火曜はどう？」妹「私は水曜がいい」兄「金曜でもいい」』。私は月曜に決めた。',
    '出発日の相談で『妹「火曜はどう？」兄「木曜はどう？」』。私は土曜に決めた。',
)


def _views(notes):
    records = [(s, '') for s in notes]
    saved = _save(records, reading='quoted_speakers')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening)
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert [n['explanation'] for n in premium['nodes']] == list(notes)
    assert [n['explanation'] for n in plus['nodes']] == list(notes)
    assert all(n['title'] == n['explanation'] and not n['context'] for n in free['nodes'])
    assert all(not n['context'] for n in plus['nodes'])
    assert all(n['summary'] == n['context'][1] + '。' for n in premium['nodes'])
    assert all([e['label'] for e in g['edges']] == [SPEAKER_EDGE] for g in (free, plus, premium))
    for tier, expected in [('plus', (plus, brief)), ('premium', (premium, detail))]:
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == expected
    return brief, detail, premium['nodes']


def test_the_same_wording_belongs_to_different_people_in_different_records():
    brief, detail, (a, b) = _views(PLACE)
    assert '母は「私は駅がいい」、父は「私は公園がいい」' in brief
    assert '父は「私は駅がいい」、母は「私は図書館がいい」' in brief
    assert '「私は駅がいい」と話したのは、一つ目の記録では母、二つ目では父です。' in detail
    assert detail.count('私は駅がいい') == 1
    assert '母は「私は駅がいい」' in a['summary'] and '父は「私は駅がいい」' in b['summary']
    assert '自分が図書館を選んだのは、雨を避けたかったからです。' in a['summary']
    assert '自分が駅を選んだのは、移動を減らしたかったからです。' in b['summary']
    assert '移動' not in str(a) and '雨を' not in str(b)


def test_adjacent_speaker_quotes_do_not_become_the_writers_choice():
    brief, detail, (a, b) = _views(LUNCH)
    assert '時間を節約したかったので、自分は弁当を選びました。' in brief
    assert '自分が定食を選んだのは、体を温めたかったからです。' in detail
    assert a['title'] == '姉・兄との会話／自分は弁当を選んだ'
    assert b['title'] == '兄・姉との会話／自分は定食を選んだ'
    assert '兄は「私は弁当がいい」' in b['summary']
    assert all('自分は寿司' not in text and '自分はカレー' not in text for text in (brief, detail))


def test_own_label_in_the_middle_does_not_claim_the_final_line_or_borrow_its_reason():
    brief, detail, nodes = _views(ROOM)
    assert '先輩は「会議室がいい」、自分は「玄関を使うと決めた」、後輩は「中庭がいい」' in brief
    assert detail.count('決めた理由は書かれていません') == 1
    assert all('決めた理由は書かれていません' in n['summary'] for n in nodes)
    assert '自分は玄関を使うと決めた' in nodes[1]['title']


def test_the_writer_and_one_other_speaker_inside_a_single_quote():
    pair = ('会場の相談で「姉：私はホールがいい。私：雨を避けたかったので、体育館を選んだ」',
            '会場の相談で「私：私は公園を選んだ。姉：私はホールがいい」')
    brief, detail, (a, b) = _views(pair)
    assert '自分は「雨を避けたかったので、体育館を選んだ」' in brief
    assert '自分は「私は公園を選んだ」、姉は「私はホールがいい」' in detail
    assert '雨を' in a['summary'] and '雨を' not in b['summary']
    assert '理由は書かれていません' in b['summary']


def test_preserve_the_question_mark_and_a_speaker_who_returns_in_the_same_quote():
    brief, detail, (a, b) = _views(QUESTION)
    for text in (brief, detail, a['summary']):
        assert '兄は「火曜はどう？」、妹は「私は水曜がいい」、兄は「金曜でもいい」' in text
    assert '自分は月曜に決めた' in a['title'] and '自分は土曜に決めた' in b['title']


def test_the_explained_answer_keeps_its_own_evidence_in_place_of_the_repeated_prompt_source():
    answer = ROOM[0].replace('私：', '私：広さを確保したかったので、')
    another = ROOM[1].replace('私：', '私：雨を避けたかったので、')
    records = [(s, '') for s in (ROOM[0], another, answer)]
    saved = _save(records, reading='quoted_speakers')
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert [n['explanation'] for n in graph['nodes']] == [another, answer]
    assert '広さを確保したかったので、中庭を使うと決めた' in detail
    assert '雨を避けたかったので、玄関を使うと決めた' in detail
    assert '理由は書かれていません' not in detail


@pytest.mark.parametrize('pair,before,after', [
    (PLACE, '父：', ''), (PLACE, '父：', '母：'), (PLACE, '母：', '誰か：'),
    (PLACE, '父：私は公園がいい', '父：私は公園がいい。私：公園を選んだ'),
    (PLACE, 'と二人が話した。', 'と私が言った。'),
    (PLACE, '私は図書館を選んだ', '父は図書館を選んだ'),
    (PLACE, '私は図書館を選んだ', '図書館を選んだ'),
    (PLACE, '私は図書館を選んだ', '私は図書館を選びたい'),
    (PLACE, '私は図書館を選んだ', '私は図書館を選んだと思った'),
    (PLACE, '雨を避けたかった', '母が雨を避けたかった'),
    (PLACE, '図書館を選んだ。', '図書館を選んだ。訂正。駅を選んだ。'),
    (PLACE, '集合場所', '展示場所'), (PLACE, '母：私は駅がいい。', '母：私は駅がいい。弟もそう言った。'),
    (LUNCH, '兄「', '兄『'), (LUNCH, '姉「私は寿司がいい」', '「私は寿司がいい」'),
    (LUNCH, '」兄「', '兄「'), (LUNCH, '姉「私は寿司がいい」', '姉「母が『寿司』と言った」'),
    (ROOM, '決めた」', '決めた」と友人が言った。'),
    (ROOM, '私：', '兄：'), (ROOM, '私：', ''), (ROOM, '後輩：', '私：'),
    (ROOM, '中庭を使うと決めた', '中庭を使うと決めた？'),
    (ROOM, '私：中庭を使うと決めた', '私：父が中庭を使うと決めた'),
])
def test_do_not_reassign_an_ambiguous_or_incomplete_exchange(pair, before, after):
    records = [(pair[0].replace(before, after), ''), (pair[1], '')]
    entries = _recorded_pairs(records, 'quoted_speakers')
    assert all(e['connection'][1] != SPEAKER_EDGE for e in entries)


def test_review_can_request_a_verdict_but_cannot_clear_an_unresolved_full_quote():
    prepared = _prepare([(s, '') for s in PLACE])
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[dict(
        source_mode='RECORDED', unknowns=[dict(source_field=f['field'], source_quote=f['text'])],
        evidence=[dict(field=f['field'], quote=f['text'])])]) for f in material['fields']]

    def eligible(readings):
        entries = ordinary_structure_candidates(prepared, material, readings, **core._ordinary_reading_options('quoted_speakers'))
        return any(e['connection'] and e['connection'][1] == SPEAKER_EDGE for e in entries)

    assert eligible(preview(material['fields'], nodes))
    assert not eligible(nodes)
    nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    assert not eligible(preview(material['fields'], nodes))
    nodes[0]['perspective'] = 'SELF'
    nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    assert not eligible(preview(material['fields'], nodes))
    nodes[0]['units'][0]['source_mode'] = 'RECORDED'
    nodes[0]['units'][0]['evidence'][0]['quote'] = '私は駅がいい'
    assert not eligible(preview(material['fields'], nodes))
