"""A check before a real reply and a hypothetical wait use distinct sources."""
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

_THEME = '人間関係'
_LEAD = THEME_SCENES[_THEME]['late'] + '、'
_OLD = '相手から連絡がなければ、どれくらい待てそうですか？'
_NEW = '相手から連絡がないままなら、約束の時刻から何分くらい待てそうですか？'
_CHECK = '集合場所と開始時刻を確認した上で引き受けた'
_RECORD = '私は先輩から発表会の受付を頼まれた。' + _CHECK + '。'
_ASK = '先輩から発表会の受付を頼まれ、集合場所と開始時刻を確認したあと、引き受ける決め手になったのは何でしたか？'
_ANSWER = '15分。訂正、「15分」ではなく「10分」です。'


def test_checked_reply_and_wait_reopen(choice_sql_source, monkeypatch):  # noqa: F811
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CHECK, record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='late', theme_angle='boundary', theme_body=_OLD,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', _ANSWER)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    decision, wish = current['meta']['overview']['primary_structures']
    assert '集合場所と開始時刻を確認したあと、発表会の受付を引き受けました' in decision['description']
    assert '予定が空いていたこと' in decision['description']
    assert wish['scope'] == 'self_report' and '相手から連絡がなければ、約束の時刻から待てそうなのは「10分」です。' in wish['description']
    assert '15分' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], _ASK), (wish['node_refs'][0], _LEAD + _NEW)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}


@pytest.mark.parametrize('method,checked', [('確認した上で', '確認した'), ('見直したうえで、', '見直した'), ('見直してから', '見直した')])
@pytest.mark.parametrize('reply,verb', [('引き受けた', '引き受ける'), ('断った', '断る')])
def test_rechecking_before_a_reply(method, checked, reply, verb):
    record = _RECORD.replace('確認した上で', method).replace('引き受けた', reply)
    result, calls = run(material(source(record)), ask(quote=reply), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('確認した', checked).replace('引き受ける', verb)
    assert calls[-1][1]['personal_decision']['判断の理由'] == []
    assert calls[-1][1]['citation'] == '集合場所と開始時刻を' + method + reply


@pytest.mark.parametrize('details', ['担当範囲と兄が作業時間', '作業時間と断る理由', '担当範囲と友人の予定'])
def test_unbound_checks_do_not_establish_a_reply(details):
    record = _RECORD.replace('集合場所と開始時刻', details)
    _, calls = run(material(source(record)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1]


@pytest.mark.parametrize('draft', [_OLD, _NEW])
def test_only_explicit_minutes_supply_a_unit(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('late', 'boundary'))
    assert result.candidate.text == _LEAD + _NEW and calls[-1][1]['body'] == _NEW
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _LEAD + _OLD] == _LEAD + _NEW
    assert short._theme(_THEME, _LEAD + _OLD, '10') is None
    assert short._theme(_THEME, _LEAD + _NEW, '10')[-1] == '10分'
    assert short._theme(_THEME, _LEAD + draft, _ANSWER)[-1] == '10分'
    for text in ('友人は10分', '10分使いました。', '25時間', '1時間60分', '10〜5分',
                 '15分。訂正、「5分」ではなく「10分」です。'):
        assert short._theme(_THEME, _LEAD + draft, text) is None


def test_available_listening_time_is_not_duration_already_spent():
    old = 'その場で、どれくらいの時間なら無理なく話を聴けますか？'
    result, _ = theme_run(_THEME, old, choose_theme=select_theme_angle('listening', 'boundary'))
    lead = THEME_SCENES[_THEME]['listening'] + '、'
    question = result.candidate.text
    assert question == lead + 'その場で無理なく時間を取れるのは、何分くらいですか？'
    for form in (question, lead + "その場で話を聞くとしたら、何分くらいなら無理なく時間を取れそうですか？"):
        for answer in ("15分なら無理なく話を聞けます。", "15分なら取れそうです。"):
            assert short._theme(_THEME, form, answer)[-1] == "15分"
        for answer in ("相手は15分なら聞けます。", "15分なら聞けません。", "15分なら待てそうです。"):
            assert short._theme(_THEME, form, answer) is None
    assert short._theme(_THEME, _LEAD + _NEW, '15分くらいなら待てそうです。')[-1] == '15分くらい'
    assert short._theme(_THEME, question, '20')[-1] == '20分'
    assert short._theme(_THEME, lead + old, '20') is None
    assert short._theme(_THEME, lead + old, '20分')[-1] == '20分'
    for text in ('30分聞いた', '友人が10分', '100時間', '30〜15分', '20分は難しい'):
        assert short._theme(_THEME, question, text) is None
