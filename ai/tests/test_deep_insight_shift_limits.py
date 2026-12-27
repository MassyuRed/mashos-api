"""A past reply, a possible shift and a working-hours limit have different meanings."""
import asyncio

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_explicit_limits import evaluate
from test_analysis_if_routes import OWNER, EngineStatus, _everyday_options, if_route, response, source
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
        ('２時間半なら無理なく勤務できそうです。', '２時間半'),
        (_HOURS + '訂正、「3時間まで」ではなく「2時間まで」です。', '2時間まで'),
    ]:
        assert short._theme(_THEME, _LEAD + draft, answer)[2] == value
    for answer in ('3時間働きました。', '母は3時間なら働けそうです。', '3時間なら働けません。',
                   '24時間半なら働けそうです。', '3〜2時間なら働けます。', '3時間なら出勤できるかもしれません。'):
        assert not short._theme(_THEME, _LEAD + draft, answer)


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
