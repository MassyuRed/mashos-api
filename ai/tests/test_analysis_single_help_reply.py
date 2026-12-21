"""An explicit time condition belongs to a single recorded reply about helping."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    accepted_choice, comparison, single_acceptance, verified_acceptance,
)
from test_analysis_consultation_turns import _save


SCHOOL = '仕事が早く終わったので、私は娘の算数の宿題の手伝いを引き受けた。'
GARDEN = '予定が重なっていたので、僕は父の庭仕事の手伝いを断りました。'


@pytest.mark.parametrize('note, task, why, reply, polite', [
    (SCHOOL, '娘の算数の宿題の手伝い', '仕事が早く終わった', '引き受けた', '引き受けました'),
    (GARDEN, '父の庭仕事の手伝い', '予定が重なっていた', '断った', '断りました'),
    ('会議が長引いたから、わたしは妹の引っ越しの手伝いを断った。',
     '妹の引っ越しの手伝い', '会議が長引いた', '断った', '断りました'),
    ('時間に余裕があったので、僕は子どもの理科の実験の手伝いを引き受けました。',
     '子どもの理科の実験の手伝い', '時間に余裕があった', '引き受けた', '引き受けました'),
])
def test_one_confirmed_reply_links_time_and_task_without_inferring_that_help_was_given(note, task, why, reply, polite):
    saved = _save(((note, ''),), reading='acceptance_reasons')
    saved = json.loads(json.dumps(saved, ensure_ascii=False))
    before = deepcopy(saved)
    assert saved['nodes'][0]['explanation'] == note
    for plan in ('plus', 'premium', 'free', 'plus'):
        graph, body = map_projection_for_plan(saved, plan)
        section, = graph['overview']['primary_structures']
        assert section['scope'] == 'in_this_record'
        assert not graph['edges']
        assert section['title'] == f'手伝いを{reply}理由'
        assert body.count(task) == 1
        assert '手伝った' not in body and '手伝いました' not in body
        assert '訂正' not in body and '共通' not in body
        if plan == 'free':
            assert not graph['nodes'] and not section['node_refs']
            assert body.endswith(f'{task}を{polite}。')
            continue
        node, = graph['nodes']
        assert node['evidence_badge_count'] == 1
        assert section['node_refs'] == [node['node_ref']]
        assert node['title'] == f'{why}ので、{task}を{reply}'
        assert why in node['explanation'] and task in node['explanation']
        if plan == 'premium':
            assert body.endswith(f'{task}を{reply}のは、{why}からです。')
            assert node['context'] == ['理由と返事', node['title']]
        else:
            assert not node['context']
            assert body.endswith(f'{task}を{polite}。理由として「{why}」と書いています。')
    assert saved == before


@pytest.mark.parametrize('note', [
    SCHOOL.replace('私は', ''), SCHOOL.replace('私は', '兄は'), SCHOOL.replace('私は', '家族が'),
    SCHOOL.replace('仕事が', '父の仕事が'), SCHOOL.replace('終わったので', '終わったら'),
    SCHOOL.replace('終わったので、', '終わった。'), SCHOOL.replace('終わったので', '終わったらしいので'),
    SCHOOL.replace('引き受けた', '引き受けたかった'), SCHOOL.replace('引き受けた', '引き受けなかった'),
    SCHOOL.replace('引き受けた', '引き受ける予定だった'), SCHOOL.replace('引き受けた', '引き受けたと聞いた'),
    SCHOOL.replace('手伝い', '代筆'), SCHOOL + '訂正、実際には断った。', SCHOOL + SCHOOL,
    GARDEN.replace('断りました', '断りたかった'), GARDEN.replace('断りました', '断っていません'),
    GARDEN.replace('予定が重なっていた', '手伝うのが面倒だった'),
])
def test_only_an_explicit_owner_causal_link_and_completed_help_reply_form_one_scene(note):
    assert not single_acceptance(note)


def test_confirmed_full_memo_is_the_only_evidence_for_this_scene():
    field = dict(field=13, source_role='ORIGINAL_INPUT', text=SCHOOL)
    def chosen(*quotes):
        return accepted_choice(1, {'memo': (field, SCHOOL)}, {13: quotes})
    complete = ('RECORDED', SCHOOL)
    choice = chosen(complete)
    assert choice and choice.roots == (dict(field=13, quote=SCHOOL),)
    assert not chosen(complete, complete)
    assert not chosen(('RECORDED', SCHOOL.split('、')[0]))
    assert not chosen(('RECORDED', SCHOOL.split('、')[1]))
    assert not chosen(('RECORDED', SCHOOL.replace('娘', '息子')))
    assert not chosen(('RECORDED', SCHOOL + '追記。'))
    assert not chosen((None, SCHOOL))
    assert not chosen(('PERSON_WISH', SCHOOL))
    assert not chosen(('PERSON_JUDGMENT', SCHOOL))
    field['fragment_is_complete_field'] = False
    assert not chosen(complete)
    field['fragment_is_complete_field'] = True
    field['source_role'] = 'USER_DEEP_INSIGHT_ANSWER'
    assert not chosen(complete)
    field['source_role'] = 'SUPPLEMENTAL_ANSWER'
    assert not chosen(complete)


def test_single_scene_does_not_create_a_pair_or_restore_a_mismatched_saved_node():
    assert not comparison((SCHOOL, SCHOOL.replace('仕事が早く終わった', '時間があった')))
    saved = _save(((SCHOOL, ''),), reading='acceptance_reasons')
    node, = saved['nodes']
    axis, = saved['overview']['primary_structures']
    assert verified_acceptance(axis, node)
    assert not verified_acceptance(axis, dict(node, explanation=SCHOOL.replace('娘', '息子')))
    assert not verified_acceptance(axis, dict(node, perspective='OTHER'))
    assert not verified_acceptance(axis, dict(node, evidence_badge_count=0))
    assert not verified_acceptance(axis, dict(node, unknowns=['未確認']))
    assert not verified_acceptance(dict(axis, description=axis['description'] + '追加'), node)
