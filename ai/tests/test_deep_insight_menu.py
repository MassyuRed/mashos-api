"""A past decision about the menu does not decide the next invitation."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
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

_THEME = '日々の過ごし方'
_BEFORE = '注文する前に、どんなことを確かめたいですか？'
_AFTER = 'その料理を注文するか決める前に、何を知っておきたいですか？'
_LEAD = 'いつもの店で食べたことのない料理を見つけたとき、'
_RECORD = '友人から夕食に誘われた。メニューと営業時間を確認してから断った。'
_ASK = '友人から夕食に誘われ、メニューと営業時間を確認したあと、断ったのはなぜですか？'
_REASON = '食べられる料理がなかったからです。'
_WISH = '友人から日曜日の夕食に誘われた。食べられる料理があるか確かめてから、返事をしたい。'
_LIMITS = ('明日までに返事をする。', '22時までに帰宅する。訂正、20時半までに帰宅する。')
_FEATURES = 'その料理を注文するか決める前に、どんな特徴を知っておきたいですか？'


def test_meal_flow(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    cue = '使われている食材と量です。'
    current, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='food', theme_angle='cue', theme_body=_FEATURES,
        answers_by_lane=[('records', _REASON), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['description'] == 'メニューと営業時間を確認したあと、夕食の誘いを断りました。' + _REASON
        assert preference['description'] == '注文する前に知っておきたいのは「使われている食材と量」です。'
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, preference))
        edge, = view['meta']['edges']
        ref, = preference['node_refs']
        for node, pair in ((edge['from_ref'], (_ASK, _REASON)), (ref, (_LEAD + _FEATURES, cue))):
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
        assert packet['reflection_answers'] == [{'anchors': [edge['to_ref']], 'text': _REASON}]
        assert cue not in prepared.messages_json
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も食べられる料理がないので断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body({'projection': current['meta']}, count=3, key='dinner-menu'),
                branch_point_id=edge['to_ref'], branch_intent_text=_WISH, constraint_texts=list(_LIMITS),
                constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text'] and '22時' not in restored['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        assert '日曜日の夕食' in action and '明日までに' in action and '20時半までに' in action
        assert '食べられる料理' in action and action.count('？') == 1 and cue not in action
        assert scenario['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {
            'source_scenario_set_ref': created['scenario_set_ref'], 'selected_scenario_ref': scenario['scenario_ref'],
            'user_note': '考えてみます。', 'idempotency_key': f'dinner-choice-{idx}'}))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3


@pytest.mark.parametrize('items', [
    'メニューと営業時間', 'お店のメニュー', '料理の量と値段', 'ラストオーダーの時刻と定休日',
])
@pytest.mark.parametrize('reply', ['断った', '参加することにした'])
def test_each_question_keeps_the_check_and_decision_separate(items, reply):
    def revised(text):
        return text.replace('メニューと営業時間', items).replace('断った', reply)

    record = revised(_RECORD)
    result, _ = run(material(source(record)), ask(quote=reply), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == revised(_ASK)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert short._decision(record, candidate.text, start, end) == ('友人', '夕食', reply)
    assert not short._decision(record, candidate.text.replace('夕食', '昼食'), start, end)
    assert not short._decision(record, candidate.text, start + 1, end)


@pytest.mark.parametrize('changed', [
    '店員が断った', '友人が断った', '予定が入ったので断った', '断ったわけではない',
])
def test_the_question_does_not_assign_the_reply_to_the_wrong_person(changed):
    original = _RECORD.replace('断った', changed)
    result, _ = run(material(source(original)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_BEFORE, _AFTER, _FEATURES, '注文する前に、料理について何を知りたいですか？'])
def test_ordering_cue_is_not_an_answer_about_the_dish_itself(draft):
    result, _ = theme_run(_THEME, draft, choose_theme=select_theme_angle('food', 'cue'))
    assert result.candidate.text == _LEAD + (_FEATURES if draft == _FEATURES else _AFTER)
    for answer, items in [
        ('使われている食材と量です。', '使われている食材と量'), ('料理の辛さを確認したいです。', '料理の辛さ'),
        ('値段と味付け。訂正、「味付け」ではなく「調理法」です。', '値段と調理法'),
    ]:
        assert short._theme(_THEME, _LEAD + draft, answer)[2] == items
        assert not short._theme(_THEME, _LEAD + 'その料理はどんな特徴がありますか？', answer)
    for answer in ('いつも辛すぎる。', '量と量', '量を調べた。', '友人の好みです。'):
        assert not short._theme(_THEME, _LEAD + draft, answer)


@pytest.mark.parametrize('claim,allowed', [
    ('食べられる料理があるので参加します。', False), ('食べたい料理がありません。', False),
    ('食べられるものはないので断ります。', False),
    ('今回も食べられる料理がないので断ります。', False), ('食べられる料理が見つかるか確かめます。', True),
    ('食べられる料理があれば参加を考えます。', True),
])
def test_a_past_menu_is_not_the_current_menu(claim, allowed):
    assert short._record_reasons(_ASK, _REASON) == ('食べられる料理がなかった',)
    assert not short._record_reasons(_ASK.replace('夕食', '映画'), _REASON)
    assert not short._record_reasons(_ASK, '友人が食べられる料理がなかったからです。')
    conflict = if_route.invitation_conflict([{'text': _REASON}], _WISH, _LIMITS, claim, ())
    assert (conflict is None) == allowed


def test_new_wish_is_not_a_reason_or_a_decision():
    wish = _WISH.replace('食べられる料理', '食べたいもの')
    result = propose((_LIMITS[0], '19時までに帰宅したい。'), wish=wish)
    assert result.status is EngineStatus.GENERATED
    for scenario in result.artifact.to_storage()['safe_projection']['scenarios']:
        action = scenario['nodes'][1]['visible_label']
        assert '19時までに帰りたいという希望' in action and '食べたいもの' in action
        assert '食べられる料理' not in action
    with_no_dish = propose(_LIMITS, wish=_WISH.replace('食べられる料理があるか確かめてから、', 'どう'))
    assert '食べられる料理' not in with_no_dish.artifact.to_storage()['content_text']


def test_an_earlier_receipt_keeps_the_original_proposal(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_AGAIN,))
        previous = propose(_LIMITS, wish=_WISH).artifact.to_storage()
    assert '食べられる料理' not in previous['content_text']
    assert if_route.from_storage(previous, authenticated_owner_scope=OWNER).to_storage() == previous
