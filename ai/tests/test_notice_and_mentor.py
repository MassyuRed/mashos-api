"""Two-recipient notifications are not confirmation requests."""
from dataclasses import replace
import json
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_if_contact_methods import propose
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, commitment, if_route, packet, response, source
from test_deep_insight_question_generation import theme_run,select_theme_angle


_WISH = '展示会の日程を父と兄に知らせたい。'
_RAW = '父にはLINE のメッセージで日程を知らせます。兄には電話で確認を求めます。'
_LEAD = '後輩から作業を手伝ってほしいと言われたとき、'
_CURRENT = 'どこまでなら無理なく手伝えそうですか？'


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
    '引き受けるとしたら、どこまで無理なく手伝えそうですか？',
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


@pytest.mark.parametrize('wish,limits,guidance', [
    ('発表会の日時を母と姉に伝えたい。', ('母には電話をかけたくない。', '姉にはメールを送らない。'),
     if_route._IF_LIMIT_NOTICE + if_route._IF_TWO_ADDRESSEES),
    ('仕事の進め方で悩んでいる弟の話を聞きたい。', ('弟の話を遮らない。', '弟に求められるまで助言をしない。'),
     if_route._IF_WAIT_FOR_WORDS),
])
def test_scoped_guidance_keeps_reserved_prompt_and_receipt(wish, limits, guidance):
    entry = scenario(wish, limits)
    current = if_route.prepare_if_model_request(entry)
    messages = current.messages()
    assert messages[0]['content'].count(guidance) == 1
    messages[0]['content'] = messages[0]['content'].replace(guidance, '')
    ref = 'analysis-if-request:' + commitment([
        if_route.if_request_binding(entry), json.loads(current.base_seed_json), messages])[7:]
    receipt = replace(response(current), request_ref=ref,
        messages_sha256=commitment(messages)[7:])
    old = if_route.prepare_if_model_request(entry, response=receipt)
    assert old.request_ref == ref != current.request_ref
    assert old.messages() == messages


@pytest.mark.parametrize('wish,limits', [
    ('集合時間を兄に知らせたい。', ('兄には電話をかけない。',)),
    ('発表会の日時を母と姉に伝えたい。', ('母には電話をかけない。', '姉には出席の確認もしたい。')),
    ('展示会の日程と場所を父と兄に知らせたい。', ('父には電話をかけたくない。', '兄にはメールを送らない。')),
])
def test_scope_does_not_erase_other_items_or_recipient_counts(wish, limits):
    instructions = if_route.prepare_if_model_request(scenario(wish, limits)).messages()[0]['content']
    assert if_route._IF_LIMIT_NOTICE not in instructions
    assert if_route._IF_WAIT_FOR_WORDS not in instructions


@pytest.mark.parametrize('step,point,expected', [
    ('父には会ったときに口頭で伝えます。兄にはその場でメモを渡します。',
     '父の都合で会えない場合は分かりません。', '父にいつ会えるかは分かりません。'),
    ('父には手渡しでメモを渡し、兄には手渡しでメモを渡します。二人が手元にある時に渡すタイミングを選びます。',
     '父と兄にいつ会えるかは分かりません。', '父と兄に、それぞれメモを手渡します。'),
    ('父には手紙を郵送し、兄には手紙を郵送します。',
     '父と兄の住所が正確かどうかは分かりません。', '父と兄に、それぞれ手紙を郵送します。'),
])
def test_notice_keeps_actors_and_new_view_after_save(step, point, expected):
    prepared = if_route.prepare_if_model_request(
        scenario(_WISH, ('父には電話をかけたくない。', '兄にはメールを送らない。')))
    data = packet(prepared)
    for row, (label, action) in zip(data['scenarios'], [
            ('直接会って伝える自分', step),
            ('相手に合わせる自分', '父には短い文を送り、兄には電話で伝えます。'),
            ('時間を相談する自分', '父と兄と都合を相談し、会う時間を決めます。')], strict=True):
        row.update(label=label, frictions=['会える時間を確かめること'], unmodelled_factors=['父と兄の予定'])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = point if action == step else '時間が合うかは分かりません。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert expected in stored['content_text'] and step in stored['model_receipt']['raw']
    row = stored['safe_projection']['scenarios'][0]
    assert any(expected in node['visible_label'] for node in row['nodes'])
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    ref = row['scenario_ref']
    choice = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-26T11:09:00+00:00').to_storage()
    assert if_route.from_storage(choice, authenticated_owner_scope=OWNER).to_storage() == choice
    assert not if_route._direct_notices(data['scenarios'], '展示会の日程を父と母に知らせたい。')


@pytest.mark.parametrize('step', [
    '父には手紙を郵送し、兄には手紙を郵送しません。', '父には手紙を郵送し、母には手紙を郵送します。',
    '父には手紙を郵送し、兄には手紙を郵送します。返信もお願いします。',
    '父には手紙を郵送し、兄には手渡しでメモを渡します。',
])
def test_no_direct_rewrite_of_negation_new_recipient_other_task_or_mixed_methods(step):
    row = dict(nodes=[dict(text=step), dict(text='住所が正しいかは分かりません。')], label='伝える自分')
    assert not if_route._direct_notices([row], _WISH)
    assert row['nodes'][0]['text'] == step


def test_one_sentence_notice_is_not_split_into_action_and_habit_again():
    prepared = if_route.prepare_if_model_request(
        scenario(_WISH, ('父には電話をかけたくない。', '兄にはメールを送らない。')))
    data = packet(prepared)
    steps = [
        ('手紙で丁寧に伝える自分', '父には手紙を郵送し、兄には手紙を郵送します。手紙の宛名と封筒の準備から始めます。'),
        ('直接会って話す自分', '父と兄が揃う機会を待ち、その場で口頭で伝えます。二人ともが空いている時間帯を探します。'),
        ('メモを渡す自分', '父には手渡しでメモを渡し、兄には手渡しでメモを渡します。二人が手元にある時に渡すタイミングを選びます。'),
    ]
    for row, (label, action) in zip(data['scenarios'], steps, strict=True):
        row.update(label=label, frictions=['準備の時間を取ること'], unmodelled_factors=['自分の予定'])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = '父と兄が同じ時間に空くかは分かりません。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert '二人が手元にある' not in saved['content_text']
    assert '父と兄の都合がいつ合うかは分かりません。' in saved['content_text']
    assert all('？' in row['nodes'][1]['visible_label'] for row in saved['safe_projection']['scenarios'])
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
