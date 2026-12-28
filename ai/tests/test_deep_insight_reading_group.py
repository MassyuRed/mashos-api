"""Separate a past invitation, a planning cue and a possible new outing."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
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

_THEME = 'これからのこと'
_EARLIER = '参加を決める前に、その集まりについて何を知っておきたいですか？'
_BODY = 'その集まりが自分に合いそうかを考えるために、何を確かめたいですか？'
_LEAD = '新しい集まりに参加してみたいと思ったとき、'
_QUESTION = _LEAD + _BODY
_RECORD = '同僚から読書会に誘われた。課題図書と開催日時を確認してから断った。'
_ASK = '同僚から読書会に誘われ、課題図書と開催日時を確認したあと、断ったのはなぜですか？'
_WISH = DINNER.replace('友人', '同僚').replace('来週の夕食', '日曜日の読書会')
_LIMITS = ('明日までに返事をする。', '20時までに帰宅する。訂正、19時半までに帰宅する。')


@pytest.mark.parametrize('items', ['課題図書と開催日時', '読む範囲と開催場所', '事前課題と開催時間', '課題の範囲と開催時刻'])
@pytest.mark.parametrize('decision', ['断った', '参加すると返事をした', '行くことにした'])
def test_preparation_check_is_an_earlier_event_not_the_reason(items, decision):
    def adapt(sentence):
        return sentence.replace('課題図書と開催日時', items).replace('断った', decision)

    original = adapt(_RECORD)
    result, calls = run(material(record_source(original)), ask(quote=decision), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == adapt(_ASK)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert original[start:end] == calls[-1][1]['citation']
    assert short._decision(original, candidate.text, start, end) == ('同僚', '読書会', decision)
    assert not short._decision(original, candidate.text.replace('同僚', '友達'), start, end)


@pytest.mark.parametrize('reply', ['兄が断った', '断ったと聞いた', '断る予定だった', '断ったわけではない', '先約があったので断った'])
def test_do_not_ask_about_another_person_or_a_known_reason(reply):
    result, _ = run(material(record_source(_RECORD.replace('断った', reply))), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_EARLIER, _BODY, '参加する前に、どんなことを知っておきたいですか？'])
def test_information_wanted_before_joining_is_neither_attendance_nor_a_preference_for_that_frequency(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('community', 'cue'))
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]['answer_kind'] == 'cue'
    full = _LEAD + draft
    for answer, wanted in [
        ('集まる頻度と一回の所要時間です。', '集まる頻度と一回の所要時間'),
        ('参加費を確認したいです。', '参加費'),
        ('どんな人が参加するか知っておきたいです。', 'どんな人が参加するか'),
        ('参加人数。訂正、「参加人数」ではなく「開催場所」です。', '開催場所'),
    ]:
        assert short._theme(_THEME, full, answer)[2] == wanted
        assert not short._theme(_THEME, _LEAD + '月に何回くらいまでなら、無理なく参加できそうですか？', answer)
    for rejected in ('月に1回', '姉の予定です。', '活動内容は聞きません。', '会費は高かった。', '参加しました。'):
        assert not short._theme(_THEME, full, rejected)


def test_existing_theme_question_uses_the_same_answer_target():
    previous = '最初はどこまでなら無理なく取り組めそうですか？'
    result, calls = theme_run(_THEME, previous, choose_theme=select_theme_angle('first_step', 'boundary'))
    assert result.candidate.text == 'やってみたいことの最初の一歩を決めるとき、一度にどこまでなら無理なく取り組めそうですか？'
    assert calls[-1][1]['answer_kind'] == 'boundary'


@pytest.mark.parametrize('past', ['課題図書を読み終える時間がなかった', '指定された本をまだ読み終えていなかった'])
def test_the_previous_book_does_not_determine_this_invitation(past):
    reason = past + 'からです。'
    assert short._record_reasons(_ASK, reason) == (past,)
    assert not short._record_reasons(_ASK.replace('読書会', '映画'), reason)
    for issue in ('今回も課題図書を読み終える時間がないので、断ります。', '本を読み終えたので、参加します。'):
        assert if_route.invitation_conflict([dict(text=reason)], _WISH, _LIMITS, issue, ())
    for open_choice in ('課題図書を読む時間があるか調べます。', '本を読んでいないなら、別の日に会います。'):
        assert not if_route.invitation_conflict([dict(text=reason)], _WISH, _LIMITS, open_choice, ())


def test_both_answers_survive_switching_plans_and_only_the_invitation_goes_to_the_route(
        choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    reason = '課題図書を読み終える時間がなかったからです。'
    cue = '集まる頻度と一回の所要時間です。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='community', theme_angle='cue', theme_body=_EARLIER,
        answers_by_lane=[('records', reason), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, survey = view['meta']['overview']['primary_structures']
        assert decision['description'] == '課題図書と開催日時を確認したあと、読書会の誘いを断りました。' + reason
        assert survey['description'] == '参加を決める前に確かめたいことは「集まる頻度と一回の所要時間」です。'
        assert decision['scope'] == 'in_this_record' and survey['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, survey))
        link, = view['meta']['edges']
        ref, = survey['node_refs']
        for node, pair in ((link['from_ref'], (_ASK, reason)), (ref, (_QUESTION, cue))):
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
        assert answers[selected] == (_ASK, reason)
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [dict(anchors=[link['to_ref']], text=reason)]
        assert cue not in prepared.messages_json
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も課題図書を読む時間がないので、断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body(dict(projection=saved['meta']), count=3, key='book-reply'),
                branch_point_id=link['to_ref'], branch_intent_text=_WISH, constraint_texts=list(_LIMITS), constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        assert '日曜日の読書会' in action and '明日までに' in action and '19時半までに' in action
        assert '20時' not in action and '課題図書' not in action and action.count('？') == 1
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenario['scenario_ref'], user_note='考えてみます。', idempotency_key=f'book-choice-{idx}')))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3


@pytest.mark.parametrize('event', ['読書会', '勉強会', '研究会'])
def test_schedule_is_checked_without_assuming_another_meeting(event):
    result = propose(_LIMITS, wish=_WISH.replace('読書会', event))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '終了予定と帰りの移動時間' in saved['content_text']
    assert '別の日に会う' in saved['content_text'] and '切り上げ' not in saved['content_text']
