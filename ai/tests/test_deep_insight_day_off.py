"""A polite request and an estimate for a day off keep independent evidence."""
import asyncio

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS,
    THEME_SCENES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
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
_LEAD = THEME_SCENES[_THEME]['rest_day'] + '、'
_OLD = '休める時間を残すには、用事を何件くらいまで入れますか？'
_NEW = '休みの日の予定を立てるとき、' + _OLD
_CHECK = '集合場所を確認してから断った'
_RECORD = '私は友人から展示会の受付をお願いされた。' + _CHECK + '。'
_ASK = '友人から展示会の受付を頼まれ、集合場所を確認したあと、断る決め手になったのは何でしたか？'
_ANSWER = '3件。訂正、「3件」ではなく「2件」です。'


def test_favor_and_day_off_reopen(choice_sql_source, monkeypatch):  # noqa: F811
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='rest_day', theme_angle='boundary', theme_body=_OLD,
        answers_by_lane=[('records', '予定が入っていたからです。'), ('theme', _ANSWER)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    decision, wish = current['meta']['overview']['primary_structures']
    assert '集合場所を確認したあと、展示会の受付を断りました' in decision['description']
    assert '予定が入っていたこと' in decision['description']
    assert wish['scope'] == 'self_report' and '休む時間も取れるように、用事を入れるなら「2件」です。' in wish['description']
    assert '3件' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _NEW)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}


@pytest.mark.parametrize('wording', ['お願いされた。', 'お願いされました。', 'お願いされて、', 'お願いされ、'])
def test_favor_is_a_request_and_not_a_decision(wording):
    record = _RECORD.replace('お願いされた。', wording)
    result, calls = run(material(source(record)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK
    assert calls[-1][1]['personal_decision']['判断の理由'] == []


@pytest.mark.parametrize('claim', ['お願いした。', 'お願いされたそうだ。', 'お願いされた。友人は', 'お願いされていない。'])
def test_no_reply_from_a_different_actor_or_request(claim):
    record = _RECORD.replace('お願いされた。', claim)
    _, calls = run(material(source(record)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1]


def test_number_of_errands_requires_a_count_question():
    result, _ = theme_run(_THEME, _OLD, choose_theme=select_theme_angle('rest_day', 'boundary'))
    assert result.candidate.text == _NEW
    revised, calls = theme_run(_THEME, '休みの日に入れる用事の件数は、何件くらいまでですか？',
                               choose_theme=select_theme_angle('rest_day', 'boundary'))
    assert revised.candidate.text == _NEW and calls[-1][1]['body'] == _OLD
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _LEAD + _OLD] == _NEW
    for question in (_NEW, _LEAD + _OLD):
        for value, expected in [('2', '2件'), ('二つまで', '二つまで'), ('0件', '0件'), (_ANSWER, '2件')]:
            assert short._theme(_THEME, question, value)[-1] == expected
        for item in ('友人は3件', '3件済ませました', '3日', '1件か2時間', '3件。訂正、「4件」ではなく「2件」です。'):
            assert short._theme(_THEME, question, item) is None
    assert short._theme(_THEME, _LEAD + '用事を何件か入れて、いつ休む時間を取りますか？', '2件') is None
