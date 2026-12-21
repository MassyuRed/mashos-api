"""A correction to the speaker and a revision of a decision are independent."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import json
from unittest.mock import AsyncMock

import pytest

import analysis_if_route_service as service
import analysis_if_route_store as store
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, packet, response
from test_analysis_if_service import request_body
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_short_answers import _saved_short_map


PREPARE = ('同僚から発表と受付を頼まれた。'
           '「発表を引き受けた」と言ったのは先輩だった。訂正：発言者は先輩ではなく同僚だった。再訂正：発言者は同僚ではなく私だった。'
           '「受付は断った」と同僚が言った。私は受付を引き受けた。訂正：私は発表の返事を保留した。'
           '訂正：私は受付を断った。再訂正：私は発表を引き受けた。発表の準備をどう進めるか考えたい。')
DECIDE = ('同僚から発表と受付を頼まれた。'
          '「発表を引き受けた」と言ったのは私だった。訂正：発言者は私ではなく先輩だった。再訂正：発言者は先輩ではなく後輩だった。'
          '私は受付を断った。発表は引き受けた。訂正：私は受付を引き受けた。再訂正：私は発表の返事を保留した。'
          '発表の返事をする前に、何を確かめるか考えたい。')
LIMITS = {'prepare': ['土曜日の午前の予定は変えない。', '準備を後輩に任せない。'],
          'decide': ['明日までに自分から返事をする。', '今夜の予定は変えない。']}


def compact(prepared, stage):
    data = packet(prepared)
    if stage == 'prepare':
        actions = [
            ('範囲を確かめる自分', '発表の担当する範囲を確かめる', '担当する範囲', '担当の範囲を尋ねること', 'どこまでが担当か'),
            ('予定を両立させる自分', '発表の自分の予定と両立させる', '準備に必要な時間', '作業ごとの時間を見積もること', '準備にかかる時間'),
            ('事前に試してみる自分', '発表の事前に試してみる', '練習に使える時間', '練習に使える時間', '通して練習できる時間があるか')]
    else:
        actions = [(label, '発表', factor, effort, '返事までに準備の内容を聞けるか') for label, factor, effort in [
            ('準備の内容を確かめる自分', '事前に必要な作業', '確認したいことをまとめる時間'),
            ('自分の予定を大切にする自分', '使える時間', '予定表を見直すこと'),
            ('自分の希望を確かめる自分', '自由に決められる範囲', '自分の考えを整理する時間')]]
    for row, (title, step, factor, effort, point) in zip(data['scenarios'], actions, strict=True):
        row.update(label=title, frictions=[factor if stage == 'prepare' else effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = step
        row['nodes'][2].update(text=point + 'は分かりません。', unknown_reasons=[effort])
    data['scenarios'].reverse()
    return data


@pytest.mark.parametrize('intent,stage', [(PREPARE, 'prepare'), (DECIDE, 'decide')])
@pytest.mark.parametrize('error', ['wrong role', 'mixed evidence', None])
def test_final_speaker_is_resolved_before_updating_each_decision(intent, stage, error):
    assert if_route.work_reply_stage(intent) == stage
    prepared = if_route.prepare_if_model_request(scenario(intent, LIMITS[stage], constraints_confirmed=True))
    data = compact(prepared, stage)
    item = data['scenarios'][2]
    if error == 'wrong role':
        item['nodes'][1]['text'] = item['nodes'][1]['text'].replace('発表', '受付')
    elif error == 'mixed evidence':
        item['frictions'] = data['scenarios'][1]['frictions']
    receipt = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, receipt)
    if error:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert '発表' in result.clarification_request['prompt_private']
        return
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert stored['session_sources'][0]['text'] == intent
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    steps = [row['nodes'][1]['visible_label'] for row in stored['safe_projection']['scenarios']]
    assert all('発表' in s and '受付' not in s and '発表の自分の' not in s and s in stored['content_text'] for s in steps)
    assert all(s.count('？') == 1 and s.endswith('？') for s in steps)
    boundary = '明日までに自分から返事をします。' if stage == 'decide' else '。'
    assert all(boundary in s for s in steps)
    assert len({s.partition(boundary)[2] for s in steps}) == 3
    expected = ('練習します', '見積もり', '尋ねます') if stage == 'prepare' else ('やってみたい', '予定表', '尋ねます')
    for text, verb in zip(steps, expected, strict=True):
        assert verb in text


@pytest.mark.parametrize('intent', [
    PREPARE.replace('発言者は同僚ではなく私', '発言者は後輩ではなく私'),
    DECIDE.replace('発表は引き受けた。', '').replace('再訂正：私は発表の返事を保留した。', ''),
    PREPARE.replace('発言者は同僚ではなく私', '発言者は同僚ではなく後輩'),
])
def test_missing_or_inconsistent_speaker_does_not_settle_a_request(intent):
    assert if_route.work_reply_stage(intent) is None
    result = if_route.prepare_if_model_request(scenario(intent, (), constraints_confirmed=True))
    assert result.status is EngineStatus.QUESTION_PENDING
    assert '発表' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('history,matched', [
    ('先輩：発表を引き受けた。訂正：発言者は先輩ではなく私だった。私：受付は断った。', True),
    ('先輩：発表を引き受けた。私：受付は断った。訂正：「発表を引き受けた」と言ったのは先輩ではなく私だった。', True),
    ('私：発表を引き受けた。後輩：発表を引き受けた。訂正：「発表を引き受けた」と言ったのは先輩だった。私：受付を断った。', False),
    ('先輩：発表を引き受けた。訂正：「発表を引き受けた」と言ったのは後輩ではなく私だった。私：受付を断った。', False),
    ('私：発表を引き受けた。後輩：受付を断った。再訂正：発表を引き受けた。', False),
])
def test_correct_only_the_named_turn_when_two_people_give_the_same_reply(history, matched):
    intent = '同僚から発表と受付を頼まれた。' + history + '発表の準備をどう進めるか考えたい。'
    assert if_route.work_reply_stage(intent) == ('prepare' if matched else None)
    if not matched:
        result = if_route.prepare_if_model_request(scenario(intent, (), constraints_confirmed=True))
        assert result.status is EngineStatus.QUESTION_PENDING


def test_linked_short_answer_survives_sql_and_is_not_a_current_constraint(choice_sql_source, sql_source, monkeypatch):
    current, _, answers = _saved_short_map(choice_sql_source, monkeypatch)
    sql_script(choice_sql_source, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    projection = current['meta']
    link, = projection['edges']
    decision = link['to_ref']
    reason = '時間がなかったからです。'
    reason_id, = [key for key, (_, text) in answers.items() if text == reason]
    bodies = []

    async def propose(prepared):
        stage = if_route.work_reply_stage(prepared.request.branch_intent.text)
        material = json.loads(prepared.messages()[1]['content'])
        assert material['reflection_answers'] == [dict(anchors=[decision], text=reason)]
        assert '今も同じ事情だと決めつけず' in prepared.messages()[0]['content']
        assert all(question not in prepared.messages_json for question, _ in answers.values())
        assert '受付までです。' not in prepared.messages_json
        assert if_route.selected_reflection_record_ids(prepared) == (reason_id,)
        assert [f['text'] for f in material['fields'][1:]] == LIMITS[stage]
        data = compact(prepared, stage)
        if stage == 'prepare':
            stale = replace(prepared.request, reflection_answers_json=json.dumps({reason_id: '予定が合わなかった。'}))
            assert 'analysis_if_reflection_unbound' in if_route.prepare_if_model_request(stale).reason_codes
            for target in (link['edge_ref'], link['from_ref']):
                ref = if_route.observed_route_reference(prepared.request.base_observed_map_ref, target)
                other = replace(prepared.request, branch_point_id=target, base_route_ref=ref)
                related = if_route.prepare_if_model_request(other)
                assert json.loads(related.messages()[1]['content'])['reflection_answers'] == [
                    dict(anchors=[link['from_ref']], text=reason)]
            seed = json.loads(prepared.base_seed_json)
            for error in ('ambiguous', 'unrelated', 'partial'):
                private = deepcopy(seed['private'])
                graph = private['graph']
                if error == 'ambiguous':
                    graph['edges'].append(dict(graph['edges'][0], edge_ref='e2'))
                elif error == 'unrelated':
                    graph['edges'][0]['label'] = '似ている点'
                else:
                    source = next(n for n in graph['nodes'] if n['node_ref'] == link['from_ref'])
                    source['evidence_refs'][0]['scalar_end'] -= 1
                assert not if_route._reflection_roots(private, seed['anchors'])
            for lead, expected in [('今回も時間がないので、', EngineStatus.QUESTION_PENDING),
                                   ('時間が足りるかどうか、', EngineStatus.GENERATED)]:
                changed = deepcopy(data)
                changed['scenarios'][0]['nodes'][1]['text'] = lead + '発表の前に一度練習して確かめます。'
                result = if_route.admit_if_model_response(prepared, response(prepared, changed))
                assert result.status is expected
        else:
            for item, label in zip(data['scenarios'], ['希望を確かめる自分', '時間を確かめる自分', '準備を尋ねる自分'], strict=True):
                item['label'] = label
        bodies.append(prepared)
        return response(prepared, data)

    model = AsyncMock(side_effect=propose)
    for intent, stage in [(PREPARE, 'prepare'), (DECIDE, 'decide')]:
        body = dict(request_body(dict(projection=projection), count=3, key='short-answer-' + stage),
                    branch_point_id=decision, branch_intent_text=intent, constraint_texts=LIMITS[stage],
                    constraints_confirmed=True)
        created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=model))
        assert created['status'] == 'GENERATED'
        assert asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        for index, row in enumerate(created['projection']['scenarios']):
            assert row['required_conditions'] == LIMITS[stage]
            assert [e['visible_condition_labels'] for e in row['edges']] == [LIMITS[stage], []]
            saved = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
                selected_scenario_ref=row['scenario_ref'], user_note='次の機会に考えます。',
                idempotency_key=f'short-{stage}-{index}')))
            reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', saved['id']))
            assert reread['projection'] == saved['projection']
        assert asyncio.run(service.create_scenario_set(OWNER, body, model_source=model))['id'] == created['id']
    assert model.await_count == len(bodies) == 2
