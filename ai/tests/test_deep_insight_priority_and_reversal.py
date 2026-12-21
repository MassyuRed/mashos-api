"""A change of plan can explain a reply without becoming a general preference."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from test_analysis_cumulative import OWNER
from test_deep_insight_answer_history import _execute

from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_decisions import task_replies
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

SOURCE = '私は友人から撮影と司会を頼まれた。両方断った。その後、司会だけ引き受けた。'
QUESTION = '撮影と司会をいったん断ったあと、司会だけ引き受けたのはなぜですか？'
BODY = 'すべてを済ませる時間がなければ、どの用事を優先するかはどう決めますか？'
THEME = 'その日の予定が急に変わったとき、' + BODY


def test_old_and_new_prompts_bind_the_same_final_reply():
    choice, = task_replies(SOURCE)
    assert choice.question == QUESTION
    start = SOURCE.index('その後')
    for question in [QUESTION, QUESTION.replace('あと、', 'あと、その後に')]:
        assert short._decision(SOURCE, question, start, len(SOURCE)-1) == ('友人', '司会', 'その後引き受けた')
    assert not short._decision(SOURCE, QUESTION.replace('司会だけ', '撮影だけ'), start, len(SOURCE)-1)


@pytest.mark.parametrize('words', ['妹の予定が変わりました。', '先約がなくなりませんでした。', '予定が変わるかもしれません。', '先約がなくなりました。訂正。'])
def test_unconfirmed_change_does_not_explain_an_answer(words):
    assert not short._reason(words)


def test_changed_plans_do_not_turn_a_priority_into_a_past_action(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    current, _, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='その後、司会だけ引き受けた', record_text=SOURCE,
        record_target='司会だけ引き受けたのはなぜ', theme_name='日々の過ごし方', scene='changed_plans',
        theme_body=BODY, answers_by_lane=[('records', '先約がなくなりました。'), ('theme', '期限が近いものです。')])
    assert set(answers.values()) == {(QUESTION, '先約がなくなりました。'), (THEME, '期限が近いものです。')}
    for tier in ('plus', 'premium', 'plus'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        text = view['content_text']
        assert '司会はいったん断りましたが、その後引き受けました。返事を変えたのは、先約がなくなったからです。' in text
        assert '優先したい用事は「期限が近いもの」です。' in text
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        link, = view['meta']['edges']
        assert nodes[link['from_ref']]['explanation'] == '先約がなくなりました。'
        assert nodes[link['to_ref']]['explanation'] == SOURCE
        assert '期限' not in link['explanation']
