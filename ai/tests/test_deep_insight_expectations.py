"""A general criterion, a past forecast and a new plan have separate sources."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_invitation_return import OWNER, EngineStatus, if_route, propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '自分の価値観'
_LEAD = '周囲の期待と自分の希望が食い違ったとき、'
_OLD = '周りの期待と自分の希望のどちらを優先するか、何が決め手になりますか？'
_BODY = 'どちらを優先するか、何を基準に決めますか？'
_RECORD = '友人からハイキングに誘われた。現地の風の強さと歩く距離を確認してから断った。'
_ASK = '友人からハイキングに誘われ、現地の風の強さと歩く距離を確認したあと、断ったのはなぜですか？'
_PAST = '風が強くなる予報でした。'
_PLAN = '友人から土曜日のハイキングに誘われた。現地の気温と風速を確かめてから返事をしたい。'
_LIMITS = ('今日中に返事をする。', '18時までに帰宅する。訂正、17時半までに帰宅する。')


def test_saved_priority_and_reason_have_separate_scopes(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    answer = '自分の予定と相手への影響。訂正、「自分の予定」ではなく「自分の体調」です。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        scene='outside_expectations', theme_name=_THEME, theme_body=_OLD,
        answers_by_lane=[('records', _PAST), ('theme', answer)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        event, criterion = view['meta']['overview']['primary_structures']
        assert event['description'] == '現地の風の強さと歩く距離を確認したあと、ハイキングの誘いを断りました。風が強くなる予報だったからです。'
        assert criterion['description'] == 'どちらを優先するかを決める手がかりは「自分の体調と相手への影響」です。'
        assert all(s['description'] in view['content_text'] for s in (event, criterion))
        assert event['scope'] == 'in_this_record' and criterion['scope'] == 'self_report'
        edge, = view['meta']['edges']
        ref, = criterion['node_refs']
        nodes = {n['node_ref']: n['title'] for n in view['meta']['nodes']}
        assert '自分の体調と相手への影響' in nodes[ref] and '自分の予定' not in view['content_text']
        assert edge['explanation'] == event['description'] and '予報だった' in nodes[edge['from_ref']]
        for node, pair in ((edge['from_ref'], (_ASK, _PAST)), (ref, (_LEAD + _BODY, answer))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair
            assert item['deep_insight'] == {'question_text': pair[0], 'answer_text': pair[1]}

    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def proposals(prepared):
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [{'anchors': [edge['to_ref']], 'text': _PAST}]
        assert '相手への影響' not in prepared.messages_json
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も風が強くなる予報なので断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body({'projection': saved['meta']}, count=3, key='walk-temps'),
                branch_point_id=edge['to_ref'], branch_intent_text=_PLAN, constraint_texts=list(_LIMITS),
                constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    reread = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert reread['content_text'] == created['content_text'] and '18時' not in reread['content_text']
    prompts = set()
    for i, option in enumerate(reread['projection']['scenarios']):
        step = option['nodes'][1]['visible_label']
        assert all(k in step for k in ('土曜日のハイキング', '現地の気温と風速', '今日中に', '17時半までに'))
        assert step in reread['content_text'] and step.count('？') == 1 and '風が強くなる' not in step
        assert option['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        prompts.add(step.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {
            'source_scenario_set_ref': created['scenario_set_ref'], 'selected_scenario_ref': option['scenario_ref'],
            'user_note': '考えてみます。', 'idempotency_key': f'forecast-choice-{i}'}))
        check = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert check['projection'] == selected['projection']
    assert len(prompts) == 3


@pytest.mark.parametrize('draft', [_OLD, _BODY, _OLD.replace('周り', '周囲'), 'どちらを優先して行動するかは、何を基準に決めますか？'])
def test_scene_names_both_choices_once(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('outside_expectations', 'priority'))
    assert result.candidate.text == _LEAD + _BODY
    assert calls[-1][1]['answer_kind'] == 'priority'
    old = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=_LEAD + draft)
    assert old.display_question_text(old.question_text) == result.candidate.text
    for answer, expected in (
        ('相手への影響と自分の体調です。', '相手への影響と自分の体調'),
        ('自分が納得できるかどうかが決め手です。', '自分が納得できるかどうか'),
        ('予定。訂正、「予定」ではなく「自分の気持ち」です。', '自分の気持ち'),
    ):
        assert short._theme(_THEME, old.question_text, answer)[2] == expected
        assert not short._theme(_THEME, _LEAD + '自分の希望を伝えるなら、まず何をしますか？', answer)
    for answer in ('自分の予定は無視します。', '父は周囲への影響を基準にします。', '体調と体調です。',
                   '体調。訂正、「予定」ではなく「自分の気持ち」です。', '体調。訂正、「体調」ではなく「風速」です。'):
        assert not short._theme(_THEME, old.question_text, answer)


@pytest.mark.parametrize('draft', [
    '身につけたことを使う場面について、先に何を確かめますか？',
    '学ぶ内容を決める前に、身につけたことを使う場面について何を確かめますか？',
])
def test_using_a_skill_remains_a_question_not_experience(draft):
    theme = 'これからのこと'
    lead = '次に身につけたいことを選ぶとき、'
    result, _ = theme_run(theme, draft, choose_theme=select_theme_angle('learning_goal', 'cue'))
    assert result.candidate.text == lead + '学んだことを生かせる場面について、何を確かめたいですか？'
    for question in (result.candidate.text, lead + draft):
        assert short._theme(theme, question, '今の仕事で使えるかどうかを確認したいです。')[2] == '今の仕事で使えるかどうか'
        assert not short._theme(theme, question, '今の仕事で使いました。')


@pytest.mark.parametrize('check', ['現地の風の強さと歩く距離', '当日の降雪量と集合時刻', '現地の気温と風速', '最低気温と集合場所'])
def test_checks_are_attached_to_the_reply(check):
    text = _RECORD.replace('現地の風の強さと歩く距離', check)
    result, _ = run(material(source(text)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert result.candidate.text == _ASK.replace('現地の風の強さと歩く距離', check)
    receipt = result.candidate.receipt
    assert text[receipt['start']:receipt['end']] == check + 'を確認してから断った'
    assert not short._decision(text, result.candidate.text.replace('友人', '同僚'), receipt['start'], receipt['end'])


@pytest.mark.parametrize('past', ['強風の予報でした。', _PAST, '寒さが心配でした。', '大雪の予報でした。', '雪が降る予報でした。'])
def test_checks_do_not_assert_an_existing_forecast(past):
    assert short._record_reasons(_ASK, past) == (past.removesuffix('でした。') + 'だった',)
    assert not short._record_reasons(_ASK, '友人は' + past)
    assert not short._record_reasons(_ASK.replace('ハイキング', '映画'), past)
    for issue in ('今回も風が強くなる予報なので断ります。', '強風の予報です。', '寒さが不安です。', '雪が降る予報です。'):
        assert if_route.invitation_conflict([{'text': past}], _PLAN, _LIMITS, issue, ())
    for possible in ('風が強くなる予報なら、別の日を提案します。', '風が強いかどうか調べます。'):
        assert not if_route.invitation_conflict([{'text': past}], _PLAN, _LIMITS, possible, ())


@pytest.mark.parametrize('event,check', [('登山', '現地の風速'), ('山登り', '当日の降雪量と最低気温'), ('散策', '雨の強さ')])
def test_forecast_matters_only_if_person_names_it(event, check):
    plan = _PLAN.replace('ハイキング', event).replace('現地の気温と風速', check)
    result = propose((_LIMITS[0], '16時までに帰宅したい。'), wish=plan)
    for option in result.artifact.to_storage()['safe_projection']['scenarios']:
        step = option['nodes'][1]['visible_label']
        assert check in step and event in step and '16時までに帰りたいという希望' in step
    other = propose(_LIMITS, wish=plan.replace(event, '映画'))
    assert check not in other.artifact.to_storage()['content_text']


def test_previous_cards_remain_readable(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_AGAIN,))
        previous = propose(_LIMITS, wish=_PLAN).artifact.to_storage()
    assert '風速' not in previous['content_text']
    assert if_route.from_storage(previous, authenticated_owner_scope=OWNER).to_storage() == previous
