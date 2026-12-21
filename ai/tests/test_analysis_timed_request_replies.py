"""Keep the reason for each decision even when it follows the reply."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    TIME_REPLY_EDGE, accepted_choice, comparison, single_acceptance,
)
from test_analysis_consultation_turns import _save

CLEANING = '私は仕事が早く終わったので、町内会の清掃の手伝いを引き受けた。'
SHOP = '僕が父の店の手伝いを断ったのは、授業が長引いたからだ。'
MOVE = '私は姉の引っ越しの手伝いを引き受けた。予定が空いたからだ。'
YES = '私は時間があったので、図書館の受付を引き受けた。'
NO = '私が図書館の受付を断ったのは、会議が長引いたからだ。'
TWO = '私は図書館の受付を断りました。時間が取れなかったからです。'


@pytest.mark.parametrize('note,task,reason,plain,polite', [
    (CLEANING, '町内会の清掃の手伝い', '仕事が早く終わった', '引き受けた', '引き受けました'),
    (SHOP, '父の店の手伝い', '授業が長引いた', '断った', '断りました'),
    (MOVE, '姉の引っ越しの手伝い', '予定が空いた', '引き受けた', '引き受けました'),
    (YES, '図書館の受付', '時間があった', '引き受けた', '引き受けました'),
    (NO, '図書館の受付', '会議が長引いた', '断った', '断りました'),
    (TWO, '図書館の受付', '時間が取れなかった', '断った', '断りました'),
    ('僕が送迎を断った理由は先約があったからです。', '送迎', '先約があった', '断った', '断りました'),
    ('時間に余裕がなかったので、私は同僚の資料作成を断った。', '同僚の資料作成', '時間に余裕がなかった', '断った', '断りました'),
])
def test_only_the_written_time_reason_and_reply_are_projected(note, task, reason, plain, polite):
    saved = _save(((note, ''),), reading='acceptance_reasons')
    before = deepcopy(saved)
    assert saved['nodes'][0]['explanation'] == note
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        section, = graph['overview']['primary_structures']
        node, = graph['nodes']
        assert section['scope'] == 'in_this_record' and not graph['edges']
        assert section['node_refs'] == [node['node_ref']]
        assert node['title'] == f'{reason}ので、{task}を{plain}'
        assert reason in node['explanation'] and task in node['explanation']
        assert 'いつも' not in body and '手伝った' not in body
        if tier == 'premium':
            assert body.endswith(f'{task}を{plain}のは、{reason}からです。')
            assert node['context'] == ['理由と返事', node['title']]
        else:
            assert body.endswith(f'{task}を{polite}。理由として「{reason}」と書いています。')
            assert node['context'] == []
    assert before == saved


@pytest.mark.parametrize('notes,refusal', [
    ((YES, NO), '会議が長引いた'),
    ((TWO, YES), '時間が取れなかった'),
])
def test_compare_opposite_replies_without_moving_a_reason_to_the_other_record(notes, refusal):
    saved = _save(tuple((note, '') for note in notes), reading='acceptance_reasons')
    restored = json.loads(json.dumps(saved, ensure_ascii=False))
    plus, brief = map_projection_for_plan(restored, 'plus')
    premium, detail = map_projection_for_plan(restored, 'premium')
    assert '時間があったので引き受け' in brief and refusal + 'ので断りました。' in brief
    assert '図書館の受付を引き受けたのは、時間があったからです。' in detail
    assert refusal + 'ので断りました。' in detail
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == TIME_REPLY_EDGE
    for graph in (plus, premium):
        section, = graph['overview']['primary_structures']
        assert section['scope'] == 'across_records' and len(section['node_refs']) == 2
        for node, note in zip(graph['nodes'], notes, strict=True):
            assert node['explanation'] == note
            reason, reply = ('時間があった', '引き受けた') if note == YES else (refusal, '断った')
            assert node['title'] == f'{reason}ので、図書館の受付を{reply}'
            if graph is premium:
                assert node['context'] == ['理由と返事', node['title']]
                assert node['summary'] == f'図書館の受付を{reply}のは、{reason}からです。'
    assert map_projection_for_plan(restored, 'plus') == (plus, brief) and restored == saved
    restored['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(restored, 'plus') == map_projection_for_plan(restored, 'premium')


@pytest.mark.parametrize('note', [
    CLEANING.replace('私は', ''), CLEANING.replace('私は', '兄が'),
    CLEANING.replace('、', '、後輩は'), CLEANING.replace('、', '、私は'),
    CLEANING.replace('終わったので', '終わったとき'), CLEANING.replace('終わったので', '終わったら'),
    CLEANING.replace('引き受けた。', '引き受けたい。'), CLEANING.replace('引き受けた。', '引き受けなかった。'),
    SHOP.replace('僕が', '母が'), SHOP.replace('授業が', '母の授業が'),
    SHOP.replace('断った', '断ろうとした'), SHOP.replace('からだ。', 'らしいからだ。'),
    SHOP + '訂正、実は引き受けた。', '「' + SHOP + '」と弟が言った。',
    MOVE.replace('からだ。', '。'), MOVE.replace('。予定', '。妹も来た。予定'),
    MOVE.replace('。予定', '。別の予定'), YES.replace('図書館の受付を', ''),
])
def test_do_not_invent_an_owner_reason_or_reply_from_incomplete_or_qualified_language(note):
    assert not single_acceptance(note)


@pytest.mark.parametrize('other', [NO.replace('図書館', '博物館'), NO.replace('私が', '先輩が'),
                                   NO.replace('会議が長引いた', '時間があった'), YES, SHOP])
def test_comparison_requires_two_confirmed_distinct_decisions_for_the_same_task(other):
    assert not comparison((YES, other))


def test_reordered_citations_need_both_recorded_sentences_from_the_same_original():
    field = dict(field=8, text=MOVE, source_role='ORIGINAL_INPUT')
    action, _, reason = MOVE.partition('。')
    first, second = ('RECORDED', action + '。'), ('RECORDED', reason)

    def choose(*quotes):
        return accepted_choice(1, {'memo': (field, MOVE)}, {8: quotes, 9: [('RECORDED', YES)]})

    assert choose(second, first).roots == (dict(field=8, quote=MOVE),)
    assert choose(('RECORDED', MOVE))
    assert not choose(first)
    assert not choose(second)
    assert not choose(first, first)
    assert not choose(first, second, second)
    assert not choose(first, ('RECORDED', reason[:-1]))
    assert not choose(first, ('PERSON_WISH', reason))
    assert not choose(('PERSON_JUDGMENT', first[1]), second)
    field['fragment_is_complete_field'] = False
    assert not choose(first, second)
    field.update(fragment_is_complete_field=True, source_role='USER_DEEP_INSIGHT_ANSWER')
    assert not choose(first, second)
