"""A future estimate and the reason for a changed decision must stay separate."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_EDITING_FORMS, THEME_SCENES, THEME_SCENE_WORDING,
    _EARLIER_FUTURE_LIMITS, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_THEME = 'これからのこと'
_BREAK = _THEME, 'break', 'boundary'
_LEAD = THEME_SCENES[_THEME]['break'] + '、'
_NEW = '一週間の休みが取れたら、予定を入れたいのは多くて何日ですか？'
_OLD = _LEAD + _EARLIER_FUTURE_LIMITS[_BREAK]
_CLAUSE = '翌日、案内を断った'
_RECORD = f'私は先輩から受付と案内を頼まれた。受付は断った。案内は引き受けた。{_CLAUSE}。'
_QUESTION = '先輩から頼まれた案内をいったん引き受けたあと、翌日に断ったのはなぜですか？'
_BEFORE = '案内をいったん引き受けたあと、翌日に断る決め手になったのは何でしたか？'
_REASON = '仕事が入ったからです。'
_LIMIT = '3日です。'


@pytest.mark.parametrize('earlier', [False, True])
def test_both_saved_answers_are_used_only_for_their_own_question(choice_sql_source, monkeypatch, earlier):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')

    def previous(db, call, answers):
        for qid, (q, answer) in answers.items():
            old = {_QUESTION: _BEFORE, _NEW: _OLD}[q]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = (old, answer)

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_CLAUSE, record_text=_RECORD, record_target=_QUESTION,
        theme_name=_THEME, scene='break', theme_angle='boundary', theme_body=_EARLIER_FUTURE_LIMITS[_BREAK],
        answers_by_lane=[('records', _REASON), ('theme', _LIMIT)], before_map=previous if earlier else None)
    assert set(answers.values()) == {(_BEFORE if earlier else _QUESTION, _REASON), (_OLD if earlier else _NEW, _LIMIT)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, estimate = view['meta']['overview']['primary_structures']
        assert decision['description'] == '案内はいったん引き受けましたが、翌日断りました。返事を変えたのは、仕事が入ったからです。'
        assert estimate['scope'] == 'self_report' and estimate['title'] == '一週間休めるとしたら'
        assert estimate['description'] == '予定を入れたい日数の目安は「3日」です。'
        assert all(s['description'] in view['content_text'] for s in (decision, estimate))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        link, = view['meta']['edges']
        assert link['explanation'] == decision['description']
        assert nodes[link['to_ref']]['explanation'] == _RECORD
        for ref, expected in ((link['from_ref'], _REASON), (estimate['node_refs'][0], _LIMIT)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert nodes[ref]['explanation'] == expected == a
            assert item['deep_insight'] == dict(question_text=q, answer_text=a)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q


@pytest.mark.parametrize('position,earlier', _EARLIER_FUTURE_LIMITS.items())
def test_written_question_and_reviewer_ask_for_the_same_limit(position, earlier):
    theme, scene, angle = position
    lead = THEME_SCENES[theme][scene] + '、'
    current = THEME_EDITING_FORMS[position]
    expected = THEME_SCENE_WORDING.get(position, THEME_SCENES[theme][scene]) + '、' + current
    assert THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + earlier] == expected
    for body in (earlier, current):
        result, calls = theme_run(theme, body, choose_theme=select_theme_angle(scene, angle))
        assert calls[-1][1]['body'] == current
        assert result.candidate.text == expected
        assert not short._theme(theme, '例えば、' + result.candidate.text, '2')
        assert not short._theme('人間関係', result.candidate.text, '2')


@pytest.mark.parametrize('prompt', [_OLD, _NEW, _LEAD + _PREVIOUS_CONDITIONAL_BODIES[_BREAK]])
def test_week_days_are_a_bounded_preference_not_a_report_of_activity(prompt):
    assert not short._theme(_THEME, _LEAD + THEME_EDITING_FORMS[_BREAK], '3日')
    for answer, expected in [('0', '0日'), ('７日間', '７日'), ('三日くらいです。', '三日くらい'),
                             ('3日です。訂正、2です。', '2日')]:
        assert short._theme(_THEME, prompt, answer) == ('一週間休めるとしたら', '予定を入れたい日数の目安', expected)
    for answer in ('8', '10日', '２件', '2時間', '2つ', '3日間休みました。', '妹は3日です。', '3日ではありません。'):
        assert not short._theme(_THEME, prompt, answer)


@pytest.mark.parametrize('scene,topic', [('several_goals', '始められそうなこと'), ('learning_goal', '学び始められそうなこと'),
                                         ('change_habits', '続けられそうな習慣')])
def test_number_of_things_retains_the_topic_from_the_exact_prompt(scene, topic):
    key = _THEME, scene, 'boundary'
    lead = THEME_SCENES[_THEME][scene] + '、'
    for body in {THEME_EDITING_FORMS[key], _EARLIER_FUTURE_LIMITS.get(key, THEME_EDITING_FORMS[key])}:
        prompt = lead + body
        for amount in ('二つ', '２', '1つまで'):
            _, label, value = short._theme(_THEME, prompt, amount + 'です。')
            assert label.endswith(topic + 'の数') and value == amount
        for answer in ('2日', '2時間', '2つ始めました。', '友人は2つです。'):
            assert not short._theme(_THEME, prompt, answer)


@pytest.mark.parametrize('when', ['翌日', 'その後'])
def test_earlier_reversal_prompts_are_not_reissued_or_bound_to_the_wrong_task(when):
    text = _RECORD.replace('翌日', when)
    clip = _CLAUSE.replace('翌日', when)
    start, end = text.index(clip), len(text)-1
    current = _QUESTION if when == '翌日' else _QUESTION.replace('翌日に', '')
    previous = _BEFORE.replace('翌日', when)
    result, calls = run(material(source(text)), ask(quote=clip), 'そうしたのはなぜですか？')
    assert result.candidate.text == calls[-1][1]['question'] == current
    for prompt in {current, previous, previous.replace('あと、その後に', 'あと、')}:
        selection = short._decision(text, prompt, start, end)
        assert selection == ('先輩', '案内', ('翌日に' if when == '翌日' else 'その後') + '断った')
        assert not short._decision(text, prompt.replace('案内', '受付'), start, end)
        assert not short._decision(text, prompt, start+1, end)
        rows = material(source(text, emlis_skipped_question=prompt))
        assert not run(rows, ask(quote=clip), 'そうしたのはなぜですか？')[0].candidate
