"""A later job, another requester and other responsibilities are separate choices."""
import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source
from test_analysis_if_two_requests import options


THREE = ('上司から交流会の受付、司会、会計を頼まれました。私は受付を断りました。会計は保留しました。'
         '司会を引き受けました。司会の準備をどう進めるか考えたいです。')
CHANGED = ('同僚から講演会の記録係と会計を頼まれた。翌日、記録係の依頼が案内役に変わった。'
           '私は会計を引き受けた。案内役の返事は保留した。案内役の返事をする前に何を確認するか考えたい。')
SHARED = ('同僚から司会を頼まれた。先輩からも司会を頼まれた。同僚からの依頼は引き受けた。'
          '先輩からの依頼は断ると決めた。先輩から頼まれた司会をどう断るか考えたい。')


def proposed(intent, stage):
    prepared, data = options(intent, stage)
    if stage == 'decline':
        data['scenarios'][2]['nodes'][1]['text'] = '今日中に先輩に司会を断り、準備で手伝えることがあるか尋ねます。'
    return prepared, data


@pytest.mark.parametrize('intent,stage,target,exclude', [
    (THREE, 'prepare', '司会', ('会計', '受付')),
    (THREE.replace('受付、司会、会計', '会計と受付と司会'), 'prepare', '司会', ('会計', '受付')),
    (THREE.replace('司会を引き受けました', '司会は断りました。訂正、司会を引き受けました'),
     'prepare', '司会', ('会計', '受付')),
    (CHANGED, 'decide', '案内役', ('記録係', '会計')),
    (CHANGED.replace('翌日、', '記録係は引き受けた。翌日、').replace('変わった', '変更になった'),
     'decide', '案内役', ('記録係', '会計')),
    (SHARED, 'decline', '先輩', ('同僚',)),
    (SHARED.replace('同僚からの依頼', '同僚からの司会').replace('先輩からの依頼', '先輩からの司会'),
     'decline', '先輩', ('同僚',)),
])
def test_one_job_in_all_three_graphs_and_saved_directions(intent, stage, target, exclude):
    prepared, data = proposed(intent, stage)
    assert if_route.work_reply_stage(intent) == stage
    data['scenarios'].reverse()
    receipt = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert stored['session_sources'][0]['text'] == intent
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    questions = set()
    for row in stored['safe_projection']['scenarios']:
        text = row['nodes'][1]['visible_label']
        assert target in text and text in stored['content_text']
        assert not any(other in text for other in exclude)
        assert text.endswith('？') and text.count('？') == 1
        questions.add(text.split('。', 1)[1])
        assert row['edges'][0]['visible_condition_labels'] == [s.text for s in prepared.request.constraints]
        assert row['edges'][1]['visible_condition_labels'] == []
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('chosen', ref),
            saved_at='2026-12-21T00:10:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(questions) == 3


@pytest.mark.parametrize('intent,stage,right,wrong', [
    (THREE, 'prepare', '司会', '受付'),
    (THREE, 'prepare', '司会', '会計'),
    (CHANGED, 'decide', '案内役', '記録係'),
    (CHANGED, 'decide', '案内役', '会計'),
    (SHARED, 'decline', '先輩', '同僚'),
    (SHARED, 'decline', '先輩に', ''),
])
def test_model_cannot_switch_to_another_role_or_requester(intent, stage, right, wrong):
    prepared, data = proposed(intent, stage)
    action = data['scenarios'][0]['nodes'][1]
    assert right in action['text']
    action['text'] = action['text'].replace(right, wrong)
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
    assert result.clarification_request['skip_allowed'] and result.clarification_request['max_answer_count'] == 1


@pytest.mark.parametrize('intent,question', [
    (SHARED.replace('先輩から頼まれた司会', '司会'), '誰から'),
    (SHARED.replace('先輩からの依頼', '司会'), '誰'),
    (CHANGED.replace('案内役の返事は保留した。', ''), '案内役'),
    (CHANGED.replace('案内役の返事をする前', '記録係の返事をする前'), '依頼の内容'),
])
def test_clarify_only_the_open_question_before_generation(intent, question):
    result = if_route.prepare_if_model_request(scenario(intent, (), constraints_confirmed=True))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
    assert question in result.clarification_request['prompt_private']
    assert result.clarification_request['skip_allowed'] and result.clarification_request['max_answer_count'] == 1


