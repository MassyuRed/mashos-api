"""An assignment and a hypothetical interruption have separate answer evidence."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_THEME = '仕事・学び'
_LEAD = THEME_SCENES[_THEME]['interrupt'] + '、'
_OLD = 'その場で対応するなら、どれくらいの時間を使えそうですか？'
_NEW = 'その場で答えるなら、何分くらいまで時間を取れそうですか？'
_CHECK = '担当範囲と作業時間を確認してから引き受けた'
_RECORD = '私は同僚から交流会の司会を頼まれた。' + _CHECK + '。'
_ASK = '同僚から交流会の司会を頼まれ、担当範囲と作業時間を確認したあと、引き受ける決め手になったのは何でしたか？'
_ANSWER = '15分。訂正、「15分」ではなく「10分」です。'


def test_work_details_and_interrupt_answers_reopen(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='interrupt', theme_angle='boundary', theme_body=_OLD,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', _ANSWER)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    decision, wish = current['meta']['overview']['primary_structures']
    assert '担当範囲と作業時間を確認したあと、交流会の司会を引き受けました' in decision['description']
    assert '予定が空いていたこと' in decision['description']
    assert wish['scope'] == 'self_report' and 'その場で答えるなら取れそうな時間の目安は「10分」' in wish['description']
    assert '15分' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _LEAD + _NEW)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == dict(question_text=q, answer_text=a)


@pytest.mark.parametrize('details', ['担当範囲と作業時間', '作業内容と締め切り', '担当内容と期限', '作業量と日程'])
@pytest.mark.parametrize('reply,verb', [('引き受けた', '引き受ける'), ('断った', '断る')])
def test_ask_about_the_reply_without_assigning_a_reason(details, reply, verb):
    record = _RECORD.replace('担当範囲と作業時間', details).replace('引き受けた', reply)
    result, calls = run(material(source(record)), ask(quote=reply), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('担当範囲と作業時間', details).replace('引き受ける', verb)
    assert calls[-1][1]['personal_decision']['判断の理由'] == []
    assert calls[-1][1]['citation'] == details + 'を確認してから' + reply


@pytest.mark.parametrize('details', ['担当範囲と兄が作業時間', '作業時間と断る理由', '担当範囲と友人の予定'])
def test_unbound_checks_do_not_establish_a_reply(details):
    record = _RECORD.replace('担当範囲と作業時間', details)
    _, calls = run(material(source(record)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1]


@pytest.mark.parametrize('draft', [_OLD, _NEW])
def test_interrupt_has_one_explicit_unit_and_preserves_old_answers(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('interrupt', 'boundary'))
    assert result.candidate.text == _LEAD + _NEW and calls[-1][1]['body'] == _NEW
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _LEAD + _OLD] == _LEAD + _NEW
    assert short._theme(_THEME, _LEAD + _OLD, '10') is None
    assert short._theme(_THEME, _LEAD + _NEW, '10')[-1] == '10分'
    assert short._theme(_THEME, _LEAD + draft, _ANSWER)[-1] == '10分'
    for text in ('友人は10分', '10分使いました。', '25時間', '1時間60分', '10〜5分',
                 '15分。訂正、「5分」ではなく「10分」です。'):
        assert short._theme(_THEME, _LEAD + draft, text) is None
