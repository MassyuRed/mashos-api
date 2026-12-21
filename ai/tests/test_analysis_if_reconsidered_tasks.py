"""A pause, another person's reply and a change of mind are separate events."""
import asyncio
from copy import deepcopy
import json
from unittest.mock import AsyncMock

import pytest

import analysis_if_route_service as service
import analysis_if_route_store as store
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, packet, response
from test_analysis_if_service import request_body
from test_analysis_if_speaker_changes import compact
from test_analysis_if_two_requests import PLANS
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_reply_changes import _save_deep_answers
from test_deep_insight_three_requests import _BOUNDARY, _QUESTION, _RECORD, _REPLY


PREPARE = ('同僚から発表と受付を頼まれた。私は発表の返事を保留した。受付は引き受けた。'
           '会議が終わった。後輩が「発表を引き受けた」と言いました。'
           'その後、私は発表を断ると決めた。手帳を開いた。考え直して、私は受付を断ると決めた。'
           '翌日、私はもう一度考え直して発表を引き受けた。発表の準備をどう進めるか考えたい。')
DECIDE = ('同僚から発表と受付を頼まれた。私は発表を引き受けた。私は受付を断った。'
          'いったん休憩した。「発表を断った」と言ったのは先輩だった。資料を印刷した。'
          '訂正：「発表を断った」と言ったのは先輩ではなく後輩だった。'
          '考え直して、私は発表を断ると決めた。会議が終わった。最後に、私は発表の返事を保留した。'
          '発表の返事をする前に、何を確かめるか考えたい。')
DECLINE = ('先輩から司会と受付を頼まれた。私は司会を断ると決めた。受付を引き受けた。'
           '予定表を確認した。考え直して、私は司会を引き受けた。'
           '「司会を引き受けた」と同僚が言った。休憩に入った。'
           'もう一度考え直して、私は司会を断ると決めた。まだ司会の返事はしていない。司会をどう断るか考えたい。')
LIMITS = {'prepare': ['今回は準備に使える時間がある。', '木曜日の午後の予定は変えない。'],
          'decide': ['明日までに自分から返事をする。', '今夜の予定は変えない。'],
          'decline': ['今日中に自分から返事をする。', '先約の内容は伝えない。']}
CASES = [(PREPARE, 'prepare'), (DECIDE, 'decide'), (DECLINE, 'decline')]


def proposed(prepared, stage):
    data = packet(prepared)
    for row, (title, step, point) in zip(data['scenarios'], PLANS[stage][1], strict=True):
        row.update(label=title, frictions=['考える時間を取ること'], unmodelled_factors=[point])
        if stage != 'decline':
            step = step.replace('上司', '同僚').replace('司会', '発表').replace('案内役', '発表')
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = point + 'はまだ分かりません。'
    return data


@pytest.mark.parametrize('intent,stage', CASES)
def test_resuming_a_decision_only_updates_the_matching_task(intent, stage):
    assert if_route.work_reply_stage(intent) == stage
    prepared = if_route.prepare_if_model_request(scenario(intent, LIMITS[stage], constraints_confirmed=True))
    assert json.loads(prepared.messages()[1]['content'])['fields'][0]['text'] == intent
    target = '司会' if stage == 'decline' else '発表'
    data = proposed(prepared, stage)
    data['scenarios'].reverse()
    raw = response(prepared, data)
    outcome = if_route.admit_if_model_response(prepared, raw)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == raw.raw and stored['session_sources'][0]['text'] == intent
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert target in step and '受付' not in step and step in stored['content_text']
        assert step.endswith('？') and step.count('？') == 1
        assert [e['visible_condition_labels'] for e in row['edges']] == [LIMITS[stage], []]
    node = data['scenarios'][-1]['nodes'][1]
    node['text'] = node['text'].replace(target, '受付')
    wrong = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert wrong.status is EngineStatus.QUESTION_PENDING and not wrong.artifact
    assert target in wrong.clarification_request['prompt_private']


@pytest.mark.parametrize('intent', [
    DECIDE.replace('最後に、私は', '最後に、'),
    DECLINE.replace('もう一度考え直して、私は', 'もう一度考え直して、'),
    DECIDE.replace('訂正：「発表を断った」と言ったのは', '訂正：直前の発言者は'),
    PREPARE.replace('翌日、私はもう一度考え直して', '翌日、後輩はもう一度考え直して'),
    PREPARE.replace('発表を引き受けた。発表の準備', '発表を引き受けたい。発表の準備'),
])
def test_a_paused_quote_or_another_person_cannot_supply_the_decision(intent):
    assert if_route.work_reply_stage(intent) is None


@pytest.mark.parametrize('reply', [
    '私：もう一度考え直して司会を断ると決めた。',
    '「もう一度考え直して司会を断ると決めた」と私が答えました。',
    '「もう一度考え直して司会を断ると決めた」と言ったのは後輩だった。訂正：発言者は後輩ではなく私だった。',
])
def test_a_named_speaker_is_still_known_after_the_pause(reply):
    intent = DECLINE.replace('もう一度考え直して、私は司会を断ると決めた。', reply)
    assert if_route.work_reply_stage(intent) == 'decline'


