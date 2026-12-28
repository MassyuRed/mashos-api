"""Cost of a past outing, a planning cue and an undecided invitation."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414 - register the database fixture
from test_analysis_if_invitation_return import OWNER, EngineStatus, if_route, propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414 - register the database fixture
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
_BEFORE = 'この先の支払いについて、何を確認しておきたいですか？'
_AFTER = 'このあと必要になる支払いのうち、先に確認しておきたいのは何ですか？'
_LEAD = '限られた予算を何に使うか決めるとき、'
_RECORD = '友人から演奏会に誘われた。チケット代と交通費を調べてから断った。'
_ASK = '友人から演奏会に誘われ、チケット代と交通費を調べたあと、断ったのはなぜですか？'
_REASON = 'チケット代と交通費を合わせると予算を超えていたからです。'
_WISH = '友人から土曜日の演奏会に誘われた。チケット代と交通費を合わせていくらになるか確かめてから、返事をしたい。'
_LIMITS = ('今日中に返事をする。', '21時までに帰宅する。訂正、20時半までに帰宅する。')


@pytest.mark.parametrize('items', [
    'チケット代と交通費', 'チケットの値段と往復の交通費', '開演時刻、終演時刻とチケット代', '入場料、交通費、集合場所',
])
@pytest.mark.parametrize('action', ['断った', '参加すると伝えた', '行くことにした'])
def test_checking_multiple_items_is_not_an_explanation(items, action):
    def revised(text):
        return text.replace('チケット代と交通費', items).replace('断った', action)

    text = revised(_RECORD)
    result, calls = run(material(source(text)), ask(quote=action), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == revised(_ASK)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert text[start:end] == calls[-1][1]['citation']
    assert short._decision(text, candidate.text, start, end) == ('友人', '演奏会', action)
    assert not short._decision(text, candidate.text.replace('演奏会', '映画'), start, end)
    assert not short._decision(text, candidate.text, start, end - 1)


@pytest.mark.parametrize('reply', [
    '姉が断った', '断ったと聞いた', '断るつもりだった', '断ったわけではない', '予定があったので断った',
])
def test_another_voice_or_an_answered_question_is_not_an_open_decision(reply):
    result, _ = run(material(source(_RECORD.replace('断った', reply))), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_BEFORE, _AFTER, '今回の使い道を決める前に、このあと必要な支払いのうち何を確かめますか？'])
def test_prior_and_current_cues_ask_about_future_payments(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('money', 'cue'))
    assert result.candidate.text == _LEAD + _AFTER
    assert calls[-1][1]['answer_kind'] == 'cue'
    question = _LEAD + draft
    for answer, value in [
            ('家賃と光熱費です。', '家賃と光熱費'), ('来月の定期代を確認しておきたいです。', '来月の定期代'),
            ('家賃と会費。訂正、「会費」ではなく「学費」です。', '家賃と学費')]:
        assert short._theme(_THEME, question, answer)[2] == value
        assert not short._theme(_THEME, _LEAD + '何を優先しますか？', answer)
    for bad in ('友人の生活費です。', '家賃は払いません。', '交通費と交通費。', '先月の家賃を払いました。'):
        assert not short._theme(_THEME, question, bad)


@pytest.mark.parametrize('claim,allowed', [
    ('今回も予算を超えているので、断ります。', False), ('予算内なので行きます。', False),
    ('予算に収まるか調べます。', True), ('予算を超えるなら、ほかの日に会うことを提案します。', True),
])
def test_a_different_outing_needs_its_own_cost_check(claim, allowed):
    assert short._record_reasons(_ASK, _REASON) == (_REASON.removesuffix('からです。'),)
    conflict = if_route.invitation_conflict([{'text': _REASON}], _WISH, _LIMITS, claim, ())
    assert (conflict is None) == allowed


@pytest.mark.parametrize('time,word', [
    ('20時までに帰宅したい。', '20時までに帰りたいという希望'), ('20時までに帰宅する。', '20時までに帰れるか'),
])
def test_wish_and_bound_are_distinct(time, word):
    result = propose((_LIMITS[0], time), wish=_WISH)
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    for row in saved['safe_projection']['scenarios']:
        assert word in row['nodes'][1]['visible_label']
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


def test_separate_both_answers_then_use_only_the_previous_reply_in_three_choices(
        choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    cue = '家賃と光熱費です。'
    current, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='money', theme_angle='cue', theme_body=_BEFORE,
        answers_by_lane=[('records', _REASON), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        decision, planning = view['meta']['overview']['primary_structures']
        assert decision['description'] == 'チケット代と交通費を調べたあと、演奏会の誘いを断りました。' + _REASON
        assert planning['description'] == '使い道を決める前に確かめたい支払いは「家賃と光熱費」です。'
        assert decision['scope'] == 'in_this_record' and planning['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, planning))
        link, = view['meta']['edges']
        ref, = planning['node_refs']
        for node, pair in ((link['from_ref'], (_ASK, _REASON)), (ref, (_LEAD + _AFTER, cue))):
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
        assert packet['reflection_answers'] == [{'anchors': [link['to_ref']], 'text': _REASON}]
        assert cue not in prepared.messages_json
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も予算を超えているので、断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body({'projection': current['meta']}, count=3, key='concert-reply'),
                branch_point_id=link['to_ref'], branch_intent_text=_WISH, constraint_texts=list(_LIMITS), constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        assert '土曜日の演奏会' in action and '今日中に' in action and '20時半までに' in action
        assert '21時' not in action and 'チケット代と交通費' in action and action.count('？') == 1
        assert '予算を超えて' not in action and cue not in action
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {'source_scenario_set_ref': created['scenario_set_ref'],
            'selected_scenario_ref': scenario['scenario_ref'], 'user_note': '考えてみます。', 'idempotency_key': f'concert-choice-{idx}'}))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3
