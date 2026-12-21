"""Use only the reflection attached to the selected decision, and leave the next answer open."""
import asyncio
from copy import deepcopy
import json

import pytest

from test_analysis_if_reflection_context import saved_map  # noqa: F401
import analysis_if_route_service as service
import analysis_if_route_store as store
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_routes import OWNER, EngineStatus, if_route, packet, response
from test_analysis_if_service import request_body
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_reply_changes import _save_deep_answers


MEAL = ('また友人から食事に誘われた。次は友人に会いたい気持ちも、一人で休む時間も大切にしたい。'
        'どんなふうに返事をするか考えたい。')
WALK = '友人に散歩に誘われた。誘ってもらったから行くと決めずに、自分が行きたいかどうかを考えて返事をしたい。'
MOVIE = '友達から映画に誘われた。今度は自分の予定も大切にしながら、どう返事をするか考えたい。'
PAST = '友人から食事に誘われた。行くと返事したが、用事が入ったし、翌朝も早かったので、断った。'
OTHER = '友人から食事に誘われた。いったん断ったけど、予定が空いたし、久しぶりに会いたかったので、行くと答えた。'
LIMITS = {MEAL: ['先に入れた予定は変えない。', '明日までに自分から返事をする。'],
          WALK: ['今日中に自分から返事をする。', '先約の内容は伝えない。'],
          MOVIE: ['日曜日の予定は変えない。', '今日中に自分から返事をする。']}


@pytest.mark.parametrize('intent', [MEAL, WALK, MOVIE, WALK.replace('返事をしたい', '返事をしたいです')])
def test_wanting_to_reply_is_not_a_completed_reply(intent):
    assert if_route.considering_invitation(intent)


@pytest.mark.parametrize('other', [
    WALK.replace('返事をしたい', '返事をした'),
    MEAL.replace('次は', 'もう行くと決めた。次は'),
    MOVIE.replace('友達から', '兄が友達から'),
    MOVIE.replace('誘われた', '誘われたと聞いた'),
    '友人に食事に誘われた。私はすでに断ると決めました。どう返事をするか考えたい。',
])
def test_a_completed_or_someone_elses_decision_does_not_open_the_same_choices(other):
    assert not if_route.considering_invitation(other)


