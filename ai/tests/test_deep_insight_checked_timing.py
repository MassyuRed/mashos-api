"""Time spent checking, reasons for deciding, and a bedtime are distinct."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_THEME = '日々の過ごし方'
_DRAFT = '翌朝に予定がある日の夜は、遅くとも何時までに休みに入りたいですか？'
_QUESTION = '翌朝に予定があるとき、何時までに寝たいですか？'
_CHECK = '予定と移動時間を確認してから引き受けた'
_RECORD = '私は先輩から上映会の受付を頼まれた。' + _CHECK + '。'
_ASK = '先輩から上映会の受付を頼まれ、予定と移動時間を確認したあと、引き受ける決め手になったのは何でしたか？'
_REVISED = '23時半。訂正、「23時半」ではなく「午後10時45分」です。'


@pytest.mark.parametrize('check', ['日程と会場', '予定と移動時間', '集合時間', '開始時刻', '所要時間', '集合場所',
                                    '受付時間と終了時刻', '開場時刻と開演時間', '終演時刻と移動時間',
                                    '勤務時間と仕事内容', '終電の時刻と交通費', '準備時間と担当範囲'])
def test_target_the_actual_reply_after_a_check(check):
    text = _RECORD.replace('予定と移動時間', check)
    result, calls = run(material(source(text)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('予定と移動時間', check)
    last = calls[-1][1]
    assert last['personal_decision']['返事の前にしたこと'] == check + 'を確認した'
    assert last['citation'] == _CHECK.replace('予定と移動時間', check)
    assert last['personal_decision']['判断の理由'] == []


@pytest.mark.parametrize('change', [
    {'判定': '前提不一致'}, {'動機': '移動時間が短かったので'}, {'判定': '回答済み'},
    {'返事を含む原文': '引き受けた'}, {'返事を含む原文': '予定と移動時間を確認してから断った'},
])
def test_no_invented_reason_or_wrong_reply_can_be_promoted(change):
    answer = {'返事を含む原文': _CHECK, '判定': '出題', '動機': '', **change}
    result, _ = run(material(source(_RECORD)), ask(quote='引き受けた'), 'そうしたのはなぜですか？', reading=answer)
    assert not result.candidate


@pytest.mark.parametrize('answer, expected', [
    (_REVISED, '午後10時45分'), ('夜の十一時半です。', '夜の十一時半'),
    ('午後１１時までには寝たいです。', '午後１１時まで'), ('二十二時三十分ごろに寝たいです。', '二十二時三十分ごろ'),
    ('十一時頃です。', '十一時頃'), ('午前零時に寝ました。', None), ('午後13時', None),
    ('23:30までには寝たいです。', '23:30まで'), ('０：０５ごろです。', '０：０５ごろ'),
    ('23:30。訂正、「23:30」ではなく「２２：４５」です。', '２２：４５'),
    ('23:30。訂正、「23:00」ではなく「22:30」です。', None),
    ('01:60', None), ('24:00', None), ('21:5', None), ('友人は23:30です。', None),
    ('21:15に寝ました。', None), ('23:30〜00:00', None), ('午後23:30', None),
    ('23時60分', None), ('二十四時半', None), ('22時半には寝ました。', None),
    ('7時間寝たいです。', None), ('友人は午後10時です。', None),
    (_REVISED.replace('「23時半」', '「23時」'), None), (_REVISED.replace('午後10時45分', '45分'), None),
])
def test_a_wish_is_not_a_report_of_sleep(answer, expected):
    result = short._theme(_THEME, _QUESTION, answer)
    if expected:
        assert result == ('翌朝に予定があるとき', '寝たい時刻の目安', expected)
    else:
        assert result is None


@pytest.mark.parametrize('answer, expected', [
    ('夜の11時半ごろまでに寝たいです。', '夜の11時半ごろまで'),
    ('23時半。訂正、「23時半」ではなく「夜の11時ぐらい」です。', '夜の11時ぐらい'),
    ('23時ごろまでに寝ました。', None), ('姉は23時までに寝たいです。', None),
    ('23時ごろごろ', None), ('22時までまで', None), ('夜の11時60分', None),
])
def test_bedtime_qualifier_stays_with_its_own_question(answer, expected):
    previous = THEME_SCENES[_THEME]['sleep'] + '、何時までに寝たいですか？'
    for question in (previous, _QUESTION):
        result = short._theme(_THEME, question, answer)
        assert result == (('翌朝に予定があるとき', '寝たい時刻の目安', expected) if expected else None)


def test_only_one_scene_before_the_question():
    result, calls = theme_run(_THEME, _DRAFT, choose_theme=select_theme_angle('sleep', 'boundary'))
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]['body'] == '何時までに寝たいですか？'


def test_work_and_bedtime_answers_reopen_separately(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    check = '勤務時間と仕事内容を確認してから引き受けた'
    record = '私は店長から休日の出勤を頼まれた。' + check + '。'
    question = '店長から休日の出勤を頼まれ、勤務時間と仕事内容を確認したあと、引き受ける決め手になったのは何でしたか？'
    bedtime = '23時半。訂正、「23時半」ではなく「夜の11時ぐらい」です。'
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=check, record_text=record, record_target=question,
        theme_name=_THEME, scene='sleep', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', bedtime)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert '勤務時間と仕事内容を確認したあと、休日の出勤を引き受けました' in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert '寝たい時刻の目安は「夜の11時ぐらい」' in wish['description'] and '23時半' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], question), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)


def test_both_answers_reopen_with_their_own_evidence(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='sleep', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', _REVISED)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert '予定と移動時間を確認したあと、上映会の受付を引き受けました' in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert wish['scope'] == 'self_report' and '寝たい時刻の目安は「午後10時45分」' in wish['description']
    assert '23時半' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)


def test_checked_times_and_minutes_reopen(choice_sql_source, monkeypatch):
    check, record, ask = [s.replace('予定と移動時間', '集合時刻と解散時刻') for s in (_CHECK, _RECORD, _ASK)]
    draft = '返信にはどれくらいの時間を使えそうですか？'
    question = THEME_SCENES[_THEME]['messages'] + '、返信に使える時間は、長くて何分くらいですか？'
    revised = '10分。訂正、「10分」ではなく「5分」です。'
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=check, record_text=record, record_target=ask,
        theme_name=_THEME, scene='messages', theme_angle='boundary', theme_body=draft,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', revised)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert '集合時刻と解散時刻を確認したあと、上映会の受付を引き受けました' in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert wish['scope'] == 'self_report' and '返信に使えそうな時間の目安は「5分」' in wish['description']
    assert '10分' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], ask), (wish['node_refs'][0], question)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)


def test_unit_only_comes_from_issued_question():
    intro = THEME_SCENES[_THEME]['messages'] + '、'
    for old in ('返信にはどれくらいの時間を使えそうですか？', 'やり取りに使える時間は、どれくらいまでですか？'):
        assert short._theme(_THEME, intro + old, '5') is None
        assert short._theme(_THEME, intro + old, '5分')[-1] == '5分'
    assert short._theme(_THEME, intro + "返信に使える時間は、長くて何分くらいですか？", '5')[-1] == '5分'


def test_reception_hours_and_digital_bedtime_reopen(choice_sql_source, monkeypatch):
    check, record, question = [s.replace('予定と移動時間', '受付時間と終了時刻') for s in (_CHECK, _RECORD, _ASK)]
    answer = '23:30。訂正、「23:30」ではなく「２２：４５」です。'
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=check, record_text=record, record_target=question,
        theme_name=_THEME, scene='sleep', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', answer)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    decision, wish = current['meta']['overview']['primary_structures']
    assert '受付時間と終了時刻を確認したあと、上映会の受付を引き受けました' in decision['description']
    assert '予定が空いていたこと' in decision['description']
    assert wish['scope'] == 'self_report' and '寝たい時刻の目安は「２２：４５」' in wish['description']
    assert '23:30' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], question), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)
