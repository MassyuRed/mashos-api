"""Separate a past invitation, a planning cue and a possible new outing."""
import asyncio
import json
from copy import deepcopy

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_if_invitation_return import DINNER, REVISED, EngineStatus, OWNER, if_route, propose, source
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, theme_run
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_EARLIER = '朝の支度にどれくらい時間を取れるか、翌朝の予定で何を確かめますか？'
_BODY = '前の晩に何を確かめて、朝の支度に使える時間を見積もりますか？'
_LEAD = '翌朝に予定があるとき、'
_QUESTION = _LEAD + _BODY
_RECORD = '友達にライブに誘われた。終演予定時刻と終電の時刻を確認してから断った。'
_ASK = '友達からライブに誘われ、終演予定時刻と終電の時刻を確認したあと、断ったのはなぜですか？'
_WISH = DINNER.replace('来週の夕食', '日曜日のライブ')


@pytest.mark.parametrize('items', [
    '終演予定時刻と終電の時刻', '開演時刻と終演予定時刻', '終演予定時刻と帰りの電車の時刻',
    '開場予定時間と開演予定時間', '開始予定時刻と会費', '集合予定時刻と交通費',
])
@pytest.mark.parametrize('reply', ['断った', '参加すると返事をした', '行かないことにした'])
@pytest.mark.parametrize('join', ['た。', 'て、'])
def test_times_are_checked_but_not_assumed_to_be_the_reason(items, reply, join):
    text = _RECORD.replace('終演予定時刻と終電の時刻', items).replace('断った', reply).replace('た。', join, 1)
    result, calls = run(material(record_source(text)), ask(quote=reply), 'そうした理由は何ですか？')
    q = result.candidate
    assert q and q.text == _ASK.replace('終演予定時刻と終電の時刻', items).replace('断った', reply)
    start, end = q.receipt['start'], q.receipt['end']
    assert text[start:end] == calls[-1][1]['citation']
    assert short._decision(text, q.text, start, end) == ('友達', 'ライブ', reply)
    assert not short._decision(text, q.text, start, end - 1)
    assert not short._decision(text, q.text.replace('友達', '同僚'), start, end)


@pytest.mark.parametrize('other', ['弟が断った', '断るつもりだ', '断ったわけではない', '断ったと聞いた', '先約があったので断った'])
def test_no_assumed_action_or_motive(other):
    text = _RECORD.replace('断った', other)
    result, _ = run(material(record_source(text)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [_EARLIER, _BODY, '朝の支度に使える時間を見積もるために、翌朝の予定の何を確かめますか？'])
def test_the_planning_cue_is_not_an_actual_time_or_an_estimate(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('sleep', 'cue'))
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]['answer_kind'] == 'cue' and calls[-1][1]['body'] == _BODY
    for full in (_QUESTION, '翌朝に予定があり夜の過ごし方を考えるとき、' + _EARLIER):
        for answer, value in [('家を出る時間です。', '家を出る時間'), ('何時に起きるかを確認します。', '何時に起きるか'),
                              ('集合時刻と駅までの移動時間です。', '集合時刻と駅までの移動時間'),
                              ('集合時刻。訂正、「集合時刻」ではなく「出発時刻」です。', '出発時刻')]:
            assert short._theme(_THEME, full, answer)[2] == value
            assert not short._theme(_THEME, _LEAD + '何時までに寝たいですか？', answer)
        for rejected in ('30分です。', '姉が起きる時間です。', '7時に起きます。', '出発時刻を調べました。',
                         '家を出る時間は確認しません。', '出発時刻。訂正、「集合時刻」ではなく「始業時刻」です。'):
            assert not short._theme(_THEME, full, rejected)


