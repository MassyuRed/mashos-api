"""A repeated reply does not imply a repeated motive (theory §21.2)."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    ACCEPTANCE_EDGE, accepted_choice, comparison,
)
from test_analysis_consultation_turns import _save


_ROLE = '部下ならすぐ応じるものだと思った'
_INTEREST = '一度やってみたかった仕事だった'
_WORK = tuple(f'上司から棚卸しを頼まれた。{reason}ので、私は引き受けた。' for reason in (_ROLE, _INTEREST))
_TOWN = ('私は町内会の清掃を引き受けた。近所の人と話してみたかったからだ。',
         '私は町内会の清掃を引き受けた。毎朝使う道をきれいにしたかったからだ。')
_DAYS = (f'{_ROLE}ので、月曜は展示の案内を引き受けた。', f'{_INTEREST}ので、金曜は展示の案内を引き受けた。')


@pytest.mark.parametrize('notes,task,reasons', [
    (_WORK, '棚卸し', [_ROLE, _INTEREST]),
    (_TOWN, '町内会の清掃', ['近所の人と話してみたかった', '毎朝使う道をきれいにしたかった']),
    (_DAYS, '展示の案内', [_ROLE, _INTEREST]),
])
def test_both_reasons_stay_with_their_own_record_even_when_the_reply_is_identical(notes, task, reasons):
    saved = _save(tuple((text, '') for text in notes), reading='acceptance_reasons')
    saved = json.loads(json.dumps(saved, ensure_ascii=False))
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert task in opening and brief.startswith(opening) and detail.startswith(opening)
    assert brief != detail and all(reason in detail and reason in brief for reason in reasons)
    assert [n['title'] for n in plus['nodes']] == reasons
    assert [n['title'] for n in premium['nodes']] == reasons
    assert [n['context'] for n in premium['nodes']] == [['引き受けた理由', reason] for reason in reasons]
    assert all(n['summary'].endswith(task + 'を引き受けました。') for n in premium['nodes'])
    assert all(not n['context'] for n in free['nodes'] + plus['nodes'])
    for graph in (plus, premium):
        edge, = graph['edges']
        assert edge['label'] == ACCEPTANCE_EDGE
        assert [n['explanation'] for n in graph['nodes']] == list(notes)
        assert [edge['from_ref'], edge['to_ref']] == [n['node_ref'] for n in graph['nodes']]
    if _ROLE in reasons:
        assert '部下としてどう応じるか' in detail and '仕事そのものへの関心' in detail
    if notes == _DAYS:
        assert f'月曜は「{_ROLE}」' in brief and f'金曜は「{_INTEREST}」' in brief
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('different', [
    '上司から棚卸しを頼まれた。先輩が部下ならすぐ応じるものだと思ったので、私は引き受けた。',
    '上司から棚卸しを頼まれた。部下ならすぐ応じるものだと言われたので、私は引き受けた。',
    '上司から棚卸しを頼まれた。部下ならすぐ応じるものだと思った。私は引き受けた。',
    _WORK[0].replace('私は', '後輩は'), _WORK[0].replace('私は', '私は清掃を'),
    _WORK[0].replace('引き受けた', '引き受けたい'), _WORK[0].replace('引き受けた', '引き受けなかった'),
    _WORK[0].replace('引き受けた', '引き受けたらよかった'), _WORK[0] + '訂正。実際には断った。',
    _WORK[1].replace('一度', '前から'), _WORK[1].replace('ので、', 'から、'),
])
def test_only_explicit_and_distinct_reasons_for_the_same_accepted_task_can_be_compared(different):
    assert not comparison([different, _WORK[1]])


def test_explanation_after_action_and_a_different_topic_are_not_interchangeable():
    first = '僕が合宿の買い出しを引き受けたのは、先輩なら率先して動くべきだと考えたからだ。'
    second = '僕が合宿の買い出しを引き受けたのは、後輩と話してみたかったからだ。'
    assert comparison([first, second])['labels'] == ['先輩なら率先して動くべきだと考えた', '後輩と話してみたかった']
    assert not comparison([first, second.replace('買い出し', '受付')])


def test_kara_in_a_reason_is_not_the_end_of_the_reason():
    first = '班長なら自分から協力するべきだと思ったので、私は地域の受付を引き受けた。'
    second = '以前から一度担当してみたかった係だったから、私は地域の受付を引き受けました。'
    result = comparison([first, second])
    assert result['labels'] == ['班長なら自分から協力するべきだと思った', '以前から一度担当してみたかった係だった']
    assert '地域の受付への関心' in result['detail']
    assert '仕事そのもの' not in result['detail']


@pytest.mark.parametrize('role', ['ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER'])
def test_one_reason_cannot_supply_evidence_for_an_action(role):
    text = _TOWN[0]
    field = dict(field=2, source_role=role, text=text)
    action, why = text.rstrip('。').split('。')
    def select(*sources):
        return accepted_choice(1, {'memo': (field, text)}, {2: sources})
    assert select(('RECORDED', action), ('PERSON_WISH', why))
    assert not select(('RECORDED', action))
    assert not select(('PERSON_WISH', text))
    assert not select(('RECORDED', text), (None, action))
    field['fragment_is_complete_field'] = False
    assert not select(('RECORDED', text))
