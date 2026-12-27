"""The decision, the time to exercise and the time to be home remain independent."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES
from test_analysis_if_invitation_return import DINNER, EngineStatus, OWNER, if_route, propose
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_THEME = '日々の過ごし方'
_DRAFT = 'ほかの用事に無理が出ないように、一回に何分くらいまで体を動かしますか？'
_QUESTION = 'ふだんの予定に運動を加えるとき、ほかの用事に響かない範囲で、一回に何分くらいまで時間を取れそうですか？'
_CHECK = '会場までの移動時間と交通費を確認してから引き受けた'
_RECORD = '私は先輩から文化祭の受付を頼まれた。' + _CHECK + '。'
_ASK = '先輩から文化祭の受付を頼まれ、会場までの移動時間と交通費を確認したあと、引き受ける決め手になったのは何でしたか？'
_REVISED = '30分。訂正、「30分」ではなく「15分くらい」です。'


@pytest.mark.parametrize('check', ['会場までの移動時間と交通費', '帰りの電車の時間と会費', '準備にかかる時間と終了時刻'])
def test_journey_considered_is_not_a_reason(check):
    text = _RECORD.replace('会場までの移動時間と交通費', check)
    result, _ = run(material(source(text)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('会場までの移動時間と交通費', check)


@pytest.mark.parametrize('answer, expected', [
    ('一回に20分なら取れます。', '20分'), ('１回あたり15分くらいです。', '15分くらい'), (_REVISED, '15分くらい'),
    ('姉は15分です。', None), ('一回30分運動しました。', None), ('一回25時間です。', None),
    ('30分。訂正、「20分」ではなく「15分くらい」です。', None), ('一回に20分なら取れません。', None),
])
def test_exercise_time_is_a_personal_estimate(answer, expected):
    previous = THEME_SCENES[_THEME]['move'] + '、ほかの用事に響かずに体を動かせるのは、一回につき何分くらいまでですか？'
    for question in (previous, _QUESTION):
        value = short._theme(_THEME, question, answer)
        assert (value[2] if value else None) == expected


def test_ask_about_time_once():
    result, _ = theme_run(_THEME, _DRAFT, choose_theme=select_theme_angle('move', 'boundary'))
    assert result.candidate.text == _QUESTION


def test_both_answers_reopen_with_their_own_evidence(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='move', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', _REVISED)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert '会場までの移動時間と交通費を確認したあと、文化祭の受付を引き受けました' in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert wish['scope'] == 'self_report' and '一回に取れそうな時間は「15分くらい」' in wish['description']
    assert '30分' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)


@pytest.mark.parametrize('home, clock', [
    ('夜の八時半までには自宅に帰っていたいです。', '夜8時半'),
    ('午後の九時までに帰宅したいです。', '午後9時'),
    ('夜の八時までに帰宅したいです。訂正、夜の九時までに帰宅したいです。', '夜9時'),
])
def test_dinner_returns(home, clock):
    limits = ('明日までに返事をする。', home)
    result = propose(limits, wish=DINNER)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert len(stored['safe_projection']['scenarios']) == 3
    for row in stored['safe_projection']['scenarios']:
        action = row['nodes'][-2]['visible_label']
        assert clock in action and '明日までに' in action and action in stored['content_text']
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
