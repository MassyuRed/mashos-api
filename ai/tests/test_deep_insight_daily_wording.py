"""Read daily decisions and estimates with the wording the owner actually answered."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_EDITING_FORMS, THEME_SCENES, THEME_SCENE_WORDING, _EARLIER_DAILY_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_CLAUSE = '私は犬の散歩を引き受けました'
_CITATION = f'「{_CLAUSE}」と書いていましたが、'
_THEME = '日々の過ごし方'
_KEY = _THEME, 'week', 'boundary'
_INTRO = THEME_SCENES[_THEME]['week'] + '、'


@pytest.mark.parametrize('earlier', [False, True])
def test_daily_answers_keep_their_exact_questions_in_both_maps(choice_sql_source, monkeypatch, earlier):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')

    def previous(db, call, answers):
        for qid, (_, answer) in answers.items():
            old = (_CITATION + '引き受ける決め手になったのは何でしたか？' if answer == '時間が空きました。'
                   else _INTRO + _EARLIER_DAILY_BODIES[_KEY])
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = (old, answer)

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CLAUSE, record_target='そのとき、何が決め手になりましたか？',
        scene='week', theme_name=_THEME, theme_angle='boundary', theme_body=THEME_EDITING_FORMS[_KEY],
        answers_by_lane=[('records', '時間が空きました。'), ('theme', '3')], before_map=previous if earlier else None)
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['description'] == '犬の散歩を引き受けました。決め手になったのは、時間が空いたことです。'
        assert preference['description'] == '一日に無理なくこなせそうな用事の目安は「3件」です。'
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        pref_ref, = preference['node_refs']
        for ref, expected in ((edge['from_ref'], '時間が空きました。'), (pref_ref, '3')):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, original = answers[item['id']]
            assert original == expected == item['memo']
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q
            assert item['deep_insight'] == dict(question_text=q, answer_text=expected)


@pytest.mark.parametrize('key,earlier', _EARLIER_DAILY_BODIES.items())
def test_previous_daily_drafts_keep_the_target_and_ask_a_single_question(key, earlier):
    theme, scene, angle = key
    intro = THEME_SCENES[theme][scene] + '、'
    expected = THEME_SCENE_WORDING.get(key, THEME_SCENES[theme][scene]) + '、' + THEME_EDITING_FORMS[key]
    assert expected != intro + earlier
    assert THEME_DISPLAY_WORDING_CORRECTIONS[theme, intro + earlier] == expected
    for body in (earlier, THEME_EDITING_FORMS[key]):
        result, calls = theme_run(theme, body, choose_theme=select_theme_angle(scene, angle))
        assert result.candidate.text == expected and expected.count('？') == 1
        assert calls[-1][1]['answer_kind'] == angle


@pytest.mark.parametrize('task,act,verb,action', [
    ('町内会の掃除', '断りました', '断る', '断った'),
    ('夕食の支度', '引き受けました', '引き受ける', '引き受けた'),
])
def test_shorter_decision_prompt_still_requires_the_right_action_and_quote(task, act, verb, action):
    text = f'私は{task}を{act}'
    lead = f'「{text}」と書いていましたが、'
    result, _ = run(material(source(text + '。')), ask(quote=text), 'そうしたのはなぜですか？')
    assert result.candidate.text == lead + 'そのとき、何が決め手になりましたか？'
    for prompt in (result.candidate.text, lead + verb + '決め手になったのは何でしたか？'):
        assert short._decision(text, prompt, 0, len(text)) == ('', task, action)
        assert not short._decision(text, prompt, 2, len(text))
        assert not short._decision(text, prompt.replace(task, '皿洗い'), 0, len(text))


@pytest.mark.parametrize('quote', ['授業に間に合った', '終電に間に合った', '最終バスに間に合いました'])
def test_on_time_prompt_asks_about_the_circumstances(quote):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{quote}」と書いていましたが、間に合った理由を振り返ると、何が思い浮かびますか？'


def test_sleep_goal_is_a_personal_estimate_only_when_the_question_asks_for_it():
    key = _THEME, 'sleep', 'boundary'
    for body in (_EARLIER_DAILY_BODIES[key], THEME_EDITING_FORMS[key]):
        q = THEME_SCENES[_THEME]['sleep'] + '、' + body
        for bedtime in ('２３時半', '午後10時', '22時30分ごろ'):
            assert short._theme(_THEME, q, bedtime + 'です。') == ('翌朝に予定があるとき', '寝たい時刻の目安', bedtime)
            assert not short._theme(_THEME, _INTRO + THEME_EDITING_FORMS[_KEY], bedtime)
        for other in ('23', '25時', '23時60分', '午後20時', '23時に寝た', '友人は23時', '7時間'):
            assert not short._theme(_THEME, q, other)
