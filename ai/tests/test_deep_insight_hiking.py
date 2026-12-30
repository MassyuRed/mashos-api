"""Separate a past invitation, a planning cue and a possible new outing."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_if_invitation_return import DINNER, EngineStatus, OWNER, if_route, propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, theme_run
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_EARLIER = '出かけるか決める前に、天気のどんな情報を確認しますか？'
_BODY = '出かけるかどうかを決める前に、天気について何を確かめますか？'
_LEAD = '外出の予定が天気で変わりそうなとき、'
_CUE = 'どんな気象情報を確かめてから、出かけるかどうかを決めますか？'
_QUESTION = _LEAD + _CUE
_RECORD = '友人からハイキングに誘われた。天気予報と集合場所を確認してから断った。'
_ASK = '友人からハイキングに誘われ、天気予報と集合場所を確認したあと、断ったのはなぜですか？'
_WISH = DINNER.replace('来週の夕食', '土曜日のハイキング')
_LIMITS = ('今日中に返事をする。', '18時までに帰宅する。訂正、17時半までに帰宅する。')


@pytest.mark.parametrize('items', ['雨が降り出す時間と集合場所', '雪がやむ時刻とコース', '天気予報と集合場所', '現地の天気と歩く時間', '当日の降水確率と歩く距離', '登山口までの移動時間とコース'])
@pytest.mark.parametrize('decision', ['断った', '参加すると返事をした', '行くことにした'])
def test_preparation_check_is_an_earlier_event_not_the_reason(items, decision):
    def adapt(sentence):
        return sentence.replace('天気予報と集合場所', items).replace('断った', decision)

    original = adapt(_RECORD)
    result, calls = run(material(record_source(original)), ask(quote=decision), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == adapt(_ASK)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert original[start:end] == calls[-1][1]['citation']
    assert short._decision(original, candidate.text, start, end) == ('友人', 'ハイキング', decision)
    assert not short._decision(original, candidate.text.replace('友人', '友達'), start, end)


@pytest.mark.parametrize('reply', ['兄が断った', '断ったと聞いた', '断る予定だった', '断ったわけではない', '先約があったので断った'])
def test_do_not_ask_about_another_person_or_a_known_reason(reply):
    result, _ = run(material(record_source(_RECORD.replace('断った', reply))), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_CUE, _EARLIER, _BODY, '外出をどうするか決める前に、天気のどんな情報を確認しますか？'])
def test_weather_cue_is_not_a_forecast(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('weather', 'cue'))
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]['answer_kind'] == 'cue'
    full = _LEAD + draft
    issued = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=full)
    assert issued.display_question_text(full) == _QUESTION
    for answer, wanted in [
        ('雨が降り始める時刻と風の強さです。', '雨が降り始める時刻と風の強さ'),
        ('降水確率を確認します。', '降水確率'),
        ('気温。訂正、「気温」ではなく「風速」です。', '風速'),
    ]:
        assert short._theme(_THEME, full, answer)[2] == wanted
    for rejected in ('明日は雨です。', '気温を確認しません。', '父が天気予報を見た。', '気温と気温です。'):
        assert not short._theme(_THEME, full, rejected)


def test_time_and_route_can_specify_a_weather_cue_but_not_a_decision():
    body = _BODY.replace('天気について', '外出時間帯や移動経路の天気について')
    result, _ = theme_run(_THEME, body, choose_theme=select_theme_angle('weather', 'cue'))
    assert result.candidate.text == _LEAD + body
    issued = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=result.candidate.text)
    display = issued.display_question_text(issued.question_text)
    assert '出かける時間帯や通り道の天気について' in display and display.count('？') == 1
    previous = _LEAD + '出かける時間帯や通り道の天気について、何を確かめてから外出するかどうかを決めますか？'
    assert issued.display_question_text(previous) == display
    for text in (display, issued.question_text, previous):
        assert short._theme(_THEME, text, '雨が降り始める時刻です。')[2] == '雨が降り始める時刻'
    assert not short._theme(_THEME, _LEAD + body.replace('前に、', '前に、姉が'), '雨が降り始める時刻です。')


def test_planning_a_trip_is_not_a_completed_journey():
    theme = 'これからのこと'
    previous = '旅の計画を立てる前に、行き先について何を知っておきたいですか？'
    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle('long_trip', 'cue'))
    assert result.candidate.text == 'いつか行ってみたい場所への旅を考えるとき、計画を立てる前に、行き先について何を知っておきたいですか？'
    assert calls[-1][1]['answer_kind'] == 'cue'
    assert short._theme(theme, result.candidate.text, '現地の気候を調べたいです。')[2] == '現地の気候'
    assert not short._theme(theme, result.candidate.text, '現地の気候は穏やかでした。')


@pytest.mark.parametrize('past', ['帰りに雨が降る予報だった', '雨の中を歩くのが心配だった', '雨の予報だった'])
def test_weather_for_the_previous_outing_is_not_a_current_forecast(past):
    reason = past + 'からです。'
    assert short._record_reasons(_ASK, reason) == (past,)
    assert not short._record_reasons(_ASK.replace('ハイキング', '映画'), reason)
    for issue in ('今回も雨の予報なので、断ります。', '雨の中を歩くのが心配です。'):
        assert if_route.invitation_conflict([dict(text=reason)], _WISH, _LIMITS, issue, ())
    for open_choice in ('雨の予報かどうか調べます。', '雨が降るなら、別の日に会います。'):
        assert not if_route.invitation_conflict([dict(text=reason)], _WISH, _LIMITS, open_choice, ())


@pytest.mark.parametrize('forecast', ['雨が降り始める', '雪が降り出す', '雨が降る', '風が強まる'])
def test_an_outbound_forecast_cannot_substitute_for_a_return_forecast(forecast):
    past = f'帰り道に{forecast}予報だった'
    reason = past + 'からです。'
    assert short._record_reasons(_ASK, reason) == (past,)
    context = [{'text': reason}]
    claim = f'今回も帰り道に{forecast}予報なので、断ります。'
    assert if_route.invitation_conflict(context, _WISH, _LIMITS, claim, ())
    outbound = (*_LIMITS, f'行きに{forecast}予報です。')
    assert if_route.invitation_conflict(context, _WISH, outbound, claim, ())
    assert not if_route.invitation_conflict(context, _WISH, outbound, claim.replace('帰り道', '行き'), ())
    for check in (f'帰り道に{forecast}予報か調べます。', f'帰り道に{forecast}なら、別の日に会います。'):
        assert not if_route.invitation_conflict(context, _WISH, _LIMITS, check, ())


@pytest.mark.parametrize('given,claimed,conflicts', [
    ('帰りに', '帰り道に', False), ('帰り道に', '帰りに', False),
    ('帰り道には、', '帰りは', False), ('行き帰りに', '帰り道に', False),
    ('行き帰りに', '行きは', False), ('帰りに', '行き帰りに', True),
    ('行きには、', '帰りに', True), ('帰り道に', '行きに', True),
    ('', '行きに', True),
])
def test_a_new_claim_must_be_supported_for_each_leg_of_the_trip(given, claimed, conflicts):
    context = [{'text': '帰り道に雨が降る予報だったからです。'}]
    limits = (*_LIMITS, given + '雨が降る予報です。')
    claim = claimed + '雨が降る予報なので、断ります。'
    assert bool(if_route.invitation_conflict(context, _WISH, limits, claim, ())) == conflicts
    assert if_route.invitation_conflict(context, _WISH, limits, claim.replace('雨', '雪'), ())


@pytest.mark.parametrize('weather,reason,cue,limits', [
    ('雪が降り出す時刻', '帰り道に雪が降り出す予報だったからです。', '雪が降り出す時刻と風の強さです。', _LIMITS),
    ('帰り道の風の強さ', '帰りに風が強くなる予報だったからです。', '帰り道の風の強さと降水確率です。',
     ('今日中に返事をする。', '遅くとも、午後五時半までに家に戻っておきたい。')),
    ('天気予報', '雨の中を歩くのが心配だったからです。', '雨が降り始める時刻と風の強さです。', _LIMITS),
    ('雨が降り出す時間', '帰りに雨が降る予報だったからです。', '雨が降り出す時間と風の強さです。',
     ('今日中に返事をする。', '夕方の五時半までに家に着いていたい。')),
])
def test_both_answers_survive_switching_plans_and_only_the_invitation_goes_to_the_route(
        choice_sql_source, sql_source, monkeypatch, weather, reason, cue, limits):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    ask = _ASK.replace('天気予報', weather)
    if '帰り道' in weather:
        ask = ask.replace('断ったのはなぜですか？', 'どんな理由で誘いを断りましたか？')
    record = _RECORD.replace('天気予報', weather)
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=record, record_target=ask,
        theme_name=_THEME, scene='weather', theme_angle='cue', theme_body=_EARLIER,
        answers_by_lane=[('records', reason), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, survey = view['meta']['overview']['primary_structures']
        assert decision['description'] == weather + 'と集合場所を確認したあと、ハイキングの誘いを断りました。' + reason
        assert survey['description'] == '出かけるかどうかを決める前に確かめたいのは「' + cue.removesuffix('です。') + '」です。'
        assert decision['scope'] == 'in_this_record' and survey['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, survey))
        link, = view['meta']['edges']
        ref, = survey['node_refs']
        for node, pair in ((link['from_ref'], (ask, reason)), (ref, (_QUESTION, cue))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair
            assert item['deep_insight'] == dict(question_text=pair[0], answer_text=pair[1])

    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def proposals(prepared):
        selected, = if_route.selected_reflection_record_ids(prepared)
        assert answers[selected] == (ask, reason)
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [dict(anchors=[link['to_ref']], text=reason)]
        assert cue not in prepared.messages_json
        wrong = _choices(prepared)
        claim = '今回も風が強くなる予報なので、断ります。' if '風' in reason else '今回も雨の予報なので、断ります。'
        if '雪が降り出す' in reason:
            claim = '今回も帰り道に雪が降り出す予報なので、断ります。'
        wrong['scenarios'][0]['nodes'][1]['text'] = claim
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body(dict(projection=saved['meta']), count=3, key='trail-reply'),
                branch_point_id=link['to_ref'], branch_intent_text=_WISH, constraint_texts=list(limits), constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        if limits == _LIMITS:
            assert '土曜日のハイキング' in action and '17時半までに' in action
        else:
            assert '土曜日' in action and 'ハイキング' in action and '午後5時半までに' in action
            assert '希望' in action and '必ず' not in action
        assert '今日中に' in action
        assert '18時' not in action and '雨の予報' not in action and action.count('？') == 1
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenario['scenario_ref'], user_note='考えてみます。', idempotency_key=f'trail-choice-{idx}')))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3


@pytest.mark.parametrize('event', ['ハイキング', '登山', '山登り'])
def test_schedule_is_checked_without_assuming_another_meeting(event):
    result = propose(_LIMITS, wish=_WISH.replace('ハイキング', event))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '解散予定と帰りの移動時間' in saved['content_text']
    assert '今日中に友人へ返事をして、別の日に会うことを提案します。' in saved['content_text']
    assert '切り上げ' not in saved['content_text']


def test_return_preference_keeps_the_corrected_clock_as_a_wish():
    limits = ('今日中に返事をする。', '18時までに帰宅する。訂正、17時半までに家に着きたい。')
    saved = propose(limits, wish=_WISH).artifact.to_storage()
    assert '解散予定と帰りの移動時間' in saved['content_text']
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for row in saved['safe_projection']['scenarios']:
        label = row['nodes'][-2]['visible_label']
        assert '今日中に' in label and '17時半までに' in label and '18時' not in label
        assert '希望' in label and '必ず' not in label


def test_existing_walks_can_still_open_in_their_original_wording():
    saved = propose(_LIMITS, wish=_WISH.replace('ハイキング', '散歩')).artifact.to_storage()
    assert '解散予定' not in saved['content_text']
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('item', ['帰り道の風の強さ', '雪が強まる時間帯', '行きの降水確率'])
def test_route_detail_does_not_decide_the_answer(item):
    note = _RECORD.replace('天気予報', item)
    old = _ASK.replace('天気予報', item)
    result, _ = run(material(record_source(note)), ask(quote='断った'), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == old.replace('断ったのはなぜですか？', 'どんな理由で誘いを断りましたか？')
    start, end = candidate.receipt['start'], candidate.receipt['end']
    for prompt in (candidate.text, old):
        assert short._decision(note, prompt, start, end) == ('友人', 'ハイキング', '断った')
    assert short._theme(_THEME, _QUESTION, item + 'です。')[2] == item
    past = [dict(text='帰り道に雪が強まる予報だったからです。')]
    assert if_route.invitation_conflict(past, _WISH, _LIMITS, '今回も雪が強まる予報なので、断ります。', ())
    assert not if_route.invitation_conflict(past, _WISH, _LIMITS, '雪が強まる時間を調べます。', ())
