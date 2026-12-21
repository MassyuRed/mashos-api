"""The full later reply can be shorter than six characters. A budget is a self-report."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_EDITING_FORMS,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_REQUEST = '私は友達から合唱祭の伴奏を頼まれた。'
_PAUSE = '家族に相談したかったので、返事はいったん保留した。'
_LATER = '友達から合唱祭の伴奏を頼まれて返事を保留したあと、'
_REPAIR = '長く使った道具を直すか買い替えるか迷ったとき、修理代はいくらまでなら出せそうですか？'
_REASON = '授業と重なっていたからです。'
_LIMIT = '3,000円までです。'


@pytest.mark.parametrize('hold', ['返事をいったん保留した', '返事はいったん保留した', '一度返答を保留にした'])
@pytest.mark.parametrize('when,spoken', [
    ('翌朝', '翌朝'), ('翌日', '翌日に'), ('翌週', '翌週に'), ('後日', '後日'),
    ('翌日の朝', '翌日の朝に'), ('次の日の朝', '次の日の朝に'),
])
def test_declining_after_a_known_reason_for_waiting(hold, when, spoken):
    clause = when + '断った'
    text = _REQUEST + '家族に相談したかったので、' + hold + '。' + clause + '。'
    question = _LATER + spoken + '断ったのはなぜですか？'
    for part in ('断った', clause):
        result, calls = run(material(source(text)), ask(quote=part), 'そうしたのはなぜですか？')
        assert calls[0][1]['decision_candidate']['quote'] == calls[-1][1]['citation'] == clause
        assert result.candidate.text == calls[-1][1]['question'] == question
        receipt = result.candidate.receipt
        assert text[receipt['start']:receipt['end']] == clause
    for field in ('emlis_open_question', 'emlis_skipped_question'):
        prior = question.replace('なぜ', 'どうして').replace('翌日の朝に', '翌朝').replace('次の日の朝に', '翌朝')
        rows = material(source(text, **{field: prior}))
        assert not run(rows, ask(quote=clause))[0].candidate


@pytest.mark.parametrize('text', [
    '翌朝断った。', _REQUEST + '翌朝断った。', _PAUSE + '翌朝断った。',
    _REQUEST + _PAUSE + '弟が翌朝断った。', _REQUEST + _PAUSE + '翌朝断ったわけではない。',
    _REQUEST + _PAUSE + '翌朝断ったと聞いた。', _REQUEST + _PAUSE + '翌朝断った。訂正。まだ迷っている。',
    _REQUEST + _PAUSE + '翌朝断った。翌朝断った。', _REQUEST + _PAUSE + '翌朝、授業があったので断った。',
])
def test_short_clip_cannot_stand_in_for_a_missing_or_explained_stage(text):
    for part in ('断った', '翌朝断った'):
        result, calls = run(material(source(text)), ask(quote=part), 'そうしたのはなぜですか？')
        assert not result.candidate
        assert 'decision_candidate' not in calls[0][1]


@pytest.mark.parametrize('theme,scene,topic', [
    ('自分の価値観', 'repair', '修理代'), ('日々の過ごし方', 'shopping', '上乗せ'),
    ('人間関係', 'thanks', 'お礼の品'), ('自分の価値観', 'shared_cost', '多めに払う'),
])
def test_a_yen_limit_matches_only_the_original_budget_prompt(theme, scene, topic):
    body = THEME_EDITING_FORMS[theme, scene, 'boundary']
    result, calls = theme_run(theme, body, choose_theme=select_theme_angle(scene, 'boundary'))
    assert calls[-1][1]['body'] == body
    prompt = result.candidate.text
    earlier = [q for (name, q), corrected in THEME_DISPLAY_WORDING_CORRECTIONS.items()
               if name == theme and corrected == prompt]
    for question in [prompt, *earlier]:
        for limit in ('０円', '3,000円まで', '１，５００円くらい', '三千円', '２万円', '一万二千円ぐらい', '5千円以内'):
            title, label, value = short._theme(theme, question, limit + 'です。')
            assert topic in label and value == limit
        assert short._theme(theme, question, '五千円ではなく、千円です。')[2] == '千円'
        for answer in ('3,000', '30,00円', '千千円', '5ドル', '3千円払いました。', '母は千円です。', '千円ではありません。'):
            assert not short._theme(theme, question, answer)
        assert not short._theme(theme, '例えば、' + question, _LIMIT)
        assert not short._theme('これからのこと', question, _LIMIT)


@pytest.mark.parametrize('body', ['贈り物には、いくらまでなら無理なく使えますか？', '無理なく贈り物に使える金額の上限は、いくらまでですか？'])
def test_gift_limit_is_distinct_from_criteria_for_dividing_up_a_budget(body):
    theme = '自分の価値観'
    result, _ = theme_run(theme, body, choose_theme=select_theme_angle('useful_gift', 'boundary'))
    assert short._theme(theme, result.candidate.text, _LIMIT) == (
        '贈り物を選ぶとき', '贈り物に無理なく使えそうな金額の目安', '3,000円まで')
    criteria = '限られた予算を何に使うか決めるとき、一つの使い道にいくらまで回すか、何を目安に決めますか？'
    assert not short._theme(theme, criteria, _LIMIT)


@pytest.mark.parametrize('pause,clause', [
    (_PAUSE, '翌朝断った'),
    (_PAUSE.replace('返事は', '返事を'), '翌朝、断った'),
])
def test_decline_and_budget_survive_issue_save_and_reread(choice_sql_source, monkeypatch, pause, clause):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    text = _REQUEST + pause + clause + '。'
    prompt = _LATER + '翌朝断ったのはなぜですか？'
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=clause, record_text=text, record_target=prompt,
        theme_name='自分の価値観', scene='repair', theme_angle='boundary',
        theme_body=THEME_EDITING_FORMS['自分の価値観', 'repair', 'boundary'],
        answers_by_lane=[('records', _REASON), ('theme', _LIMIT)])
    assert set(answers.values()) == {(prompt, _REASON), (_REPAIR, _LIMIT)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, estimate = view['meta']['overview']['primary_structures']
        assert decision['description'] == 'いったん返事を保留し、翌朝、合唱祭の伴奏を断りました。決め手になったのは、授業と重なっていたことです。'
        assert estimate['scope'] == 'self_report' and estimate['description'] == '修理代として出せそうな金額の目安は「3,000円まで」です。'
        assert all(s['description'] in view['content_text'] for s in (decision, estimate))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        link, = view['meta']['edges']
        assert link['explanation'] == decision['description']
        assert nodes[link['to_ref']]['explanation'] == text
        assert nodes[link['to_ref']]['title'].endswith('翌朝断った')
        for ref, expected in ((link['from_ref'], _REASON), (estimate['node_refs'][0], _LIMIT)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert nodes[ref]['explanation'] == expected == a
            assert item['deep_insight'] == dict(question_text=q, answer_text=a)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q
