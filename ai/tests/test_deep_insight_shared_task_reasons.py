"""Keep the two stated reasons bound to one reply and the exact requester."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_reply_changes import _save_deep_answers, sql_script
from test_deep_insight_three_requests import _SAME_JOB


_THEME = '自分の価値観'
_SCENE = '自分の大切な予定が二つ重なったとき、'
_CONTEXT = '同僚から会場の設営を頼まれたとき、'
_OLD_CHOICE = _SCENE + 'どちらを優先するか、何を大切にして決めますか？'
_CHOICE = _SCENE + 'どちらを優先するかは、何を基準に決めますか？'
_OLD_REASON = _CONTEXT + '断る決め手になったのは何でしたか？'
_REASON = _CONTEXT + '断ったのはなぜですか？'
_BOTH = '先約があったし、準備する時間もなかったからです。'
_PRIORITY = '約束した順番と相手の都合です。'


@pytest.mark.parametrize('previous', [False, True])
def test_saved_reasons_are_bound_to_the_answered_request(choice_sql_source, monkeypatch, previous):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')

    def previous_edition(db, call, answers):
        for qid, (q, answer) in answers.items():
            old = {_REASON: _OLD_REASON, _CHOICE: _OLD_CHOICE}[q]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = (old, answer)

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, record_text=_SAME_JOB, quote='会場の設営は断った', record_target=_REASON,
        scene='competing_commitments', theme_name=_THEME, theme_body=_OLD_CHOICE.removeprefix(_SCENE),
        answers_by_lane=[('records', _BOTH), ('theme', _PRIORITY)], before_map=previous_edition if previous else None)
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _OLD_CHOICE] == _CHOICE
    assert set(answers.values()) == {(_OLD_REASON if previous else _REASON, _BOTH),
                                     (_OLD_CHOICE if previous else _CHOICE, _PRIORITY)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        choice, preference = view['meta']['overview']['primary_structures']
        assert '同僚' in choice['title'] and '先輩' not in choice['title']
        assert choice['description'] == ('同僚から頼まれた会場の設営を断りました。'
                                         '理由は、先約があったことと、準備する時間がなかったことです。')
        assert choice['description'] in view['content_text']
        assert preference['description'] == '優先する予定を選ぶ決め手は「約束した順番と相手の都合」です。'
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == choice['description']
        assert nodes[edge['to_ref']]['explanation'] == _SAME_JOB
        assert nodes[edge['to_ref']]['title'] == '同僚から頼まれた会場の設営を断った'
        assert nodes[edge['from_ref']]['title'] == '先約があったことと、準備する時間がなかったこと'
        for ref, expected in ((edge['from_ref'], _BOTH), (preference['node_refs'][0], _PRIORITY)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, original = answers[item['id']]
            assert expected == original == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=q, answer_text=expected)


@pytest.mark.parametrize('text', [
    '同僚は先約があったし、時間がなかったからです。',
    '先約があったし、先輩は時間もなかったからです。',
    '先約があったし、準備する時間もなかったかもしれないからです。',
    '先約があったし、先約もなかったからです。',
    '先約があったし、準備する時間もなかったからではありません。',
    '先約があったし、準備する時間もなかったし、仕事が入ったからです。',
    '先約があったし、予定が変わったのかもしれません。',
    _BOTH + '訂正、違いました。',
])
def test_partial_or_conflicting_reasons_do_not_create_a_link(text):
    assert not short._answer_reasons(text)


def test_a_correction_replaces_the_entire_reason_pair_and_its_witness_must_be_complete():
    for comma in ('、', ',', '，', ''):
        assert short._answer_reasons(_BOTH.replace('、', comma)) == ('先約があった', '準備する時間がなかった')
    assert short._answer_reasons(_BOTH + '訂正、体調が悪かったからです。') == ('体調が悪かった',)
    assert short._answer_reasons('日程が合ったし、時間もあったからです。') == ('日程が合った', '時間があった')
    parts = [('RECORDED', '先約があったし、'), ('RECORDED', '準備する時間もなかったからです。')]
    assert short._covered_answer(_BOTH, parts, ('RECORDED',))
    for subset in (parts[:1], parts[1:], parts[::-1]):
        assert not short._covered_answer(_BOTH, subset, ('RECORDED',))


def test_two_criteria_require_a_matching_question_and_a_complete_self_report():
    for q in (_OLD_CHOICE, _CHOICE):
        assert short._theme(_THEME, q, _PRIORITY)[2] == '約束した順番と相手の都合'
        for text in ('相手の都合と相手の都合です。', '先約と友人の話です。', '重要度と緊急度だと思います。'):
            assert not short._theme(_THEME, q, text)
        assert not short._theme('仕事・学び', q, _PRIORITY)
        assert not short._theme(_THEME, q + '？', _PRIORITY)
    start = _SAME_JOB.index('会場の設営は断った')
    for q in (_OLD_REASON, _REASON):
        assert short._decision(_SAME_JOB, q, start, len(_SAME_JOB) - 1) == ('同僚', '会場の設営', '断った')
        assert not short._decision(_SAME_JOB, q.replace('同僚', '先輩'), start, len(_SAME_JOB) - 1)
