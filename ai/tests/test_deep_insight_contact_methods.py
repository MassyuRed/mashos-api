"""Keep the intended channel, the chosen action, and any later answer separate."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


def test_method_answers_preserve_distinct_reasons_in_one_map(choice_sql_source, monkeypatch):
    db = choice_sql_source
    quote = '兄に電話するつもりだったが、メールを送った'
    question = 'メールを送ったのは、どんな理由からですか？'
    premium, call, answers = _save_deep_answers(
        db, monkeypatch, quote=quote, record_target=question, scene='contact_channel',
        theme_body='どちらにするかは、何を決め手にしますか？',
        answers_by_lane=[
            ('theme', '今日中に返事がほしかったので、兄に電話をかけた。'),
            ('records', '日程を正確に伝えたかったので、兄にメールを送った。'),
        ])
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert plus['report_id'] == premium['report_id']
    expected = {
        '兄に電話をかけた': ('何を決め手にしますか？', '今日中に返事がほしかった'),
        '兄にメールを送った': (question, '日程を正確に伝えたかった'),
    }
    for tier, current in [('plus', plus), ('premium', premium)]:
        assert current['map_subscription_tier'] == tier
        axis, = current['meta']['overview']['primary_structures']
        assert axis['title'] == '兄への連絡方法'
        assert '返事が来た' not in current['content_text'] and '日程を伝えられた' not in current['content_text']
        nodes = current['meta']['nodes']
        assert {node['title'] for node in nodes} == set(expected)
        remaining = answers.copy()
        for node in nodes:
            body, reason = expected[node['title']]
            raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=node['node_ref'])
            item, = maps._project_evidence(OWNER, raw)
            original, answer = remaining.pop(item['id'])
            assert original.endswith(body) and original not in current['content_text']
            assert item['deep_insight'] == dict(question_text=original, answer_text=answer)
            assert node['explanation'] == answer
            assert node['context'] == (['選んだ理由', reason] if tier == 'premium' else [])
            assert reason in axis['description'] and reason in current['content_text']
        assert not remaining


@pytest.mark.parametrize('theme,scene,angle,body', [
    ('人間関係', 'contact_channel', 'cue', '相手に落ち着いて読んだり聞いたりしてもらうために、何を確かめたいですか？'),
    ('自分の価値観', 'risk', 'cue', '試すなら、失敗してもやり直せる条件について何を確かめたいですか？'),
    ('仕事・学び', 'question', 'cue', '質問するとしたら、その前に説明のどの部分を思い返しますか？'),
    ('日々の過ごし方', 'waiting', 'cue', '列の進み方について、何を確かめてから決めますか？'),
    ('これからのこと', 'time_budget', 'first_action', '時間をつくるなら、どの予定から見直しますか？'),
])
def test_theme_does_not_assume_the_user_has_already_made_the_choice(theme, scene, angle, body):
    old = _PREVIOUS_CONDITIONAL_BODIES[theme, scene, angle]
    lead = THEME_SCENES[theme][scene] + '、'
    result, calls = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + body
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == body
    item = HistoryQuestion(id=UUID(int=61), lane='theme', theme=theme, question_text=lead + old,
                           issued_on='2026-12-01', answered_at='2026-12-01T13:00:00+09:00',
                           answer_text='その日の状況によります。')
    assert item.model_dump()['question_text'] == result.candidate.text
    assert item.question_text == lead + old and item.model_dump()['answer_text'] == item.answer_text
    variant = item.model_copy(update={'question_text': '時間があれば、' + item.question_text})
    assert variant.model_dump()['question_text'] == variant.question_text


@pytest.mark.parametrize('text,clip,body', [
    ('兄に電話するつもりだったが、メールを送った', 'メールを送った', 'メールを送ったのは、どんな理由からですか？'),
    ('先輩にメールを送ろうと思ったけど、家族に電話をかけた', '電話をかけた', '家族に電話をかけたのは、どんな理由からですか？'),
    ('友人と直接話すつもりだったが、メールにした', 'メールにした', 'メールにしたのは、どんな理由からですか？'),
    ('メッセージを送ろうとしたけど、結局直接話した', '結局直接話した', '直接話したのは、どんな理由からですか？'),
    ('母に電話する予定でしたが、メッセージを送りました', 'メッセージを送りました', 'メッセージを送ったのは、どんな理由からですか？'),
])
def test_record_question_names_only_the_final_stated_action(text, clip, body):
    rows = material(source(None, action=text + '。'))
    for citation in (text, clip):
        plan = ask(source='r1.action', quote=citation)
        result, calls = run(rows, plan, 'そうしたのはなぜですか？')
        assert result.candidate.text == f'「{text}」と書いていましたが、{body}'
        assert calls[1][1]['quote'] == calls[-1][1]['citation'] == text and calls[-1][1]['body'] == body
        rejected, _ = run(rows, plan, 'そうしたのはなぜですか？',
                          reading={'verdict': 'reject', 'reason': 'already_answered'})
        assert rejected.candidate is None


@pytest.mark.parametrize('reason', ['日程を伝えたかったから。', '後で読み返せるようにしたかったからです。'])
def test_record_question_does_not_repeat_the_reason(reason):
    text = '兄に電話するつもりだったが、メールを送った'
    for quote in [text, 'メールを送った']:
        result, _ = run(material(source(text + '。' + reason)), ask(quote=quote), 'そうしたのはなぜですか？')
        assert result.candidate is None and result.plan_rejection_reason == 'known_reason'


@pytest.mark.parametrize('suffix', ['と聞いた', 'わけではない', 'らしい', 'かもしれない', 'と妹が話した'])
def test_reported_or_denied_contact_is_not_an_action(suffix):
    text = '兄に電話するつもりだったが、メールを送った'
    for quote in [text + suffix, text, 'メールを送った']:
        result, _ = run(material(source(text + suffix + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
        assert result.candidate is None
