"""The reason for waiting is not necessarily the reason for the later answer."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.deferred_replies import (
    DEFERRED_EDGE, comparison, deferred_choice,
)
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


_REQUEST = '同僚から図書室の当番を頼まれた。'
_YES = _REQUEST + '家族に相談したかったので、私は返事を保留した。翌日、予定が空いたので、私は引き受けた。'
_NO = _REQUEST + '勤務表を確認したかったので、私は返事を保留した。翌日、先約と重なっていたので、私は断った。'
_NOTES = ((_YES, ''), (_NO, ''))


def test_when_and_why_the_two_replies_differ_survives_storage_and_rereading():
    assert not _recorded_pairs(_NOTES, 'acceptance_reasons')
    saved = _save(_NOTES, reading='deferred_replies')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '図書室の当番' in opening and '家族' not in opening and '勤務表' not in opening
    assert brief.startswith(opening) and detail.startswith(opening) and brief != detail
    assert '家族に相談したかったので、返事を保留しました。翌日、予定が空いたので、引き受けました。' in brief
    assert '勤務表を確認したかったので、返事を保留しました。翌日、先約と重なっていたので、断りました。' in brief
    assert '保留したのは、家族に相談したかったからです。翌日に引き受けたのは、予定が空いたからです。' in detail
    assert '保留したのは、勤務表を確認したかったからです。翌日に断ったのは、先約と重なっていたからです。' in detail
    assert '相談しました' not in detail and '勤務表を確認しました' not in detail
    assert [n['title'] for n in free['nodes']] == ['返事を保留し、翌日に引き受けた', '返事を保留し、翌日に断った']
    for graph in (plus, premium):
        assert [n['title'] for n in graph['nodes']] == [
            '家族に相談したかったので保留／翌日、予定が空いたので引き受けた',
            '勤務表を確認したかったので保留／翌日、先約と重なっていたので断った']
        edge, = graph['edges']
        assert edge['label'] == DEFERRED_EDGE and edge['explanation'] in brief
        assert [n['node_ref'] for n in graph['nodes']] == [edge['from_ref'], edge['to_ref']]
        assert [n['explanation'] for n in graph['nodes']] == [_YES, _NO]
    assert not any(n['context'] for n in free['nodes'] + plus['nodes'])
    for node in premium['nodes']:
        assert node['context'] == [DEFERRED_EDGE, node['summary']]
        assert node['summary'] in brief
    reread = json.loads(json.dumps(saved))
    assert map_projection_for_plan(reread, 'plus') == (plus, brief)
    assert map_projection_for_plan(reread, 'premium') == (premium, detail)
    reread['nodes'][0]['explanation'] = _YES.replace('家族', '友人')
    assert map_projection_for_plan(reread, 'premium') == map_projection_for_plan(reread, 'plus')


def test_one_shared_reason_for_waiting_does_not_explain_either_final_reply():
    first = '先生から合唱祭の受付を頼まれた。予定を確認したかったので、返事を保留した。'
    pair = ((first + '翌日、時間が取れたので、', '引き受けた。'),
            (first, '翌日、仕事が入ったので、断った。'))
    graph, detail = map_projection_for_plan(_save(pair, reading='deferred_replies'), 'premium')
    assert detail.count('予定を確認したかった') == 1
    assert '一方では、時間が取れたので翌日に引き受けました。' in detail
    assert 'もう一方では、仕事が入ったので翌日に断りました。' in detail
    assert [n['explanation'] for n in graph['nodes']] == [a + b for a, b in pair]


def test_clauses_can_give_the_reason_after_the_answer_or_leave_it_open():
    held = _REQUEST + '返事を保留したのは、夫に相談したかったからだ。次の日、引き受けたのは時間が空いたからだ。'
    other = _REQUEST + 'シフトを確かめたくて、返事を保留したが、翌日は断った。'
    result = comparison([held, other])
    assert result['flow_summaries'] == [
        '夫に相談したかったので、返事を保留しました。翌日、時間が空いたので、引き受けました。',
        'シフトを確かめたかったので、返事を保留しました。翌日、断りました。']
    assert '断ったのは' not in result['detail']


@pytest.mark.parametrize('comma', ['', '、'])
def test_forecast_never_becomes_the_juniors_actual_reaction(comma):
    reason = f'自分が先に引き受けると{comma}後輩が断りづらくなるかもしれないと思った'
    result = comparison([_YES.replace('家族に相談したかった', reason).replace('私は返事', '私は一旦返事'), _NO])
    assert reason in result['detail'] and reason in result['flow_summaries'][0]
    assert '後輩が断りづらくなった' not in str(result)


@pytest.mark.parametrize('before,after', [
    ('返事を保留した', '返事を保留しようと考えた'),
    ('私は返事を', '私は同僚が返事を'), ('私は引き受けた', '私は後輩が引き受けた'),
    ('私は引き受けた', '私は引き受けたかった'), ('私は引き受けた', '私は別の当番を引き受けた'),
    ('予定が空いた', '予定が空くかもしれないと思った'), ('予定が空いたので、', '予定が空いた。'),
    ('家族に相談したかったので、', '家族に相談したかった。'), ('引き受けた。', '引き受けた。訂正、断った。'),
    ('図書室', '音楽室'), ('翌日、', '後日、'), ('引き受けた', '断った'),
])
def test_no_assumed_causality_actor_following_day_or_shared_request(before, after):
    assert not comparison([_YES.replace(before, after), _NO])


@pytest.mark.parametrize('role', ['ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER'])
def test_each_sentence_has_to_be_supported_by_that_record(role):
    field = dict(field=1, text=_YES, source_role=role)
    sentences = _YES.rstrip('。').split('。')

    def selected(*items):
        return deferred_choice(1, {'memo': (field, _YES)}, {1: items})

    quotes = [('RECORDED', part) for part in sentences]
    assert selected(*quotes)
    assert selected(('RECORDED', sentences[0]), ('RECORDED', '。'.join(sentences[1:])))
    for i in range(3):
        assert not selected(*quotes[:i], *quotes[i+1:], quotes[(i+1) % 3])
    for other in ('PERSON_WISH', 'DECIDED_PLAN', None):
        assert not selected(*quotes, (other, sentences[2]))
    field['fragment_is_complete_field'] = False
    assert not selected(*quotes)


def test_whole_answer_with_explicit_reason_takes_precedence_over_an_unexplained_refusal():
    first = _NO.replace('先約と重なっていたので、', '')
    pair = ((first, ''), (_YES, ''), (_NO, ''))
    saved = _save(pair, reading='deferred_replies')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert '先約と重なっていた' in body
        assert [n['explanation'] for n in graph['nodes']] == [_YES, _NO]


def test_first_person_after_the_reason_is_independent_of_the_final_reply_subject():
    result = comparison([_YES.replace('私は引き受けた', '引き受けた'), _NO])
    assert result['flow_summaries'][0] == '家族に相談したかったので、返事を保留しました。翌日、予定が空いたので、引き受けました。'
