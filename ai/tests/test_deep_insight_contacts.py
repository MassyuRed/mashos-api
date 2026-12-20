"""Bind a question to the right recipient without inventing what either person said."""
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


def test_two_answers_about_a_scholarship_retain_the_correct_advisers_in_both_plans(choice_sql_source, monkeypatch):
    db = choice_sql_source
    quote = '奨学金について先生に相談してから、両親に相談した'
    question = '両親に相談したのは、どんな理由からですか？'
    theme_body = '誰かに頼ろうと思う決め手は何ですか？'
    premium, call, answers = _save_deep_answers(
        db, monkeypatch, quote=quote, record_target=question, scene='asking_help', theme_body=theme_body,
        answers_by_lane=[
            ('theme', '奨学金について悩んだ。申請の条件を知りたかったので、先生に相談した。'),
            ('records', '奨学金について悩んだ。家計の状況を知りたかったので、両親に相談した。'),
        ])
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert plus['report_id'] == premium['report_id']
    assert '申請の条件を知りたかったので、先生に相談しました。' in plus['content_text']
    assert '家計の状況を知りたかったので、両親に相談しました。' in plus['content_text']
    assert '先生に相談したのは、申請の条件を知りたかったからです。' in premium['content_text']
    assert '両親に相談したのは、家計の状況を知りたかったからです。' in premium['content_text']
    for tier, current in [('plus', plus), ('premium', premium)]:
        assert current['map_subscription_tier'] == tier
        axis, = current['meta']['overview']['primary_structures']
        assert axis['title'] == '奨学金について相談した相手'
        first, last = current['meta']['nodes']
        assert [first['title'], last['title']] == ['先生に相談した', '両親に相談した']
        remaining = answers.copy()
        for node, body, reason in [(first, theme_body, '申請の条件を知りたかった'), (last, question, '家計の状況を知りたかった')]:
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
    ('人間関係', 'asking_help', 'cue', '誰に頼むか決める前に、相手の状況について何を確かめたいですか？'),
    ('自分の価値観', 'keepsake', 'boundary', '残すとしたら、保管するためにどれくらいのスペースを空けられますか？'),
    ('仕事・学び', 'handover', 'boundary', '引き継ぎのあとも手伝うとしたら、どこまでなら無理なく対応できますか？'),
    ('日々の過ごし方', 'library', 'first_action', '読みたい本を見つけるために、最初に何をしますか？'),
    ('これからのこと', 'change_place', 'priority', 'いくつか候補があれば、どんな点を重視して選びますか？'),
])
def test_edited_question_keeps_the_saved_scope_and_response(theme, scene, angle, body):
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
    ('奨学金について先生に相談してから、両親に相談した', '両親に相談した', '両親に相談したのは、どんな理由からですか？'),
    ('先輩に相談した後、友人にも相談しました', '友人にも相談しました', '友人にも相談したのは、どんな理由からですか？'),
    ('まず上司に連絡して、次に同僚に連絡した', '次に同僚に連絡した', '同僚に連絡したのは、どんな理由からですか？'),
    ('担当者に質問してから、先生にも質問できた', '先生にも質問できた', '先生にも質問できたきっかけは何でしたか？'),
    ('上司に報告したが、課長には報告しなかった', '課長には報告しなかった', '課長には報告しなかったのは、どんな事情からですか？'),
    ('友人に電話したあとで、家族に電話しました', '家族に電話しました', '家族に電話したのは、どんな理由からですか？'),
])
def test_last_recipient_is_named_with_the_same_action_and_polarity(text, clip, body):
    rows = material(source(None, action=text + '。'))
    for citation in (text, clip):
        plan = ask(source='r1.action', quote=citation)
        result, calls = run(rows, plan, 'そうしたのはなぜですか？')
        assert result.candidate.text == f'「{text}」と書いていましたが、{body}'
        assert calls[1][1]['quote'] == calls[-1][1]['citation'] == text and calls[-1][1]['body'] == body
        rejected, _ = run(rows, plan, 'そうしたのはなぜですか？',
                          reading={'verdict': 'reject', 'reason': 'already_answered'})
        assert rejected.candidate is None


@pytest.mark.parametrize('text,clip', [
    ('先生に相談した後、両親に相談した', '先生に相談した'),
    ('先輩は先生に相談した後、両親に相談した', '両親に相談した'),
    ('先輩に相談してから、友人が両親に相談した', '両親に相談した'),
    ('先輩に相談してから、両親に相談したわけではない', '両親に相談した'),
    ('先輩に相談した後、友達から相談された', '友達から相談された'),
    ('先生に相談してから、両親に相談したと聞いた', '両親に相談した'),
])
def test_first_contact_another_speaker_and_a_report_do_not_supply_the_later_contact(text, clip):
    result, _ = run(material(source(text + '。')), ask(quote=clip), 'そうしたのはなぜですか？')
    assert not result.candidate


@pytest.mark.parametrize('reason', ['費用を確かめたかったから。', '家計の状況を知りたかったからです。帰りに買い物をした。'])
def test_avoid_reasking_why_the_writer_contacted_the_second_person(reason):
    text = '先輩に相談してから、両親に相談した。'
    for row in (source(text + reason), source(text, action=text + reason)):
        result, calls = run(material(row), ask(quote='両親に相談した'), 'そうしたのはなぜですか？')
        assert result.plan_rejection_reason == 'known_reason' and not result.candidate and len(calls) == 1
