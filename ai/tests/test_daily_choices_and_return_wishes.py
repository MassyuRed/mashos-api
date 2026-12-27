"""Two kinds of choices in a record, a count answer and three possible futures."""

import asyncio

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_invitation_return import DINNER, EngineStatus, if_route, propose, source as route_source
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_OLD = 'ゆとりを残すために、予定は一日にいくつまでにしますか？'
_LEAD = '自由に使える時間が少ない日、'
_QUESTION = _LEAD + 'ゆとりを残すには、予定を何件までにしたいですか？'
_DRAFT = '少しゆとりを残すなら、自由時間に詰め込む予定は何件までですか？'
_REPEATED = 'ゆとりを残すために、その日に入れる予定の件数は何件までにしたいですか？'
_CHECK = '集合時間と持ち物を確認してから断った'
_RECORD = '私は友人から展示会の受付をお願いされた。' + _CHECK + '。'
_ASK = '友人から展示会の受付を頼まれ、集合時間と持ち物を確認したあと、断る決め手になったのは何でしたか？'
_LIMIT = '3件。訂正、「3件」ではなく「2件くらい」です。'


def test_supplies_and_revised_estimate_in_reread_map(choice_sql_source, monkeypatch):  # noqa: F811
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='short_day', theme_angle='boundary', theme_body=_REPEATED,
        answers_by_lane=[('records', '予定が入っていたからです。'), ('theme', _LIMIT)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    decision, estimate = current['meta']['overview']['primary_structures']
    assert '集合時間と持ち物を確認したあと、展示会の受付を断りました' in decision['description']
    assert '予定が入っていたこと' in decision['description']
    assert estimate['scope'] == 'self_report' and '一日に入れる予定の目安は「2件くらい」です。' in estimate['description']
    assert '3件' not in estimate['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (estimate['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}


@pytest.mark.parametrize('what', ['持ち物', '必要な持ち物', '参加費と会場', '交通費と集合時間'])
def test_checked_items_do_not_explain_the_answer(what):
    record = _RECORD.replace('集合時間と持ち物', what)
    result, calls = run(material(source(record)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('集合時間と持ち物', what)
    assert calls[-1][1]['personal_decision']['判断の理由'] == []


@pytest.mark.parametrize('what', ['友人は持ち物', '交通費が高いと友人', '参加費を誰が払うかと友人'])
def test_different_checker_or_speaker(what):
    record = _RECORD.replace('集合時間と持ち物', what)
    _, calls = run(material(source(record)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1]


@pytest.mark.parametrize('draft', [_DRAFT, _REPEATED])
def test_daily_count_in_the_issued_question(draft):
    result, _ = theme_run(_THEME, _OLD, choose_theme=select_theme_angle('short_day', 'boundary'))
    assert result.candidate.text == _QUESTION
    revised, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('short_day', 'boundary'))
    assert revised.candidate.text == _QUESTION and revised.candidate.question_key == result.candidate.question_key
    assert calls[0][1]['target'] == calls[-1][1]['target'] == 'その日に入れる予定の件数'
    assert calls[-1][1]['body'] == _QUESTION.removeprefix(_LEAD)
    assert short._theme(_THEME, _LEAD + _DRAFT, '2件') is None
    for question in (_LEAD + _OLD, _LEAD + _OLD.replace('、', ''), _QUESTION):
        for raw, expected in [('0', '0件'), ('0件', '0件'), ('二つまで', '二つまで'), (_LIMIT, '2件くらい')]:
            assert short._theme(_THEME, question, raw)[-1] == expected
        for raw in ('友達は2件', '2件済ませました', '1時間', '3件。訂正、「4件」ではなく「2件」です。'):
            assert short._theme(_THEME, question, raw) is None
    assert short._theme(_THEME, _LEAD + '何時に出かけますか？', '0件') is None


@pytest.mark.parametrize('condition,clock', [
    ('21時までに帰宅していたいです。', '21時'),
    ('夜の９時半までに家に着いていたいです。', '夜9時半'),
    ('午後の8時30分までに帰宅したいです。', '午後8時30分'),
    ('20:30までに家に帰っておきたい。', '20時30分'),
    ('22時までに帰宅する。訂正、午後9時半までには自宅に戻っていたいです。', '午後9時半'),
])
def test_home_by_then_is_a_wish_in_each_scenario(condition, clock):
    limits = ('明日までに返事をする。', condition)
    result = propose(limits, wish=DINNER)
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    actions = {}
    for row in stored['safe_projection']['scenarios']:
        text = row['nodes'][-2]['visible_label']
        assert text in stored['content_text'] and clock + 'までに' in text and '明日までに' in text
        assert '希望' in text and '22時' not in text and text.count('？') == 1
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        actions[row['visible_label']] = text
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=route_source('selected', ref),
            saved_at='2026-12-27T04:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(actions) == 3 and '帰ってからの時間を' in actions['休む時間を残す自分']
    conflict = propose(limits, action='23時に帰宅します。', wish=DINNER)
    assert conflict.status is EngineStatus.QUESTION_PENDING and '希望' in conflict.clarification_request['prompt_private']


def test_spoken_hour_keeps_earlier_cards_and_rejects_a_late_return(monkeypatch):
    limits = ('今日中に返事をする。', '夜の９時半までに家に着いていたいです。')
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', tuple(if_route._RETURN_BY_THEN))
        old = propose(limits, wish=DINNER).artifact.to_storage()
    assert '夜9時半' not in old['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    late = propose(limits, action='夜の10時に家に帰ります。', wish=DINNER)
    assert late.status is EngineStatus.QUESTION_PENDING and '希望' in late.clarification_request['prompt_private']


def test_earlier_home_card_keeps_its_original_reading(monkeypatch):
    limits = ('明日までに返事をする。', '21時までに帰宅していたいです。')
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', tuple(if_route._RETURN_ARRIVALS))
        stored = propose(limits, wish=DINNER).artifact.to_storage()
    assert '21時' not in stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('other', ['友人は21時までに帰宅していたい。', '21時までに帰宅していたかった。',
                                   '21時までに家に帰っておきたいわけではない。'])
def test_avoid_assuming_a_current_home_wish(other):
    result = propose((other,), wish=DINNER)
    for row in result.artifact.to_storage()['safe_projection']['scenarios']:
        assert '21時' not in row['nodes'][-2]['visible_label']
