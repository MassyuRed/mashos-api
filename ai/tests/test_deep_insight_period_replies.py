"""A period accepted once does not state a recurring limit."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine import deep_insight_decisions as decisions
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


_THEME = '人間関係'
_OLD_BODY = '頼まれたことのうち、どの範囲なら無理なく自分でできそうですか？'
_THEME_Q = '人から頼み事を受けたとき、どこまでなら自分で無理なく引き受けられそうですか？'
_OLD_THEME_Q = '人から頼み事を受けたとき、' + _OLD_BODY
_PREFERENCE = '自分の予定を変えずに済む範囲です。'
_CASES = [
    ('同僚から受付を頼まれた。午前だけ引き受けた。', '午前だけ引き受けた',
     '同僚から受付を頼まれたとき、午前だけ引き受けたのはなぜですか？',
     '午後に先約があったからです。', '受付を午前だけ引き受けました。'),
    ('先輩から写真撮影を頼まれた。午後だけ引き受けた。', '午後だけ引き受けた',
     '先輩から写真撮影を頼まれたとき、午後だけ引き受けたのはなぜですか？',
     '午前中は授業があったからです。', '写真撮影を午後だけ引き受けました。'),
]


@pytest.mark.parametrize('record,quote,prompt,reason,action', _CASES)
def test_issued_time_limited_reply_and_future_preference_have_distinct_evidence(
        choice_sql_source, monkeypatch, record, quote, prompt, reason, action):
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=quote, record_text=record, record_target=prompt,
        theme_name=_THEME, scene='favors', theme_angle='boundary', theme_body=_OLD_BODY,
        answers_by_lane=[('records', reason), ('theme', _PREFERENCE)])
    assert set(answers.values()) == {(prompt, reason), (_THEME_Q, _PREFERENCE)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert preference['description'] == '自分の予定を変えずに済む範囲なら、頼み事を引き受けられそうです。'
        assert action + reason in decision['description']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert nodes[edge['to_ref']]['explanation'] == record
        for ref, expected in ((edge['from_ref'], reason), (preference['node_refs'][0], _PREFERENCE)):
            evidence = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, evidence)
            question, original = answers[item['id']]
            assert original == expected == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=question, answer_text=expected)


def test_already_issued_questions_preserve_the_same_limit():
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _OLD_THEME_Q] == _THEME_Q
    for q in (_OLD_THEME_Q, _THEME_Q):
        assert short._theme(_THEME, q, _PREFERENCE)[-1] == _PREFERENCE.removesuffix('です。')
        for bad in ('自分の予定を変えずに済む範囲だった。', '同僚の予定を変えずに済む範囲です。', '午後に先約があったからです。'):
            assert not short._theme(_THEME, q, bad)


def test_do_not_ask_about_an_unrecorded_refusal_or_borrow_a_different_time():
    record, quote, prompt, _, _ = _CASES[0]
    reply, = decisions.task_replies(record)
    assert not reply.matches('引き受けた')
    result, calls = run(material(source(record)), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == prompt
    assert calls[-1][1]['citation'] == quote
    start = record.index(quote)
    for bad in ('午後を断った', '午後だけ引き受けた', '引き受けた'):
        assert not short._decision(record, prompt.replace(quote, bad), start, start + len(quote))
    assert not decisions.task_replies(record.replace(quote, '午後に先約があったので、' + quote))


@pytest.mark.parametrize('record,quote,prompt,reason,action', _CASES)
def test_previous_wording_and_route_reason_are_bound_to_the_entire_period(record, quote, prompt, reason, action):
    previous = f'「{quote}」と書いていましたが、そのとき、何が決め手になりましたか？'
    start = record.index(quote)
    target = short._decision(record, previous, start, start + len(quote))
    assert target == short._decision(record, prompt, start, start + len(quote))
    assert short._record_reasons(previous, reason) == short._record_reasons(prompt, reason)
    decision = dict(title=target[1] + 'を' + target[2], explanation=record)
    why = dict(title=reason.removesuffix('からです。'), explanation=reason)
    assert short.matches_reply_reason(decision, why, '返事の決め手')
    assert not short.matches_reply_reason(dict(decision, title=target[1] + 'を引き受けた'), why, '返事の決め手')
    assert not short.matches_reply_reason(decision, why, '判断の決め手')
    for field in ('emlis_open_question', 'emlis_skipped_question'):
        prior = material(source(record, **{field: previous}))
        assert not run(prior, ask(quote=quote), 'そうしたのはなぜですか？')[0].candidate
