"""An event, a separate time estimate and a hypothetical return home."""
import asyncio

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_invitation_return import (
    DINNER,
    OWNER,
    EngineStatus,
    if_route,
    propose,
)
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_DRAFT = 'ほかの予定に響かないように、一人の時間をどれくらいまで取りますか？'
_QUESTION = '家で一人でゆっくりしたいとき、ほかの予定に響かない範囲で、何分くらい自分の時間を取れそうですか？'
_CHECK = 'リハーサルの時間と本番の時間を確認してから引き受けた'
_RECORD = '私は先輩から発表会の司会を頼まれた。' + _CHECK + '。'
_ASK = '先輩から発表会の司会を頼まれ、リハーサルの時間と本番の時間を確認したあと、引き受ける決め手になったのは何でしたか？'
_REVISED = '30分。訂正、「30分」ではなく「15分くらい」です。'


@pytest.mark.parametrize('check', ['リハーサルの時間と本番の時間', '翌朝の予定と最終バスの時刻', '翌日の予定と終電の時刻'])
def test_performance_check_is_not_a_reason(check):
    text = _RECORD.replace('リハーサルの時間と本番の時間', check)
    result, _ = run(material(source(text)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('リハーサルの時間と本番の時間', check)


@pytest.mark.parametrize('answer, expected', [
    ('20分なら取れます。', '20分'), ('15分くらいです。', '15分くらい'), (_REVISED, '15分くらい'),
    ('姉は15分です。', None), ('30分は出かけたいです。', None), ('25時間です。', None),
    ('30分。訂正、「20分」ではなく「15分くらい」です。', None), ('20分なら取れません。', None),
])
def test_quiet_time_is_a_personal_estimate(answer, expected):
    previous = THEME_SCENES[_THEME]['quiet_time'] + '、ほかの予定に響かない範囲で、どれくらいの時間を確保できそうですか？'
    for question in (previous, _QUESTION):
        value = short._theme(_THEME, question, answer)
        assert (value[2] if value else None) == expected


def test_numeric_answers_depend_on_the_unit_actually_asked():
    previous = THEME_SCENES[_THEME]['quiet_time'] + '、' + _DRAFT
    assert short._theme(_THEME, previous, '20') is None
    assert short._theme(_THEME, _QUESTION, '20')[2] == '20分'


def test_ask_about_time_once():
    result, _ = theme_run(_THEME, _DRAFT, choose_theme=select_theme_angle('quiet_time', 'boundary'))
    assert result.candidate.text == _QUESTION


def test_both_answers_reopen_with_their_own_evidence(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='quiet_time', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', _REVISED)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert 'リハーサルの時間と本番の時間を確認したあと、発表会の司会を引き受けました' in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert wish['scope'] == 'self_report' and '家で一人で過ごせそうな時間は「15分くらい」' in wish['description']
    assert '30分' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}


@pytest.mark.parametrize('home, clock', [
    ('夜の八時半までには自宅に帰っていたいです。', '夜8時半'),
    ('午後の九時までに帰宅したいです。', '午後9時'),
    ('夜の八時までに帰宅したいです。訂正、夜の九時までに帰宅したいです。', '夜9時'),
])
def test_concert_returns(home, clock):
    limits = ('明日までに返事をする。', home)
    result = propose(limits, wish=DINNER.replace('来週の夕食', '日曜日のコンサート'))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert len(stored['safe_projection']['scenarios']) == 3
    assert "終演予定時刻" in stored["content_text"] and "切り上げ" not in stored["content_text"]
    for row in stored['safe_projection']['scenarios']:
        action = row['nodes'][-2]['visible_label']
        assert clock in action and '明日までに' in action and action in stored['content_text']
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
