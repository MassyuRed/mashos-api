"""Keep preparation for a past study group separate from a new invitation and review plans."""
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

_THEME = '仕事・学び'
_BEFORE = '復習の順番を決める前に、自力で思い出せるか試したいのはどの部分ですか？'
_AFTER = 'どこから始めるか決める前に、何を自力で思い出してみますか？'
_LEAD = '覚えたつもりの内容を復習するとき、'
_RECORD = '同僚から勉強会に誘われた。予習の範囲と開始時刻を確認してから断った。'
_ASK = '同僚から勉強会に誘われ、予習の範囲と開始時刻を確認したあと、断ったのはなぜですか？'
_REASON = '予習をする時間が取れなかったからです。'
_WISH = '同僚から土曜日の勉強会に誘われた。予習の時間が取れるか確かめてから、返事をしたい。'
_LIMITS = ('明日までに返事をする。', '22時までに帰宅する。訂正、20時半までに帰宅する。')


@pytest.mark.parametrize('items', ['予習の範囲と開始時刻', '事前に読む資料', '事前課題の内容と開催場所', '事前資料の分量'])
@pytest.mark.parametrize('answer', ['断った', '参加することにした'])
def test_ask_about_a_decision_after_checking_preparation(items, answer):
    def revised(text):
        return text.replace('予習の範囲と開始時刻', items).replace('断った', answer)

    original = revised(_RECORD)
    result, calls = run(material(source(original)), ask(quote=answer), 'そうしたのはなぜですか？')
    q = result.candidate
    assert q.text == revised(_ASK)
    start, end = q.receipt['start'], q.receipt['end']
    assert original[start:end] == calls[-1][1]['citation']
    assert short._decision(original, q.text, start, end) == ('同僚', '勉強会', answer)
    assert not short._decision(original, q.text.replace('同僚', '友人'), start, end)
    assert not short._decision(original, q.text, start + 1, end)


@pytest.mark.parametrize('reply', ['先輩が断った', '断るつもりだった', '断ったわけではない', '予定が入ったので断った'])
def test_declining_on_anothers_behalf_or_without_an_open_reason(reply):
    result, _ = run(material(source(_RECORD.replace('断った', reply))), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_BEFORE, _AFTER, '復習する順番を決める前に、自分の覚え具合について何を確かめたいですか？'])
def test_recall_the_item_without_asserting_success(draft):
    result, _ = theme_run(_THEME, draft, choose_theme=select_theme_angle('review', 'cue'))
    assert result.candidate.text == _LEAD + _AFTER
    question = _LEAD + draft
    for answer, subject in [
        ('例題の解き方です。', '例題の解き方'), ('英単語の意味を思い出してみたいです。', '英単語の意味'),
        ('自力で公式を思い出せるか確かめたいです。', '公式'),
        ('公式と要点。訂正、「要点」ではなく「用語の意味」です。', '公式と用語の意味')]:
        assert short._theme(_THEME, question, answer)[2] == subject
        assert not short._theme(_THEME, _LEAD + 'まず何から始めますか？', answer)
    for answer in ('公式を覚えました。', '公式と公式', '兄の手順', '例題の解き方を思い出せた。'):
        assert not short._theme(_THEME, question, answer)


@pytest.mark.parametrize('premise,ok', [
    ('予習の時間が取れないので断ります。', False), ('事前資料を読む時間があります。', False),
    ('今回も予習の時間が取れそうにないので断ります。', False),
    ('事前課題を終える時間が確保できるので参加します。', False),
    ('予習の時間が取れるか考えます。', True), ('予習の時間が取れるなら参加を考えます。', True),
])
def test_preparation_time_must_not_be_copied_forward(premise, ok):
    assert short._record_reasons(_ASK, _REASON) == ('予習をする時間が取れなかった',)
    assert not short._record_reasons(_ASK.replace('勉強会', '映画'), _REASON)
    conflict = if_route.invitation_conflict([{'text': _REASON}], _WISH, _LIMITS, premise, ())
    assert (conflict is None) == ok


@pytest.mark.parametrize('task', ['予習の', '予習をする', '事前資料を読む', '事前課題を終える'])
def test_new_topic_and_preferred_arrival_are_kept(task):
    result = propose((_LIMITS[0], '19時までに帰宅したい。'), wish=_WISH.replace('予習の', task))
    assert result.status is EngineStatus.GENERATED
    for scenario in result.artifact.to_storage()['safe_projection']['scenarios']:
        action = scenario['nodes'][1]['visible_label']
        assert '19時までに帰りたいという希望' in action and task + '時間' in action


def test_an_earlier_model_receipt_keeps_its_recorded_wording(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_AGAIN,))
        previous = propose(_LIMITS, wish=_WISH).artifact.to_storage()
    assert '予習' not in previous['content_text']
    assert if_route.from_storage(previous, authenticated_owner_scope=OWNER).to_storage() == previous


def test_study_flow(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    cue = '公式と例題の解き方です。'
    current, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='review', theme_angle='cue', theme_body=_BEFORE,
        answers_by_lane=[('records', _REASON), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        decision, recall = view['meta']['overview']['primary_structures']
        assert decision['description'] == '予習の範囲と開始時刻を確認したあと、勉強会の誘いを断りました。' + _REASON
        assert recall['description'] == '自力で思い出してみたいのは「公式と例題の解き方」です。'
        assert decision['scope'] == 'in_this_record' and recall['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, recall))
        edge, = view['meta']['edges']
        ref, = recall['node_refs']
        for node, pair in ((edge['from_ref'], (_ASK, _REASON)), (ref, (_LEAD + _AFTER, cue))):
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
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も予習の時間が取れないので断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body({'projection': current['meta']}, count=3, key='study-group'),
                branch_point_id=edge['to_ref'], branch_intent_text=_WISH, constraint_texts=list(_LIMITS),
                constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text'] and '22時' not in restored['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        assert '土曜日の勉強会' in action and '明日までに' in action and '20時半までに' in action
        assert '予習の時間' in action and action.count('？') == 1 and cue not in action
        assert scenario['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {
            'source_scenario_set_ref': created['scenario_set_ref'], 'selected_scenario_ref': scenario['scenario_ref'],
            'user_note': '考えてみます。', 'idempotency_key': f'study-choice-{idx}'}))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3
