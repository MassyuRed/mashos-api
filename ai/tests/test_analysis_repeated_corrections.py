"""Repeated corrections are not evidence of repeated real changes of mind."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.repeated_corrections import (
    CORRECTION_EDGE, comparison, corrected_choice,
)
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


_WRITTEN = ('私は人形劇の会場を講堂に決めた。訂正、会議室に決めた。再訂正、どちらも書き間違いだった。'
            '車椅子で入りやすいので、最初から多目的室に決めていた。')
_CHANGED = ('私は人形劇の会場を講堂に決めた。席が足りなかったので、体育館に決め直した。'
            '声が届きにくかったので、音楽室に決め直した。')
_NOTES = ((_WRITTEN, ''), (_CHANGED, ''))
_MODE = 'repeated_corrections'


def test_comparison_preserves_corrected_entries_and_each_change_with_its_reason_after_replay():
    assert not any(e['connection'][1] == CORRECTION_EDGE for e in _recorded_pairs(_NOTES, 'quoted_speakers'))
    saved = _save(_NOTES, reading=_MODE)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening) and detail.startswith(opening)
    assert '記載を訂正したときと、実際に決め直したとき' in opening
    assert '車椅子' not in opening and '席が足りなかった' not in opening
    assert '「講堂」と「会議室」はいずれも書き間違いでした。' in brief
    assert '車椅子で入りやすいので、最初から多目的室に決めていました。' in brief
    assert ('最初に講堂に決めました。席が足りなかったので、体育館に決め直しました。'
            '声が届きにくかったので、音楽室に決め直しました。') in brief
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == [
        '最初から多目的室に決めていた', '音楽室に決め直した']
    assert [n['explanation'] for n in plus['nodes']] == [_WRITTEN, _CHANGED]
    assert all(not n['context'] for n in free['nodes'] + plus['nodes'])
    assert [n['summary'] for n in premium['nodes']] == [
        '最初から多目的室に決めていたのは、車椅子で入りやすいから。',
        '体育館に決め直したのは、席が足りなかったから。音楽室に決め直したのは、声が届きにくかったから。']
    for node in premium['nodes']:
        for reason in node['context'][1].split('。'):
            assert reason + 'です。' in detail
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == CORRECTION_EDGE
    reread = json.loads(json.dumps(saved))
    assert map_projection_for_plan(reread, 'plus') == (plus, brief)
    assert map_projection_for_plan(reread, 'premium') == (premium, detail)
    reread['nodes'][1]['explanation'] = _CHANGED.replace('音楽室', '中庭')
    assert map_projection_for_plan(reread, 'premium') == map_projection_for_plan(reread, 'plus')


def test_corrected_reason_is_not_promoted_and_a_subsequent_real_decision_is_separate():
    first = ('私は読書会の会場を教室に決めた。訂正、席が足りなかったので、集会室に決めた。'
             '再訂正、駅から近かったので、図書館に決めた。雨が降ったので、公民館に決め直した。')
    second = '私は読書会の会場を教室に決めた。訂正、講堂に決めた。再訂正、図書館に決めた。再々訂正、教室に決めた。'
    result = comparison((first, second))
    assert '席が足りなかった' not in str(result)
    assert result['contexts'][0][1] == '図書館に決めたのは、駅から近かったから。公民館に決め直したのは、雨が降ったから'
    assert '講堂' in result['detail'] and 'さらに「教室」と書き直しました。' in result['detail']
    assert '決め直した' not in result['labels'][1]


@pytest.mark.parametrize('topic,initial,reverse', [
    ('遠足に', '行く', '行かない'),
    ('司会を', '引き受ける', '断る'),
    ('夏祭りに', '参加する', '参加を見送る'),
])
def test_return_to_original_wording_does_not_turn_bare_corrections_into_actual_changes(topic, initial, reverse):
    pair = [f'私は{topic}{a}と決めた。訂正、{b}ことにした。再訂正、{a}と決めた。'
            for a, b in ((initial, reverse), (reverse, initial))]
    result = comparison(pair)
    assert result['labels'] == [f'訂正後は{initial}と記した', f'訂正後は{reverse}と記した']
    assert '決め直した' not in str(result) and '書き間違い' not in str(result)


def _selected(text, citations, *, answer=False, complete=True, extra=()):
    field = dict(field=1, text=text, fragment_is_complete_field=complete,
                 source_role='USER_DEEP_INSIGHT_ANSWER' if answer else 'ORIGINAL_INPUT')
    readings = [('RECORDED', quote) for quote in citations] + list(extra)
    return corrected_choice(1, {'memo': (field, text)}, {1: readings})


def test_answer_can_use_every_selectable_sentence_when_the_menu_hides_a_repeated_decision_and_marker():
    text = ('私は母に朗読会について相談した。私は参加すると決めた。その後、私は母に朗読会についてもう一度相談した。'
            '訂正。私は参加を見送ることにした。再訂正。仲間と参加したかったので、私は参加すると決めた。')
    citations = core._semantic_qualification_spans(text)
    assert '訂正。' not in citations and '私は参加すると決めた。' not in citations
    assert _selected(text, citations, answer=True).roots == (dict(field=1, quote=text),)
    for i in range(len(citations)):
        assert not _selected(text, citations[:i] + citations[i + 1:], answer=True)
    assert not _selected(text, citations, answer=True, complete=False)
    assert not _selected(text, citations, answer=True, extra=[(None, text)])
    assert not _selected(text.replace('その後、私は母', 'その後、私は父'), [text], answer=True)


def test_a_missing_original_boundary_never_supplies_an_uncited_intermediate_step_or_an_answer():
    written = core._semantic_qualification_spans(_WRITTEN)
    changed = core._semantic_qualification_spans(_CHANGED)
    selected = [written[0], written[1] + written[2], '車椅子で入りやすいので']
    assert _selected(_WRITTEN, selected) and _selected(_CHANGED, changed[1:])
    assert not _selected(_WRITTEN, selected, answer=True)
    assert not _selected(_CHANGED, changed[1:], answer=True)
    assert not _selected(_WRITTEN, selected[:-1])
    assert not _selected(_WRITTEN, [written[0], written[2], written[3]])
    assert not _selected(_CHANGED, [changed[0], changed[2]])
    assert not _selected(_CHANGED, changed[:-1])
    assert not _selected(_CHANGED, changed, extra=[('PERSON_WISH', _CHANGED)])


@pytest.mark.parametrize('index,before,after', [
    (0, '会議室に決めた', '母が会議室に決めた'),
    (0, '会議室に決めた', '「会議室に決めた」と聞いた'),
    (0, 'どちらも', '片方だけ'),
    (0, '最初から', ''),
    (0, '多目的室', '講堂'),
    (0, '決めていた。', '決めていた。訂正。'),
    (0, '決めていた。', '決めていた。再訂正、まだ決めていない。'),
    (0, '人形劇', '影絵'),
    (0, '会議室に決めた。再訂正', '会議室に決めた。別の話だ。再訂正'),
    (0, '訂正、会議室', '再訂正、会議室'),
    (1, '体育館に決め直した。', '体育館に決め直したい。'),
    (1, '音楽室に決め直した。', '音楽室に決め直したと父が言った。'),
    (1, '音楽室に決め直した。', '音楽室に決め直さなかった。'),
    (1, '声が届きにくかったので、', 'たぶん声が届きにくかったので、'),
    (1, '音楽室に決め直した。', '遠足に行くと決め直した。'),
])
def test_no_cross_subject_inference_and_no_unfinished_or_disputed_corrections(index, before, after):
    pair = [_WRITTEN, _CHANGED]
    pair[index] = pair[index].replace(before, after)
    assert not comparison(pair)


def test_twice_citing_one_multi_decision_phrase_cannot_supply_a_second_source_or_an_unchecked_axis():
    from dataclasses import replace

    from test_analysis_named_contacts import _prepare
    from test_analysis_occurrence_v17_record_owners import packet
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    prepared = replace(_prepare(_NOTES), recover_witnessed_structures=True)
    first = core._semantic_qualification_spans(_WRITTEN)
    second = core._semantic_qualification_spans(_CHANGED)
    raw = packet(prepared, [[[(1, text) for text in first]], [[(2, ''.join(second[1:]))]]])
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
    messages = core.semantic_node_local_v4_wire_messages(prepared, 'NODES', plan=plan)
    _, _, node_reply = bind_reply(messages)
    nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, node_reply)
    messages = core.semantic_node_local_v4_wire_messages(prepared, 'RELATIONS', plan=plan, nodes=nodes)
    _, _, relations = bind_reply(messages)
    axis = dict(anchors=['n1.u1.e1', 'n2.u1.e1', 'n2.u1.e1'], scope='across_records',
                decision_factor='理由', criterion='会場を選んだ理由', case_reading='確認できない提案', heading='提案')
    relations.update(primary_structures=[axis], edges=[])
    retained = []
    core.semantic_node_local_v4_relations(prepared, plan, nodes, relations,
                                         ordinary_reading=_MODE, retained_axes=retained)
    assert len(retained) == 1 and '確認できない提案' not in str(retained)
    assert retained[0][1]['witnessed_ordinary_structure']['connection'][1] == CORRECTION_EDGE
    for invalid in (dict(axis, anchors=['n1.u1.e1', 'n1.u1.e1']),
                    dict(axis, anchors=['n2.u1.e1', 'n2.u1.e1', 'n3.u1.e1']),
                    dict(axis, heading='文' * 61)):
        with pytest.raises(core.AnalysisSemanticMapError):
            core.semantic_node_local_v4_relations(prepared, plan, nodes,
                dict(relations, primary_structures=[invalid]), ordinary_reading=_MODE)