def _choices(prepared):
    data = packet(prepared)
    choices = [
        ('別の日を提案する自分', 'その日に都合がつかなければ、自分から別の日を提案します。',
         '別の日にお互いの都合が合うかは分かりません。', '別の日の予定を確かめること', '都合が合う日'),
        ('休む時間を残す自分', '予定表を開き、帰ってから一人で休む時間を取れるか確かめます。',
         '帰宅後にどれだけ時間が残るかは分かりません。', '予定を見直すこと', '帰宅できる時刻'),
        ('自分の希望を確かめる自分', '誘われていなくても自分から行きたいかどうかを考えます。',
         '返事の前に考える時間を取れるかは分かりません。', '自分の希望を言葉にすること', '考える時間'),
    ]
    for row, (title, action, unknown, effort, factor) in zip(data['scenarios'], choices, strict=True):
        row.update(label=title, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = action
        row['nodes'][2].update(text=unknown, unknown_reasons=[factor])
    return data


def test_reflecting_on_declining_an_invitation_does_not_bind_the_next_reply(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    current, _, answers = _save_deep_answers(
        db, monkeypatch, quote='行くと返事したが、結局断った', record_text='友人から食事に誘われた。行くと返事したが、結局断った。',
        scene='invitation', theme_body='行くかどうかの決め手になるのは、どんなことですか？',
        answers_by_lane=[('theme', OTHER), ('records', PAST)])
    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    projection = current['meta']
    decision, = [n['node_ref'] for n in projection['nodes'] if n['title'] == '断った']

    async def propose(prepared):
        material = json.loads(prepared.messages()[1]['content'])
        assert material['reflection_answers'] == [dict(anchors=[decision], text=PAST)]
        assert all(question not in prepared.messages_json for question, _ in answers.values())
        assert OTHER not in prepared.messages_json
        assert prepared.messages()[0]['content'].endswith(if_route.INVITATION_REPLY)
        data = _choices(prepared)
        for line in ('また用事が入ったので、断ります。', '今回も翌朝が早いので、断ります。',
                     '友人の都合だけで参加を決めます。', '来週まで返事を待ってもらいます。'):
            wrong = deepcopy(data)
            wrong['scenarios'][0]['nodes'][1]['text'] = line
            result = if_route.admit_if_model_response(prepared, response(prepared, wrong))
            assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        if prepared.request.branch_intent.text != MEAL:
            for i in (0, 2):
                row = data['scenarios'][i]
                step, point = row['nodes'][-2:]
                step['text'], point['text'] = point['text'], row['frictions'][0]
                if i == 2:
                    row['frictions'], row['unmodelled_factors'] = row['unmodelled_factors'], row['frictions']
            for change in ('label', 'frictions', 'factor', 'reason', 'point'):
                wrong = deepcopy(data)
                row = wrong['scenarios'][2]
                if change == 'label':
                    row['label'] = '別の日を提案する自分'
                elif change == 'frictions':
                    row['frictions'] = ['用事の確認']
                elif change == 'factor':
                    row['unmodelled_factors'] = ['別の日の予定']
                elif change == 'reason':
                    row['nodes'][-1]['unknown_reasons'] = ['別の日の予定']
                else:
                    row['nodes'][-1]['text'] = '別の日の予定を確かめること'
                result = if_route.admit_if_model_response(prepared, response(prepared, wrong))
                assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        return response(prepared, data)

    for i, (intent, limits) in enumerate(LIMITS.items()):
        body = dict(request_body(dict(projection=projection), count=3, key=f'again-{i}'),
                    branch_point_id=decision, branch_intent_text=intent, constraint_texts=limits, constraints_confirmed=True)
        created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=propose))
        assert created['status'] == 'GENERATED'
        displayed = created['projection']
        assert asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == displayed
        for index, row in enumerate(displayed['scenarios']):
            assert [e['visible_condition_labels'] for e in row['edges']] == [limits, []]
            past, action, unknown = [n['visible_label'] for n in row['nodes']]
            assert past == PAST and '翌朝も早かった' not in action + unknown
            assert ('食事', '散歩', '映画')[i] in action
            emphasis = (('会いたい気持ちを伝えて', '何時に帰れば', 'いつ会うかを分けて'),
                        ('次の誘いを待たずに', '行けるかどうかと行きたいかどうか', 'もし誰にも誘われていなかったら'),
                        ('日曜日の予定と重なるなら', '日曜日の予定はそのまま', '日曜日の予定と両立できるか'))
            assert emphasis[i][index] in action
            assert action.endswith('？') and action.count('？') == 1
            assert '分かりません。' not in action and unknown.endswith('分かりません。')
            if index == 2:
                assert row['frictions'] == ['自分の希望を言葉にすること']
                assert row['unmodelled_factors'] == ['考える時間']
            saved = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
                selected_scenario_ref=row['scenario_ref'], user_note='考えてみます。', idempotency_key=f'choice-{i}-{index}')))
            reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', saved['id']))
            assert reread['projection'] == saved['projection']


@pytest.mark.parametrize('proposal,allowed', [
    ('先約の内容を伝えます。', False),
    ('先約の内容は伝えずに返事をします。', True),
    ('明日の予定を確認してから返事をします。', True),
    ('来週なら会えると返事をします。', True),
    ('明日まで返事を待ってもらいます。', False),
    ('また用事が入ったら、断ります。', True),
    ('翌朝が早いか確かめます。', True),
])
def test_an_open_condition_and_the_date_of_the_invitation_are_not_a_late_reply(proposal, allowed):
    issue = if_route.invitation_conflict([dict(text=PAST)], WALK, LIMITS[WALK], proposal, ())
    assert (issue is None) == allowed


