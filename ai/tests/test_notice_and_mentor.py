"""Two-recipient notifications are not confirmation requests."""
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_if_contact_methods import propose
from test_analysis_if_routes import EngineStatus, OWNER, if_route, source
from test_deep_insight_question_generation import theme_run,select_theme_angle


_WISH = '展示会の日程を父と兄に知らせたい。'
_RAW = '父にはLINE のメッセージで日程を知らせます。兄には電話で確認を求めます。'
_LEAD = '後輩から作業を手伝ってほしいと言われたとき、'
_CURRENT = '引き受けるとしたら、どこまでにしますか？'


def test_notify_both_without_requesting_confirmation_or_losing_saved_intent():
    result = propose(_RAW, wish=_WISH)
    assert result.status == EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    row = saved['safe_projection']['scenarios'][-1]
    action = row['nodes'][1]['visible_label']
    assert '父にはLINEで日程を知らせ、兄には電話で同じ内容を伝えます。' in action
    assert action in saved['content_text'] and '確認を求め' not in saved['content_text']
    assert _RAW in saved['model_receipt']['raw']
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    ref = row['scenario_ref']
    choice = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected',ref),
        saved_at='2026-12-26T11:09:00+00:00').to_storage()
    assert if_route.from_storage(choice,authenticated_owner_scope=OWNER).to_storage() == choice


@pytest.mark.parametrize('limits', [
    ('父には電話をかけない。','兄には電話をかけない。'),
    ('父にはLINEを使わない。','兄にはメールを送らない。'),
])
def test_no_unwanted_contact_method(limits):
    assert propose(_RAW, wish=_WISH, limits=limits).status == EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('wish', [
    '展示会の日程を父と兄に知らせて確認を求めたい。', '展示会の開催日を父と兄に知らせたい。',
    '展示会の日程を父と祖父に知らせたい。',
])
def test_other_subjects_and_explicit_requests_are_not_rewritten(wish):
    assert _RAW in propose(_RAW, wish=wish).artifact.to_storage()['content_text']


@pytest.mark.parametrize('draft', [
    _CURRENT, 'どこまでなら、自分で作業を引き受けますか？', '後輩の作業を引き受けるとしたら、どこまでにしますか？',
    '後輩の作業のうち、どこまでなら自分で引き受けますか？',
])
def test_mentor_no_repetition_with_compatible_history_and_map(draft):
    result,_ = theme_run('仕事・学び',draft,choose_theme=select_theme_angle('mentor','boundary'))
    assert result.candidate.text == _LEAD + _CURRENT
    item = HistoryQuestion(id=UUID(int=96), lane='theme', theme='仕事・学び',question_text=_LEAD+draft,
        issued_on='2026-12-20', answered_at='2026-12-20T16:00:00+09:00',answer_text='資料の作成までなら大丈夫です。')
    assert item.model_dump()['question_text'] == _LEAD + _CURRENT and item.question_text == _LEAD + draft
    assert short._theme(item.theme,item.question_text,item.answer_text)[-1] == '資料の作成まで'
    assert not short._theme(item.theme, '例えば、'+item.question_text,item.answer_text)
    assert not short._theme(item.theme, item.question_text,'資料の作成まではできません。')


@pytest.mark.parametrize('body', [
    '自分が引き受ける範囲はどこまでにしますか？',
    'どこまでなら自分で引き受けられそうですか？',
])
def test_issued_scope_paraphrase_matches_only_this_hypothetical_scene(body):
    q = _LEAD + body
    assert short._theme('仕事・学び', q, '30分までなら手伝えます。')[-1] == '30分まで'
    assert not short._theme('仕事・学び', q.replace('後輩', '上司'), '30分までなら手伝えます。')
    assert not short._theme('仕事・学び', q, '30分しか手伝えませんでした。')
    assert not short._theme('仕事・学び', q.replace('どこまで', 'いつまで'), '30分までなら手伝えます。')
