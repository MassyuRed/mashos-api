"""Separate a past invitation, a planning cue and a possible new outing."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_if_invitation_return import DINNER, EngineStatus, OWNER, if_route, propose, source
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, theme_run
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_EARLIER = '移動や準備にかかる時間を見積もるために、何を確かめますか？'
_BODY = '次の用事に間に合うように、移動や準備について何を確かめますか？'
_LEAD = '用事の間に少しだけ空き時間ができたとき、'
_QUESTION = _LEAD + _BODY
_RECORD = '友達から展覧会に誘われた。閉館時刻と最終バスの時刻を確認してから断った。'
_ASK = '友達から展覧会に誘われ、閉館時刻と最終バスの時刻を確認したあと、断ったのはなぜですか？'
_WISH = DINNER.replace('来週の夕食', '土曜日の展覧会')
_LIMITS = ('今日中に返事をする。', '19時までに帰宅する。訂正、18時半までに帰宅する。')


@pytest.mark.parametrize('scene,items', [
    ('展覧会', '閉館時刻と最終バスの時刻'), ('美術館', '最終入館時刻と帰りのバスの時刻'),
    ('展覧会', '最終入場時刻'), ('美術館', '開館時間と閉館時間'),
])
@pytest.mark.parametrize('action', ['断った', '行くことにした', '参加すると返事をした'])
def test_exhibit_check_precedes_the_reply_without_implying_a_reason(scene, items, action):
    def adapt(text):
        return text.replace('閉館時刻と最終バスの時刻', items).replace('展覧会', scene).replace('断った', action)

    text = adapt(_RECORD)
    result, calls = run(material(record_source(text)), ask(quote=action), 'そうしたのはなぜですか？')
    q = result.candidate
    assert q and q.text == adapt(_ASK)
    start, end = q.receipt['start'], q.receipt['end']
    assert text[start:end] == calls[-1][1]['citation']
    assert short._decision(text, q.text, start, end) == ('友達', scene, action)
    assert not short._decision(text, q.text.replace('友達', '上司'), start, end)
    assert not short._decision(text, q.text, start, end - 1)


@pytest.mark.parametrize('other', [
    '友達が断った', '断るつもりだった', '断ったと聞いた', '断ったわけではない', '先約が入ったので断った',
])
def test_do_not_assume_the_reply_or_probe_an_explained_reason(other):
    result, _ = run(material(record_source(_RECORD.replace('断った', other))), ask(quote='断った'), 'その理由は何ですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_EARLIER, _BODY, '次の用事の移動や準備にかかる時間について、何を確かめますか？'])
def test_what_the_person_checks_is_distinct_from_the_amount_of_time_available(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('between_tasks', 'cue'))
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]['answer_kind'] == 'cue'
    for full in (_LEAD + draft, _QUESTION):
        for answer, cue in [
            ('準備にかかる時間です。', '準備にかかる時間'), ('次の場所までの移動時間を調べます。', '次の場所までの移動時間'),
            ('次の予定の開始時刻と移動時間を確かめます。', '次の予定の開始時刻と移動時間'),
            ('集合時刻。訂正、「集合時刻」ではなく「バスの出発時刻」です。', 'バスの出発時刻'),
        ]:
            assert short._theme(_THEME, full, answer)[2] == cue
            assert not short._theme(_THEME, _LEAD + 'まず何をしますか？', answer)
        for rejected in ('10分', 'バスの出発時刻は調べません。', '先輩の移動時間', 'バスの時刻を確認しました。',
                         '集合時刻。訂正、「移動時間」ではなく「開始時刻」です。'):
            assert not short._theme(_THEME, full, rejected)


@pytest.mark.parametrize('theme,scene,angle,previous,now', [
    (_THEME, 'free_morning', 'change', '何をきっかけに、途中で別のことをしたくなりますか？',
     'どんなきっかけで、朝の過ごし方を途中で変えたくなりますか？'),
    ('自分の価値観', 'shared_cost', 'boundary', '自分が多めに払う場合、納得できる金額の上限はいくらですか？',
     '自分が多めに払うとしたら、自分の負担はいくらまでなら納得できますか？'),
])
def test_edit_only_the_same_scene_and_answer_target(theme, scene, angle, previous, now):
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES

    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle(scene, angle))
    lead = THEME_SCENES[theme][scene] + '、'
    assert result.candidate.text == lead + now == THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + previous]
    assert (theme, '友達の場合、' + lead + previous) not in THEME_DISPLAY_WORDING_CORRECTIONS
    assert calls[-1][1]['answer_kind'] == angle


@pytest.mark.parametrize('phrase,allowed', [
    ('閉館までに展示をゆっくり見る時間が取れるか調べます。', True),
    ('閉館までにゆっくり見る時間が取れないなら、別の日を提案します。', True),
    ('今回も閉館までにゆっくり見る時間が取れないので、断ります。', False),
    ('閉館までに作品をじっくり見られるので、参加します。', False),
])
def test_an_earlier_exhibition_does_not_determine_this_one(phrase, allowed):
    past = [dict(text='閉館までにゆっくり見る時間が取れなかったからです。')]
    assert (if_route.invitation_conflict(past, _WISH, _LIMITS, phrase, ()) is None) == allowed


@pytest.mark.parametrize('reason,cue,value', [
    ('閉館までにゆっくり見る時間が取れなかった', '次の場所までの移動時間です。', '次の場所までの移動時間'),
    ('最終バスに間に合うか心配だった', '集合時刻。訂正、「集合時刻」ではなく「バスの出発時刻」です。', 'バスの出発時刻'),
])
def test_separate_answers_reopen_with_their_original_questions(choice_sql_source, monkeypatch, reason, cue, value):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='between_tasks', theme_angle='cue', theme_body=_EARLIER,
        answers_by_lane=[('records', reason + 'からです。'), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, planned = view['meta']['overview']['primary_structures']
        assert past['description'] == f'閉館時刻と最終バスの時刻を確認したあと、展覧会の誘いを断りました。{reason}からです。'
        assert planned['description'] == f'次の用事に間に合うように、先に確かめたいことは「{value}」です。'
        assert past['scope'] == 'in_this_record' and planned['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (past, planned))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        ref, = planned['node_refs']
        assert nodes[edge['to_ref']]['explanation'] == _RECORD
        assert nodes[ref]['title'] + 'です。' == planned['description']
        for node, target in ((edge['from_ref'], _ASK), (ref, _QUESTION)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert q == target and item['deep_insight'] == dict(question_text=q, answer_text=a)
            assert nodes[node]['explanation'] == a


def test_admission_time_and_reply_deadline_are_visible_when_reopening_each_possible_choice():
    result = propose(_LIMITS, wish=_WISH)
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '最終入場時刻と帰りの移動時間' in saved['content_text']
    assert '切り上げ' not in saved['content_text']
    questions = set()
    for row in saved['safe_projection']['scenarios']:
        action = row['nodes'][-2]['visible_label']
        assert action in saved['content_text'] and action.endswith('？') and action.count('？') == 1
        assert '土曜日の展覧会' in action and '今日中に' in action and '18時半までに' in action
        assert '19時' not in action and row['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        questions.add(action.split('。')[-1])
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-28T03:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    assert len(questions) == 3


@pytest.mark.parametrize('proposal', ['19時に家に着きます。', '明後日、友人に返事をします。'])
def test_do_not_rewrite_incompatible_outing_into_an_acceptable_one(proposal):
    result = propose(_LIMITS, proposal, _WISH)
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


def test_previous_unspecific_route_remains_readable(monkeypatch):
    with monkeypatch.context() as patched:
        patched.setattr(if_route, 'considering_invitation', lambda *a, **kw: False)
        earlier = propose(_LIMITS, wish=_WISH).artifact.to_storage()
    assert '最終入場時刻' not in earlier['content_text']
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier


@pytest.mark.parametrize('activity,admission', [('美術館', '最終入館時刻'), ('展覧会', '最終入場時刻')])
def test_arrival_is_only_a_preference_when_stated_as_one(activity, admission):
    wish = _WISH.replace('展覧会', activity)
    choices = propose(('今日中に返事をする。', '18時までに家に帰りたい。'), wish=wish)
    assert choices.status is EngineStatus.GENERATED
    text = choices.artifact.to_storage()['content_text']
    assert admission in text and '希望' in text and '切り上げ' not in text


@pytest.mark.parametrize('reply', ['次の場所まで何分かかるか', '移動と準備にかかる時間', '次の予定が始まる時刻'])
def test_check_can_be_a_complete_phrase(reply):
    assert short._theme(_THEME, _QUESTION, reply + 'を確認します。')[2] == reply


@pytest.mark.parametrize('body', ['何をきっかけに、途中で別のことをしたくなりますか？', 'どんなきっかけで、朝の過ごし方を途中で変えたくなりますか？'])
def test_morning_change_remains_a_condition_and_not_an_event(body):
    question = '予定のない休みの日の朝、' + body
    for reply in ('雨が降ってきたとき', '晴れてきたとき', '友人から連絡が来た時', '眠くなったとき'):
        assert short._theme(_THEME, question, reply + 'です。')[2] == reply
    for reply in ('きのう雨が降った。', '姉が眠くなったとき。', '友人に誘われたときではありません。'):
        assert not short._theme(_THEME, question, reply)


@pytest.mark.parametrize('past,current', [
    ('閉館までほとんど時間がなかった', '閉館までほとんど時間がない'),
    ('閉館までに作品をゆっくり見られなかった', '閉館までに展示をゆっくり見られない'),
    ('閉館までに見て回る時間がなかった', '閉館までに見て回る時間が取れない'),
])
def test_past_reason_is_usable_but_not_a_new_condition(past, current):
    answer = past + 'からです。'
    assert short._record_reasons(_ASK, answer) == (past,)
    context = [dict(text=answer)]
    assert if_route.invitation_conflict(context, _WISH, _LIMITS, current + 'ので、断ります。', ())
    assert not if_route.invitation_conflict(context, _WISH, _LIMITS, current + 'かどうか調べます。', ())


def test_selecting_invitation_excludes_the_other_answer_and_preserves_the_reply_date(
        choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    reason = '閉館までほとんど時間がなかったからです。'
    cue = '移動と準備にかかる時間です。'
    current, _, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='between_tasks', theme_angle='cue', theme_body=_BODY,
        answers_by_lane=[('records', reason), ('theme', cue)])
    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    link, = current['meta']['edges']
    decision = link['to_ref']

    async def proposals(prepared):
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [dict(anchors=[decision], text=reason)]
        assert cue not in prepared.messages_json
        selected, = if_route.selected_reflection_record_ids(prepared)
        assert answers[selected] == (_ASK, reason)
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も閉館までほとんど時間がないので、断ります。'
        conflict = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert conflict.status is EngineStatus.QUESTION_PENDING and not conflict.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body(dict(projection=current['meta']), count=3, key='gallery-reply'),
                branch_point_id=decision, branch_intent_text=_WISH, constraint_texts=list(_LIMITS), constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text']
    for row in restored['projection']['scenarios']:
        action = row['nodes'][1]['visible_label']
        assert '今日中に' in action and '18時半' in action and '展覧会' in action
        assert 'ほとんど時間がない' not in action and cue not in action
