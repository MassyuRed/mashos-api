"""A bare first-person reply refers to the immediately preceding single task."""

import pytest

from test_analysis_if_routes import EngineStatus, if_route, response
from test_analysis_if_two_requests import (
    options,
    test_only_the_named_job_in_each_choice_question_and_reread as _verify_routes,
)


_PREPARE = '私は上司から司会を頼まれた。引き受けた。私は先輩から受付を頼まれた。断った。司会の準備をどう進めるか考えたい。'
_HOLD = ('同僚から案内役を頼まれた。私は保留した。私は先輩から会計を頼まれた。引き受けた。'
         '案内役を引き受けるか決める前に何を確かめたいか考えたい。')
_DECLINE = ('私は先輩から司会を頼まれた。断ると決めた。私は上司から会計を頼まれた。引き受けました。'
            'まだ司会の返事はしていない。司会をどう断るか考えたい。')


@pytest.mark.parametrize('intent,stage,target', [
    (_PREPARE, 'prepare', '司会'), (_HOLD, 'decide', '案内役'), (_DECLINE, 'decline', '司会'),
    (_PREPARE.replace('私は先輩', '先輩').replace('断った。', '私は断った。'), 'prepare', '司会'),
])
def test_check_the_three_routes_and_reread_for_each_stage(intent, stage, target):
    _verify_routes(intent, stage, target, True)


@pytest.mark.parametrize('bad', [
    '受付の準備をします。', '司会の進め方を先輩に確かめます。', '司会と受付を準備します。',
])
def test_do_not_mistake_a_different_role_or_person_for_the_target(bad):
    prep, data = options(_PREPARE, 'prepare')
    data['scenarios'][0]['nodes'][1]['text'] = bad
    out = if_route.admit_if_model_response(prep, response(prep, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '司会' in out.clarification_request['prompt_private']


@pytest.mark.parametrize('change', [
    ('私は上司', '上司'), ('司会を頼まれた', '司会と発表を頼まれた'),
    ('引き受けた', '姉が引き受けた'), ('引き受けた', '引き受けたい'),
    ('引き受けた', '引き受けたと聞いた'), ('引き受けた', '保留した'),
    ('引き受けた', '休憩に入った。引き受けた'), ('司会の準備', '受付の準備'),
])
def test_never_bind_another_person_or_a_non_decision(change):
    assert if_route.work_reply_stage(_PREPARE.replace(*change)) is None


def _with_effort_in_the_last_node():
    prepared, data = options(_PREPARE, 'prepare')
    for row, (name, action, note, effort, factor) in zip(data['scenarios'], [
        ('範囲を確かめる自分', '司会の担当する範囲を上司に確かめる準備をする',
         'どこまでが担当かは分かりません。', '担当の範囲を尋ねること', '担当する範囲'),
        ('予定を両立させる自分', '司会の準備に必要な作業ごとの時間を上司に確認する準備をする',
         '準備にかかる時間は分かりません。', '作業ごとの時間を見積もること', '準備に必要な時間'),
        ('事前に試してみる自分', '司会の当日の流れを想像して一度練習する準備をする',
         '通して練習できる時間があるかは分かりません。', '一度練習する時間', '練習に使える時間'),
    ], strict=True):
        row.update(label=name, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = action
        row['nodes'][2].update(text=note + effort, unknown_reasons=[factor])
    return prepared, data


def test_time_check_keeps_the_requester_and_rehearsal_keeps_the_number_of_times():
    from test_analysis_if_routes import OWNER, source

    prep, data = _with_effort_in_the_last_node()
    data['scenarios'].reverse()
    raw = response(prep, data)
    out = if_route.admit_if_model_response(prep, raw)
    assert out.status is EngineStatus.GENERATED
    original = out.artifact.to_storage()
    assert original['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(original, authenticated_owner_scope=OWNER).to_storage() == original
    prompts = set()
    for row in original['safe_projection']['scenarios']:
        choice = row['nodes'][1]['visible_label']
        assert '司会' in choice and '受付' not in choice and '準備をする' not in choice
        assert choice in original['content_text'] and choice.count('？') == 1
        assert row['nodes'][2]['visible_label'].endswith('分かりません。')
        if '作業ごと' in choice:
            assert '時間を見積もって上司に確かめます。' in choice and '自分の予定' in choice
        elif '練習' in choice:
            assert '練習を一度' in choice
        else:
            assert 'どこまで担当するのかを上司に確かめます。' in choice
        prompts.add(choice.partition('。')[2])
        ref = row['scenario_ref']
        selection = if_route.save_route_intent(
            out.artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
            selection_source=source('selected', ref), saved_at='2026-12-29T10:00:00+00:00',
        ).to_storage()
        assert if_route.from_storage(selection, authenticated_owner_scope=OWNER).to_storage() == selection
    assert len(prompts) == 3


@pytest.mark.parametrize('change', ['requester', 'task', 'effort'])
def test_do_not_infer_the_estimate_or_change_its_recipient(change):
    prep, data = _with_effort_in_the_last_node()
    row = data['scenarios'][1]
    if change == 'effort':
        row['frictions'] = ['質問を考える時間']
    else:
        old, new = ('司会', '受付') if change == 'task' else ('上司', '先輩')
        row['nodes'][1]['text'] = row['nodes'][1]['text'].replace(old, new)
    out = if_route.admit_if_model_response(prep, response(prep, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
