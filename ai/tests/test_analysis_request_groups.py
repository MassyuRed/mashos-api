"""Compare named tasks or requesters, without using a neighbouring reply as evidence."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.paired_requests import (
    REQUESTS_EDGE, comparison, paired_choice, read_request_group, read_request_pair, read_requesters,
)
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


_TASKS = '同僚から資料作りと発表と受付を頼まれた。'
_START = _TASKS + '私は資料作りを引き受けた。'
_NO = _START + '発表は時間がなかったので断った。受付は引き受けた。'
_YES = _START + '発表は一度やってみたかったので引き受けた。受付は引き受けた。'
_FIRST = '先輩から会場の設営を頼まれた。私は時間があったので引き受けた。'
_NEXT = '同僚からも会場の設営を頼まれた。先約があったので断った。'
_REVERSED = '先輩から会場の設営を頼まれた。私は授業と重なったので断った。同僚からも会場の設営を頼まれた。予定が空いたので引き受けた。'


@pytest.mark.parametrize('tasks', [_TASKS, _TASKS.replace('と', '、'), _TASKS.replace('と', '、', 1)])
def test_three_decisions_are_matched_by_name_and_only_the_changed_one_gets_the_reason(tasks):
    records = [(tasks, _NO[len(_TASKS):]), (tasks, '私は受付を引き受けた。資料作りも引き受けた。発表は一度やってみたかったので引き受けた。')]
    saved = _save(records, reading='paired_requests')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '資料作りと受付はどちらのときも引き受けました。' in opening
    assert '時間がなかった' not in opening and '一度やってみたかった' not in opening
    assert not any(n['context'] for n in free['nodes'] + plus['nodes'])
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == REQUESTS_EDGE
    assert '発表を断ったのは、時間がなかったからです。' in detail
    assert '発表を引き受けたのは、一度やってみたかったからです。' in detail
    for graph in (plus, premium):
        assert [n['title'] for n in graph['nodes']] == ['発表を断った', '発表を引き受けた']
        assert [n['explanation'] for n in graph['nodes']] == [s + t for s, t in records]
        for node, why in zip(graph['nodes'], ('時間がなかった', '一度やってみたかった')):
            assert why in node['summary'] and why in brief and why in graph['edges'][0]['explanation']
            assert '受付は' + why not in node['summary']
            if graph is premium:
                assert node['context'] == ['選んだ理由', why]
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    saved['nodes'][0]['explanation'] = _YES
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_same_work_for_two_requesters_keeps_four_distinct_reasons():
    records = [(_FIRST, _NEXT), (_REVERSED, '')]
    saved = _save(records, reading='paired_requests')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '会場の設営' in brief and '先輩からの依頼は時間があったので引き受けました。' in brief
    assert '同僚からの依頼は先約があったので断りました。' in brief
    assert '先輩からの依頼は、時間があったので引き受けたときと、授業と重なったので断ったとき' in detail
    assert '同僚からの依頼は、先約があったので断ったときと、予定が空いたので引き受けたとき' in detail
    for graph in (plus, premium):
        assert [n['explanation'] for n in graph['nodes']] == [_FIRST + _NEXT, _REVERSED]
        assert [n['title'] for n in graph['nodes']] == [
            '先輩の依頼を引き受け、同僚の依頼を断った', '同僚の依頼を引き受け、先輩の依頼を断った']
        assert '先約' in graph['nodes'][0]['summary'] and '授業' not in graph['nodes'][0]['summary']
        assert '授業' in graph['nodes'][1]['summary'] and '先約' not in graph['nodes'][1]['summary']
    assert all(n['context'][0] == REQUESTS_EDGE for n in premium['nodes'])


@pytest.mark.parametrize('records,guidance', [
    ([(_NO, ''), (_YES, '')], '三つの用件'),
    ([(_FIRST, _NEXT), (_REVERSED, '')], '同じ作業を別々の人'),
])
def test_plan_links_each_of_the_four_sentences_to_its_field(records, guidance):
    messages = core.semantic_node_local_v4_wire_messages(_prepare(records), 'PLAN')
    instruction, nodes = messages[0]['content'].split('nodesは次の通りです。')
    assert guidance in instruction
    for node, fields in zip(json.loads(nodes), records, strict=True):
        unit, = node['units']
        assert [e['quote'] for e in unit['evidence']] == ''.join(fields).rstrip('。').split('。')


def test_a_reversal_and_a_correction_have_different_timelines():
    start = _TASKS + '私は三つとも引き受けた。'
    first = start + '翌日、先約があったので、発表だけ断った。'
    second = start + '訂正、受付だけ断った。'
    pair, = _recorded_pairs([(first, ''), (second, '')], 'paired_requests')
    assert '発表はいったん引き受けました。翌日、先約があったので断りました。' in pair['visible']['description']
    assert '訂正後の記録では、受付は断りました。' in pair['visible']['description']
    assert '翌日、受付' not in pair['visible']['description']
    assert read_request_pair(first) is None
    assert not comparison([first, first.replace('先約があったので、', '')])
    assert not comparison([first, second.replace('同僚', '姉')])
    assert not comparison([_FIRST + _NEXT, _REVERSED.replace('設営', '片付け')])


@pytest.mark.parametrize('bad', [
    _NO.replace('私は', '後輩は'), _NO.replace('断った', '断りたかった'),
    _NO.replace('時間がなかった', '父が忙しかった'), _NO + '仮の話だ。',
    _NO.replace('受付は引き受けた。', ''), _NO.replace('受付は', '発表は'),
    _NO.replace('受付は', '会場は'), _NO.replace('発表は', '発表も'),
    _TASKS + '私は両方とも引き受けた。翌日、発表だけ断った。',
    _TASKS + '私は三つとも引き受けた。翌日、一つだけ断った。',
])
def test_missing_conflicting_or_borrowed_decisions_do_not_complete_a_set(bad):
    assert read_request_group(bad) is None
    assert not comparison([bad, _YES])


@pytest.mark.parametrize('bad', [
    _FIRST + _NEXT.replace('同僚', '先輩'), _FIRST + _NEXT.replace('設営', '受付'),
    _FIRST + _NEXT.replace('断った', '断ったと聞いた'), _FIRST + _NEXT + 'これは仮の話だ。',
    _FIRST.replace('私は', '') + _NEXT, _FIRST + _NEXT.replace('先約', '姉は先約'),
    _FIRST + _NEXT.replace('断った', '片付けを断った'),
    _FIRST + _NEXT.replace('先約が', '僕は先約が'),
])
def test_requester_is_explicit_in_each_request_and_the_actor_cannot_change(bad):
    assert not read_requesters(bad)
    assert not comparison([bad, _REVERSED])


@pytest.mark.parametrize('account', [_NO, _FIRST + _NEXT])
def test_all_clauses_need_complete_firsthand_evidence(account):
    field = dict(field=1, text=account, source_role='ORIGINAL_INPUT')
    fields = {'memo': (field, account)}
    quotes = [('RECORDED', s) for s in account.rstrip('。').split('。')]
    assert paired_choice(1, fields, {1: quotes})
    assert not paired_choice(1, fields, {1: quotes[:-1]})
    assert not paired_choice(1, fields, {1: quotes[:-1] + [('PERSON_WISH', quotes[-1][1])]})
    field['fragment_is_complete_field'] = False
    assert not paired_choice(1, fields, {1: quotes})


def test_joint_reply_can_supply_an_outcome_but_not_a_missing_motive_or_a_question():
    joint = _TASKS + '私は三つとも引き受けた。'
    assert read_request_group(joint) is None
    graph, text = map_projection_for_plan(_save([(_NO, ''), (joint, '')], reading='paired_requests'), 'premium')
    assert '発表を引き受けた理由は、この記録には書かれていません。' in text
    assert '発表を断ったのは、時間がなかったからです。' in text
    assert '時間' not in graph['nodes'][1]['summary']
    assert not comparison([_NO, joint.replace('三つとも', '両方とも')])
