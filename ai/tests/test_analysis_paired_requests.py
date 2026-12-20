"""Keep each response attached to its own task, including a later change."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.paired_requests import (
    REQUESTS_EDGE, comparison, paired_choice, read_request_pair,
)
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


_EVENT = '上司から受付と会場の片付けを頼まれた。'
_START = _EVENT + '私はどちらも引き受けた。'
_LEFT = _START + '翌日、先約と重なったので、会場の片付けだけ断った。'
_RIGHT = _START + '翌日、授業と重なったので、受付だけ断った。'
_TALK = '同僚から資料作りと発表を頼まれた。私は資料作りを引き受けた。'
_DECLINE = _TALK + '発表は準備する時間がなかったので断った。'
_ACCEPT = _TALK + '発表は一度やってみたかったので引き受けた。'


def test_later_change_survives_the_three_phases_and_paid_projection():
    records = ((_LEFT, ''), (_RIGHT, ''))
    assert not _recorded_pairs(records, 'deferred_replies')
    saved = _save(records, reading='paired_requests')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening) and detail.startswith(opening)
    assert '先約' not in opening and '授業' not in opening
    assert '先約と重なったので会場の片付けを断りました。' in brief
    assert '授業と重なったので受付を断りました。' in brief
    assert '会場の片付けを断ったのは、先約と重なったからです。' in detail
    assert '受付を断ったのは、授業と重なったからです。' in detail
    assert all('翌日' in text for text in (brief, detail))
    assert not any(n['context'] for n in plus['nodes'] + free['nodes'])
    for graph in plus, premium:
        assert graph['edges'][0]['label'] == REQUESTS_EDGE
        assert [n['explanation'] for n in graph['nodes']] == [_LEFT, _RIGHT]
        assert [n['title'] for n in graph['nodes']] == [
            '受付は引き受けた／翌日、会場の片付けは先約と重なったので断った',
            '会場の片付けは引き受けた／翌日、受付は授業と重なったので断った']
    assert all(n['context'][0] == REQUESTS_EDGE for n in premium['nodes'])
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    saved['nodes'][0]['explanation'] = _RIGHT
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_an_answer_can_explain_one_of_two_decisions_without_rewriting_the_other():
    incomplete = _TALK + '発表は断った。'
    pair, = _recorded_pairs([(s, '') for s in (incomplete, _ACCEPT, _DECLINE)], 'paired_requests')
    assert {s[2] for s in pair['scenes']} == {_ACCEPT, _DECLINE}
    assert {s[0][0]['field'] for s in pair['scenes']} == {2, 3}
    graph, detail = map_projection_for_plan(_save(
        [(_TALK, s[len(_TALK):]) for s in (_DECLINE, _ACCEPT)], reading='paired_requests'), 'premium')
    assert '資料作りはどちらのときも引き受けました。' in detail
    assert '発表を断ったのは、準備する時間がなかったからです。' in detail
    assert '発表を引き受けたのは、一度やってみたかったからです。' in detail
    assert [n['explanation'] for n in graph['nodes']] == [_DECLINE, _ACCEPT]
    assert '資料作りは準備' not in detail and '資料作りは一度' not in detail


def test_plan_exposes_all_three_sentences_only_for_complete_entries():
    def plan(s):
        prepared = _prepare([(s, ''), (_LEFT, '')])
        return core.semantic_node_local_v4_wire_messages(prepared, 'PLAN')[0]['content']
    assert '先の返事だけを繰り返さず' not in plan(_RIGHT + 'これは架空の話です。')
    instruction, nodes = plan(_RIGHT).split('nodesは次の通りです。')
    assert '先の返事だけを繰り返さず' in instruction
    for i, node in enumerate(json.loads(nodes), 1):
        unit, = node['units']
        assert len({e['quote'] for e in unit['evidence']}) == 3
        assert {e['field'] for e in unit['evidence']} == {i}


def test_correcting_an_entry_does_not_invent_an_actual_later_reversal():
    a = _START + '訂正、会場の片付けだけ断った。'
    b = _START + '訂正、受付だけ断った。'
    branch = comparison([a, b])
    assert '訂正後' in branch['description'] and '翌日' not in branch['description']
    assert '変えた' not in branch['detail']
    assert comparison([a, a]) is None
    assert comparison([a, b.replace('上司', '同僚')]) is None
    assert comparison([a, b.replace('受付', '会計')]) is None


@pytest.mark.parametrize('text', [
    _RIGHT + '実際には違った。', _RIGHT.replace('受付だけ', '片方だけ'),
    _LEFT.replace('会場の片付けだけ', '別の仕事だけ'), _START + '翌日、断った。',
    _RIGHT.replace('私は', '同僚は'), _RIGHT.replace('私は', ''), _RIGHT.replace('翌日、', '翌日、僕は'),
    _RIGHT.replace('受付だけ', '受付だけは姉が'), _RIGHT.replace('断った', '断りたい'),
    _RIGHT.replace('授業と重なったので、', '母が困っていたので、'),
    _EVENT + '私は受付を断った。受付を引き受けた。', _RIGHT.replace('受付と', '会場の片付けと'),
    _LEFT.replace('受付と会場の片付け', '受付と案内と会場の片付け'),
    _RIGHT.replace('断った。', '引き受けた。'), _DECLINE.replace('発表は', '発表は先生が'),
    _LEFT.replace('。翌日、', '。誰かが言った。翌日、'), _RIGHT.replace('翌日', '明日'),
    _RIGHT.replace('断った。', '断ったと聞いた。'), _LEFT.replace('受付と', '前者と'),
])
def test_two_complete_unambiguous_personal_decisions_are_required(text):
    assert read_request_pair(text) is None


def test_duplicate_early_evidence_does_not_stand_for_the_last_change():
    field = dict(field=1, text=_LEFT, source_role='ORIGINAL_INPUT')
    fields = {'memo': (field, _LEFT)}
    start = ('RECORDED', _START)
    assert not paired_choice(1, fields, {1: [start, start]})
    assert not paired_choice(1, fields, {1: [start, ('PERSON_WISH', _LEFT[len(_START):])]})
    assert paired_choice(1, fields, {1: [('RECORDED', _LEFT)]})
    field['fragment_is_complete_field'] = False
    assert not paired_choice(1, fields, {1: [('RECORDED', _LEFT)]})


def test_additive_particle_must_refer_to_the_same_answer_before_a_correction():
    account = read_request_pair(_TALK + '発表も引き受けた。訂正、発表は断った。')
    assert [(d.task, d.answer) for d in account.decisions] == [('資料作り', '引き受けた'), ('発表', '断った')]
    assert account.when == '訂正'
    assert read_request_pair(_TALK + '発表も断った。') is None
    assert read_request_pair(_TALK.replace('作りを', '作りも') + '発表も引き受けた。') is None
