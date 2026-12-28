"""A past reply, a possible shift and a working-hours limit have different meanings."""
import asyncio
from dataclasses import replace
from itertools import product

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_explicit_limits import evaluate
from test_analysis_if_routes import (
    OWNER, EngineStatus, _DECISIONS, _everyday_options, _paired_if_request, if_route, packet, response, source,
)
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask, material, run, select_theme_angle, theme_run,
)
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '仕事・学び'
_LEAD = 'いつもと違う日に出勤を頼まれたとき、'
_BODY = '引き受けるなら、何時間くらいまで無理なく働けそうですか？'
_OLD = '引き受けるとしたら、その日は何時間くらいまで無理なく働けそうですか？'
_CHECK = '勤務開始時刻と終了時刻'
_RECORD = f'店長から休日出勤を頼まれた。{_CHECK}を確認してから断った。'
_ASK = f'店長から休日出勤を頼まれ、{_CHECK}を確認したあと、断る決め手になったのは何でしたか？'
_HOURS = '3時間までなら働けそうです。'
_PRIORITY = '引き受けるかどうかを決めるうえで、何をいちばん大切にしたいですか？'
_EARLIER_PRIORITY = 'その日の出勤を引き受けるかどうか、何が決め手になりますか？'


@pytest.mark.parametrize('checked', [_CHECK, '出勤時間と退勤時間', '休憩時間と勤務時間', 'シフトと休憩時間'])
@pytest.mark.parametrize('reply, verb', [('断った', '断る'), ('引き受けた', '引き受ける')])
def test_shift_check_alone_is_not_a_reason_for_reply(checked, reply, verb):
    text = _RECORD.replace(_CHECK, checked).replace('断った', reply)
    lead = checked + 'を確認してから'
    result, calls = run(material(record_source(text)), ask(quote=lead), 'そうした理由は何ですか？')
    q = result.candidate
    assert q and q.text == _ASK.replace(_CHECK, checked).replace('断る', verb)
    start, end = q.receipt['start'], q.receipt['end']
    assert text[start:end] == calls[-1][1]['citation'] == lead + reply
    assert short._decision(text, q.text, start, end) == ('店長', '休日出勤', reply)
    assert not short._decision(text, q.text, start, end - len(reply))
    assert not short._decision(text, q.text.replace('店長', '上司'), start, end)


