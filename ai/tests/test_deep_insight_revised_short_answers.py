"""Retain the correction in the evidence, and use the corrected answer in the map."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS, THEME_SCENES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_RECORD = '私は同僚から案内と発表を頼まれた。案内は引き受けた。発表は断った。'
_QUESTION = '同僚から案内と発表を頼まれたとき、発表を断ったのはなぜですか？'
_REASON = '経験がなかったからです。訂正、練習する時間がなかったからです。'
_THEME = '日々の過ごし方'
_BODY = THEME_EDITING_FORMS[_THEME, 'changed_plans', 'priority']
_PROMPT = THEME_SCENES[_THEME]['changed_plans'] + '、' + _BODY
_PRIORITY = '重要度です。訂正、相手の都合です。'


@pytest.mark.parametrize('reason,priority', [
    (_REASON, _PRIORITY),
    ('先約があったからです。訂正、' + _REASON, '期限が近いものです。訂正、' + _PRIORITY),
    ('経験がなかったからではなく、練習する時間がなかったからです。', '重要度じゃなくて、相手の都合です。'),
])
def test_answer_revisions_are_separate_from_one_another_and_the_source(
        choice_sql_source, monkeypatch, reason, priority):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, record_text=_RECORD, quote='発表は断った',
        record_target='発表を断った', scene='changed_plans', theme_name=_THEME, theme_body=_BODY,
        answers_by_lane=[('records', reason), ('theme', priority)])
    assert set(answers.values()) == {(_QUESTION, reason), (_PROMPT, priority)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        assert view['content_text'] == saved['content_text']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record'
        assert decision['description'] == '発表を断りました。決め手になったのは、練習する時間がなかったことです。'
        assert preference['scope'] == 'self_report'
        assert preference['description'] == '優先する用事を選ぶ基準は「相手の都合」です。'
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        link, = view['meta']['edges']
        assert link['explanation'] == decision['description']
        assert nodes[link['to_ref']]['explanation'] == _RECORD
        assert nodes[link['from_ref']]['title'] == '練習する時間がなかった'
        labels = view['content_text'] + ''.join(n['title'] for n in nodes.values())
        assert not any(word in labels for word in ('経験', '重要度', '期限', '先約'))
        pref_ref, = preference['node_refs']
        assert nodes[pref_ref]['node_kind'] == 'SELF_POSITION'
        assert '相手の都合' in nodes[pref_ref]['title']
        for ref, expected in ((link['from_ref'], reason), (pref_ref, priority)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, original = answers[item['id']]
            assert original == expected == nodes[ref]['explanation'] == item['memo']
            assert item['deep_insight'] == dict(question_text=q, answer_text=expected)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['answer_text'] == original


@pytest.mark.parametrize('answer', [
    '同僚は時間がなかったからです。訂正、体力がなかったからです。',
    '経験がなかったからです。訂正、友人は時間がなかったからです。',
    '時間がなかったからです。訂正、経験がなかったかもしれません。',
    '経験がなかったからです。訂正、違います。訂正、時間がなかったからです。',
    '経験がなかったからです。訂正、時間がなかったからではありません。',
    '経験がなかったからです。時間がなかったからです。',
    '経験がなかったからです。訂正します。',
    '経験がなかったからです。訂正、相手の都合です。',
    '経験がなかったからではなく、練習する時間がなかったからでもありません。',
    '先約があったからではなく、時間がなかったからではなく、仕事が入ったからです。',
    '友人は経験がなかったからではなく、練習する時間がなかったからです。',
])
def test_unresolved_revisions_do_not_give_a_decision_a_reason(answer):
    assert not short._reason(answer)


@pytest.mark.parametrize('answer', [
    '重要度です。訂正、同僚は相手の都合です。',
    '先方は重要度です。訂正、相手の都合です。',
    '重要度です。訂正、たぶん相手の都合です。',
    '重要度です。相手の都合です。',
    '重要度です。訂正、経験がなかったからです。',
    '重要度です。訂正、相手の都合です。訂正、取り消します。',
    '重要度じゃなくて、相手の都合だと思います。',
])
def test_revised_theme_answer_must_still_answer_the_original_question(answer):
    assert not short._theme(_THEME, _PROMPT, answer)


def test_issued_question_still_controls_the_unit_and_scope_after_a_correction():
    question = THEME_SCENES[_THEME]['week'] + '、' + THEME_EDITING_FORMS[_THEME, 'week', 'boundary']
    answer = '3件です。訂正します。2です。'
    assert short._theme(_THEME, question, answer)[2] == '2件'
    assert not short._theme(_THEME, _PROMPT, answer)
    assert not short._theme(_THEME, '例えば、' + question, answer)
    assert not short._theme('自分の価値観', _PROMPT, _PRIORITY)


def test_split_answer_witnesses_must_cover_the_entire_correction_in_order():
    allowed = ('RECORDED', 'PERSON_JUDGMENT')
    a, b = [('RECORDED', '経験がなかったからです。'), ('PERSON_JUDGMENT', '訂正、練習する時間がなかったからです。')]
    assert short._covered_answer(_REASON, [a, b], allowed)
    for proof in ([a], [b], [b, a], [a, b, b], [a, (None, b[1])], [a, (b[0], b[1][3:])]):
        assert not short._covered_answer(_REASON, proof, allowed)