@pytest.mark.parametrize('reason,cue,value', [
    ('終電に間に合うか心配だった', '家を出る時間です。', '家を出る時間'),
    ('最終電車を逃しそうだった', '集合時刻。訂正、「集合時刻」ではなく「出発時刻」です。', '出発時刻'),
])
def test_separate_answers_reopen_with_their_original_questions(choice_sql_source, monkeypatch, reason, cue, value):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='sleep', theme_angle='cue', theme_body=_EARLIER,
        answers_by_lane=[('records', reason + 'からです。'), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, planned = view['meta']['overview']['primary_structures']
        assert past['description'] == f'終演予定時刻と終電の時刻を確認したあと、ライブの誘いを断りました。{reason}からです。'
        assert planned['description'] == f'翌朝の支度に使える時間を見積もる手がかりは「{value}」です。'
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


def test_show_time_and_reply_deadline_are_visible_when_reopening_each_possible_choice():
    result = propose(REVISED, wish=_WISH)
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '終演予定時刻と会場から家までの移動時間' in saved['content_text']
    assert '切り上げ' not in saved['content_text']
    questions = set()
    for row in saved['safe_projection']['scenarios']:
        action = row['nodes'][-2]['visible_label']
        assert action in saved['content_text'] and action.endswith('？') and action.count('？') == 1
        assert '日曜日のライブ' in action and '明日までに' in action and '21時半までに' in action
        assert '22時' not in action and row['edges'][0]['visible_condition_labels'] == list(REVISED)
        questions.add(action.split('。')[-1])
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-28T03:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    assert len(questions) == 3


@pytest.mark.parametrize('proposal', ['22時に家に着きます。', '明後日、友人に返事をします。'])
def test_do_not_rewrite_incompatible_outing_into_an_acceptable_one(proposal):
    result = propose(REVISED, proposal, _WISH)
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


@pytest.mark.parametrize('judgment,reason,verdict,accepted', [
    (_RECORD, '', '出題', True), (_RECORD[:-1], '', '出題', True),
    (_RECORD.split('。')[1] + '。', '', '出題', True),
    (_RECORD.split('。')[0], '', '出題', False),
    ('断った', '', '出題', False), (_RECORD[:-2], '', '出題', False),
    (_RECORD.replace('友達', '同僚'), '', '出題', False),
    (_RECORD.replace('断った', '断らなかった'), '', '出題', False),
    (_RECORD, '時間がなかった', '出題', False), (_RECORD, '', '回答済み', False),
])
def test_reviewer_may_include_the_invitation_only_with_the_exact_complete_reply(judgment, reason, verdict, accepted):
    result, calls = run(material(record_source(_RECORD)), ask(quote='断った'), 'そうしたのはなぜですか？',
                        reading={'本人の判断': judgment, '動機': reason, '判定': verdict})
    assert bool(result.candidate) == accepted
    if accepted:
        q = result.candidate
        start, end = q.receipt['start'], q.receipt['end']
        assert _RECORD[start:end] == calls[-1][1]['citation'] == _RECORD.split('。')[1]
        assert short._decision(_RECORD, q.text, start, end) == ('友達', 'ライブ', '断った')


@pytest.mark.parametrize('reply', ['断った', '行かないことにした'])
def test_if_inherits_only_the_past_answer_for_the_chosen_reply(choice_sql_source, sql_source, monkeypatch, reply):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    reason = '終電に間に合うか心配だったからです。'
    cue = '家を出る時間です。'
    saved, _, answers = _save_deep_answers(
        db, monkeypatch, quote=reply, record_text=_RECORD.replace('断った', reply), record_target=_ASK.replace('断った', reply),
        theme_name=_THEME, scene='sleep', theme_angle='cue', theme_body=_EARLIER,
        answers_by_lane=[('records', reason), ('theme', cue)])
    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    projection = saved['meta']
    link, = projection['edges']
    decision = link['to_ref']

    async def proposals(prepared):
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet.get('reflection_answers') == [dict(anchors=[decision], text=reason)]
        assert cue not in prepared.messages_json
        assert all(q not in prepared.messages_json for q, _ in answers.values())
        selected, = if_route.selected_reflection_record_ids(prepared)
        assert answers[selected] == (_ASK.replace('断った', reply), reason)
        seed = json.loads(prepared.base_seed_json)
        for mistake in ('wrong_link', 'different_event', 'other_reply', 'partial'):
            private = deepcopy(seed['private'])
            graph = private['graph']
            nodes = {node['node_ref']: node for node in graph['nodes']}
            if mistake == 'wrong_link':
                graph['edges'][0]['label'] = '別の回答'
            elif mistake == 'different_event':
                nodes[decision]['explanation'] = '友人に仕事を頼まれて断った。'
            elif mistake == 'other_reply':
                nodes[decision]['title'] = '別の判断'
            else:
                nodes[link['from_ref']]['evidence_refs'][0]['scalar_end'] -= 1
            assert not if_route._reflection_roots(private, seed['anchors'])
        data = _choices(prepared)
        wrong = deepcopy(data)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も終電に間に合わないので、友人に断りの返事をします。'
        conflict = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert conflict.status is EngineStatus.QUESTION_PENDING and conflict.artifact is None
        return response(prepared, data)

    body = dict(request_body(dict(projection=projection), count=3, key='show-reply'),
                branch_point_id=decision, branch_intent_text=_WISH, constraint_texts=list(REVISED), constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    reopened = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert reopened['projection'] == created['projection']
    assert reopened['content_text'] == created['content_text']
    for i, row in enumerate(reopened['projection']['scenarios']):
        action = row['nodes'][1]['visible_label']
        assert '終電' not in action and cue not in action
        assert '日曜日のライブ' in action and '明日までに' in action and '21時半までに' in action
        selected = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=row['scenario_ref'], user_note='考えてみます。', idempotency_key=f'show-choice-{i}')))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']


@pytest.mark.parametrize('phrase,allowed', [
    ('終電に間に合うか調べます。', True),
    ('もし終電に間に合わないなら、別の日に会うことを提案します。', True),
    ('今回も終電に間に合うか心配です。', False),
    ('終電に間に合うので、参加します。', False),
    ('終電に間に合うか不安なので、見送ります。', False),
    ('終電に間に合いません。', False),
    ('終電を逃すので、参加を見送ります。', False),
])
def test_an_earlier_concern_does_not_settle_the_next_journey(phrase, allowed):
    past = [dict(text='終電に間に合うか心配だったからです。')]
    assert (if_route.invitation_conflict(past, _WISH, REVISED, phrase, ()) is None) == allowed


@pytest.mark.parametrize('theme,scene,angle,before,after', [
    ('これからのこと', 'new_role', 'outcome',
     'もし引き受けたら、自分や周りのどんな変化を見て、その役割を選んでよかったと思いますか？',
     '気になる役割を引き受けたとしたら、自分や周りにどんな変化があれば、その役割を選んでよかったと思えますか？'),
    ('人間関係', 'conflict_repair', 'cue',
     '言い直す前に、あなたの言葉がどう伝わったかを確かめるために、相手に何を聞きますか？',
     '自分の言葉が相手に違って伝わったと気づいたとき、言い直す前に、相手の受け取り方を確かめるなら何を聞きますか？'),
])
def test_existing_answer_stays_bound_to_the_same_question(theme, scene, angle, before, after):
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES

    result, calls = theme_run(theme, before, choose_theme=select_theme_angle(scene, angle))
    previous = THEME_SCENES[theme][scene] + '、' + before
    assert result.candidate.text == after == THEME_DISPLAY_WORDING_CORRECTIONS[theme, previous]
    assert calls[-1][1]['answer_kind'] == angle
    assert (theme, '他の人が' + previous) not in THEME_DISPLAY_WORDING_CORRECTIONS
