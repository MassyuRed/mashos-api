"""Keep a quoted first person with the labelled speaker, including a change of speaker."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, preview, speaker_choice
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


TRAVEL = (
    '移動手段の相談。伯母「私はバスがいい」。叔父「私は船がいい」。伯母「私はバスがいい」。時間を節約したかったので、私は電車を選んだ。',
    '移動手段の相談で「叔父：私は船がいい。伯母：私はバスがいい。叔父：私は船がいい」。景色を楽しみたかったので、私は船を選んだ。',
)
GIFT = (
    '記念品の相談で「先輩：私は花束がいい。私は時計がいい。後輩：私は写真がいい」。予算を守りたかったので、私は手紙を選んだ。',
    '記念品の相談で、後輩「私は時計がいい」「私は手紙がいい」先輩「私は花束がいい」。気持ちを伝えたかったので、私は写真を選んだ。',
)
UNNAMED = ('会場の相談で「私は屋上がいい」「私は庭がいい」。私は和室に決めた。',
           '会場の相談で「私は庭がいい」「私は屋上がいい」。私は広場に決めた。')
COMBINED = ('待ち合わせ場所の相談で「姉：駅がいい。駅がいい。兄：公園がいい。私：書店を選んだ」',
            '待ち合わせ場所の相談で「姉：駅がいい。兄：駅がいい。私：公園を選んだ」')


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
    (PLACE, '父：', '母：'), (PLACE, '母：', '誰か：'),
    (PLACE, '父：私は公園がいい', '父：私は公園がいい。私：公園を選んだ'),
    (PLACE, 'と二人が話した。', 'と私が言った。'),
    (PLACE, '私は図書館を選んだ', '父は図書館を選んだ'),
    (PLACE, '私は図書館を選んだ', '図書館を選んだ'),
    (PLACE, '私は図書館を選んだ', '私は図書館を選びたい'),
    (PLACE, '私は図書館を選んだ', '私は図書館を選んだと思った'),
    (PLACE, '雨を避けたかった', '母が雨を避けたかった'),
    (PLACE, '図書館を選んだ。', '図書館を選んだ。訂正。駅を選んだ。'),
    (PLACE, '集合場所', '展示場所'), (PLACE, '母：私は駅がいい。', '母：私は駅がいい。弟もそう言った。'),
    (LUNCH, '兄「', '兄『'),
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


def test_repeated_remarks_are_counted_in_the_original_not_by_number_of_model_citations():
    brief, detail, (a, b) = _views(TRAVEL)
    assert '伯母は「私はバスがいい」、叔父は「私は船がいい」、伯母はもう一度「私はバスがいい」' in brief
    assert '伯母は「私はバスがいい」と二度話しました。その間に叔父が「私は船がいい」と話しました。' in detail
    assert '叔父は「私は船がいい」と二度話しました。その間に伯母が「私はバスがいい」と話しました。' in detail
    assert '自分が電車を選んだのは、時間を節約したかったからです' in a['summary']
    assert '自分が船を選んだのは、景色を楽しみたかったからです' in b['summary']
    assert '叔父は「私は船がいい」と二度' not in a['summary']
    assert '伯母は「私はバスがいい」と二度' not in b['summary']


def test_a_missing_speaker_in_the_middle_is_neither_neighbour_or_the_writer():
    brief, detail, (a, b) = _views(GIFT)
    for body in (brief, detail, a['summary']):
        assert '先輩は「私は花束がいい」と話しました。誰が「私は時計がいい」と話したかは書かれていません。後輩は「私は写真がいい」' in body
    assert '誰が「私は手紙がいい」と話したかは書かれていません。' in b['summary']
    assert '自分は手紙を選んだ' in a['title'] and '自分は写真を選んだ' in b['title']
    assert '気持ち' not in str(a) and '予算' not in str(b)


@pytest.mark.parametrize('pair,omitted,remark,action', [
    (PLACE, '父：', '私は公園がいい', '図書館を選んだ'),
    (LUNCH, '姉', '私は寿司がいい', '弁当を選んだ'),
])
def test_one_missing_attribution_keeps_the_independently_stated_choice(pair, omitted, remark, action):
    brief, detail, (node, _) = _views((pair[0].replace(omitted, ''), pair[1]))
    for text in (brief, detail, node['summary']):
        assert f'誰が「{remark}」と話したかは書かれていません。' in text
    assert omitted.rstrip('：') not in str(node) and action in node['title']


def test_no_named_speakers_in_the_quotes_can_supply_the_writers_reason():
    brief, detail, (a, b) = _views(UNNAMED)
    assert '自分が決めたのは、一方では和室、もう一方では広場でした' in brief
    for body in (brief, detail):
        assert body.count('誰の発言かは書かれていません') == 2
        assert '「私は屋上がいい」、「私は庭がいい」という発言がありました。' in body
        assert '「私は庭がいい」、「私は屋上がいい」という発言がありました。' in body
    assert 'どちらの記録にも、自分が決めた理由は書かれていません' in detail
    assert '自分は和室に決めた' in a['title'] and '自分は広場に決めた' in b['title']


def test_equal_unlabelled_words_cannot_inherit_the_speaker_or_increase_their_count():
    brief, detail, (a, b) = _views(COMBINED)
    assert '二度目の「駅がいい」は、誰の発言か書かれていません。' in a['summary']
    assert '姉は「駅がいい」、兄は「駅がいい」' in b['summary']
    assert all('二度話しました' not in t and 'もう一度' not in t for t in (brief, detail))


def test_duplicate_original_lines_do_not_excuse_any_other_gap_or_an_answer_fragment():
    text = TRAVEL[0]
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=text)
    cited = [('RECORDED', '叔父「私は船がいい」。'), ('RECORDED', '時間を節約したかったので、私は電車を選んだ。')]
    def choice(items):
        return speaker_choice(1, {'memo': (field, text)}, {1: items})
    assert choice(cited) and choice(cited + cited)
    assert not choice(cited[1:]) and not choice(cited[:1])
    assert not choice([cited[0], ('RECORDED', '私は電車を選んだ。')])
    assert not choice([cited[0], ('PERSON_WISH', cited[1][1])])
    assert not choice(cited + [(None, cited[0][1])])
    field.update(source_role='USER_DEEP_INSIGHT_ANSWER', fragment_is_complete_field=False)
    assert not choice(cited)
    field.update(fragment_is_complete_field=True, text=text.replace('伯母', '姉', 1))
    assert not choice(cited)


def test_an_additional_wish_reference_needs_the_exact_recorded_choice_in_the_same_node():
    prepared = _prepare([(s, '') for s in TRAVEL])
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[dict(
        source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=s)
            for s in core._semantic_qualification_spans(f['text'])])]) for f in material['fields']]
    root = nodes[1]['units'][0]['evidence'][-1]
    wish = dict(source_mode='PERSON_WISH', unknowns=[], evidence=[root.copy()])
    nodes[1]['units'].append(wish)

    def eligible():
        entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('quoted_speakers'))
        return any(e['connection'] and e['connection'][1] == SPEAKER_EDGE for e in entries)

    assert eligible()
    wish['unknowns'] = [dict(source_field=2, source_quote=root['quote'])]
    assert not eligible()
    wish['unknowns'] = []
    nodes[1]['units'][0]['evidence'].pop()
    assert not eligible()


def test_three_repetitions_and_a_topic_attached_to_the_first_line():
    pair = (TRAVEL[0].replace('相談。', '相談で、'),
            '移動手段の相談。叔父「船がいい」。叔父「船がいい」。叔父「船がいい」。私は船を選んだ。')
    brief, detail, (a, b) = _views(pair)
    assert '伯母は「私はバスがいい」と二度話しました。' in a['summary']
    for body in (brief, detail, b['summary']):
        assert '叔父は「船がいい」と三度続けて話しました。' in body
        assert body.count('「船がいい」') == 1
    assert '自分が選んだ理由は書かれていません。' in detail


def test_a_shorter_speaker_name_inside_another_name_cannot_supply_the_missing_line():
    text = '果物の相談。祖母「私は梨がいい」。母「私は梨がいい」。私は林檎を選んだ。'
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=text)
    cited = [('RECORDED', '祖母「私は梨がいい」。'), ('RECORDED', '私は林檎を選んだ。')]
    assert not speaker_choice(1, {'memo': (field, text)}, {1: cited})


def test_an_exact_repetition_of_the_writers_own_line_preserves_one_choice():
    pair = ('展示の相談で「私：広間を選んだ。弟：屋外がいい。私：広間を選んだ」',
            '展示の相談で「私：中庭を選んだ。弟：屋外がいい」')
    brief, detail, (a, b) = _views(pair)
    assert '自分はもう一度「広間を選んだ」と話しました。' in brief
    assert a['title'].count('選んだ') == 1 and '二度選んだ' not in detail
    assert '中庭' not in a['summary'] and '広間' not in b['summary']


def test_an_earlier_saved_map_with_unmarked_repeats_keeps_its_exact_premium_explanations():
    pair = ('楽器の相談で「兄：私は笛がいい。姉：私は太鼓がいい。兄：私は笛がいい」。私は鈴を選んだ。',
            '楽器の相談で「姉：私は笛がいい。兄：私は太鼓がいい。姉：私は笛がいい」。私は鍵盤を選んだ。')
    saved = _save([(s, '') for s in pair], reading='quoted_speakers')
    old = json.loads(json.dumps(saved, ensure_ascii=False).replace('もう一度', ''))
    plus, brief = map_projection_for_plan(old, 'plus')
    premium, detail = map_projection_for_plan(old, 'premium')
    assert 'もう一度' not in brief and '二度' not in detail
    assert 'どちらの記録にも、自分が選んだ理由は書かれていません。' in detail
    assert all(n['context'] for n in premium['nodes']) and not any(n['context'] for n in plus['nodes'])
    assert '兄は「私は笛がいい」、姉は「私は太鼓がいい」、兄は「私は笛がいい」' in premium['nodes'][0]['summary']
    # A different attribution is not an old rendering of the same source.
    axis = old['overview']['primary_structures'][0]
    axis['description'] = axis['description'].replace('兄は', '母は', 1)
    old['edges'][0]['explanation'] = axis['description']
    rejected, _ = map_projection_for_plan(old, 'premium')
    assert not any(n['context'] for n in rejected['nodes'])