@pytest.mark.parametrize('suffix', ['弟が断った', '断ったわけではない', '断ろうと思った', '断ったと聞いた'])
def test_a_checked_schedule_cannot_supply_an_unverified_reply(suffix):
    text = _RECORD.replace('断った', suffix)
    result, _ = run(material(record_source(text)), ask(quote=_CHECK + 'を確認してから'), 'そうした理由は何ですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_OLD, _BODY, '引き受けるとしたら、何時間くらいまでなら無理がないですか？'])
def test_same_question_about_the_length_of_a_possible_shift(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('shift', 'boundary'))
    assert result.candidate.text == _LEAD + _BODY and calls[-1][1]['body'] == _BODY
    for answer, value in [
        (_HOURS, '3時間まで'), ('3時間なら出勤できます。', '3時間'),
        ('長くても２時間なら働けそうです。', '長くても２時間'),
        ('最長で一時間半だったら勤務できます。', '最長で一時間半'),
        ('二時間くらいだったら出勤できます。', '二時間くらい'),
        ('２時間半なら無理なく勤務できそうです。', '２時間半'),
        (_HOURS + '訂正、「3時間まで」ではなく「2時間まで」です。', '2時間まで'),
    ]:
        assert short._theme(_THEME, _LEAD + draft, answer)[2] == value
    for answer in ('3時間働きました。', '母は3時間なら働けそうです。', '3時間なら働けません。',
                   '24時間半なら働けそうです。', '3〜2時間なら働けます。', '3時間なら出勤できるかもしれません。'):
        assert not short._theme(_THEME, _LEAD + draft, answer)


@pytest.mark.parametrize('draft', [_PRIORITY, _EARLIER_PRIORITY, '引き受けるかどうかは、何を基準に決めますか？'])
def test_a_personal_priority_is_not_a_duration_or_a_past_explanation(draft):
    result, _ = theme_run(_THEME, draft, choose_theme=select_theme_angle('shift', 'priority'))
    assert result.candidate.text == _LEAD + _PRIORITY
    for answer, expected in [('家族との約束を守れるかどうかです。', '家族との約束を守れるかどうか'),
                             ('仕事に興味があるかどうか。', '仕事に興味があるかどうか'),
                             ('家族との約束を守りたいです。', '家族との約束を守ること'),
                             ('自分の予定を優先したいです。', '自分の予定'),
                             ('自分の予定に無理がないか。', '自分の予定に無理がないか'),
                             ('自分の時間。訂正、「自分の時間」ではなく「先約」です。', '先約'),
                             ('自分の時間をいちばん大切にしたいです。', '自分の時間')]:
        assert short._theme(_THEME, _LEAD + draft, answer)[2] == expected
        assert not short._theme(_THEME, _LEAD + _BODY, answer)
    for answer in ('二時間まで。', '同僚は仕事に興味があるかどうか。', '家族との約束を守りたかったからです。',
                   '家族との約束を守りたくないです。', '先約。訂正、「自分の時間」ではなく「勤務時間」です。',
                   '家族との約束を守れるかどうか。訂正、まだ決めていません。'):
        assert not short._theme(_THEME, _LEAD + draft, answer)


@pytest.mark.parametrize('checked,reply,reason,priority', [
    ('何時まで働くかを聞い', '引き受けた', '上司の力になりたかった', '家族との約束を守れるかどうか'),
    ('何時まで働くかを聞い', '引き受けた', '仕事そのものに興味があった', '自分の時間を確保できるかどうか'),
    ('家族との予定を確認し', '断った', '家族との約束を守りたかった', '仕事に興味があるかどうか'),
    ('退勤時刻を聞い', '断った', '自分の時間も大切にしたかった', '上司の力になれるかどうか'),
])
def test_selected_shift_motive_and_future_priority_stay_separate(choice_sql_source, monkeypatch, checked, reply, reason, priority):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    lead = checked + 'てから'
    record = f'上司から休日出勤を頼まれた。{lead}、{reply}。'
    question = f'上司から休日出勤を頼まれ、{checked}たあと、{reply}のはなぜですか？'
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=lead, record_text=record, record_target=question,
        theme_name=_THEME, scene='shift', theme_angle='priority', theme_body=_EARLIER_PRIORITY,
        answers_by_lane=[('records', reason + 'からです。'), ('theme', priority + 'です。')])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, future = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and future['scope'] == 'self_report'
        verb = '引き受けました' if reply == '引き受けた' else '断りました'
        assert decision['description'] == f'{checked}たあと、休日出勤を{verb}。{reason}からです。'
        assert future['description'] == f'出勤を頼まれたとき、大切にしたいのは「{priority}」です。'
        assert all(s['description'] in view['content_text'] for s in (decision, future))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        ref, = future['node_refs']
        assert nodes[edge['to_ref']]['explanation'] == record
        assert nodes[ref]['title'] + 'です。' == future['description']
        for node, target in ((edge['from_ref'], question), (ref, _LEAD + _PRIORITY)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert q == target and item['deep_insight'] == dict(question_text=q, answer_text=a)
            assert nodes[node]['explanation'] == a


@pytest.mark.parametrize('check', ['退勤時刻を聞いてから', '何時まで働くかを聞いてから', '何時から何時までか確認してから',
                                   '家族との予定を確かめてから', '家族との約束を思い出してから'])
def test_shift_wordings_keep_the_task_and_the_actual_reply(check):
    for who, task, join, reply in product(
            ('店長', '上司', '同僚', '先輩'), ('休日の出勤', '休日出勤', '休日勤務'),
            ('頼まれた。', '頼まれて、'), ('引き受けた', '断った')):
        text = f'{who}から{task}を{join}{check}、{reply}。'
        result, _ = run(material(record_source(text)), ask(quote=check), 'そうした理由は何ですか？')
        assert result.candidate
        q = result.candidate
        start, end = q.receipt['start'], q.receipt['end']
        assert q.text.startswith(f'{who}から{task}を頼まれ、') and q.text.endswith(f'{reply}のはなぜですか？')
        assert short._decision(text, q.text, start, end) == (who, task, reply)
    for invalid in ('父が断った', '断ったわけではない', '断りたい', '断ったと聞いた', '予定があったから断った'):
        text = f'上司から休日出勤を頼まれた。{check}、{invalid}。'
        assert not run(material(record_source(text)), ask(quote=check), 'そうした理由は何ですか？')[0].candidate


def test_both_answers_keep_their_own_evidence_when_switching_plans(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='shift', theme_angle='boundary', theme_body=_OLD,
        answers_by_lane=[('records', '先約があったからです。'), ('theme', _HOURS)])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, possible = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record'
        assert decision['description'] == f'{_CHECK}を確認したあと、休日出勤を断りました。決め手になったのは、先約があったことです。'
        assert possible['scope'] == 'self_report'
        assert possible['description'] == 'いつもと違う日に出勤するなら、無理なく働けそうなのは「3時間まで」です。'
        assert all(s['description'] in view['content_text'] for s in (decision, possible))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert nodes[edge['to_ref']]['explanation'] == _RECORD
        ref, = possible['node_refs']
        assert nodes[ref]['title'] == 'いつもと違う日に出勤するなら、無理なく働けそうなのは「3時間まで」'
        assert nodes[ref]['title'] + 'です。' == possible['description']
        for node, expected in ((edge['from_ref'], _ASK), (ref, _LEAD + _BODY)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)
            assert nodes[node]['explanation'] == a


_WISH = '上司から休日の出勤を頼まれた。自分の予定を大切にしながら、できる範囲で協力したい。'
_LIMIT = '働けるのは3時間まで。'


@pytest.mark.parametrize('limit, action', [
    (_LIMIT, 'その日は4時間だけ働きます。'), (_LIMIT, '5時間勤務します。'),
    ('出勤できるのは長くても三時間です。', '上司に4時間なら出勤できると伝えます。'),
    ('勤務時間は最大で３時間です。', '４時間くらい働きます。'),
    ('働けるのは6時間まで。訂正、最長で3時間です。', '四時間だったら勤務できます。'),
    (_LIMIT, '上司に4時間出勤できると伝えます。'), (_LIMIT, '4時間だけ出勤します。'),
    (_LIMIT, '2時間勤務します。その後さらに2時間勤務します。'), (_LIMIT, '4時間のシフトを引き受けます。'),
    ('勤務時間は３時間以内です。', '三時間半勤務します。'),
    ('働けるのは4時間まで。訂正、3時間まで。', '4時間だけ出勤します。'),
])
def test_working_time_limit_applies_to_an_offer(limit, action):
    outcome = evaluate(_WISH, limit, action)
    assert outcome.status is EngineStatus.QUESTION_PENDING and outcome.artifact is None
    assert '3時間以内' in outcome.clarification_request['prompt_private']


@pytest.mark.parametrize('limit, action', [
    (_LIMIT, '上司に3時間だけ働けると伝えます。'), (_LIMIT, '同僚が5時間働きます。'),
    (_LIMIT, '1時間の会議後に2時間だけ働きます。'), (_LIMIT, '4時間の勤務は断ります。'),
    (_LIMIT, '4時間のシフトを引き受けることはしません。'), (_LIMIT, '4時間出勤できないと答えます。'),
    ('上司が働けるのは3時間まで。', '4時間だけ働きます。'),
    (_LIMIT + '訂正、4時間まで。', '4時間だけ出勤します。'),
])
def test_another_person_a_refusal_and_an_explicit_revision_are_not_excess_hours(limit, action):
    assert evaluate(_WISH, limit, action).status is EngineStatus.GENERATED


def test_three_ways_of_replying_keep_the_actual_limit_in_the_text_and_diagram():
    prepared, packet = _everyday_options(_WISH, _LIMIT, (
        ('空いている時間を伝える自分', '予定を確認し、午後なら3時間働けると伝えます。', '午後に人手が必要'),
        ('担当する仕事を相談する自分', '3時間でどの作業を担当できるか、上司に相談します。', '担当できる作業がある'),
        ('別の日の準備を申し出る自分', '今回は出勤を断り、平日にできる準備があるか聞きます。', '平日に準備ができる'),
    ))
    outcome = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert outcome.status is EngineStatus.GENERATED
    saved = outcome.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert _LIMIT in saved['content_text']
    rows = saved['safe_projection']['scenarios']
    assert len(rows) == 3
    for row in rows:
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [_LIMIT]
        assert row['nodes'][1]['visible_label'] in saved['content_text']
    ref = rows[0]['scenario_ref']
    choice = if_route.save_route_intent(
        outcome.artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
        selection_source=source('selected', ref), saved_at='2026-12-27T08:00:00+00:00').to_storage()
    assert if_route.from_storage(choice, authenticated_owner_scope=OWNER).to_storage() == choice


def test_shift_cards_bind_the_open_question_to_each_choice_even_after_reload():
    prepared, packet = _everyday_options(_WISH, _LIMIT, (
        ('自分の時間を先に確認する自分', '上司に自分の予定を確認し、働ける時間帯を伝えます。その時間帯にできることを相談します。', '必要な時間帯が空いている'),
        ('できる範囲を相談する自分', '限られた時間で何を担当できるかを上司と相談します。その範囲内で協力する約束をします。', '時間内に任せてもらえる作業がある'),
        ('別の日に準備する自分', '休日には出勤せず、別の日にできる準備があるか尋ねます。その準備を進める方法を提案します。', '別の日にできる準備がある'),
    ))
    for row in packet['scenarios']:
        row['frictions'] = ['予定を確認すること']
    result = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    body = saved['content_text']
    assert '上司に自分の予定を確認' not in body
    for row, detail in zip(saved['safe_projection']['scenarios'], ('予定も一つの約束', 'どこまで担当するか', 'ほかの形で力に'), strict=True):
        assert detail in row['nodes'][1]['visible_label'] and detail in body
        assert body.count(row['nodes'][2]['visible_label']) == 1 and row['required_conditions'] == [_LIMIT]


_BOTH = '上司に休日出勤を頼まれました。自分の予定も大事にしながら、無理のない範囲で協力したいです。'
_TWO_HOURS = '出勤できるのは長くても二時間です。'


def _three_routes(branch, limit=_TWO_HOURS):
    request = replace(_paired_if_request(_DECISIONS, branch=branch), branch_intent=source('wish', _BOTH),
                      constraints=(source('hours', limit),))
    prepared = if_route.prepare_if_model_request(request)
    data = packet(prepared)
    for row, (title, step, point) in zip(data['scenarios'], (
        ('自分の予定を先に確認する自分', '上司に自分の予定を伝え、働ける時間帯を伝えます。その時間帯の中で、二時間の範囲でどう協力するかを相談します。',
         '必要な時間帯が空いているかは分かりません。'),
        ('任せてもらえる作業を限定する自分', '二時間の制限を伝え、その中で具体的に何を担当できるかを相談します。限られた時間で確実に成果を出せる作業を選びます。',
         '時間内に任せてもらえる作業があるかは分かりません。'),
        ('別の日に準備ができるか探す自分', '休日の出勤はできないことを伝え、別の日にできる準備があるか尋ねます。その日の予定を優先しつつ、後日でも貢献できる方法を模索します。',
         '別の日にできる準備があるかは分かりません。'),
    ), strict=True):
        row['label'] = title
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = point
        row['edges'][0]['condition_refs'] = []
        row['edges'][1]['condition_refs'] = []
        row['unmodelled_factors'] = [point]
    return prepared, data


@pytest.mark.parametrize('branch,focus,absent', [
    ('n1', 'どこに人手が必要かを聞く自分', '仕事に興味を引かれたとき'),
    ('n2', 'やってみたい仕事を相談する自分', '前のように力になりたい'),
])
def test_the_same_three_choices_can_mean_something_different(branch, focus, absent):
    prepared, data = _three_routes(branch)
    assert prepared.messages()[0]['content'].endswith(if_route._IF_SHIFT_REASON)
    data['scenarios'].reverse()
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    saved = result.artifact.to_storage()
    assert saved['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    body = saved['content_text']
    assert focus in body and absent not in body and '確実に成果' not in body
    assert '予定を伝え、働ける時間帯を伝え' not in body
    for row in saved['safe_projection']['scenarios']:
        anchor, step, point = row['nodes']
        assert anchor['visible_label'] in body and step['visible_label'] in body
        assert step['visible_label'].endswith('？') and body.count(point['visible_label']) == 1
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [_TWO_HOURS]
        assert row['edges'][1]['visible_condition_labels'] == []
        ref = row['scenario_ref']
        intent = if_route.save_route_intent(
            result.artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
            selection_source=source('selected', ref), saved_at='2026-12-28T00:00:00+00:00').to_storage()
        assert if_route.from_storage(intent, authenticated_owner_scope=OWNER).to_storage() == intent


def test_a_different_proposal_or_limit_is_not_rewritten_to_match_the_past():
    prepared, data = _three_routes('n1')
    data['scenarios'][1]['nodes'][1]['text'] = '出勤の返事を待ってもらいます。いつも家族との予定を確認してから返事をします。'
    assert not if_route._shift_reason_choices(data['scenarios'], _BOTH)
    prepared, data = _three_routes('n2', '出勤できるのは長くても1時間です。')
    assert not if_route._shift_reason_choices(data['scenarios'], _BOTH)
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
    data['scenarios'][1]['nodes'][1]['text'] = '2時間なら勤務できると伝えます。先に働ける時間を伝えます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


def test_past_interest_does_not_define_today_or_assume_the_shift_is_today():
    prepared, data = _three_routes('n2')
    for row, step in zip(data['scenarios'], (
        '上司に自分の予定を確認した上で、働ける時間帯を伝えます。その時間内で任せてもらえる作業の有無を確認します。',
        '二時間の制限の中で、自分が担当できる作業を上司と相談します。仕事に興味があったため、その限られた時間で何ができるかを確認します。',
        '今日は出勤せず、別の日にできる準備があるか上司に尋ねます。その日に手伝えないときも、ほかの形で力になれるか考えます。',
    ), strict=True):
        row['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    text = saved['content_text']
    assert '今日' not in text and '上司に自分の予定を確認' not in text
    assert '前のように仕事に興味を引かれたとき、自分の希望をどう伝えたいですか？' in text
    assert '仕事に興味があったため、その限られた時間' not in text
    for row in saved['safe_projection']['scenarios']:
        assert row['edges'][0]['visible_condition_labels'] == [_TWO_HOURS]
        assert row['nodes'][1]['visible_label'] in text