def test_an_identical_outing_can_mean_different_things_to_the_writer():
    from cocolon_meaning_experience_engine.cores.analysis.if_invitation_reply import _priority_questions
    one = _priority_questions(MEAL.replace('食事', '映画'), LIMITS[MOVIE])
    two = _priority_questions(WALK.replace('散歩', '映画'), LIMITS[MOVIE])
    three = _priority_questions(MOVIE, LIMITS[MOVIE])
    for key in one:
        texts = [one[key], two[key], three[key]]
        assert len(set(texts)) == 3 and all('映画' in text and '翌朝' not in text for text in texts)
        assert '日曜日' not in one[key] + two[key] and '日曜日' in three[key]
    assert not _priority_questions(MOVIE.replace('自分の予定', '兄の予定'), LIMITS[MOVIE])


@pytest.mark.parametrize('reflection', [True, False])
@pytest.mark.parametrize('limits', [('今日中に返事をする。',), tuple(LIMITS[WALK])])
def test_reply_deadline_even_without_past_answers_or_a_second_limit(saved_map, reflection, limits):
    from test_analysis_if_multiple_limits import scenario, RELEVANT_ID, RELEVANT_ANSWER

    base = saved_map['projection']['projection_of']
    wish = '同僚から食事に誘われた。先約がなくなって行けるようになった。自分が行きたいかどうかを考えて返事をしたい。'
    req = scenario(wish, limits, base_observed_map_ref=base, base_route_ref=if_route.observed_route_reference(base, 'n1'),
        base_projection_json=json.dumps(saved_map['projection'], ensure_ascii=False),
        base_private_evidence_json=json.dumps(saved_map['private'], ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: RELEVANT_ANSWER}, ensure_ascii=False) if reflection else '')
    prepared = if_route.prepare_if_model_request(req)
    instruction = prepared.messages()[0]['content']
    assert '二文' not in instruction and instruction.count('choice.text=') == 3
    assert instruction.count('unknown.text=') == 3
    # A request already started with the older template must remain readable.
    messages = prepared.messages()
    context = if_route._IF_REFLECTION_CONTEXT if reflection else if_route._IF_DISTINCT_REASONS
    messages[0]['content'] = (if_route._IF_SELF_OVER_TIME + context + if_route._IF_MULTIPLE_LIMITS
                              + if_route.INVITATION_REPLY_V1)
    seed = json.loads(prepared.base_seed_json)
    ref = if_route.commitment([if_route.if_request_binding(req), seed, messages])[7:]
    previous = if_route.AnalysisIfModelPrepared(req, 'analysis-if-request:' + ref,
                                               if_route._json(messages), prepared.base_seed_json)
    old = if_route.admit_if_model_response(previous, response(previous, _choices(previous)))
    assert old.status is EngineStatus.GENERATED
    data = _choices(prepared)
    invalid = deepcopy(data)
    invalid['scenarios'][0]['nodes'][1]['text'] = '明日になったら同僚に返信します。'
    conflict = if_route.admit_if_model_response(prepared, response(prepared, invalid))
    assert conflict.status is EngineStatus.QUESTION_PENDING
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    choices = saved['safe_projection']['scenarios']
    assert len(choices) == 3 and '行きたい気持ち' in saved['content_text']
    assert all(row['nodes'][1]['visible_label'].endswith('？') and row['required_conditions'] == list(limits)
               for row in choices)


@pytest.mark.parametrize('statement', ['もう断った。', '行くことにした。', '行けると返事をしたい。'])
def test_do_not_reopen_an_existing_choice(statement):
    assert not if_route.considering_invitation('友人から食事に誘われた。' + statement + 'どう返事をするか考えたい。')