@pytest.mark.parametrize('intent,person,role,stage', [
    (SHARED.replace('先輩', '石井さん').replace('同僚', '青木さん').replace('をどう断るか', 'の断り方を'),
     '石井さん', '司会', 'decline'),
    (THREE.replace('の準備をどう進めるか', 'の準備を何から始めるか'), '上司', '司会', 'prepare'),
    (CHANGED.replace('の返事をする前に', 'を引き受けるかどうか決める前に、'), '同僚', '案内役', 'decide'),
    ('上司から受付を頼まれた。受付は断った。部長から会計を頼まれた。会計は保留した。'
     '先輩から資料作りを頼まれた。資料作りは引き受けた。資料作りをどう進めるか考えたい。',
     '先輩', '資料作り', 'prepare'),
])
def test_replies_belong_to_the_named_requester_even_when_interleaved(intent, person, role, stage):
    focus = if_route.paired_job(intent)
    assert (focus.person, focus.role, focus.stage) == (person, role, stage)


@pytest.mark.parametrize('intent,stage', [(THREE, 'prepare'), (CHANGED, 'decide'), (SHARED, 'decline')])
def test_model_repetition_removed_without_rewriting_the_receipt_or_the_earlier_display(intent, stage):
    prepared, data = proposed(intent, stage)
    first, second, third = data['scenarios']
    if stage == 'prepare':
        first['nodes'][1]['text'] = '司会の担当する範囲を上司に確認する準備をする。'
        second['nodes'][1]['text'] = '司会の準備に必要な作業ごとの時間を確認する。'
        second['frictions'] = ['作業ごとの時間を見積もること']
        third['nodes'][1]['text'] = '司会の当日の流れを想像して、一度練習する時間を作る。'
        words = ('上司に確認します。', '時間を見積もります。', '練習する時間を取ります。')
        repeated = '確認する準備をする'
    elif stage == 'decide':
        repeated = '案内役の返事をする前に、'
        first['nodes'][1]['text'] = '同僚に案内役に必要な準備を尋ね、明日までに自分から返事をします。'
        first['nodes'][2]['unknown_reasons'] = ['確認したいことをまとめる時間']
        first['frictions'] = ['事前に必要な作業']
        first['unmodelled_factors'] = ['案内役の具体的な業務範囲が不明']
        for row in data['scenarios']:
            row['nodes'][1]['text'] = repeated + row['nodes'][1]['text']
        words = ('準備が必要かを同僚に尋ね', '確認したいことをまとめる時間', '案内役としてどこまで担当するか')
    else:
        repeated = '司会など本人が頼まれた役目は引き受けられないことだけを簡潔に伝えます。'
        third['nodes'][1]['text'] = '先輩に司会を断ったうえで、準備で手伝えることがあるか尋ねます。'
        for row in data['scenarios']:
            row['nodes'][1]['text'] = repeated + row['nodes'][1]['text']
        words = ('お礼', '今日中に', '先輩に司会を引き受けられないと伝え、準備で手伝えること')
    receipt = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw and repeated in receipt.raw
    assert repeated not in stored['content_text']
    assert all(word in stored['content_text'] for word in words)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    selected = stored['safe_projection']['scenarios'][1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=selected, selection_source=source('chosen', selected),
        saved_at='2026-12-21T00:10:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    old = if_route._multiple_limits_view(data, if_route._REPLY_READINGS[stage], intent=intent)
    assert repeated in old['scenarios'][0]['nodes'][1]['text']


def test_an_echo_of_the_job_in_the_instructions_is_not_evidence_about_the_action():
    prepared, data = proposed(SHARED, 'decline')
    data['scenarios'][0]['nodes'][1]['text'] = (
        '司会など本人が頼まれた役目は引き受けられないことだけを簡潔に伝えます。先輩に会計を引き受けられないと伝えます。')
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