@pytest.mark.parametrize('intent,stage', [(PREPARE, 'prepare'), (DECLINE, 'decline')])
@pytest.mark.parametrize('mixed', [False, True])
def test_incomplete_action_only_uses_agreeing_heading_and_effort(intent, stage, mixed):
    prepared = if_route.prepare_if_model_request(scenario(intent, LIMITS[stage], constraints_confirmed=True))
    if stage == 'prepare':
        data = compact(prepared, stage)
        data['scenarios'][0]['nodes'][2]['unknown_reasons'] = ['一度練習する時間']
    else:
        data = packet(prepared)
        rows = [('結論を率直に伝える自分', '短い返事を考えること', '話せる時間'),
                ('感謝も伝える自分', 'お礼と返事を言葉にすること', '話せる時間'),
                ('別の形で協力を申し出る自分', '準備の内容を尋ねること', '準備に必要な作業')]
        for item, (title, effort, factor) in zip(data['scenarios'], rows, strict=True):
            item.update(label=title, frictions=[effort], unmodelled_factors=[factor])
            item['nodes'][1]['text'] = '司会'
            item['nodes'][2]['text'] = 'いつ連絡が取れるかは分かりません。'
    if mixed:
        data['scenarios'][0]['frictions'] = data['scenarios'][1]['frictions']
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    if mixed:
        assert result.status is EngineStatus.QUESTION_PENDING
        return
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    first = stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert ('練習します。' if stage == 'prepare' else '簡潔に伝えます。') in first


@pytest.mark.parametrize('prior,unstated,possible', [
    ('予定が空きました。', '予定が空いているため、', '予定が空いているか確認します。'),
    ('仕事が入りました。', '仕事が入っています。', '仕事が入っているなら、'),
    ('時間がありませんでした。', '今回も時間がありません。', '時間がないか確かめます。'),
    ('時間が足りませんでした。', '時間が足りないので、', '時間が足りなければ、'),
    ('予定が合いませんでした。', '予定が合いませんから、', '予定が合うか確かめます。'),
    ('体力がなかった。', '体力がないため、', '体力がない場合は、'),
    ('時間があった。', '今も時間があります。', '時間があるなら、'),
])
def test_only_explicit_current_limits_can_confirm_a_previous_reason(prior, unstated, possible):
    context = [dict(text=prior)]
    rule, = if_route._unstated_reasons(context, [])
    assert rule.search(unstated)
    assert not rule.search(possible)
    assert not list(if_route._unstated_reasons(context, [unstated]))
    assert list(if_route._unstated_reasons(context, ['同僚は' + unstated]))
    assert list(if_route._unstated_reasons(context, ['今は時間がないか確認する。']))


def test_short_reason_and_current_conditions_replayed_from_separate_sql_records(
        choice_sql_source, sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    reason = '時間がありませんでした。'
    current, _, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_QUESTION,
        theme_name='仕事・学び', scene='collaboration', theme_angle='boundary', theme_body=_BOUNDARY,
        answers_by_lane=[('records', reason), ('theme', '30分までです。')])
    sql_script(choice_sql_source, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    projection = current['meta']
    link, = projection['edges']
    decision = link['to_ref']
    assert '時間がなかった' in link['explanation']
    assert '発表を断り' in link['explanation']

    async def propose(prepared):
        stage = if_route.work_reply_stage(prepared.request.branch_intent.text)
        material = json.loads(prepared.messages()[1]['content'])
        assert material['reflection_answers'] == [dict(anchors=[decision], text=reason)]
        assert all(q not in prepared.messages_json for q, _ in answers.values())
        assert '30分まで' not in prepared.messages_json
        data = proposed(prepared, stage)
        for phrase in ['今回も時間がありません。', '時間がないので、']:
            changed = deepcopy(data)
            step = changed['scenarios'][0]['nodes'][1]
            step['text'] = phrase + step['text']
            wrong = if_route.admit_if_model_response(prepared, response(prepared, changed))
            assert wrong.status is EngineStatus.QUESTION_PENDING
        return response(prepared, data)

    model = AsyncMock(side_effect=propose)
    for intent, stage in CASES:
        body = dict(request_body(dict(projection=projection), count=3, key='reconsidered-' + stage),
                    branch_point_id=decision, branch_intent_text=intent, constraint_texts=LIMITS[stage],
                    constraints_confirmed=True)
        created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=model))
        assert created['status'] == 'GENERATED'
        assert asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        for index, row in enumerate(created['projection']['scenarios']):
            assert row['required_conditions'] == LIMITS[stage]
            saved = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
                selected_scenario_ref=row['scenario_ref'], user_note='また考えたいです。',
                idempotency_key=f'reconsidered-{stage}-{index}')))
            reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', saved['id']))
            assert reread['projection'] == saved['projection']
        assert asyncio.run(service.create_scenario_set(OWNER, body, model_source=model))['id'] == created['id']
    assert model.await_count == 3
