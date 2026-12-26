"""A check names the context of a decision. Only the answer supplies its reason."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_decisions import task_replies
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_REQUEST = '私は同僚から文化祭の受付を頼まれた。'
_BASE = '同僚から文化祭の受付を頼まれ、'
_THEME = ('これからのこと', 'community', 'boundary')
_FREQ = '新しい集まりに参加してみたいと思ったとき、月に何回くらいまでなら、無理なく参加できそうですか？'
_ANSWER = '月に3回まで。訂正、「月に3回まで」ではなく「月に2回まで」です。'


@pytest.mark.parametrize('clause,checked,reply', [
    ('家族と予定を確認してから断った', '家族と予定を確認した', '断る'),
    ('家族の予定を確かめてから断った', '家族の予定を確かめた', '断る'),
    ('姉に日程を確認してから断りました', '姉に日程を確認した', '断る'),
    ('自分の予定を調べたあと、引き受けた', '自分の予定を調べた', '引き受ける'),
    ('父と勤務表を見てから、引き受けた', '父と勤務表を見た', '引き受ける'),
    ('自分のシフトを確認してから、引き受けました', '自分のシフトを確認した', '引き受ける'),
])
@pytest.mark.parametrize('split', [True, False])
def test_the_question_identifies_the_decision_and_keeps_who_checked(clause, checked, reply, split):
    text = (_REQUEST if split else _REQUEST[:-2] + 'て、') + clause + '。'
    quote = clause if split else text[:-1]
    result, calls = run(material(source(text)), ask(quote=quote), 'そうしたのはなぜですか？')
    prompt = _BASE + checked + 'あと、' + reply + '決め手になったのは何でしたか？'
    assert result.candidate and result.candidate.text == prompt == calls[-1][1]['question']
    a, b = (result.candidate.receipt[k] for k in ('start', 'end'))
    assert text[a:b] == quote and short._decision(text, prompt, a, b)
    assert not short._decision(text, prompt.replace(checked, '予定を確認した'), a, b)
    assert not short._decision(text, prompt, a + 1, b)


@pytest.mark.parametrize('other', [
    '家族が予定を確認してから断った', '家族と予定を確認してから母が断った', '姉が日程を確認して断った',
    '姉に日程を確認してから断るつもりだ', '弟の予定を確認したから断った', '姉に「日程を確認してから断った」と聞いた',
    '父と勤務表を見てから断ったわけではない', '自分の予定を調べてから断った。訂正、まだ返事はしていない',
])
def test_no_decision_evidence_from_a_different_speaker_or_scope(other):
    assert not task_replies(_REQUEST + other + '。')


@pytest.mark.parametrize('value,expected', [
    (_ANSWER, '月に2回まで'),
    ('月に1回くらいなら参加できそうです。', '月に1回くらい'),
    ('二週間に一度なら無理なく参加できます。', '二週間に一度'),
    (_ANSWER + '訂正、「月に2回まで」ではなく「週に1回」です。', '週に1回'),
])
def test_frequency_is_an_estimate_not_attendance(value, expected):
    assert short._theme(_THEME[0], _FREQ, value)[2] == expected
    generated = _FREQ.replace('なら、', 'なら')
    assert short._theme(_THEME[0], generated, value)[2] == expected
    for changed in (generated.replace('月に', '週に'), generated.replace('参加', '見学'),
                    generated.replace('月に', '月に最低'), generated.replace('無理なく', '')):
        assert not short._theme(_THEME[0], changed, value)


@pytest.mark.parametrize('wrong', [
    '月に4〜1回', '3時間', '母は月に2回', '月に2回参加した', '月に2回なら参加できない', '月に2回かもしれない',
])
def test_wrong_unit_or_qualification_cannot_replace_the_answer(wrong):
    assert not short._theme(_THEME[0], _FREQ, _ANSWER.replace('月に2回まで', wrong))
    assert not short._theme(_THEME[0], _FREQ, _ANSWER.replace('「月に3回まで」', '「月に1回まで」'))


def test_reread_both_lanes_with_the_original_answer_and_the_corrected_label(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    clause = '家族と予定を確認してから断った'
    question = _BASE + '家族と予定を確認したあと、断る決め手になったのは何でしたか？'
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=clause, record_text=_REQUEST + clause + '。', record_target=question,
        theme_name=_THEME[0], scene=_THEME[1], theme_angle=_THEME[2], theme_body=THEME_EDITING_FORMS[_THEME],
        answers_by_lane=[('records', '先約があったからです。'), ('theme', _ANSWER)])
    assert (_FREQ, _ANSWER) in answers.values()
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, estimate = view['meta']['overview']['primary_structures']
        assert decision['description'] == '家族と予定を確認したあと、文化祭の受付を断りました。決め手になったのは、先約があったことです。'
        assert estimate['scope'] == 'self_report'
        assert estimate['description'] == '無理なく参加できそうな頻度は「月に2回まで」です。'
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        assert nodes[edge['to_ref']]['title'] == '家族と予定を確認したあと、文化祭の受付を断った'
        ref, = estimate['node_refs']
        assert '月に2回まで' in nodes[ref]['title'] and '月に3回' not in view['content_text']
        assert nodes[ref]['explanation'] == _ANSWER
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        assert item['deep_insight'] == dict(question_text=_FREQ, answer_text=_ANSWER)
