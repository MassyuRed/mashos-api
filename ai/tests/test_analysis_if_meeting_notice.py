"""A wish to meet again and a promise to meet on a given day are different."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_routes import if_route, OWNER, commitment, request, packet, response, source
from test_analysis_if_reflection_context import RELEVANT_ID, semantic, sample, candidate, map_response


INTENT = '仕事で友人との約束に行けなくなったので、別の日に会いたいと伝えたい。'
LIMIT = '次の予定が分かるまでは、会う日を約束したくない。'
SHIFT = '来月のシフトが出るまで日程を確定しません。'
ANCHOR = '会えないと分かった時点で友人に知らせたい'
ANSWER = '代わりの日を探しているうちに連絡が遅れた。' + ANCHOR + '。'


@pytest.mark.parametrize('limit, action', [
    (LIMIT, '次の予定が分かる前に、会う日を約束します。'),
    (LIMIT, '今すぐに会う日を決めます。'),
    (LIMIT, '来週の土曜日に会うと約束します。'),
    (LIMIT, '次の予定を確認せずに、日程を決めます。'),
    (LIMIT, '友人の希望日を聞いて、会う日を決めます。'),
    (LIMIT, '友人の予定を確認してから、会う日を決めます。'),
    (LIMIT, '会う約束をしてから、自分の予定を確認します。'),
    ('自分の都合を確認する前には、日程を決めません。', '日程を先に確定します。'),
    (SHIFT, '予定を確認したら日程を確定します。'),
    (SHIFT, '来月のシフトが出なくても日程を確定します。'),
])
def test_a_promise_before_own_availability_is_known_is_not_an_option(limit, action):
    result = evaluate(INTENT, limit, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert result.clarification_request['prompt_private'].endswith('何を先に伝えたいですか？')


@pytest.mark.parametrize('limit, action', [
    (LIMIT, '次の予定を確認したら会う日を約束します。'),
    (LIMIT, '次の予定が分かったら、次に会う日を決めます。'),
    (LIMIT, '候補日を挙げて友人の都合を聞きます。'),
    (LIMIT, '会う日を決めずに、友人の予定を尋ねます。'),
    (LIMIT, '次の予定が分かるまで日程を決めません。'),
    (LIMIT, '予定が分かったら、改めて連絡すると約束します。'),
    (LIMIT, '来週の日曜日に連絡する約束をします。'),
    (LIMIT, '来週の土曜日に会うと約束するのはやめます。'),
    (LIMIT, '会う日を先に決めるのは避けます。'),
    (LIMIT, '自分の予定が確定し次第、会う日を決めます。'),
    ('以前は予定が分かるまで日程を決めたくなかった。', '日程を先に決めます。'),
    (SHIFT, '来月のシフトが出たら日程を確定します。'),
])
def test_contact_candidates_negations_and_later_promises_remain_available(limit, action):
    result = evaluate(INTENT, limit, action)
    assert result.status is EngineStatus.GENERATED, result.reason_codes


def notification_request(answered):
    snapshot = sample()
    snapshot['tier'] = 'premium'
    snapshot['members'].append(dict(original=dict(id=RELEVANT_ID, created_at='2026-10-10T15:00:00+00:00',
        memo=ANSWER, memo_action='', category=[], emotions=[], emotion_details=[]), thread=None, events=[],
        deep_insight=dict(user_id=OWNER, lane='records', theme=None, question_text='次はいつ連絡したいですか？',
                          issued_on='2026-10-11')))
    prepared = semantic.prepare_semantic_map(OWNER, snapshot)
    proposal = candidate()
    proposal['nodes'][0].update(title=ANCHOR, summary=ANCHOR + '。', explanation=ANSWER,
                                evidence=[dict(field=4, quote=ANSWER)])
    base, _ = semantic.build_semantic_map(prepared, map_response(prepared, proposal))
    return replace(request(count=3), base_observed_map_ref=base.reference,
        base_route_ref=if_route.observed_route_reference(base.reference, 'n1'),
        base_projection_json=json.dumps(base.safe_projection(authenticated_owner_scope=OWNER), ensure_ascii=False),
        base_private_evidence_json=json.dumps(base.private_evidence(), ensure_ascii=False),
        branch_intent=source('intent', INTENT), constraints=(source('constraint', LIMIT),),
        reflection_answers_json=json.dumps({RELEVANT_ID: ANSWER}, ensure_ascii=False) if answered else '')


NOTICES = (
    ('先に知らせる自分', '会えなくなったことを先に友人に伝えます。', '今分かっていること'),
    ('次に連絡する自分', '自分の予定が分かったら改めて連絡すると伝えます。', '次にいつ連絡'),
    ('都合を聞く自分', '友人に都合のいい日を聞きます。', '相手の希望'),
)


@pytest.mark.parametrize('answered', [True, False])
def test_meeting_wish_stays_in_all_three_graphs_after_saving(answered):
    prepared = if_route.prepare_if_model_request(notification_request(answered))
    prompt = json.loads(prepared.messages()[1]['content'])
    assert prompt.get('reflection_answers', []) == ([dict(anchors=['n1'], text=ANSWER)] if answered else [])
    data = packet(prepared)
    for row, (label, action, _) in zip(data['scenarios'], reversed(NOTICES), strict=True):
        row['label'] = label
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = '連絡できるかは分かりません。'
        row['frictions'] = ['予定の確認']
        row['unmodelled_factors'] = ['連絡を取れる時間']
        row['edges'][0]['condition_refs'] = []
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert ANSWER not in stored['content_text'] and ANSWER not in str(rows)
    for row, (_, _, topic) in zip(rows, reversed(NOTICES), strict=True):
        anchor, option, unknown = [n['visible_label'] for n in row['nodes']]
        assert anchor == ANCHOR
        assert topic in option and '友人' in option and '会いたい' in option
        assert option.endswith('？') and option.count('？') == 1
        assert option in stored['content_text'] and unknown in stored['content_text']
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [LIMIT]
        assert row['edges'][1]['visible_condition_labels'] == []
        assert row['frictions'] and row['unmodelled_factors']
    ref = rows[1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-15T15:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('previous', [True, False])
def test_a_repeated_script_is_not_three_choices_even_on_an_old_reservation(previous):
    current = if_route.prepare_if_model_request(notification_request(True))
    messages = current.messages()
    assert messages[0]['content'].endswith(if_route._IF_MEETING_NOTICE)
    prepared = current
    if previous:
        messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_MEETING_NOTICE)
        key = commitment([if_route.if_request_binding(current.request), json.loads(current.base_seed_json), messages])[7:]
        prepared = replace(current, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    data = packet(prepared)
    for row, title in zip(data['scenarios'], ('誠実さを優先する自分', '柔軟性を重視する自分', '優先順位を明確にする自分'), strict=True):
        row['label'] = title
        row['nodes'][1]['text'] = '「急用で今日行けなくなりました。次の予定が確定したら必ず連絡します」と伝える。'
        row['nodes'][2]['text'] = LIMIT
        row['edges'][1]['condition_refs'] = row['edges'][0]['condition_refs'].copy()
    receipt = response(prepared, data)
    replay = if_route.prepare_if_model_request(prepared.request, response=receipt)
    assert replay.messages() == messages
    result = if_route.admit_if_model_response(replay, receipt)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('extra', [
    dict(requested_candidate_count=1), dict(requested_candidate_count=2),
    dict(scenario_choices=(source('choice', '詳しい事情は伝えずに連絡します。'),)),
    dict(branch_intent=source('intent', '仕事で友人との約束に行けなくなったので、今は連絡したくない。')),
    dict(constraints=(source('constraint', LIMIT), source('other', '希望日は聞きたくない。'))),
])
def test_three_steps_do_not_override_a_personal_option_or_extra_constraint(extra):
    prepared = if_route.prepare_if_model_request(replace(notification_request(True), **extra))
    assert if_route._IF_MEETING_NOTICE not in prepared.messages()[0]['content']


DETAILS = (
    ('即座に状況を共有する自分', '友人にすぐに連絡する手間', '友人が今すぐ返信できる状態かどうか', '探す前に'),
    ('自分の予定確定後に連絡する自分', '予定が確定するまでの待ち時間', '自分のスケジュール調整の完了状況', '改めて候補日'),
    ('相手の都合を優先して聞く自分', '相手の都合を伺うための対話の手間', '友人の空き時間の把握状況', 'いつなら会えそうか'),
)


@pytest.mark.parametrize('change', [None, 'same_effort', 'mismatch', 'unrelated_person', 'other_goal'])
def test_identical_wishes_need_independent_support_for_each_action(change):
    prepared = if_route.prepare_if_model_request(replace(notification_request(True), constraints_confirmed=True))
    data = packet(prepared)
    for row, (title, effort, factor, _) in zip(data['scenarios'], reversed(DETAILS), strict=True):
        row['label'] = title
        row['nodes'][1].update(text=INTENT, source_refs=[])
        row['nodes'][2]['text'] = '次の予定を確認できるかは分かりません。'
        row['frictions'] = [effort]
        row['unmodelled_factors'] = [factor]
    first, second, last = data['scenarios']
    if change == 'same_effort':
        first['frictions'] = second['frictions'] = last['frictions']
    elif change == 'mismatch':
        first['frictions'], second['frictions'] = second['frictions'], first['frictions']
    elif change == 'unrelated_person':
        last['frictions'] = ['同僚にすぐに連絡する手間']
    elif change == 'other_goal':
        second['nodes'][1]['text'] = INTENT.replace('友人', '同僚')
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    if change:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        return
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, (_, _, _, concept) in zip(rows, reversed(DETAILS), strict=True):
        step = row['nodes'][1]['visible_label']
        assert concept in step and '会いたい' in step and step.count('？') == 1
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [LIMIT]
        assert row['edges'][1]['visible_condition_labels'] == []
    follow_up = rows[1]['nodes'][1]['visible_label']
    assert follow_up.index('すぐに友人に') < follow_up.index('予定が分かったら') < follow_up.index('候補日')
    assert all(word not in stored['content_text'] for word in ['今日', '急用', '必ず', '返信できる状態'])
